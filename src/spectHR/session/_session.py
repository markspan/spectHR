# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/session/_session.py
"""
:class:`Session`, the root container for one physiological recording.

Architecture
------------
A ``Session`` owns three typed channel dicts (``samples``, ``events``,
``intervals``) and an epoch table.  The channel types,
:class:`~._core.Samples`, :class:`~._core.Events`,
:class:`~._core.Intervals`, are pure data; they know nothing about the
session.  The session is the sole owner; there are no circular references.

Computation flows one way::

    Session  →  AnalysisConfig  →  EpochContext  →  @epoch_metric

:meth:`Session.scoped_to` collapses all channels to a single epoch window
with zero copying and returns a ``Session`` with no epoch table, the
epoch IS the session.  This makes all channel operations naturally
epoch-scoped without any special casing in metric code.

:meth:`Session.epochs_table` evaluates every registered ``@epoch_metric``
and ``@epoch_metric_group`` for all active epochs and returns a
:class:`MetricsTable`.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import numpy as np

from spectHR.logger import logger
from spectHR.session._core import Events, Intervals, Samples

if TYPE_CHECKING:
    from spectHR.analysis.psd._config import PsdMethod

# ---------------------------------------------------------------------------
# Epoch
# ---------------------------------------------------------------------------

@dataclass
class Epoch:
    """A labelled time window within a recording."""

    label:  str
    start:  float
    end:    float
    active: bool = True

    @property
    def duration(self) -> float:
        return self.end - self.start


# ---------------------------------------------------------------------------
# TransferConfig, typed settings for the per-epoch transfer-function metrics
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TransferConfig:
    """Transfer-function metric settings for one analysis run.

    Carried by :class:`AnalysisConfig` and consumed by
    :attr:`~spectHR.analysis.epoch_context.EpochContext.transfer_result`.

    Attributes
    ----------
    input_signal
        Which channel drives the transfer input: ``"bp_sys"`` / ``"bp_dia"``
        select the blood-pressure channel, anything else selects respiration.
    min_coherence
        Coherence floor below which a band's gain/phase is masked.
    f_max
        Upper frequency bound of the analysis (Hz).
    bands
        ``{name: (low, high)}`` frequency bands the metric reports over.
    """

    input_signal:  str   = "bp_sys"
    min_coherence: float = 0.5
    f_max:         float = 0.5
    bands:         dict[str, tuple[float, float]] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# AnalysisConfig, typed replacement for workspace-dict kwargs
# ---------------------------------------------------------------------------

@dataclass
class AnalysisConfig:
    """All parameters needed to run epoch metrics.

    Replaces the scattered keyword arguments on
    ``Session.epochs_table``.  Build from a workspace dict
    via :meth:`from_workspace`.
    """

    psd_method:             PsdMethod | None = None
    rsa_lag_s:              float = 1.0
    rsa_max_ibi_deviation:  float | None = None
    rsa_max_rate_deviation: float | None = None
    b_point_guard_ms:       float = 30.0
    # None disables the transfer metrics for this run.
    transfer_config:        TransferConfig | None = None
    prsa_window:            int   = 30
    log_band_power:         bool  = False
    # Standard-deviation divisor N - sd_ddof: 0 (N, CARSPAN) or 1 (N - 1,
    # Task Force); see spectHR.analysis._dispersion.
    sd_ddof:                int   = 0

    @classmethod
    def from_workspace(cls, workspace: dict | None) -> AnalysisConfig:
        """Build from a raw workspace dict.

        A thin shim over :meth:`~spectHR.config.WorkspaceView.analysis_config`,
        which owns the single mapping from typed workspace settings to this flat
        metric-facing config.
        """
        from spectHR.config import WorkspaceView
        return WorkspaceView(workspace).analysis_config()


# ---------------------------------------------------------------------------
# MetricsTable
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MetricsTable:
    """Result of :meth:`Session.epochs_table`.

    Attributes
    ----------
    labels
        Epoch label for each row.  Shape ``(n_epochs,)``.
    columns
        Metric name for each column.  Length ``n_metrics``.
    values
        Float matrix, shape ``(n_epochs, n_metrics)``.  ``NaN`` when a
        metric could not be computed for an epoch.
    error_mask
        Boolean matrix parallel to :attr:`values`, ``True`` where the metric
        *raised* an exception (a real failure, logged when it happened) as
        opposed to legitimately returning ``NaN`` (e.g. too few IBIs to
        compute the metric).  A cell that is ``NaN`` with ``error_mask`` False
        is a valid "not enough data" result, not a bug.  ``None`` on the empty
        table.
    contexts
        ``label → EpochContext`` mapping.  Contexts carry cached PSD,
        RSA, and ICG results so an :class:`~spectHR.analysis.exporter.EpochExporter`
        can reuse them without recomputation.
    """

    labels:     np.ndarray
    columns:    list[str]
    values:     np.ndarray
    contexts:   dict[str, Any]
    error_mask: np.ndarray | None = None


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

@dataclass
class Session:
    """Root container for one physiological recording.

    Parameters
    ----------
    name
        Recording identifier (file name or study label).
    samples
        Continuous waveforms keyed by channel name.
        Conventional keys: ``"ecg"``, ``"resp"``, ``"bp"``, ``"icg"``.
    events
        Point-event series keyed by channel name.
        Conventional key: ``"hrv"`` for the R-peak series.
    intervals
        Labelled segment series keyed by channel name.
        Conventional key: ``"breath"`` for INH/EXH phases.
    epochs
        Named time windows.  Only ``active=True`` epochs are included in
        :meth:`epochs_table`.
    signal_map
        Which recorded channel each signal role uses and where the active
        beats came from (see :mod:`spectHR.dataset.signals`): ``{"ecg":
        "mlii", "resp": "resp (recorded)", "beats": "mlii"}``.  A role mapped
        to ``""`` is switched off.  Empty means everything is automatic.

    Code that derives a new session from an old one uses
    :func:`dataclasses.replace`, so fields added later (``signal_map``) are
    carried along rather than silently dropped.
    """

    name:       str
    samples:    dict[str, Samples]   = field(default_factory=dict)
    events:     dict[str, Events]    = field(default_factory=dict)
    intervals:  dict[str, Intervals] = field(default_factory=dict)
    epochs:     dict[str, Epoch]     = field(default_factory=dict)
    signal_map: dict[str, str]       = field(default_factory=dict)

    def __setstate__(self, state: dict) -> None:
        """Unpickle, giving sessions cached before ``signal_map`` existed one."""
        state.setdefault("signal_map", {})
        self.__dict__.update(state)

    # --- typed getters by convention ---
    #
    # These resolve a channel by its *canonical* key (plus a couple of close
    # synonyms).  Device-suffixed keys (``ecg-[vuams]``, ``dzdt-[…]``) are
    # aliased onto the canonical keys once, early in the load pipeline, by
    # :func:`spectHR.dataset.preprocessing.apply_canonical_channels`; the
    # device-aware resolvers it uses (``resolve_ecg`` / ``resolve_resp`` / …)
    # are the layer that knows the device-naming conventions.  After that step
    # these getters are all downstream code needs.

    @property
    def hrv(self) -> Events | None:
        return self.events.get("hrv")

    @property
    def breath(self) -> Intervals | None:
        return self.intervals.get("breath")

    @property
    def ecg(self) -> Samples | None:
        return self.samples.get("ecg")

    @property
    def resp(self) -> Samples | None:
        return self.samples.get("resp") or self.samples.get("respiration")

    @property
    def bp(self) -> Samples | None:
        return self.samples.get("bp") or self.samples.get("nibp")

    @property
    def icg(self) -> Samples | None:
        return self.samples.get("icg")

    # --- scoping ---

    def scoped_to(self, epoch_label: str) -> Session:
        """Return a new ``Session`` with every channel windowed to *epoch_label*.

        The returned session has an empty epoch table, it *is* the epoch.
        All windowing is zero-copy (O(log n) per channel).

        Example, per-breath RSA within one epoch::

            ep = session.scoped_to("A")
            for t0, t1 in ep.intervals["breath"].windows_of("INH"):
                phase_beats = ep.events["hrv"].window(t0, t1)
                rsa = compute_rsa(phase_beats, ...)
        """
        ep = self.epochs[epoch_label]
        return replace(
            self,
            name=f"{self.name}[{epoch_label}]",
            samples={k: v.window(ep.start, ep.end) for k, v in self.samples.items()},
            events={k: v.window(ep.start, ep.end) for k, v in self.events.items()},
            intervals={k: v.window(ep.start, ep.end) for k, v in self.intervals.items()},
            epochs={},
        )

    # --- epoch metrics table ---

    def epochs_table(self, config: AnalysisConfig | None = None) -> MetricsTable:
        """Evaluate every registered ``@epoch_metric`` for all active epochs.

        Reuses :class:`~spectHR.analysis.epoch_context.EpochContext` caching:
        PSD, RSA, and ICG results are computed at most once per epoch regardless
        of how many metrics request them.  A metric whose declared
        ``requires=`` channels the epoch lacks is not called: its cell is NaN,
        "not applicable", the same as the metric would return.

        Parameters
        ----------
        config
            Analysis parameters.  ``None`` uses :class:`AnalysisConfig` defaults.
        """
        from spectHR.analysis.epoch_context import EpochContext
        from spectHR.analysis.registry import group_specs, metric_specs

        config = config or AnalysisConfig()
        active = {k: v for k, v in self.epochs.items() if v.active}

        if not active or self.hrv is None:
            return MetricsTable(
                labels=np.array(list(active), dtype=object),
                columns=[],
                values=np.empty((len(active), 0)),
                contexts={},
                error_mask=np.empty((len(active), 0), dtype=bool),
            )

        metrics, groups = metric_specs(), group_specs()
        contexts: dict[str, EpochContext] = {}
        rows: list[dict[str, float]] = []
        # Per row, the columns whose metric *raised* (a real error), kept
        # apart from those legitimately NaN (too little data).
        row_errors: list[set[str]] = []
        for label in active:
            # Window every channel to the epoch once (zero-copy) and share it.
            scoped = self.scoped_to(label)
            ctx = contexts[label] = EpochContext(
                view=scoped.events["hrv"],
                bp_ts=scoped.bp,
                rsp_ts=scoped.resp,
                rsp_phases=scoped.breath,
                icg_ts=scoped.icg,
                ecg_ts=scoped.ecg,
                config=config,
            )
            row, errored = _evaluate(ctx, label, metrics, groups)
            rows.append(row)
            row_errors.append(errored)

        all_cols = list(dict.fromkeys(c for r in rows for c in r))
        matrix   = np.full((len(rows), len(all_cols)), np.nan)
        errmask  = np.zeros((len(rows), len(all_cols)), dtype=bool)
        col_idx  = {c: i for i, c in enumerate(all_cols)}
        for i, (row, errored) in enumerate(zip(rows, row_errors)):
            for col, val in row.items():
                matrix[i, col_idx[col]] = val
            for col in errored:
                errmask[i, col_idx[col]] = True

        return MetricsTable(
            labels=np.array(list(active), dtype=object),
            columns=all_cols,
            values=matrix,
            contexts=contexts,
            error_mask=errmask,
        )

    # --- preprocessing helpers (functional, return new Session) ---


def _evaluate(ctx, label: str, metrics: dict, groups: dict) -> tuple[dict[str, float], set[str]]:
    """One epoch's row: every metric and metric group evaluated on *ctx*.

    Returns ``(row, errored)``.  A metric whose ``requires=`` channels the
    epoch lacks is NaN without being called; ``None`` also means "not
    applicable".  A metric that raises is a genuine failure: it is logged,
    its cell is NaN and its name is in *errored*, so the table can tell it
    from an honest "not enough data".  A failing group drops its columns for
    the epoch (they are unknown), and is logged too.
    """
    row: dict[str, float] = {}
    errored: set[str] = set()
    for name, spec in metrics.items():
        if ctx.missing_channels(spec.requires):
            row[name] = np.nan
            continue
        try:
            value = spec.func(ctx)
            row[name] = np.nan if value is None else float(value)
        except Exception as exc:   # noqa: BLE001, one metric must not abort the table
            logger.warning("Epoch metric %r failed for epoch %r: %s: %s",
                           name, label, type(exc).__name__, exc)
            logger.debug("Traceback for metric %r (epoch %r):", name, label, exc_info=True)
            row[name] = np.nan
            errored.add(name)
    for name, spec in groups.items():
        if ctx.missing_channels(spec.requires):
            continue
        try:
            extra = spec.func(ctx)
            if isinstance(extra, dict):
                row.update({k: float(v) for k, v in extra.items()})
        except Exception as exc:   # noqa: BLE001
            logger.warning("Epoch metric group %r failed for epoch %r: %s: %s",
                           name, label, type(exc).__name__, exc)
            logger.debug("Traceback for metric group %r (epoch %r):", name, label,
                         exc_info=True)
    return row, errored

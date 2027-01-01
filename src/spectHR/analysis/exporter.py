# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/analysis/exporter.py
"""
EpochExporter: collect per-epoch PSD, profile, transfer and respiration
arrays for CSV / HDF5 export, plus the writers that serialise them.

Qt-free.  It reuses the cached :class:`~spectHR.analysis.epoch_context.EpochContext`
results from :meth:`~spectHR.session.Session.epochs_table` (``ctx.psd`` /
``ctx.rsa_beats`` / ``ctx.pep_detail`` and the epoch-scoped ``ctx.rsp_ts`` /
``ctx.bp_ts`` transfer inputs) so the export pass only recomputes the
profiles / transfers.

Public surface
--------------
EpochExporter(workspace, contexts).collect() -> dict[label, data]
write_results_csv(path, table), the per-epoch metrics table, one CSV row per epoch.
write_results_h5(path, table, epoch_data), every array + scalar, hierarchically.
"""
from __future__ import annotations

import csv
import datetime
import math
from pathlib import Path

import numpy as np

from spectHR._version import __version__
from spectHR.analysis.profile import (
    compute_band_power_profile,
    profile_band_data,
    profile_summary_scalars,
)
from spectHR.analysis.psd._band_power import band_power_rectangular
from spectHR.analysis.transfer import (
    compute_transfer,
    compute_transfer_profile,
    transfer_summary_scalars,
)
from spectHR.config import WorkspaceView
from spectHR.logger import logger


class EpochExporter:
    """Compute per-epoch export data, reusing :class:`EpochContext` caches.

    Parameters
    ----------
    workspace
        Raw workspace configuration dict (or ``None``).
    contexts
        ``dict[label, EpochContext]`` from :attr:`MetricsTable.contexts`
        (:meth:`~spectHR.session.Session.epochs_table`).  The PSD, RSA, and ICG
        computations on each context are already cached; only profile /
        transfer / transfer-profile computations are run fresh.
    """

    def __init__(self, workspace, contexts: dict) -> None:
        self._ws = WorkspaceView(workspace)
        self.contexts: dict = contexts

    @staticmethod
    def _transfer_input(ctx, input_signal: str):
        """Epoch-scoped transfer input + the *effective* signal name.

        Returns ``(timeseries, signal)``: the requested channel, but reverting
        to respiration when a BP input is requested on a recording without BP
        (mirrors :class:`~spectICL.widgets.grid.transfer` so the export matches
        what the dock shows).
        """
        sig = str(input_signal).lower()
        if sig.startswith(("rsp", "resp")):
            return ctx.rsp_ts, input_signal
        if sig.startswith("bp"):
            if ctx.bp_ts is None and ctx.rsp_ts is not None:
                return ctx.rsp_ts, "rsp"
            return ctx.bp_ts, input_signal
        return (ctx.rsp_ts or ctx.bp_ts), input_signal

    # ------------------------------------------------------------------

    def collect(self) -> dict[str, dict]:
        """Compute all per-epoch export data.

        Returns
        -------
        epoch_data : dict[str, dict]
            Mapping ``label → data`` where each value has keys:

            ``scalars``
                Profile / transfer scalar columns for the CSV.  (The
                ``@epoch_metric`` scalars are added by the caller.)
            ``psd``
                Dict with ``freqs``, ``power``, ``unit``, ``method``,
                ``freq_res``, ``bands`` (per-band sub-dict).
            ``profile``
                Sliding-window band-power profile dict, or ``None``.
            ``transfer``
                Transfer-function dict, or ``None`` (no RSP channel).
            ``transfer_profile``
                Transfer-profile dict, or ``None``.
            ``respiration``
                Per-breath RSA arrays dict, or ``None``.
            ``icg``
                PEP ensemble detail dict, or ``None``.
        """
        result: dict[str, dict] = {}
        for label, ctx in self.contexts.items():
            epoch: dict = {"scalars": {}}
            for section, build in (("psd", self._psd), ("profile", self._profile),
                                   ("transfer", self._transfer),
                                   ("transfer_profile", self._transfer_profile),
                                   ("respiration", self._respiration)):
                epoch[section] = None
                try:
                    epoch[section] = build(ctx, epoch["scalars"])
                except ValueError as exc:   # too little data (an epoch shorter than a window)
                    logger.info("No %s export for epoch %r: %s", section, label, exc)
                except Exception as exc:   # noqa: BLE001, one section must not sink the export
                    logger.warning("%s export failed for epoch %r: %s", section, label, exc)
            epoch["icg"] = ctx.pep_detail          # already computed for the table
            result[label] = epoch
        return result

    # -- sections: each returns its dict (or None) and may add CSV scalars ---

    def _psd(self, ctx, _scalars: dict) -> dict | None:
        """The epoch's spectrum (already computed for the table) and its bands."""
        psd, method = ctx.psd, self._ws.psd_method
        if psd is None or method is None:
            return None
        freqs, power = np.asarray(psd.freqs), np.asarray(psd.power)
        bands = {}
        for name, band in method.bands.items():
            mask = (freqs >= band.low) & (freqs <= band.high)
            bands[name] = {
                "freqs": freqs[mask],
                "power": power[mask],
                "integrated": float(band_power_rectangular(freqs, power, band.low, band.high)),
                "low": band.low,
                "high": band.high,
            }
        return {
            "freqs": freqs,
            "power": power,
            "unit": psd.unit or "",
            "psd_unit": (psd.unit or "").replace("/Hz", ""),
            "method": psd.method or "",
            "freq_res": float(freqs[1] - freqs[0]) if freqs.size > 1 else 0.0,
            "bands": bands,
        }

    def _profile(self, ctx, scalars: dict) -> dict:
        """The sliding-window band-power profile, and its summary scalars."""
        cfg = self._ws.profile_settings
        emit_bands, adaptive_band = self._ws.resolved_profile_bands
        profile = compute_band_power_profile(
            ctx.view,
            window_s=cfg["window_s"],
            step_s=cfg["step_s"],
            psd_method=self._ws.psd_method,
            adaptive_source=cfg["adaptive_source"],
            smooth_breath_freq=cfg["smooth_breath_freq"],
        )
        ts = np.asarray(profile.timestamps)
        t_rel = ts - (ts[0] - cfg["window_s"] / 2.0) if ts.size else ts   # from the epoch start
        scalars.update(profile_summary_scalars(
            profile, t_rel,
            emit_bands=emit_bands,
            window_s=cfg["window_s"],
            step_s=cfg["step_s"],
            adaptive_band_name=adaptive_band,
            adaptive_source=cfg["adaptive_source"],
        ))
        return {
            "timestamps": ts,
            "t_rel": t_rel,
            "unit": profile.unit or "",
            "method": profile.method or "",
            "window_s": cfg["window_s"],
            "step_s": cfg["step_s"],
            "adaptive_band": adaptive_band or "",
            "adaptive_source": cfg["adaptive_source"],
            "resp_freqs": (np.asarray(profile.resp_freqs, dtype=np.float64).ravel()
                           if profile.resp_freqs is not None else None),
            "bands": profile_band_data(profile, t_rel, emit_bands=emit_bands),
        }

    def _transfer_bands(self) -> dict[str, tuple[float, float]]:
        """The analysis bands' edges, as the transfer functions take them."""
        return {name: (float(spec["low"]), float(spec["high"]))
                for name, spec in self._ws.display_bands.items()
                if name != "FullRange" and "low" in spec and "high" in spec}

    def _transfer_args(self, ctx):
        """``(input series, effective input signal, bands)``, or ``None`` when
        the epoch has no input channel or no bands are configured."""
        cfg = self._ws.transfer_settings
        series, signal = self._transfer_input(ctx, str(cfg["input_signal"]))
        bands = self._transfer_bands()
        return (series, signal, bands) if series is not None and bands else None

    def _transfer(self, ctx, scalars: dict) -> dict | None:
        """The input → HR transfer function of the epoch, as the Transfer dock
        computes it, and its summary scalars."""
        args = self._transfer_args(ctx)
        if args is None:
            return None
        series, signal, bands = args
        cfg = self._ws.transfer_settings
        min_coh, f_max = float(cfg["min_coherence"]), float(cfg["f_max"])
        tf = compute_transfer(ctx.view, series, input_signal=signal, bands=bands,
                              min_coherence=min_coh, f_max=f_max)
        freqs, mod = np.asarray(tf.freqs), np.asarray(tf.modulus)
        pw, pu, coh = (np.asarray(tf.phase_wrapped), np.asarray(tf.phase_unwrapped),
                       np.asarray(tf.coherence))
        per_band = {}
        for name, (low, high) in bands.items():
            mask = (freqs >= low) & (freqs <= high)
            bt = (tf.band_results or {}).get(name)
            per_band[name] = {
                "freqs": freqs[mask],
                "modulus_raw": mod[mask],
                "phase_wrapped_raw": pw[mask],
                "phase_unwrapped_raw": pu[mask],
                "coherence_raw": coh[mask],
                "low": low,
                "high": high,
                "modulus": float(bt.modulus) if bt else np.nan,
                "phase_wrapped": float(bt.phase) if bt else np.nan,
                "phase_unwrapped": float(bt.phase_unwrapped) if bt else np.nan,
                "weighted_coherence": float(bt.weighted_coherence) if bt else np.nan,
                "n_points": int(bt.n_points) if bt else 0,
                "n_coherent": int(bt.n_coherent) if bt else 0,
            }
        scalars.update(transfer_summary_scalars(tf, min_coherence=min_coh, f_max=f_max))
        return {
            "input_signal": signal,
            "freqs": freqs,
            "modulus": mod,
            "phase_wrapped": pw,
            "phase_unwrapped": pu,
            "coherence": coh,
            "method": tf.method or "",
            "freq_resolution": float(tf.freq_resolution),
            "min_coherence": min_coh,
            "f_max": f_max,
            "bands": per_band,
        }

    def _transfer_profile(self, ctx, _scalars: dict) -> dict | None:
        """The sliding-window transfer function of the epoch, per band."""
        args = self._transfer_args(ctx)
        if args is None:
            return None
        series, signal, bands = args
        cfg = self._ws.transfer_settings
        window_s, step_s = float(cfg["window_s"]), float(cfg["step_s"])
        min_coh, f_max = float(cfg["min_coherence"]), float(cfg["f_max"])
        tfp = compute_transfer_profile(ctx.view, series, input_signal=signal, bands=bands,
                                       window_s=window_s, step_s=step_s,
                                       min_coherence=min_coh, f_max=f_max)
        return {
            "input_signal": signal,
            "timestamps": np.asarray(tfp.timestamps),
            "method": tfp.method or "",
            "window_s": window_s,
            "step_s": step_s,
            "min_coherence": min_coh,
            "f_max": f_max,
            "bands": {name: {
                "modulus": np.asarray(tfp.modulus[b]),
                "phase": np.asarray(tfp.phase[b]),
                "phase_unwrapped": np.asarray(tfp.phase_unwrapped[b]),
                "weighted_coherence": np.asarray(tfp.weighted_coherence[b]),
                "n_coherent": np.asarray(tfp.n_coherent[b], dtype=np.int32),
            } for b, name in enumerate(tfp.band_names)},
        }

    @staticmethod
    def _respiration(ctx, _scalars: dict) -> dict | None:
        """The per-breath RSA (already computed for the table)."""
        rsa = ctx.rsa_beats
        if rsa is None or rsa.size == 0:
            return None
        valid = np.isfinite(rsa) & (rsa > 0)
        return {
            "rsa": rsa,
            "rsa0": np.where(valid, rsa, 0.0),
            "breath_times": ctx.breath_times[:rsa.size],
            "lag_s": ctx.rsa_lag_s,
            "n_breaths": int(rsa.size),
            "n_valid": int(np.sum(valid)),
        }


# ---------------------------------------------------------------------------
# Writers, CSV (the metrics table) and HDF5 (all per-epoch arrays)
# ---------------------------------------------------------------------------


#: Token written into a metrics-table cell whose metric *raised* (a real
#: failure), to distinguish it from a legitimately-empty (NaN) cell, which
#: stays blank.  Kept as a named constant so downstream readers can match it.
ERROR_CELL_TEXT = "ERR"


def _fmt_csv(value) -> str:
    """Format a metrics-table cell for CSV (blank for NaN/None)."""
    if value is None:
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return "" if math.isnan(f) else f"{f:.6g}"


def _fmt_csv_bool(value) -> str:
    """Format a 1.0/0.0 metric as True/False for CSV (blank for NaN/None)."""
    if value is None:
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return "" if math.isnan(f) else ("True" if f else "False")


def write_results_csv(path, table) -> None:
    """Write the per-epoch metrics *table* to *path* as CSV (one row per epoch).

    *table* is the :class:`~spectHR.session.MetricsTable` from
    :meth:`Session.epochs_table` (``labels`` / ``columns`` / ``values``).

    A cell whose metric raised (``table.error_mask``) is written as
    :data:`ERROR_CELL_TEXT` rather than left blank, so a genuine failure is
    visible in the CSV and not mistaken for an honest "not enough data" NaN.
    """
    from spectHR.analysis.respiration_metrics import BOOLEAN_METRIC_COLUMNS
    path = Path(path)
    err = table.error_mask
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["epoch", *table.columns])
        for i, label in enumerate(table.labels):
            row = [str(label)]
            for c, col in enumerate(table.columns):
                if err is not None and err.size and err[i, c]:
                    row.append(ERROR_CELL_TEXT)
                    continue
                val = table.values[i, c] if table.values.size else None
                if col in BOOLEAN_METRIC_COLUMNS:
                    row.append(_fmt_csv_bool(val))
                else:
                    row.append(_fmt_csv(val))
            w.writerow(row)


def _h5_write_node(grp, data: dict) -> None:
    """Recursively write a nested dict of arrays / scalars into an h5 group.

    ``dict`` → sub-group, ``ndarray`` (or numeric sequence) → dataset, numeric /
    string scalar → attribute.  ``None`` is skipped.
    """
    for key, val in data.items():
        name = str(key)
        if isinstance(val, dict):
            _h5_write_node(grp.require_group(name), val)
        elif val is None:
            continue
        elif isinstance(val, np.ndarray):
            grp.create_dataset(name, data=np.asarray(val).ravel(),
                               compression="gzip", compression_opts=4)
        elif isinstance(val, (int, float, str, np.integer, np.floating, bool)):
            try:
                grp.attrs[name] = val
            except Exception:   # noqa: BLE001, unserialisable attr, skip
                grp.attrs[name] = str(val)
        else:
            arr = np.asarray(val)
            if arr.dtype.kind in "fiub":
                grp.create_dataset(name, data=arr.ravel())
            else:
                grp.attrs[name] = str(val)


#: Root group of the HDF5 export describing each column (underscore-prefixed
#: so it cannot be mistaken for an epoch).
COLUMNS_GROUP = "_columns"


def _power_unit(table) -> str:
    """Band-power unit the table was computed in (``"mMI²"`` / ``"ms²"``)."""
    for ctx in (getattr(table, "contexts", None) or {}).values():
        method = getattr(ctx, "psd_method", None)
        if method is not None:
            return str(getattr(method, "plot_units", "mMI²/Hz")).replace("/Hz", "").strip()
    return "mMI²"


def _write_column_info(group, columns, power_unit: str) -> None:
    """One sub-group per column, its declaration as attributes.

    ``label``, ``unit`` (band powers in *power_unit*), ``family``,
    ``decimals``, ``requires`` (comma-separated channel keys) and
    ``description``: what the metric's ``@epoch_metric`` declares, so the
    file explains its own numbers without spectHR at hand.
    """
    from spectHR.analysis.metric_info import metric_info

    for column in columns:
        info = metric_info(column)
        node = group.require_group(column)
        node.attrs["label"] = info.label
        node.attrs["unit"] = info.unit_for(power_unit)
        node.attrs["family"] = info.family
        node.attrs["decimals"] = int(info.decimals)
        node.attrs["requires"] = ",".join(sorted(c.value for c in info.requires))
        node.attrs["description"] = info.description


def write_results_h5(path, table, epoch_data: dict) -> None:
    """Write every per-epoch array and scalar to *path* as a hierarchical HDF5.

    Root carries export metadata (time, spectHR version, export format
    version) and a ``_columns`` group describing every column; each epoch is a
    group whose attributes are the metrics-table scalars (plus the
    profile/transfer summary scalars), with ``psd`` / ``profile`` /
    ``transfer`` / ``transfer_profile`` / ``respiration`` / ``icg`` sub-groups
    holding the arrays.

    Format version 4 added ``_columns`` and ``spectHR_version``.
    """
    import h5py


    path = Path(path)
    cols = list(table.columns)
    with h5py.File(path, "w") as hf:
        hf.attrs["exported_at"] = datetime.datetime.now().isoformat(timespec="seconds")
        hf.attrs["specthr_export_version"] = "4"
        hf.attrs["spectHR_version"] = __version__
        _write_column_info(hf.require_group(COLUMNS_GROUP), cols, _power_unit(table))

        for i, label in enumerate(table.labels):
            eg = hf.require_group(str(label))
            # Metrics-table scalars as epoch attributes.
            for c, col in enumerate(cols):
                v = table.values[i, c] if table.values.size else float("nan")
                if v is not None and not (isinstance(v, float) and math.isnan(v)):
                    eg.attrs[col] = float(v)

            ed = epoch_data.get(str(label), {})
            for k, v in (ed.get("scalars") or {}).items():
                try:
                    eg.attrs[k] = v
                except Exception:   # noqa: BLE001
                    eg.attrs[k] = str(v)
            for key in ("psd", "profile", "transfer", "transfer_profile",
                        "respiration", "icg"):
                node = ed.get(key)
                if node:
                    _h5_write_node(eg.require_group(key), node)

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/analysis/registry.py
"""
Epoch-metric registry: every per-epoch parameter, declared where it is computed.

A metric is a plain function decorated with :func:`epoch_metric`.  The
decorator registers it for :meth:`Session.epochs_table
<spectHR.session.Session.epochs_table>` *and* declares everything else the
program needs to know about it, so a new parameter is one function in one
place::

    @epoch_metric(label="RMSSD", unit="ms", family=Family.TIME_DOMAIN, decimals=1)
    def rmssd(series) -> float:
        \"\"\"Root mean square of successive differences.\"\"\"
        ...

    @epoch_metric(label="Pre-ejection period", unit="ms", family=Family.ICG,
                  decimals=1, requires=Channel.ICG)
    def pep(ctx) -> float:
        ...

What a declaration carries
--------------------------
* **Presentation**: label, unit, family and display precision, read by the
  Results table, the generated metric reference and any other front end
  (:mod:`spectHR.analysis.metric_info`).  The CSV keeps the raw column name,
  the function's ``__name__``.
* **Order**: within a family, metrics are shown in the order they are
  declared, so a module reads in the order the table shows it.
* **Required channels** (:class:`Channel`): the table does not call a metric
  whose epoch lacks a required channel; the cell is NaN ("not applicable"),
  exactly what the metric itself would return, without the work.  The
  requirement is also what the documentation and tooltips quote.
* **Description**: the first paragraph of the docstring.

Groups
------
:func:`epoch_metric_group` registers a *multi-column* metric whose column set
is data-driven (one column per configured frequency band).  Its declaration
lists the :class:`ColumnPattern` s its columns follow (``{band}_power`` …), so
those columns are presented, documented and linked back to the group without
any per-suffix table elsewhere.

Calling convention
------------------
A metric receives one positional argument: a bare ``series``-like (``.times``,
``.ibi``, ``.labels``) when called directly, or an
:class:`~spectHR.analysis.epoch_context.EpochContext` on the table path, which
offers the same series interface plus the epoch's other channels and cached
intermediate results.  It returns a value coercible to ``float``; ``None`` or
NaN means "not applicable".  A group always receives an ``EpochContext`` and
returns ``dict[str, float]`` (empty: no columns this epoch).

This module imports nothing beyond the standard library, so the headless
library and every front end can depend on it.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from enum import StrEnum
from itertools import count
from typing import Callable, Iterable, overload

__all__ = [
    "POWER_UNIT",
    "Channel",
    "ColumnPattern",
    "Family",
    "GroupSpec",
    "MetricSpec",
    "epoch_metric",
    "epoch_metric_group",
    "get_metric_groups",
    "get_metrics",
    "group_specs",
    "metric_specs",
    "ResolvedColumn",
    "resolve_column",
]

#: Placeholder for the band-power unit, which follows the PSD unit setting
#: (``"mMI²"`` or ``"ms²"``); front ends substitute it when displaying.
POWER_UNIT = "{power}"


class Family(StrEnum):
    """Metric families, in the order the Results table presents them."""

    HEART_RATE = "Heart rate and intervals"
    TIME_DOMAIN = "Time-domain variability"
    FREQUENCY = "Frequency domain"
    POINCARE = "Poincaré"
    NONLINEAR = "Non-linear and stationarity"
    PRSA = "Phase-rectified signal averaging"
    BLOOD_PRESSURE = "Blood pressure"
    RESPIRATION = "Respiration and RSA"
    ICG = "Cardiac timing (ICG)"
    TRANSFER = "Transfer function"
    ECG_WAVEFORM = "ECG waveform"
    REVIEW = "Beat review"
    OTHER = "Other"


class Channel(StrEnum):
    """A recording channel a metric can require, beyond the beat series.

    The values are the :class:`~spectHR.session.Session` channel keys.  The
    detected beats (``events["hrv"]``) are not listed: every metric has them,
    since the table is not built without them.
    """

    ECG = "ecg"                    #: continuous ECG (waveform metrics, Q-onset)
    RESPIRATION = "resp"           #: continuous respiration signal
    BREATH_PHASES = "breath"       #: detected inhalation/exhalation phases
    BLOOD_PRESSURE = "bp"          #: continuous (calibrated) blood pressure
    ICG = "icg"                    #: impedance cardiogram, dZ/dt

    @property
    def title(self) -> str:
        """Human-readable name, for documentation and tooltips."""
        return _CHANNEL_TITLES[self]


_CHANNEL_TITLES = {
    Channel.ECG: "ECG",
    Channel.RESPIRATION: "respiration",
    Channel.BREATH_PHASES: "breath phases",
    Channel.BLOOD_PRESSURE: "blood pressure",
    Channel.ICG: "ICG (dZ/dt)",
}

_Requires = Channel | Iterable[Channel] | None


def _channels(requires: _Requires) -> frozenset[Channel]:
    """Normalise a ``requires=`` argument (one channel or several) to a set."""
    if requires is None:
        return frozenset()
    if isinstance(requires, Channel):
        return frozenset({requires})
    return frozenset(Channel(c) for c in requires)


def _description(func: Callable) -> str:
    """First paragraph of *func*'s docstring, on one line."""
    doc = inspect.getdoc(func) or ""
    return " ".join(doc.split("\n\n")[0].split())


# One counter across metrics and groups, so declaration order is total.
_SEQUENCE = count()


@dataclass(frozen=True)
class MetricSpec:
    """Everything declared about one single-valued metric.

    Attributes
    ----------
    name
        Column name in the table and CSV (the function's ``__name__``).
    func
        The metric function.
    label, unit, family, decimals, boolean
        Presentation (see :mod:`spectHR.analysis.metric_info`).  ``unit`` may
        contain :data:`POWER_UNIT`; ``boolean`` marks a yes/no column stored
        as 1.0 / 0.0.
    requires
        Channels the epoch must have for the metric to apply.
    sequence
        Declaration order, used to order metrics within a family.
    """

    name: str
    func: Callable
    label: str
    unit: str
    family: Family
    decimals: int
    boolean: bool
    requires: frozenset[Channel]
    sequence: int

    @property
    def description(self) -> str:
        """First paragraph of the metric's docstring."""
        return _description(self.func)


@dataclass(frozen=True)
class ColumnPattern:
    """One kind of column a metric group emits, matched by name suffix.

    ``label`` is a template in which ``{band}`` is replaced by the upper-case
    band name (``"{band} power"`` → ``"LF power"``).  ``description`` is the
    column's own help text; empty means the group's docstring applies.
    """

    suffix: str
    label: str
    unit: str = ""
    family: Family = Family.OTHER
    decimals: int = 2
    description: str = ""

    def band_of(self, column: str) -> str | None:
        """The band prefix of *column* when it follows this pattern, else None."""
        if column.endswith(self.suffix) and len(column) > len(self.suffix):
            return column[: -len(self.suffix)]
        return None


@dataclass(frozen=True)
class GroupSpec:
    """Everything declared about one multi-column metric group."""

    name: str
    func: Callable
    columns: tuple[ColumnPattern, ...]
    requires: frozenset[Channel]
    sequence: int

    @property
    def description(self) -> str:
        """First paragraph of the group's docstring."""
        return _description(self.func)


_REGISTRY: dict[str, MetricSpec] = {}
_GROUP_REGISTRY: dict[str, GroupSpec] = {}


def _check_unique(name: str, registry: dict, kind: str) -> None:
    if name in registry:
        raise ValueError(
            f"{kind} '{name}' is already registered. "
            "Rename the function or remove the duplicate decorator."
        )


@overload
def epoch_metric(func: Callable, /) -> Callable: ...
@overload
def epoch_metric(
    *,
    label: str | None = ...,
    unit: str = ...,
    family: Family = ...,
    decimals: int = ...,
    boolean: bool = ...,
    requires: _Requires = ...,
) -> Callable[[Callable], Callable]: ...


def epoch_metric(
    func: Callable | None = None,
    /,
    *,
    label: str | None = None,
    unit: str = "",
    family: Family = Family.OTHER,
    decimals: int = 2,
    boolean: bool = False,
    requires: _Requires = None,
):
    """Register a single-valued per-epoch metric, with its declaration.

    Use with arguments (``@epoch_metric(label=..., unit=..., family=...)``)
    for a metric that ships with spectHR; the bare form (``@epoch_metric``)
    registers a quick plug-in under its own name in family *Other*.

    Parameters
    ----------
    label
        Human-readable name; defaults to the function name.
    unit
        Unit, empty when unitless; may contain :data:`POWER_UNIT`.
    family
        The :class:`Family` it is presented under.
    decimals
        Digits shown after the decimal point.
    boolean
        True for a yes/no column (1.0 / 0.0).
    requires
        A :class:`Channel`, or several, the epoch must have.

    Raises
    ------
    ValueError
        If a metric of the same name is already registered, so two modules
        cannot silently overwrite each other.

    Example
    -------
    >>> from spectHR.analysis.registry import Family, epoch_metric
    >>> @epoch_metric(label="Mean IBI ×2", unit="ms", family=Family.OTHER)
    ... def doubled_mean(series) -> float:
    ...     return 2 * float(series.ibi.mean())
    """
    def register(fn: Callable) -> Callable:
        name = fn.__name__
        _check_unique(name, _REGISTRY, "Epoch metric")
        _REGISTRY[name] = MetricSpec(
            name=name,
            func=fn,
            label=label or name,
            unit=unit,
            family=Family(family),
            decimals=int(decimals),
            boolean=bool(boolean),
            requires=_channels(requires),
            sequence=next(_SEQUENCE),
        )
        return fn

    return register(func) if func is not None else register


def epoch_metric_group(
    func: Callable | None = None,
    /,
    *,
    columns: Iterable[ColumnPattern] = (),
    requires: _Requires = None,
):
    """Register a **multi-column** per-epoch metric group.

    Unlike :func:`epoch_metric` (one function, one column), a group returns a
    ``dict[str, float]`` whose keys are column names, for parameters whose
    column *set* is data-driven: the workspace lets the researcher rename or
    add frequency bands, so ``{band}_power`` columns only exist once the bands
    are configured.  *columns* declares the patterns those names follow.

    A group is always called with an
    :class:`~spectHR.analysis.epoch_context.EpochContext`.  Keys that collide
    with a single-valued metric are dropped by the table, so the declared
    metric wins.

    Raises
    ------
    ValueError
        If a group of the same name is already registered.
    """
    def register(fn: Callable) -> Callable:
        name = fn.__name__
        _check_unique(name, _GROUP_REGISTRY, "Epoch metric group")
        _GROUP_REGISTRY[name] = GroupSpec(
            name=name,
            func=fn,
            columns=tuple(columns),
            requires=_channels(requires),
            sequence=next(_SEQUENCE),
        )
        return fn

    return register(func) if func is not None else register


def metric_specs() -> dict[str, MetricSpec]:
    """Every single-valued metric's declaration (``name → MetricSpec``)."""
    return dict(_REGISTRY)


def group_specs() -> dict[str, GroupSpec]:
    """Every metric group's declaration (``name → GroupSpec``)."""
    return dict(_GROUP_REGISTRY)


def get_metrics() -> dict[str, Callable]:
    """The registered metric functions (``name → function``)."""
    return {name: spec.func for name, spec in _REGISTRY.items()}


def get_metric_groups() -> dict[str, Callable]:
    """The registered group functions (``name → function``)."""
    return {name: spec.func for name, spec in _GROUP_REGISTRY.items()}


@dataclass(frozen=True)
class ResolvedColumn:
    """What a table column is: a metric, or one pattern of a group."""

    metric: MetricSpec | None = None
    group: GroupSpec | None = None
    pattern: ColumnPattern | None = None
    band: str = field(default="")


def resolve_column(column: str) -> ResolvedColumn | None:
    """Find the declaration behind table column *column* (``None`` if unknown).

    A single metric's own name resolves to its :class:`MetricSpec`; a group's
    name to its :class:`GroupSpec`; a data-driven column (``lf_power``) to the
    group and :class:`ColumnPattern` that emit it, with the band prefix.  The
    longest matching suffix wins, so patterns never shadow one another.
    """
    if column in _REGISTRY:
        return ResolvedColumn(metric=_REGISTRY[column])
    if column in _GROUP_REGISTRY:
        return ResolvedColumn(group=_GROUP_REGISTRY[column])
    best: ResolvedColumn | None = None
    for group in _GROUP_REGISTRY.values():
        for pattern in group.columns:
            band = pattern.band_of(column)
            longer = best is None or len(pattern.suffix) > len(best.pattern.suffix)
            if band is not None and longer:
                best = ResolvedColumn(group=group, pattern=pattern, band=band)
    return best

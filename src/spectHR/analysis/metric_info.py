# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/analysis/metric_info.py
"""
Presentation metadata for every Results-table column: label, unit, family and
display precision.

Each metric declares its presentation where it is computed, in its
``@epoch_metric(...)`` / ``@epoch_metric_group(columns=...)`` decoration
(:mod:`spectHR.analysis.registry`).  This module turns those declarations into
one flat :class:`MetricInfo` per column, so any front end (the Results dock, a
report generator) shows the same names, units and groupings.  It holds no
numbers and changes nothing about what is computed or exported: the CSV keeps
its raw column names.

Band-power units depend on the PSD unit setting, so they are written as
:data:`POWER_UNIT`, a placeholder the front end fills in (``"mMI²"`` or
``"ms²"``).

:func:`metric_info` never fails: an unknown column gets a neutral fallback, so
a metric registered with the bare ``@epoch_metric`` still shows, under
"Other" (``tests/test_metric_info.py`` flags any built-in metric left there).
"""
from __future__ import annotations

from dataclasses import dataclass

from spectHR.analysis.registry import POWER_UNIT, Channel, Family, resolve_column

__all__ = [
    "FAMILIES",
    "POWER_UNIT",
    "MetricInfo",
    "metric_info",
    "presentation_key",
    "requirement_text",
]

#: Metric families in presentation order (the values of :class:`Family`).
FAMILIES: tuple[str, ...] = tuple(family.value for family in Family)

# A group's column patterns sort just after the group's own declaration, in
# the order the patterns are listed; this step keeps them before the next one.
_PATTERN_STEP = 0.01


@dataclass(frozen=True)
class MetricInfo:
    """How to present one column.

    Attributes
    ----------
    key
        The raw column name (as in the CSV).
    label
        Human-readable name, e.g. ``"RMSSD"``.
    unit
        Unit, possibly containing :data:`POWER_UNIT`; empty when unitless.
    family
        One of :data:`FAMILIES`.
    decimals
        Digits after the decimal point when displayed.
    boolean
        True for a yes/no column (stored as 1.0 / 0.0).
    order
        Position within its family (lower first); see :func:`presentation_key`.
    requires
        Channels the column needs, beyond the beats (empty: none).
    description
        Help text: the metric's docstring, or the column pattern's own text.
    """

    key: str
    label: str
    unit: str
    family: str
    decimals: int = 2
    boolean: bool = False
    order: float = 0.0
    requires: frozenset[Channel] = frozenset()
    description: str = ""

    def unit_for(self, power_unit: str) -> str:
        """The unit with :data:`POWER_UNIT` replaced by *power_unit*."""
        return self.unit.replace(POWER_UNIT, power_unit)

    def heading(self, power_unit: str = "mMI²") -> str:
        """``"RMSSD (ms)"``, or just the label when unitless."""
        unit = self.unit_for(power_unit)
        return f"{self.label} ({unit})" if unit else self.label

    @property
    def requirement_text(self) -> str:
        """``"Needs ICG (dZ/dt)."``, or empty when nothing beyond the beats."""
        return requirement_text(self.requires)


def requirement_text(channels: frozenset[Channel]) -> str:
    """``"Needs ICG (dZ/dt)."`` for *channels*, or empty when there are none."""
    if not channels:
        return ""
    return "Needs " + " and ".join(sorted(channel.title for channel in channels)) + "."


def _band_title(band: str) -> str:
    return "Full range" if band.lower() == "fullrange" else band.upper()


def metric_info(column: str) -> MetricInfo:
    """Presentation metadata for the Results column *column* (never raises)."""
    resolved = resolve_column(column)
    if resolved is not None and resolved.metric is not None:
        spec = resolved.metric
        return MetricInfo(
            key=column, label=spec.label, unit=spec.unit, family=spec.family.value,
            decimals=spec.decimals, boolean=spec.boolean, order=float(spec.sequence),
            requires=spec.requires, description=spec.description,
        )
    if resolved is not None and resolved.pattern is not None:
        group, pattern = resolved.group, resolved.pattern
        offset = group.columns.index(pattern) * _PATTERN_STEP
        return MetricInfo(
            key=column,
            label=pattern.label.format(band=_band_title(resolved.band)),
            unit=pattern.unit, family=pattern.family.value, decimals=pattern.decimals,
            order=group.sequence + offset, requires=group.requires,
            description=pattern.description or group.description,
        )
    return MetricInfo(column, column, "", Family.OTHER.value, 3)


def presentation_key(column: str, position: int = 0) -> tuple[int, float, int]:
    """Sort key placing *column* in presentation order.

    Family first (:data:`FAMILIES`), then the metric's place within it (its
    declaration order), then *position* (its index in the table) to keep
    same-rank columns, such as one band's power after another's, in the
    table's own order.
    """
    info = metric_info(column)
    return FAMILIES.index(info.family), info.order, position

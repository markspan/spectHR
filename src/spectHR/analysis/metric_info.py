# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
# spectHR/analysis/metric_info.py
"""
Presentation metadata for every Results-table column: label, unit, family and
display precision.

The registry (:mod:`spectHR.analysis.registry`) knows *how* to compute each
metric; this module knows how to *present* it, so any front end (the Results
dock, a report generator) shows the same names, units and groupings.  It
holds no numbers and changes nothing about what is computed or exported: the
CSV keeps its raw column names.

Columns emitted by metric groups carry a band name (``lf_power``,
``hf_tf_coherence`` …) and are described by suffix.  Band-power units depend
on the PSD unit setting, so they are written as :data:`POWER_UNIT`, a
placeholder the front end fills in (``"mMI²"`` or ``"ms²"``).

:func:`metric_info` never fails: an unknown column gets a neutral fallback,
so a newly registered metric still shows, under "Other", until it is
described here (``tests/test_metric_info.py`` flags any undescribed metric).
"""
from __future__ import annotations

from dataclasses import dataclass, replace

__all__ = ["FAMILIES", "POWER_UNIT", "MetricInfo", "metric_info", "presentation_key"]

#: Placeholder for the band-power unit, which follows the PSD unit setting.
POWER_UNIT = "{power}"

#: Metric families in presentation order.
FAMILIES: tuple[str, ...] = (
    "Heart rate and intervals",
    "Time-domain variability",
    "Frequency domain",
    "Poincaré",
    "Non-linear and stationarity",
    "Phase-rectified signal averaging",
    "Blood pressure",
    "Respiration and RSA",
    "Cardiac timing (ICG)",
    "Transfer function",
    "ECG waveform",
    "Other",
)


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
    """

    key: str
    label: str
    unit: str
    family: str
    decimals: int = 2
    boolean: bool = False
    order: float = 0.0

    def unit_for(self, power_unit: str) -> str:
        """The unit with :data:`POWER_UNIT` replaced by *power_unit*."""
        return self.unit.replace(POWER_UNIT, power_unit)

    def heading(self, power_unit: str = "mMI²") -> str:
        """``"RMSSD (ms)"``, or just the label when unitless."""
        unit = self.unit_for(power_unit)
        return f"{self.label} ({unit})" if unit else self.label


_HR, _TD, _FD, _PC, _NL, _PRSA, _BP, _RSP, _ICG, _TF, _ECG, _OTHER = FAMILIES


def _m(key, label, unit, family, decimals=2, boolean=False) -> tuple[str, MetricInfo]:
    return key, MetricInfo(key, label, unit, family, decimals, boolean)


#: Every individually registered metric.
_METRICS: dict[str, MetricInfo] = dict([
    # Heart rate and intervals
    _m("count", "Valid intervals", "", _HR, 0),
    _m("mean", "Mean IBI", "ms", _HR, 1),
    _m("median", "Median IBI", "ms", _HR, 0),
    _m("min", "Minimum IBI", "ms", _HR, 0),
    _m("max", "Maximum IBI", "ms", _HR, 0),
    _m("mean_hr", "Mean heart rate", "bpm", _HR, 1),
    _m("sd_hr", "SD of heart rate", "bpm", _HR, 2),
    # Time-domain variability
    _m("rmssd", "RMSSD", "ms", _TD, 1),
    _m("sdnn", "SDNN", "ms", _TD, 1),
    _m("sdsd", "SDSD", "ms", _TD, 1),
    _m("nn50", "NN50", "", _TD, 0),
    _m("pnn50", "pNN50", "%", _TD, 1),
    _m("nn20", "NN20", "", _TD, 0),
    _m("pnn20", "pNN20", "%", _TD, 1),
    _m("cvnn", "CVNN", "%", _TD, 2),
    _m("cvsd", "CVSD", "%", _TD, 2),
    _m("hrv_ti", "HRV triangular index", "", _TD, 2),
    _m("tinn", "TINN", "ms", _TD, 1),
    # Frequency domain (fixed columns; per-band columns by suffix below)
    _m("total_power", "Total power", POWER_UNIT, _FD, 1),
    _m("lf_nu", "LF", "n.u.", _FD, 1),
    _m("hf_nu", "HF", "n.u.", _FD, 1),
    _m("ln_hf", "ln HF", f"ln {POWER_UNIT}", _FD, 2),
    _m("lf_hf_ratio", "LF/HF", "", _FD, 2),
    # Poincaré
    _m("sd1", "SD1", "ms", _PC, 1),
    _m("sd2", "SD2", "ms", _PC, 1),
    _m("sd_ratio", "SD1/SD2", "", _PC, 3),
    _m("ellipse_area", "Ellipse area", "ms²", _PC, 0),
    _m("csi", "CSI", "", _PC, 2),
    _m("cvi", "CVI", "", _PC, 2),
    _m("modified_csi", "Modified CSI", "ms", _PC, 1),
    _m("hra_gi", "Guzik's index", "%", _PC, 1),
    _m("hra_pi", "Porta's index", "%", _PC, 1),
    _m("hra_c1d", "C1d", "", _PC, 3),
    _m("hra_c2d", "C2d", "", _PC, 3),
    # Non-linear and stationarity
    _m("dfa_a1", "DFA α1", "", _NL, 3),
    _m("dfa_a2", "DFA α2", "", _NL, 3),
    _m("stationarity", "Drift (IBI–time r)", "", _NL, 3),
    _m("stationarity_z", "Stationarity z", "", _NL, 2),
    # Phase-rectified signal averaging
    _m("dc", "Deceleration capacity", "ms", _PRSA, 2),
    _m("ac", "Acceleration capacity", "ms", _PRSA, 2),
    # Blood pressure
    _m("bp_sbp", "Systolic BP", "mmHg", _BP, 1),
    _m("bp_dbp", "Diastolic BP", "mmHg", _BP, 1),
    _m("bp_pp", "Pulse pressure", "mmHg", _BP, 1),
    _m("bp_map", "Mean arterial pressure", "mmHg", _BP, 1),
    _m("sbp_sd", "SD of systolic BP", "mmHg", _BP, 2),
    _m("dbp_sd", "SD of diastolic BP", "mmHg", _BP, 2),
    # Respiration and RSA
    _m("resp_freq", "Breathing frequency", "Hz", _RSP, 3),
    _m("resp_rate_bpm", "Breathing rate", "breaths/min", _RSP, 1),
    _m("rrv", "Breath-duration SD", "s", _RSP, 2),
    _m("hf_resp_in_band", "Breathing within HF band", "", _RSP, 0, boolean=True),
    _m("resp_mvo", "Mean respiratory volume", "", _RSP, 2),
    _m("resp_svo", "Sampled respiratory volume", "", _RSP, 2),
    _m("rsa", "RSA (valid breaths)", "ms", _RSP, 1),
    _m("rsa0", "RSA (invalid as zero)", "ms", _RSP, 1),
    # Cardiac timing (ICG)
    _m("pep", "Pre-ejection period", "ms", _ICG, 1),
    _m("pep_b_ms", "B-point latency", "ms", _ICG, 1),
    _m("pep_c_ms", "C-point latency", "ms", _ICG, 1),
    _m("pep_q_ms", "Q-onset latency", "ms", _ICG, 1),
    _m("pep_n_beats", "PEP ensemble beats", "", _ICG, 0),
    _m("heather_index", "Heather index", "", _ICG, 2),
    # ECG waveform
    _m("twave_amplitude", "T-wave amplitude", "", _ECG, 2),
])

# Number each metric by its place above, so a family reads in that order.
_METRICS = {key: replace(info, order=float(i)) for i, (key, info) in enumerate(_METRICS.items())}

#: Group-emitted columns, matched by suffix: (suffix, label template, unit,
#: family, decimals, order).  ``{band}`` is filled with the upper-case band
#: name.  The per-band frequency columns sort ahead of the fixed ones (total
#: power, normalised units, ratio): powers, then shares, then peaks.
_FD_FIRST = _METRICS["total_power"].order - 0.9
_SUFFIXES: tuple[tuple[str, str, str, str, int, float], ...] = (
    ("_tf_modulus", "{band} transfer gain |H|", "", _TF, 2, 0.0),
    ("_tf_coherence", "{band} coherence", "", _TF, 2, 0.1),
    ("_tf_phase_w", "{band} phase", "rad", _TF, 2, 0.2),
    ("_peak_hz", "{band} peak frequency", "Hz", _FD, 3, _FD_FIRST + 0.2),
    ("_power", "{band} power", POWER_UNIT, _FD, 1, _FD_FIRST),
    ("_pct", "{band} share of power", "%", _FD, 1, _FD_FIRST + 0.1),
)


def metric_info(column: str) -> MetricInfo:
    """Presentation metadata for the Results column *column* (never raises)."""
    known = _METRICS.get(column)
    if known is not None:
        return known
    for suffix, label, unit, family, decimals, order in _SUFFIXES:
        if column.endswith(suffix) and len(column) > len(suffix):
            band = column[: -len(suffix)]
            pretty = "Full range" if band.lower() == "fullrange" else band.upper()
            return MetricInfo(column, label.format(band=pretty), unit, family,
                              decimals, order=order)
    return MetricInfo(column, column, "", _OTHER, 3)


def presentation_key(column: str, position: int = 0) -> tuple[int, float, int]:
    """Sort key placing *column* in presentation order.

    Family first (:data:`FAMILIES`), then the metric's place within it, then
    *position* (its index in the table) to keep same-rank columns, such as
    one band's power after another's, in the table's own order.
    """
    info = metric_info(column)
    return FAMILIES.index(info.family), info.order, position

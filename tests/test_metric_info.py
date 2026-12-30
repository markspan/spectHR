# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Tests for :mod:`spectHR.analysis.metric_info` (Results-table presentation)."""
from __future__ import annotations

import pytest

from spectHR.analysis.metric_info import (
    FAMILIES,
    POWER_UNIT,
    metric_info,
    presentation_key,
)
from spectHR.analysis.registry import get_metrics


def test_every_registered_metric_is_described():
    """A built-in metric declares its label, unit and family, never falling to Other."""
    undescribed = [name for name in get_metrics() if metric_info(name).family == "Other"]
    assert not undescribed, f"declare label= and family= in their @epoch_metric(...): {undescribed}"


@pytest.mark.parametrize("column, family, unit", [
    ("lf_power", "Frequency domain", POWER_UNIT),
    ("hf_pct", "Frequency domain", "%"),
    ("vlf_peak_hz", "Frequency domain", "Hz"),
    ("lf_tf_modulus", "Transfer function", ""),
    ("hf_tf_coherence", "Transfer function", ""),
    ("lf_tf_phase_w", "Transfer function", "rad"),
])
def test_group_columns_are_described_by_suffix(column, family, unit):
    info = metric_info(column)
    assert info.family == family and info.unit == unit
    assert column.split("_")[0].upper() in info.label


def test_full_range_band_reads_naturally():
    assert metric_info("FullRange_power").label == "Full range power"


def test_headings_carry_units():
    assert metric_info("rmssd").heading() == "RMSSD (ms)"
    assert metric_info("lf_hf_ratio").heading() == "LF/HF"            # unitless
    assert metric_info("lf_power").heading("ms²") == "LF power (ms²)"
    assert metric_info("ln_hf").heading("mMI²") == "ln HF (ln mMI²)"


def test_unknown_column_falls_back_without_raising():
    info = metric_info("brand_new_metric")
    assert info.family == "Other" and info.label == "brand_new_metric"


def test_presentation_order_groups_families_and_sorts_within():
    columns = ["lf_hf_ratio", "rmssd", "hf_power", "lf_power", "mean", "lf_pct", "sd1"]
    ordered = sorted(columns, key=lambda c: presentation_key(c, columns.index(c)))
    # families in FAMILIES order; within frequency: powers, shares, then ratio
    assert ordered == ["mean", "rmssd", "hf_power", "lf_power", "lf_pct",
                       "lf_hf_ratio", "sd1"]
    assert FAMILIES[0] == "Heart rate and intervals" and FAMILIES[-1] == "Other"


def test_boolean_metric_is_flagged():
    assert metric_info("hf_resp_in_band").boolean

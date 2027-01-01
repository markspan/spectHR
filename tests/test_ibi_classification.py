# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Tests for the interval classifier (:func:`classify_ibi`).

The rule under test: an interval is judged by its neighbours only. Were it part
of its own window, an outlier would widen the limits it is judged by.
"""
from __future__ import annotations

import numpy as np
import pytest

from spectHR.signal.ibi_classification import classify_ibi


def _series(n: int = 60, mean: float = 0.9, sd: float = 0.01) -> np.ndarray:
    """A calm resting series (s) in which no interval is an outlier."""
    return mean + sd * np.sin(np.arange(n) * 1.7)


def _labels(ibi: np.ndarray, **kwargs) -> np.ndarray:
    """Labels of *ibi*, which gets the trailing NaN that ``Events.ibi`` has."""
    full = np.append(ibi, np.nan)
    labels = np.full(full.size, "N", dtype=object)
    classify_ibi(full, labels, **kwargs)
    return labels[:-1]


def test_a_calm_series_is_normal():
    assert set(_labels(_series())) == {"N"}


def test_both_halves_of_a_split_interval_are_flagged():
    """Two equal outliers in one window never exceed 3 SD if they count themselves."""
    ibi = np.insert(_series(), 30, 0.45)
    ibi[31] = 0.45
    labels = _labels(ibi)
    assert list(labels[30:32]) == ["S", "S"]
    assert np.count_nonzero(labels != "N") == 2


@pytest.mark.parametrize("index", [0, 1, -2, -1])
def test_an_outlier_at_either_end_is_flagged(index):
    """The window shifts inwards at the ends; it holds no copies of the outlier."""
    ibi = _series()
    ibi[index] = 1.8
    labels = _labels(ibi)
    assert labels[index] == "L"
    assert np.count_nonzero(labels != "N") == 1


def test_a_perfectly_regular_series_is_normal():
    """Identical neighbours have an SD of zero: rounding error is no outlier."""
    assert set(_labels(np.diff(np.arange(200) * 0.8))) == {"N"}


@pytest.mark.parametrize("change, label", [(0.14, "N"), (0.16, "L"), (-0.14, "N"), (-0.16, "S")])
def test_the_sd_is_at_least_five_percent_of_the_mean(change, label):
    """In a regular stretch 3 SD is 15 % of the mean, however small the real SD."""
    ibi = np.full(60, 0.8)
    ibi[30] *= 1 + change
    assert _labels(ibi)[30] == label


def test_a_short_series_is_judged_by_its_other_intervals():
    ibi = _series(15)
    ibi[7] = 1.8
    assert list(np.flatnonzero(_labels(ibi) != "N")) == [7]


def test_too_few_neighbours_flag_nothing():
    """Half a window of neighbours is the least that gives usable limits."""
    ibi = _series(10)
    ibi[5] = 1.8
    assert set(_labels(ibi)) == {"N"}


def test_excluded_intervals_do_not_widen_the_limits():
    ibi = _series()
    ibi[28], ibi[30] = 5.0, 1.2
    labels = _labels(ibi)
    assert labels[28] == "TL"
    assert labels[30] == "L"


def test_short_then_long_is_an_ectopic_pair():
    ibi = _series()
    ibi[30], ibi[31] = 0.6, 1.2
    assert list(_labels(ibi)[30:32]) == ["SL", "L"]


@pytest.mark.parametrize("window_length", [1, 2, 7, 21, 500])
def test_any_window_length_is_accepted(window_length):
    assert set(_labels(_series(), window_length=window_length)) <= {"N", "S", "L", "SL", "SNS"}

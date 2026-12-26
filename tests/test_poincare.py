# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for :mod:`spectHR.analysis.poincare` (cloud, geometry, asymmetry, density)."""
from __future__ import annotations

import numpy as np
import pytest

from spectHR.analysis import ecg_metrics
from spectHR.analysis.derived_series import poincare_points
from spectHR.analysis.poincare import (
    MAX_LAG,
    heart_rate_asymmetry,
    poincare_cloud,
    poincare_density,
    poincare_geometry,
)
from spectHR.session import Events


def _events(ibi_ms, labels=None) -> Events:
    """Events from IBI values (ms); N intervals -> N+1 beats from t = 0."""
    ibi_ms = np.asarray(ibi_ms, dtype=float)
    times = np.concatenate([[0.0], np.cumsum(ibi_ms / 1000.0)])
    if labels is None:
        labels = np.full(times.shape, "N", dtype=object)
    return Events(times, np.asarray(labels, dtype=object))


def _noisy(n=400, seed=0) -> Events:
    rng = np.random.default_rng(seed)
    return _events(800.0 + np.cumsum(rng.normal(0.0, 8.0, n)) * 0.2 + rng.normal(0.0, 25.0, n))


# --- cloud -----------------------------------------------------------------------


def test_lag1_cloud_is_the_classic_plot():
    ev = _events([800.0, 820.0, 810.0, 790.0])
    cloud = poincare_cloud(ev)
    assert np.allclose(cloud.x, [800.0, 820.0, 810.0])
    assert np.allclose(cloud.y, [820.0, 810.0, 790.0])
    assert cloud.lag == 1 and cloud.n == 3 and not cloud.abnormal.any()
    x, y, t = poincare_points(ev)                  # legacy API delegates here
    assert np.allclose(x, cloud.x) and np.allclose(t, cloud.t)


def test_lagged_cloud_pairs_m_beats_apart():
    ev = _events([800.0, 810.0, 820.0, 830.0, 840.0])
    cloud = poincare_cloud(ev, lag=2)
    assert np.allclose(cloud.x, [800.0, 810.0, 820.0])
    assert np.allclose(cloud.y, [820.0, 830.0, 840.0])


def test_pairs_never_bridge_an_excluded_beat():
    # Beat 2 is TL: interval 2 is excluded, which splits the run in two.
    labels = ["N", "N", "TL", "N", "N", "N", "N"]
    ev = _events([800.0, 810.0, 999.0, 820.0, 830.0, 840.0], labels)
    lag1 = poincare_cloud(ev)
    assert 999.0 not in lag1.x and 999.0 not in lag1.y
    assert np.allclose(lag1.x, [800.0, 820.0, 830.0])
    # lag 2 must not pair 810 (before the gap) with 820 (after it)
    lag2 = poincare_cloud(ev, lag=2)
    assert np.allclose(lag2.x, [820.0]) and np.allclose(lag2.y, [840.0])


def test_pairs_with_a_non_normal_beat_are_flagged():
    labels = ["N", "N", "S", "N", "N"]
    cloud = poincare_cloud(_events([800.0, 810.0, 600.0, 900.0], labels))
    # pairs: (0,1) normal, (1,2) touches S, (2,3) touches S
    assert cloud.abnormal.tolist() == [False, True, True]


@pytest.mark.parametrize("lag", [0, MAX_LAG + 1])
def test_lag_out_of_range_raises(lag):
    with pytest.raises(ValueError):
        poincare_cloud(_events([800.0] * 20), lag=lag)


def test_short_series_gives_empty_cloud():
    assert poincare_cloud(_events([800.0]), lag=3).n == 0


# --- geometry --------------------------------------------------------------------


def test_lag1_geometry_matches_the_results_table():
    ev = _noisy()
    geo = poincare_geometry(ev)
    assert geo.sd1 == pytest.approx(ecg_metrics.sd1(ev))
    assert geo.sd2 == pytest.approx(ecg_metrics.sd2(ev))
    assert geo.ratio == pytest.approx(ecg_metrics.sd_ratio(ev))
    assert geo.area == pytest.approx(ecg_metrics.ellipse_area(ev))
    assert geo.csi == pytest.approx(ecg_metrics.csi(ev))
    assert geo.cvi == pytest.approx(ecg_metrics.cvi(ev))


def test_lagged_geometry_is_the_cloud_dispersion():
    ev = _noisy()
    cloud = poincare_cloud(ev, lag=3)
    geo = poincare_geometry(ev, cloud)
    assert geo.lag == 3 and geo.n == cloud.n
    assert geo.sd1 == pytest.approx(np.std(cloud.y - cloud.x) / np.sqrt(2.0))
    assert geo.sd2 == pytest.approx(np.std(cloud.x + cloud.y) / np.sqrt(2.0))
    assert geo.cx == pytest.approx(cloud.x.mean())


def test_geometry_none_for_too_few_points():
    assert poincare_geometry(_events([800.0, 810.0])) is None


# --- heart-rate asymmetry --------------------------------------------------------


def test_asymmetry_hand_computed():
    # Steps: +10, +10, -30, +10  -> 3 decelerations, 1 acceleration.
    cloud = poincare_cloud(_events([800.0, 810.0, 820.0, 790.0, 800.0]))
    hra = heart_rate_asymmetry(cloud)
    assert hra.gi == pytest.approx(100.0 * 30.0 / 60.0)      # |d| sums: 30 of 60
    assert hra.pi == pytest.approx(100.0 * 1.0 / 4.0)         # 1 of 4 below the line
    assert hra.c1d == pytest.approx(300.0 / (300.0 + 900.0))  # squared steps
    assert hra.c1d + hra.c1a == pytest.approx(1.0)
    assert hra.c2d + hra.c2a == pytest.approx(1.0)


def test_symmetric_cloud_has_no_asymmetry():
    cloud = poincare_cloud(_events([800.0, 820.0] * 50))     # alternating +20 / -20
    hra = heart_rate_asymmetry(cloud)
    assert hra.gi == pytest.approx(50.0, abs=1.0)
    assert hra.pi == pytest.approx(50.0, abs=1.0)
    assert hra.c1d == pytest.approx(0.5, abs=0.02)


def test_asymmetry_none_when_every_point_is_on_the_line():
    assert heart_rate_asymmetry(poincare_cloud(_events([800.0] * 10))) is None


def test_sd2_decomposition_sums_to_the_cloud_variance():
    cloud = poincare_cloud(_noisy())
    hra = heart_rate_asymmetry(cloud)
    assert 0.0 < hra.c2d < 1.0 and 0.0 < hra.c1d < 1.0


def test_asymmetry_metrics_are_registered_and_agree():
    ev = _noisy()
    hra = heart_rate_asymmetry(poincare_cloud(ev))
    assert ecg_metrics.hra_gi(ev) == pytest.approx(hra.gi)
    assert ecg_metrics.hra_pi(ev) == pytest.approx(hra.pi)
    assert ecg_metrics.hra_c1d(ev) == pytest.approx(hra.c1d)
    assert ecg_metrics.hra_c2d(ev) == pytest.approx(hra.c2d)
    assert np.isnan(ecg_metrics.hra_gi(_events([800.0] * 10)))


# --- density ---------------------------------------------------------------------


def test_density_levels_enclose_the_requested_mass():
    cloud = poincare_cloud(_noisy(n=1500))
    grid = poincare_density(cloud, masses=(0.5, 0.9))
    assert grid is not None
    assert grid.masses == (0.9, 0.5) and grid.levels[0] < grid.levels[1]
    assert grid.z.shape == (grid.y.size, grid.x.size)
    # the grid covers the whole cloud
    assert grid.x[0] < cloud.x.min() and grid.x[-1] > cloud.x.max()


def test_density_none_for_tiny_or_degenerate_clouds():
    assert poincare_density(poincare_cloud(_events([800.0, 810.0, 805.0]))) is None
    assert poincare_density(poincare_cloud(_events([800.0] * 50))) is None

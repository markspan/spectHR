# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/analysis/poincare.py
"""
Poincaré-plot analysis: the point cloud, its geometry, heart-rate asymmetry
and a density estimate.

This module is the single definition of every Poincaré quantity in spectHR.
The Results table's ``sd1`` / ``sd2`` / ``hra_*`` columns
(:mod:`spectHR.analysis.ecg_metrics`) and the Poincaré dock both call it, so
the plot can never show a different number from the table.

The cloud
---------
A Poincaré plot pairs every interval with the one *m* beats later,
``(IBIₙ, IBIₙ₊ₘ)``; *m* = 1 is the classic plot, larger lags expose
correlation over longer horizons ([Thakre & Smith 2006](#ref-thakre2006)).
Intervals are the artefact-aware ones from :mod:`spectHR.analysis.ibi_helpers`:
an excluded beat (``TL``/``T``) breaks the chain, and a pair is formed only
inside one unbroken run of valid intervals, so no pair bridges a gap.  Pairs
that involve a beat the classifier marked as non-normal (any label other than
``"N"``) are flagged, ectopy and missed beats form characteristic patterns
off the main cloud.

Geometry
--------
SD1 (short-term, perpendicular to the identity line) and SD2 (long-term, along
it) as in [Brennan et al. (2001)](#ref-brennan2001).  At lag 1 they are the
Results table's values exactly (SD2 via Brennan's identity, see
:func:`sd2_ms`); at larger lags they are the dispersions of the lagged cloud.
All standard deviations divide by N - ddof (the ``Statistics.sd_divisor``
setting, :mod:`spectHR.analysis._dispersion`; *N* by default), CARSPAN
parity, see the conventions in :mod:`spectHR.analysis.ecg_metrics`.

Heart-rate asymmetry
--------------------
Points above the identity line are decelerations (the interval lengthens),
points below are accelerations.  A healthy heart decelerates in more, smaller
steps and accelerates in fewer, larger ones; the indices quantify that:

* **GI**, Guzik's index ([Guzik et al. 2006](#ref-guzik2006)): the share (%)
  of the total distance to the identity line contributed by decelerations.
* **PI**, Porta's index ([Porta et al. 2008](#ref-porta2008)): the share (%)
  of off-line points that are accelerations.
* **C1d / C1a**, the deceleration / acceleration shares of SD1², and
  **C2d / C2a** of SD2² ([Piskorski & Guzik 2007](#ref-piskorski2007);
  [2011](#ref-piskorski2011)).  C1d > 0.5 is the usual healthy pattern.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from spectHR.analysis._dispersion import ddof_of, sd, var
from spectHR.analysis.ibi_helpers import ibi_ms_full_with_mask, successive_diffs_ms

__all__ = [
    "MAX_LAG",
    "PoincareCloud",
    "PoincareGeometry",
    "HeartRateAsymmetry",
    "DensityGrid",
    "poincare_cloud",
    "poincare_geometry",
    "heart_rate_asymmetry",
    "poincare_density",
    "sd1_ms",
    "sd2_ms",
]

#: Largest lag the lagged Poincaré plot offers.
MAX_LAG = 10

#: The classifier's label for a normal beat; every other label is flagged.
NORMAL_LABEL = "N"

#: Two intervals closer than this (ms) count as equal: the point lies *on* the
#: identity line.  IBIs come from subtracting floating-point beat times, so
#: "equal" intervals differ by ~1e-10 ms of rounding noise; without a tolerance
#: that noise would sort them at random into decelerations and accelerations.
#: It matters in practice: at a 100 Hz sampling rate IBIs are quantised to 10
#: ms and many consecutive intervals are genuinely equal.  1 ns is far below
#: any physiological or sampling resolution.
ON_LINE_TOL_MS = 1e-6

_SQRT_HALF = np.sqrt(0.5)


# ---------------------------------------------------------------------------
# SD1 / SD2 of the lag-1 plot (the Results-table definitions)
# ---------------------------------------------------------------------------


def sd1_ms(series, ddof: int | None = None) -> float:
    """Poincaré SD1 (ms): ``std(ΔIBI) / √2`` over adjacent valid intervals.

    The divisor is ``N - ddof``; by default the ``Statistics.sd_divisor``
    setting of an epoch context, *N* for a plain beat series.
    """
    return sd(successive_diffs_ms(series), ddof_of(series, ddof)) * _SQRT_HALF


def sd2_ms(series, ddof: int | None = None) -> float:
    """Poincaré SD2 (ms) via Brennan's identity ``SD2² = 2·Var(IBI) − ½·Var(ΔIBI)``.

    Uses every valid interval for ``Var(IBI)`` (CARSPAN parity), which is why
    it can differ slightly from the dispersion of the lag-1 cloud alone.  The
    divisor is as for :func:`sd1_ms`.
    """
    ibi_ms, valid = ibi_ms_full_with_mask(series)
    ibi_ms = ibi_ms[valid]
    d = successive_diffs_ms(series)
    if ibi_ms.size < 2 or not d.size:
        return np.nan
    k = ddof_of(series, ddof)
    value = 2.0 * var(ibi_ms, k) - 0.5 * var(d, k)
    return float(np.sqrt(value)) if value > 0.0 else np.nan


# ---------------------------------------------------------------------------
# The cloud
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PoincareCloud:
    """The ``(IBIₙ, IBIₙ₊ₘ)`` point cloud of one stretch of beats.

    Attributes
    ----------
    x, y
        ``IBIₙ`` and ``IBIₙ₊ₘ`` (ms), aligned.
    t
        R-peak time (s) of beat *n*, so a point can be traced back to the
        recording.
    abnormal
        True where either interval of the pair belongs to a non-normal beat.
    lag
        The lag *m*.
    """

    x: np.ndarray
    y: np.ndarray
    t: np.ndarray
    abnormal: np.ndarray
    lag: int = 1

    @property
    def n(self) -> int:
        """Number of points."""
        return int(self.x.size)


def poincare_cloud(events, lag: int = 1) -> PoincareCloud:
    """The lag-*lag* Poincaré cloud of an R-peak :class:`Events` channel.

    Raises ``ValueError`` for a lag outside ``1 .. MAX_LAG``.
    """
    if not 1 <= int(lag) <= MAX_LAG:
        raise ValueError(f"lag must be in 1..{MAX_LAG}, got {lag}")
    lag = int(lag)
    ibi_ms, valid = ibi_ms_full_with_mask(events)
    empty = np.array([], dtype=float)
    if ibi_ms.size <= lag:
        return PoincareCloud(empty, empty, empty, np.array([], dtype=bool), lag)

    # Number the unbroken runs of valid intervals; a pair must stay in one run.
    run_id = np.cumsum(~valid)
    pair_ok = valid[:-lag] & valid[lag:] & (run_id[:-lag] == run_id[lag:])

    labels = np.asarray(events.labels, dtype=object)
    normal = labels == NORMAL_LABEL
    abnormal = ~(normal[:-lag] & normal[lag:])
    times = np.asarray(events.times, dtype=float)
    return PoincareCloud(
        x=ibi_ms[:-lag][pair_ok],
        y=ibi_ms[lag:][pair_ok],
        t=times[:-lag][pair_ok],
        abnormal=abnormal[pair_ok],
        lag=lag,
    )


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PoincareGeometry:
    """SD1/SD2 ellipse of a cloud and the indices derived from it (ms)."""

    n: int
    lag: int
    sd1: float
    sd2: float
    cx: float
    cy: float

    @property
    def ratio(self) -> float:
        """SD1 / SD2."""
        return self.sd1 / self.sd2 if self.sd2 > 0 else np.nan

    @property
    def area(self) -> float:
        """Ellipse area ``π·SD1·SD2`` (ms²)."""
        return float(np.pi * self.sd1 * self.sd2)

    @property
    def csi(self) -> float:
        """Cardiac sympathetic index ``SD2 / SD1`` (Toichi et al. 1997)."""
        return self.sd2 / self.sd1 if self.sd1 > 0 else np.nan

    @property
    def cvi(self) -> float:
        """Cardiac vagal index ``log10(16·SD1·SD2)`` (Toichi et al. 1997)."""
        product = 16.0 * self.sd1 * self.sd2
        return float(np.log10(product)) if product > 0 else np.nan


def poincare_geometry(events, cloud: PoincareCloud | None = None,
                      lag: int = 1, ddof: int | None = None) -> PoincareGeometry | None:
    """SD1/SD2 geometry of the lag-*lag* cloud, or ``None`` below two points.

    At lag 1, SD1/SD2 are the Results-table values (:func:`sd1_ms`,
    :func:`sd2_ms`); at larger lags they are the cloud's own dispersions
    perpendicular to and along the identity line.  Pass a precomputed
    *cloud* to avoid building it twice.  *ddof* sets the SD divisor
    (:func:`sd1_ms`).
    """
    cloud = cloud if cloud is not None else poincare_cloud(events, lag)
    if cloud.n < 2:
        return None
    if cloud.lag == 1:
        sd1, sd2 = sd1_ms(events, ddof), sd2_ms(events, ddof)
    else:
        k = ddof_of(events, ddof)
        sd1 = sd(cloud.y - cloud.x, k) * _SQRT_HALF
        sd2 = sd(cloud.x + cloud.y, k) * _SQRT_HALF
    if not (np.isfinite(sd1) and np.isfinite(sd2)):
        return None
    return PoincareGeometry(
        n=cloud.n, lag=cloud.lag, sd1=sd1, sd2=sd2,
        cx=float(np.mean(cloud.x)), cy=float(np.mean(cloud.y)),
    )


# ---------------------------------------------------------------------------
# Heart-rate asymmetry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HeartRateAsymmetry:
    """Heart-rate-asymmetry indices of a cloud (see the module docstring).

    ``gi`` and ``pi`` are percentages; the ``c*`` contributions are fractions
    (``c1d + c1a == 1`` and ``c2d + c2a == 1``).
    """

    gi: float
    pi: float
    c1d: float
    c1a: float
    c2d: float
    c2a: float


def heart_rate_asymmetry(cloud: PoincareCloud) -> HeartRateAsymmetry | None:
    """Guzik, Porta and Piskorski-Guzik asymmetry of *cloud*.

    ``None`` when no point lies off the identity line (no asymmetry to
    measure).  Definitions, with ``dᵢ = (yᵢ − xᵢ)/√2`` the signed distance to
    the identity line (positive above: decelerations), ``Dᵢ = (xᵢ + yᵢ −
    2μ)/√2`` the signed distance along it from the mean ``μ``, and *n* the
    number of points::

        GI   = Σ_{d>0} |dᵢ| / Σ_{d≠0} |dᵢ| · 100
        PI   = #{d<0} / #{d≠0} · 100
        SD1d² = Σ_{d>0} dᵢ² / n          SD1a² = Σ_{d<0} dᵢ² / n
        SD2d² = (Σ_{d>0} Dᵢ² + ½ Σ_{d=0} Dᵢ²) / n,  SD2a² likewise
        C1d = SD1d² / (SD1d² + SD1a²)    C2d = SD2d² / (SD2d² + SD2a²)

    Points on the line add nothing to SD1 and are split equally between the
    two SD2 halves (Piskorski & Guzik 2011).

    Reading GI: at lag 1 the signed distances telescope, the deceleration and
    acceleration sums differ only by the net change in IBI across each unbroken
    run of beats, so GI stays close to 50 % on a stationary epoch.  C1d, the
    variance-based form, weights large steps more and is the more sensitive
    index of short-term asymmetry.
    """
    if cloud.n == 0:
        return None
    step = cloud.y - cloud.x
    step = np.where(np.abs(step) < ON_LINE_TOL_MS, 0.0, step)
    d = step * _SQRT_HALF
    above, below = d > 0, d < 0
    off = above | below
    if not off.any():
        return None
    mu = 0.5 * (float(np.mean(cloud.x)) + float(np.mean(cloud.y)))
    big_d2 = ((cloud.x + cloud.y - 2.0 * mu) * _SQRT_HALF) ** 2
    on_line = big_d2[~off].sum() * 0.5

    abs_d = np.abs(d)
    gi = 100.0 * abs_d[above].sum() / abs_d[off].sum()
    pi = 100.0 * below.sum() / off.sum()
    sd1d2, sd1a2 = (d[above] ** 2).sum(), (d[below] ** 2).sum()
    sd2d2, sd2a2 = big_d2[above].sum() + on_line, big_d2[below].sum() + on_line
    sd2_total = sd2d2 + sd2a2
    c2d = sd2d2 / sd2_total if sd2_total > 0 else np.nan
    return HeartRateAsymmetry(
        gi=float(gi), pi=float(pi),
        c1d=float(sd1d2 / (sd1d2 + sd1a2)), c1a=float(sd1a2 / (sd1d2 + sd1a2)),
        c2d=float(c2d), c2a=float(1.0 - c2d) if np.isfinite(c2d) else np.nan,
    )


# ---------------------------------------------------------------------------
# Density (highest-density-region contours)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DensityGrid:
    """A kernel-density estimate of a cloud on a regular grid.

    ``z[i, j]`` is the density at ``(x[j], y[i])``.  ``levels`` are the density
    thresholds enclosing the matching ``masses`` of the points (ascending
    levels, so descending masses): the boundary of a highest-density region.
    """

    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    levels: tuple[float, ...]
    masses: tuple[float, ...]


def poincare_density(
    cloud: PoincareCloud,
    masses: tuple[float, ...] = (0.5, 0.9),
    grid: int = 64,
    max_points: int = 2000,
    pad: float = 0.15,
) -> DensityGrid | None:
    """Gaussian KDE of *cloud* with highest-density-region levels.

    The contour at mass *p* encloses the densest region holding a fraction
    *p* of the points (estimated from the density at the points themselves,
    so it needs no numerical integration).  At most *max_points* points (a
    fixed-seed random subset) feed the estimate, keeping it fast for long
    recordings.  ``None`` for fewer than 10 points or a degenerate cloud
    (no spread, or perfectly collinear).
    """
    from scipy.stats import gaussian_kde  # heavy import, only when asked for

    if cloud.n < 10:
        return None
    pts = np.vstack([cloud.x, cloud.y])
    if np.ptp(pts, axis=1).min() < ON_LINE_TOL_MS:     # no spread: nothing to estimate
        return None
    if cloud.n > max_points:
        pick = np.random.default_rng(0).choice(cloud.n, size=max_points, replace=False)
        pts = pts[:, pick]
    try:
        kde = gaussian_kde(pts)
    except (np.linalg.LinAlgError, ValueError):
        return None

    lo, hi = pts.min(axis=1), pts.max(axis=1)
    span = np.maximum(hi - lo, 1.0)
    gx = np.linspace(lo[0] - pad * span[0], hi[0] + pad * span[0], grid)
    gy = np.linspace(lo[1] - pad * span[1], hi[1] + pad * span[1], grid)
    xx, yy = np.meshgrid(gx, gy)
    z = kde(np.vstack([xx.ravel(), yy.ravel()])).reshape(xx.shape)

    at_points = kde(pts)
    ordered = sorted(masses, reverse=True)                # 0.9 first: lowest level
    levels = [float(np.quantile(at_points, 1.0 - m)) for m in ordered]
    if any(b <= a for a, b in zip(levels, levels[1:])):   # contour needs increasing
        return None
    return DensityGrid(x=gx, y=gy, z=z, levels=tuple(levels), masses=tuple(ordered))

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/signal/ibi_classification.py
"""
Standalone IBI classification algorithm.

The rolling-window beat-label assignment logic, kept as a pure function so it
is independently testable.  :meth:`spectHR.session.Events.detect` and the
re-classification helpers call it with the IBI and label arrays.

Public surface
--------------
classify_ibi(ibi_sec, labels, *, window_length, n_std, max_ibi_sec) -> None
    Classify inter-beat intervals and write labels in-place.
"""
from __future__ import annotations

import numpy as np

from spectHR.logger import logger

__all__ = ["MIN_SD_SHARE", "classify_ibi"]

#: The SD behind the limits is at least this share of the local mean, CARSPAN's
#: ``MinSD`` of 5 %. Without it a very regular stretch, whose SD is close to
#: zero, would have its smallest deviations flagged.
MIN_SD_SHARE = 0.05


def _neighbour_windows(values: np.ndarray, window_length: int) -> np.ndarray:
    """One row per interval: its window of intervals, without the interval itself.

    The window holds *window_length* intervals centred on the tested one. Near
    the ends of the series it shifts inwards instead of being padded, so every
    interval is compared with as many real neighbours as any other. A series
    shorter than the window is one window.

    Parameters
    ----------
    values : np.ndarray
        Intervals, length N, with NaN where an interval may not contribute.
    window_length : int
        Window size in intervals, the tested interval included.

    Returns
    -------
    np.ndarray
        Shape ``(N, min(window_length, N))``, NaN at the tested interval.
    """
    n = values.size
    width = min(window_length, n)
    index = np.arange(n)
    start = np.clip(index - window_length // 2, 0, n - width)
    windows = np.lib.stride_tricks.sliding_window_view(values, width)[start]  # a copy
    windows[index, index - start] = np.nan
    return windows


def _thresholds(
    values: np.ndarray, window_length: int, n_std: float
) -> tuple[np.ndarray, np.ndarray]:
    """Lower and upper limit for each interval, from its neighbours only.

    The limits are ``mean ± n_std * SD`` (population SD, as CARSPAN), with an SD
    of at least :data:`MIN_SD_SHARE` of the mean. They are infinite, so that
    nothing is flagged, where fewer than half a window of valid neighbours is
    left to estimate them from.
    """
    windows = _neighbour_windows(values, window_length)
    enough = np.count_nonzero(~np.isnan(windows), axis=1) >= max(2, window_length // 2)
    lower = np.full(values.size, -np.inf)
    upper = np.full(values.size, np.inf)
    if enough.any():
        mean = np.nanmean(windows[enough], axis=1)
        sd = np.maximum(np.nanstd(windows[enough], axis=1), MIN_SD_SHARE * mean)
        margin = n_std * sd
        lower[enough] = mean - margin
        upper[enough] = mean + margin
    return lower, upper


def classify_ibi(
    ibi_sec: np.ndarray,
    labels: np.ndarray,
    *,
    window_length: int   = 20,
    n_std:         float = 3.0,
    max_ibi_sec:   float = 2.5,
) -> None:
    """Classify inter-beat intervals and write beat labels in-place.

    Operates on *labels* in-place: the array is modified and nothing is
    returned. Passes through quietly when *ibi_sec* is empty.

    Labels written
    --------------
    ``"N"``   - normal
    ``"L"``   - long (above rolling upper threshold)
    ``"S"``   - short (below rolling lower threshold)
    ``"TL"``  - too long (> *max_ibi_sec*); excluded from statistics
    ``"SL"``  - short-then-long pattern (ectopic pair)
    ``"SNS"`` - short-normal-short pattern (compensatory pause pair)
    ``"T"``   - degenerate (NaN or <= 0)

    Parameters
    ----------
    ibi_sec : np.ndarray
        Inter-beat intervals in seconds, length N. The last element is
        typically NaN (the per-beat alignment sentinel from ``Events.ibi``).
    labels : np.ndarray
        Label array of the same length N. Modified in-place; earlier labels
        do not influence the result.
    window_length : int
        Size in beats of the centred rolling window for the local mean and
        SD, the tested interval included. When ``N < window_length`` the whole
        series is the window (short-series fallback).
        Loaded from ``workspace["CardioParameters"]["IbiClassification"]
        ["window_length"]``. Default 20, the application default
        (:class:`~spectHR.config.CardioParams`; a test keeps them equal).
    n_std : float
        Threshold width in standard deviations: ``mean ± n_std * std``
        defines the S/L boundaries, with an SD of at least
        :data:`MIN_SD_SHARE` of the mean. At the default of 3.0 an interval
        within 15 % of the local mean is therefore never flagged.
    max_ibi_sec : float
        Absolute ceiling in seconds. IBIs longer than this are labeled
        ``"TL"`` before rolling statistics are computed, so large
        artefacts do not distort the local thresholds. Default 2.5.

    Algorithm
    ---------
    Step 1  Tag degenerate beats (NaN or <= 0) as ``"T"`` and beats
            exceeding *max_ibi_sec* as ``"TL"``.
    Step 2  Build *ibi_stats*: a copy of *ibi_sec* with T/TL intervals
            replaced by NaN so they do not bias rolling statistics.
    Step 3  Limits: the mean and SD of each interval's neighbours, the
            window of *window_length* beats around it **without the interval
            itself**, with an SD of at least MIN_SD_SHARE of the mean. Near
            the ends the window shifts inwards; a short series
            (N < window_length) is one window.
    Step 4  Pointwise classification: each non-T/TL beat is labeled
            ``"L"``, ``"S"``, or ``"N"`` based on its position relative
            to its limits.
    Step 5  A short series stops here, without the sequence heuristics.
    Step 6  Sequence heuristics: a ``"S"`` followed immediately by
            ``"L"`` becomes ``"SL"``; a ``"S"``-``"N"``-``"S"`` triplet
            labels the first ``"S"`` as ``"SNS"``.
    Step 7  Log a per-label count summary at INFO level.

    Notes
    -----
    The tested interval is left out of its own mean and SD, as in CARSPAN
    (``TDataCorrect.SetRunningMeanAndStdDev``: "Exclude value at Index from
    mean and SD calculation"). Included, an outlier widens the limits it is
    judged by: in a window of 20, one outlier reaches at most 4.4 SD and two
    equal ones at most 3.0 SD however large they are, so at the default of
    3 SD the two halves of an interval split by an extra beat could never be
    flagged. Other outliers in the window still widen the limits; CARSPAN also
    leaves out the intervals it has already flagged, this classifier does not.
    """
    n = ibi_sec.size
    if n == 0:
        return

    # Step 1: degenerate and too-long
    degenerate = np.isnan(ibi_sec) | (ibi_sec <= 0)
    labels[degenerate] = "T"
    too_long = ibi_sec > max_ibi_sec
    labels[too_long] = "TL"

    # Step 2: IBI array for statistics (exclude T and TL)
    ibi_stats = ibi_sec.astype(float, copy=True)
    excluded = degenerate | too_long
    ibi_stats[excluded] = np.nan

    if np.all(np.isnan(ibi_stats)):
        return

    # Step 3: limits from each interval's neighbours
    lower, upper = _thresholds(ibi_stats, window_length, n_std)

    # Step 4: pointwise classification. Decided by the interval, never by the
    # label it came in with: a repaired interval must lose its "T" or "TL".
    for i in range(n):
        if excluded[i]:
            continue
        labels[i] = (
            "L" if ibi_sec[i] > upper[i] else "S" if ibi_sec[i] < lower[i] else "N"
        )

    # Step 5: short-series fallback
    if n < window_length:
        return

    # Step 6: sequence heuristics
    for i in range(n - 1):
        if labels[i] == "S" and labels[i + 1] == "L":
            labels[i] = "SL"
    for i in range(n - 2):
        if labels[i] == "S" and labels[i + 1] == "N" and labels[i + 2] == "S":
            labels[i] = "SNS"

    # Step 7: summary
    unique, counts = np.unique(labels, return_counts=True)
    logger.info(f"IBI classification summary (n_IBI={n}):")
    for lab, cnt in zip(unique, counts):
        logger.info(f"  {lab}: {cnt}")

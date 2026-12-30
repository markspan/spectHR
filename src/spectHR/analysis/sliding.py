# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The sliding-window steps shared by the profile, spectrogram and transfer
profile analyses.

An epoch is cut into overlapping windows (:func:`window_grid`, CARSPAN's
``GetNrOfProfiles`` / ``GetProfileData``), a spectrum is estimated per window
(:func:`window_psds`), and, for an adaptive (respiration-following) band, the
breathing frequency per window (:func:`breathing_frequencies`).
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np

from spectHR.analysis._smoothing import smooth3 as _ma3
from spectHR.analysis._smoothing import smooth3_triangular as _tri3
from spectHR.analysis.psd._config import PsdMethod
from spectHR.analysis.psd._engine import PSDEngine
from spectHR.logger import logger
from spectHR.signal.respiration import mean_breath_frequency_hz

__all__ = ["breathing_frequencies", "smoothed_ignoring_nan", "window_grid", "window_psds"]


def window_grid(
    series,
    *,
    window_s: float,
    step_s: float,
    context: str = "profile",
) -> tuple[int, np.ndarray, float]:
    """Validate sliding-window parameters and build the window time-axis.

    Shared by :func:`~spectHR.analysis.profile.compute_band_power_profile` and
    :func:`~spectHR.analysis.transfer.compute_transfer_profile` so both
    pipelines enumerate windows on exactly the same arithmetic - the
    Delphi ``GetNrOfProfiles`` / ``GetProfileData`` rules
    (``T_AnaFunctions.pas`` 1115, 1153).

    Parameters
    ----------
    series : series-like
        Series exposing ``.times`` (sorted seconds).
    window_s, step_s : float
        Sliding-window length and step in seconds.  ``step_s`` must be
        strictly smaller than ``window_s`` so consecutive windows overlap.
    context : str
        Label used in error messages (e.g. ``"transfer profile"``) so the
        ValueError points the user at the right pipeline.

    Returns
    -------
    n_windows : int
        ``N = floor((T - W) / S) + 1`` where ``T = times[-1] - times[0]``.
    timestamps : (n_windows,) ndarray
        Window-centre times in seconds - pre-filled so callers can leave
        empty-window NaN cells without losing their time-axis entry.
    t0 : float
        Time of the first R-peak; window ``i`` spans
        ``[t0 + i * step_s,  t0 + i * step_s + window_s]``.

    Raises
    ------
    ValueError
        On non-positive parameters, ``step_s >= window_s``, a sub-2-peak
        series, or a series shorter than one window.
    """
    if window_s <= 0 or step_s <= 0:
        raise ValueError(
            f"window_s and step_s must both be > 0 "
            f"(got window_s={window_s}, step_s={step_s})."
        )
    if step_s >= window_s:
        raise ValueError(
            f"step_s ({step_s}) must be strictly smaller than "
            f"window_s ({window_s}) so the windows overlap."
        )
    if series.times.size < 2:
        raise ValueError(f"Need at least 2 R-peaks for a {context}.")

    t0       = float(series.times[0])
    t_end    = float(series.times[-1])
    duration = t_end - t0
    if duration < window_s:
        raise ValueError(
            f"View too short ({duration:.1f}s) for window={window_s}s."
        )
    n_windows  = int((duration - window_s) / step_s) + 1
    # Window centres t_i^c = t0 + i*step_s + W/2 (Delphi GetProfileData,
    # T_AnaFunctions.pas:1115). Pre-filled so windows that hit the < 4
    # R-peak gate still get a correct time-axis entry.
    timestamps = t0 + np.arange(n_windows) * step_s + window_s / 2.0
    return n_windows, timestamps, t0


def window_psds(series, starts: np.ndarray, window_s: float, method: PsdMethod, *,
                smooth: bool) -> list:
    """The band-power PSD of each window ``[start, start + window_s]``.

    ``None`` for a window with fewer than 4 R-peaks or on which the estimator
    fails; its cells then stay NaN.  *smooth* applies CARSPAN's AutoSpectrum
    WindowSize=3 triangular smoother, which the band-power profile integrates
    over.
    """
    psds = []
    for i, start in enumerate(starts):
        view = series.window(start, start + window_s)
        psd = None
        if view.times.size >= 4:
            try:
                psd = PSDEngine(view).for_band_power(method)
            except Exception as exc:   # noqa: BLE001, one bad window must not sink the rest
                logger.debug("Window %d skipped: %s", i, exc)
        if psd is not None and smooth:
            psd = replace(psd, power=_tri3(psd.power))
        psds.append(psd)
    return psds


def breathing_frequencies(psds: list, starts: np.ndarray, window_s: float,
                          peak_range: tuple[float, float], rsp_phases=None, *,
                          from_psd_peak: bool = True) -> np.ndarray:
    """Each window's breathing frequency (Hz), NaN where none is found.

    From the respiration phases when given (the mean breath frequency in the
    window); where they yield none, and *from_psd_peak*, from the highest PSD
    peak inside *peak_range* (the adaptive band's default edges).
    """
    low, high = peak_range
    freqs = np.full(len(psds), np.nan, dtype=np.float64)
    for i, (psd, start) in enumerate(zip(psds, starts)):
        if psd is None:
            continue
        if rsp_phases is not None:
            rf = mean_breath_frequency_hz(rsp_phases.window(start, start + window_s))
            if rf is not None:
                freqs[i] = rf
        if from_psd_peak and not np.isfinite(freqs[i]):
            mask = (psd.freqs >= low) & (psd.freqs <= high)
            if mask.any():
                freqs[i] = float(psd.freqs[mask][int(np.argmax(psd.power[mask]))])
    return freqs


def smoothed_ignoring_nan(values: np.ndarray) -> np.ndarray:
    """3-point moving average of *values*; NaN cells stay NaN (and count as 0)."""
    finite = np.isfinite(values)
    if not finite.any():
        return values
    smoothed = _ma3(np.where(finite, values, 0.0))
    smoothed[~finite] = np.nan
    return smoothed

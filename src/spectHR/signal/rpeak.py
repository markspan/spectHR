# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/signal/rpeak.py
"""
R-peak detection: QRS complexes found the Pan & Tompkins way, R-peaks placed
on the ECG itself with sub-sample precision.

Public surface
--------------
detect_rpeaks(ts, *, min_peak_distance_ms) -> np.ndarray
    R-peak timestamps (seconds) of an ECG ``TimeSeries``-like.

Algorithm
---------
1. **QRS energy** (Pan & Tompkins 1985): the ECG band-passed to 5–15 Hz
   (where the QRS complex has its energy and the T-wave, P-wave and baseline
   wander little), differentiated, squared and integrated over 150 ms.
2. **Adaptive thresholds**: candidate peaks of the energy, at least 200 ms
   apart, are classified against running estimates of the signal and noise
   peak levels (threshold = noise + ¼ (signal − noise)), so the detector
   follows amplitude changes over a recording instead of using one global
   level.  A candidate within 360 ms of the previous beat whose steepest
   slope is under half that beat's is a T-wave.  When no beat follows within
   1.66 × the recent mean RR interval, the largest skipped candidate above
   half the threshold is recovered (search-back).  Two safeguards Pan &
   Tompkins lacked: a beat's update of the signal level is capped at three
   times the current level, so one artefact (a lead coming off) cannot lift
   the threshold above every later beat; and after 3 s without a beat (a
   dropout) the signal level is halved, never below the noise level.  The
   initial levels are the medians of the stronger and weaker candidates in
   the first 8 s.
3. **R location**: each QRS's R-peak is the maximum of the ECG as given (so
   polarity correction and prefiltering, done before, are respected) within
   100 ms of the QRS energy peak; beats closer than *min_peak_distance_ms*
   keep the taller.
4. **Sub-sample correction**: the amplitude asymmetry of each peak's two
   neighbours shifts its time by up to half a sample.

Missing samples (NaN gaps) are bridged for detection; no R-peak is placed
inside a gap.

Pan J, Tompkins WJ. A real-time QRS detection algorithm. IEEE Trans Biomed
Eng 1985;32(3):230-236.
"""
from __future__ import annotations

import numpy as np
import scipy.signal as signal

from spectHR.logger import logger
from spectHR.signal.filters import bridge_gaps

__all__ = ["detect_rpeaks"]

_QRS_BAND_HZ = (5.0, 15.0)       # QRS energy band (Pan & Tompkins)
_INTEGRATION_S = 0.150           # moving-window integration: one QRS wide
_CANDIDATE_GAP_S = 0.200         # QRS candidates at least this far apart
_LEARNING_S = 8.0                # initial signal / noise levels from the first seconds
_T_WAVE_S = 0.360                # a candidate this close to a beat may be a T-wave
_SLOPE_S = 0.075                 # the slope is the steepest in this span before a peak
_SEARCH_BACK = 1.66              # recover a missed beat after this many mean RRs
_R_SEARCH_S = 0.100              # the R-peak lies this close to the QRS energy peak
_LEVEL_CAP = 3.0                 # a beat raises the signal level by at most this factor's share
_NO_BEAT_S = 1.5                 # before two beats are known, the longest expected gap
_RELEARN_S = 3.0                 # no beat for this long: the signal level is lowered


def detect_rpeaks(
    ts,
    *,
    min_peak_distance_ms: float = 300.0,
) -> np.ndarray:
    """Detect R-peak timestamps from an ECG TimeSeries.

    Parameters
    ----------
    ts : TimeSeries-like
        Object with ``.times`` and ``.values`` attributes, both 1-D
        float arrays of the same length.
    min_peak_distance_ms : float
        Minimum distance between successive R-peaks in milliseconds.
        Acts as a physiological refractory period equivalent to
        CARSPAN's ``Trefr`` (default 300 ms → max ~200 bpm).

    Returns
    -------
    peak_times : np.ndarray
        Sub-sample-corrected R-peak timestamps in the same time base as
        ``ts.times``.  Empty array when no peaks are detected or the
        input is too short.

    See the module docstring for the algorithm.
    """
    times  = np.asarray(ts.times,  dtype=float)
    values = np.asarray(ts.values, dtype=float)

    if times.size < 2 or values.size < 2:
        logger.warning("ECG TimeSeries too short for peak detection.")
        return np.array([], dtype=float)

    time_deltas = np.diff(times)
    time_deltas = time_deltas[time_deltas > 0]
    if time_deltas.size == 0:
        raise ValueError(
            "Cannot estimate sampling rate from ECG times (no positive deltas)."
        )

    sampling_rate_hz = 1.0 / float(np.mean(time_deltas))
    missing = ~np.isfinite(values)
    if missing.all() or values.size < int(_LEARNING_S * sampling_rate_hz):
        logger.warning("No R-peaks detected (no usable ECG).")
        return np.array([], dtype=float)
    values = bridge_gaps(values)

    band, energy = _qrs_energy(values, sampling_rate_hz)
    qrs = _qrs_locations(energy, band, sampling_rate_hz)
    peak_indices = _r_peaks(values, qrs, sampling_rate_hz, min_peak_distance_ms)
    peak_indices = peak_indices[~missing[peak_indices]]

    if peak_indices.size == 0:
        logger.warning("No R-peaks detected.")
        return np.array([], dtype=float)

    # Sub-sample timing correction.
    # For each detected peak, the amplitude asymmetry between the left and
    # right neighbours gives a fractional-sample offset estimate.
    pre_values  = values[np.clip(peak_indices - 1, 0, values.size - 1)]
    post_values = values[np.clip(peak_indices + 1, 0, values.size - 1)]
    peak_values = values[peak_indices]

    local_contrast = np.maximum(
        np.abs(peak_values - pre_values),
        np.abs(post_values - peak_values),
    )
    local_contrast[local_contrast == 0] = 1e-12

    correction_sec = (
        (post_values - pre_values) / sampling_rate_hz / (2.0 * local_contrast)
    )
    peak_times = times[peak_indices] + correction_sec

    return np.asarray(peak_times, dtype=float)


def _qrs_energy(values: np.ndarray, fs: float) -> tuple[np.ndarray, np.ndarray]:
    """``(band-passed ECG, QRS energy)``: 5–15 Hz, then d/dt, squared, integrated."""
    nyq = 0.5 * fs
    high = min(_QRS_BAND_HZ[1], 0.45 * fs) / nyq        # stays below Nyquist at low rates
    sos = signal.butter(2, [_QRS_BAND_HZ[0] / nyq, high], btype="bandpass", output="sos")
    band = signal.sosfiltfilt(sos, values)
    slope = np.gradient(band) * fs
    width = max(1, int(round(_INTEGRATION_S * fs)))
    energy = np.convolve(slope * slope, np.ones(width) / width, mode="same")
    return band, energy


def _qrs_locations(energy: np.ndarray, band: np.ndarray, fs: float) -> np.ndarray:
    """Sample indices of the QRS complexes: energy peaks classified against
    adaptive signal / noise levels, with T-wave rejection and search-back."""
    candidates, _ = signal.find_peaks(energy, distance=max(1, int(_CANDIDATE_GAP_S * fs)))
    if candidates.size == 0:
        return candidates
    # Initial levels: the medians of the stronger and weaker halves of the
    # candidates in the first seconds (the beats and the rest), robust to a
    # single spike there, where a quarter of the maximum is not.
    first = np.sort(energy[candidates[candidates < int(_LEARNING_S * fs)]])
    if first.size < 2:
        first = np.sort(energy[candidates])
    half = first.size // 2
    signal_level = float(np.median(first[half:]))
    noise_level = float(np.median(first[:half])) if half else 0.0
    slope_span = max(1, int(_SLOPE_S * fs))
    steepness = np.abs(np.gradient(band))

    def slope_before(i: int) -> float:
        return float(steepness[max(0, i - slope_span):i + 1].max())

    beats: list[int] = []
    beat_slope = 0.0
    skipped: list[int] = []          # candidates rejected since the last beat

    def accept(k: int, weight: float) -> None:
        nonlocal signal_level, beat_slope, skipped
        beats.append(int(k))
        beat_slope = slope_before(k)
        # Capped: one artefact far above the beats (a lead coming off) must
        # not lift the level beyond every real beat for the rest of the record.
        value = min(float(energy[k]), _LEVEL_CAP * signal_level)
        signal_level = weight * value + (1.0 - weight) * signal_level
        skipped = []

    for i in candidates:
        threshold = noise_level + 0.25 * (signal_level - noise_level)
        silence = (_SEARCH_BACK * float(np.mean(np.diff(beats[-9:]))) if len(beats) >= 2
                   else _NO_BEAT_S * fs)
        if beats and i - beats[-1] > silence and skipped:
            missed = max(skipped, key=lambda k: energy[k])
            if energy[missed] > 0.5 * threshold:
                accept(missed, 0.25)
        if beats and i - beats[-1] > _RELEARN_S * fs:
            # No beat for seconds: the signal came back weaker (after a
            # dropout or an electrode change), so lower the expected level.
            signal_level = max(0.5 * signal_level, noise_level)
        threshold = noise_level + 0.25 * (signal_level - noise_level)
        value = float(energy[i])
        is_beat = value > threshold
        if is_beat and beats and i - beats[-1] < _T_WAVE_S * fs:
            is_beat = slope_before(i) >= 0.5 * beat_slope        # else a T-wave
        if is_beat:
            accept(i, 0.125)
        else:
            noise_level = 0.125 * value + 0.875 * noise_level
            skipped.append(int(i))
    return np.asarray(beats, dtype=int)


def _r_peaks(values: np.ndarray, qrs: np.ndarray, fs: float,
             min_peak_distance_ms: float) -> np.ndarray:
    """The R-peak of each QRS (the ECG's maximum near it), at least
    *min_peak_distance_ms* apart (of two closer peaks, the taller stays)."""
    reach = max(1, int(_R_SEARCH_S * fs))
    peaks = []
    for q in qrs:
        lo, hi = max(0, q - reach), min(values.size, q + reach + 1)
        peaks.append(lo + int(np.argmax(values[lo:hi])))
    peaks = np.unique(np.asarray(peaks, dtype=int))
    gap = max(1, int((min_peak_distance_ms / 1000.0) * fs))
    kept: list[int] = []
    for k in peaks:
        if kept and k - kept[-1] < gap:
            if values[k] > values[kept[-1]]:
                kept[-1] = int(k)
        else:
            kept.append(int(k))
    return np.asarray(kept, dtype=int)

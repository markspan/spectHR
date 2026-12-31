# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""R-peak detection on synthetic ECGs built to provoke each known failure:
tall T-waves, baseline wander, missing samples, an artefact spike, an
amplitude change, and timing between samples."""
from __future__ import annotations

import numpy as np
import pytest

from spectHR.dataset.preprocessing import apply_beat_detection
from spectHR.session import Epoch, Samples, Session
from spectHR.signal.filters import butterworth_filter
from spectHR.signal.rpeak import detect_rpeaks

FS = 250.0


def ecg(beats: np.ndarray, *, duration: float, t_wave: float = 0.4, wander: float = 0.0,
        noise: float = 0.01, seed: int = 0) -> Samples:
    """An ECG with an R-peak (1 mV, 12 ms) at each of *beats* and a broad
    T-wave of *t_wave* mV 250 ms later; optional 0.3 Hz baseline wander."""
    t = np.arange(0.0, duration, 1.0 / FS)
    x = np.zeros_like(t)
    for b in beats:
        x += np.exp(-0.5 * ((t - b) / 0.012) ** 2)
        x -= 0.15 * np.exp(-0.5 * ((t - b - 0.03) / 0.010) ** 2)          # S-wave
        x += t_wave * np.exp(-0.5 * ((t - b - 0.25) / 0.045) ** 2)
    x += wander * np.sin(2 * np.pi * 0.3 * t)
    x += noise * np.random.default_rng(seed).standard_normal(t.size)
    return Samples(t, x, "ecg")


def beats_at(duration: float, *, rr: float = 0.85, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out, t = [], 1.0
    while t < duration - 1.0:
        out.append(t)
        t += rr + 0.04 * rng.standard_normal()
    return np.asarray(out)


def matched(detected: np.ndarray, truth: np.ndarray, tol: float = 0.05) -> float:
    """Share of true beats with a detection within *tol* seconds."""
    if detected.size == 0:
        return 0.0
    j = np.clip(np.searchsorted(detected, truth), 1, detected.size - 1)
    nearest = np.minimum(np.abs(detected[j] - truth), np.abs(detected[j - 1] - truth))
    return float(np.mean(nearest <= tol))


def test_tall_t_waves_are_not_beats():
    """T-waves as tall as the R-peak, plus baseline wander: each beat once."""
    truth = beats_at(120.0)
    detected = detect_rpeaks(ecg(truth, duration=120.0, t_wave=1.0, wander=0.8))
    assert detected.size == truth.size
    assert matched(detected, truth, tol=1.0 / FS) == 1.0          # within one sample


def test_missing_samples_are_bridged_without_beats_inside():
    truth = beats_at(120.0)
    signal = ecg(truth, duration=120.0)
    values = signal.values.copy()
    gap = (signal.times > 40.0) & (signal.times < 41.5)
    values[gap] = np.nan
    detected = detect_rpeaks(Samples(signal.times, values, "ecg"))
    outside = truth[(truth < 39.9) | (truth > 41.6)]
    assert matched(detected, outside) == 1.0
    assert not np.any((detected > 40.0) & (detected < 41.5))


def test_the_pipeline_detects_beats_in_a_recording_with_gaps():
    """The default 0.5 Hz high-pass once turned the whole ECG NaN at one gap."""
    truth = beats_at(120.0)
    signal = ecg(truth, duration=120.0, wander=0.5)
    values = signal.values.copy()
    values[5000:5040] = np.nan
    session = apply_beat_detection(Session(
        name="gap", samples={"ecg": Samples(signal.times, values, "ecg")},
        epochs={"all": Epoch("all", 0.0, 120.0, True)}), None)
    assert matched(session.hrv.times, truth[np.abs(truth - 20.08) > 0.3]) == 1.0


def test_one_artefact_spike_does_not_blind_the_detector():
    """A lead coming off: one deflection 50x a beat must not end detection."""
    truth = beats_at(180.0)
    signal = ecg(truth, duration=180.0)
    values = signal.values.copy()
    spike = (signal.times > 30.40) & (signal.times < 30.48)
    values[spike] += 50.0
    detected = detect_rpeaks(Samples(signal.times, values, "ecg"))
    assert matched(detected, truth[truth > 35.0]) > 0.99


def test_it_follows_an_amplitude_change():
    """The ECG drops to a quarter of its amplitude half-way (electrode change):
    a sixteenth of the QRS energy.  A few beats at the step may be missed;
    from 10 s after it every beat is found again."""
    truth = beats_at(180.0)
    signal = ecg(truth, duration=180.0, noise=0.002)
    values = np.where(signal.times > 90.0, 0.25 * signal.values, signal.values)
    detected = detect_rpeaks(Samples(signal.times, values, "ecg"))
    assert matched(detected, truth[truth < 90.0]) == 1.0
    assert matched(detected, truth[truth > 100.0]) == 1.0


def test_sub_sample_timing_is_kept():
    """R-peaks half-way between samples are placed closer than the sample grid."""
    truth = beats_at(60.0) + 0.5 / FS                     # off the grid by half a sample
    detected = detect_rpeaks(ecg(truth, duration=60.0, noise=0.0))
    error = np.abs(detected - truth[: detected.size])
    assert np.median(error) < 0.25 / FS                   # grid quantisation alone: 0.5


def test_refractory_distance_is_respected():
    truth = beats_at(60.0, rr=0.85)
    detected = detect_rpeaks(ecg(truth, duration=60.0), min_peak_distance_ms=300.0)
    assert np.diff(detected).min() >= 0.3


@pytest.mark.parametrize("values", [np.full(1000, np.nan), np.zeros(10)])
def test_unusable_input_gives_no_beats(values):
    t = np.arange(values.size) / FS
    assert detect_rpeaks(Samples(t, values, "ecg")).size == 0


def test_filtering_bridges_gaps_and_leaves_complete_signals_alone():
    t = np.arange(0.0, 20.0, 1.0 / FS)
    x = np.sin(2 * np.pi * 1.3 * t) + 0.5 * t / 20.0
    complete = butterworth_filter(x, FS, filter_type="highpass", cutoff=0.5, order=4)
    gapped = x.copy()
    gapped[1000:1030] = np.nan
    bridged = butterworth_filter(gapped, FS, filter_type="highpass", cutoff=0.5, order=4)
    assert np.isfinite(complete).all()
    assert np.isnan(bridged[1000:1030]).all()
    assert np.isfinite(np.delete(bridged, range(1000, 1030))).all()
    assert np.max(np.abs(bridged[3000:] - complete[3000:])) < 1e-3

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The conditioning pipeline: one definition, used by the app and by scripts."""
from __future__ import annotations

import pickle
from pathlib import Path

from spectHR.dataset import PIPELINE, load, load_recording, preprocess
from spectHR.dataset import preprocessing as P

EXAMPLE = Path(__file__).resolve().parents[1] / "ExampleData" / "data" / "EXAMP1.EVT"


def test_pipeline_order():
    """Keys first, polarity before detection, breath phases after the beats."""
    assert PIPELINE == (
        P.apply_canonical_channels,
        P.apply_ecg_polarity,
        P.apply_rsp_source,
        P.apply_bp_calibration,
        P.apply_beat_detection,
        P.apply_breath_phases,
    )


def test_load_recording_is_load_plus_pipeline():
    conditioned = load_recording(EXAMPLE)
    by_hand = preprocess(load(EXAMPLE))
    assert conditioned.hrv is not None
    assert (conditioned.hrv.times == by_hand.hrv.times).all()


def test_custom_steps_run_in_order():
    seen: list[str] = []

    def mark(name):
        def step(session, params):   # noqa: ARG001
            seen.append(name)
            return session
        return step

    preprocess(load(EXAMPLE), steps=(mark("a"), mark("b")))
    assert seen == ["a", "b"]


def test_cached_session_is_not_conditioned_again(tmp_path, monkeypatch):
    session = load_recording(EXAMPLE)
    cached = tmp_path / "cached.pkl"
    cached.write_bytes(pickle.dumps(session))
    monkeypatch.setattr("spectHR.dataset.preprocess",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("re-ran")))
    assert load_recording(cached).hrv is not None

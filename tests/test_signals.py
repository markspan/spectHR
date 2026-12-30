# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Signal roles: choosing the channel per role, and beat series remembered per ECG."""
from __future__ import annotations

import pickle
import shutil
import struct
from pathlib import Path

import numpy as np
import pytest

from spectHR.dataset import load_recording, recording_choices, reselect_signals
from spectHR.dataset.loaders import load
from spectHR.dataset.signals import (
    SignalSelection,
    channel_names,
    normalise_channels,
    parked_sources,
)
from spectHR.study import StudyDesign, run_study

DATA = Path(__file__).resolve().parents[1] / "ExampleData" / "data"


def _two_lead_record(folder: Path) -> Path:
    """A WFDB record with leads MLII and V5, respiration, and beat annotations."""
    fs, gain = 360, 200
    t = np.arange(fs * 120) / fs
    lead = lambda shift, amp: amp * np.exp(-(((t - shift) % 0.8) - 0.1) ** 2 / 0.00015)  # noqa: E731
    signals = np.column_stack([lead(0.0, 1.0), lead(0.004, 0.7), np.sin(2 * np.pi * 0.25 * t)])
    (folder / "rec.dat").write_bytes(np.round(signals * gain).astype("<i2").tobytes())
    (folder / "rec.hea").write_text(
        f"rec 3 {fs} {t.size}\n" + "".join(
            f"rec.dat 16 {gain}(0)/mV 12 0 0 0 0 {name}\n" for name in ("MLII", "V5", "RESP")),
        encoding="latin-1")
    beats = (np.arange(0.1, 119.5, 0.8) * fs).astype(int)
    out, previous = bytearray(), 0
    for sample in beats:
        out += struct.pack("<H", (1 << 10) | (int(sample) - previous))   # 'N', gap < 1024
        previous = int(sample)
    (folder / "rec.atr").write_bytes(bytes(out + b"\x00\x00"))
    return folder / "rec.hea"


@pytest.fixture
def record(tmp_path) -> Path:
    return _two_lead_record(tmp_path)


def test_choices_name_every_channel_and_the_automatic_pick(record):
    choices = recording_choices(record)
    assert choices.channels == ("mlii", "v5", "resp (recorded)")
    assert choices.automatic == {"ecg": "mlii", "resp": "resp (recorded)"}
    assert choices.has_file_beats


def test_a_fresh_load_records_its_roles(record):
    session = load_recording(record)
    assert session.signal_map["ecg"] == "mlii" and session.signal_map["beats"] == "file"
    assert session.hrv.times.size == 150


def test_beat_series_are_remembered_per_ecg(record):
    session = load_recording(record)
    v5 = SignalSelection(ecg="v5", beats="detect")
    session = reselect_signals(session, v5)
    assert session.signal_map["beats"] == "v5" and parked_sources(session) == ["file"]

    session.events["hrv"] = session.hrv.removed(float(session.hrv.times[5]))   # a correction
    corrected = session.hrv.times.copy()

    session = reselect_signals(session, SignalSelection(ecg="mlii", beats="detect"))
    assert session.signal_map["beats"] == "mlii"
    assert set(parked_sources(session)) == {"file", "v5"}

    session = reselect_signals(session, v5)                      # back: the correction is there
    assert np.array_equal(session.hrv.times, corrected)

    session = reselect_signals(session, SignalSelection(ecg="v5"))   # the file's beats
    assert session.signal_map["beats"] == "file" and session.hrv.times.size == 150

    restored = pickle.loads(pickle.dumps(reselect_signals(session, v5)))   # and after saving
    assert np.array_equal(restored.hrv.times, corrected)


def test_a_role_can_be_switched_off(record):
    session = reselect_signals(load_recording(record), SignalSelection(resp=""))
    assert session.signal_map["resp"] == "" and "resp" not in session.samples
    assert "breath" not in session.intervals
    back = reselect_signals(session, SignalSelection())
    assert back.signal_map["resp"] == "resp (recorded)" and "breath" in back.intervals


def test_raw_load_follows_the_selection(record):
    session = load_recording(record, signals=SignalSelection(ecg="v5", beats="detect"))
    assert session.signal_map["ecg"] == "v5" and session.signal_map["beats"] == "v5"
    assert parked_sources(session) == ["file"]


def test_a_channel_stored_under_a_role_name_gets_its_own():
    session = normalise_channels(load(DATA / "GR4T02.evt"))
    assert session.samples["ecg"] is session.samples["ecg (recorded)"]
    assert "ecg (recorded)" in channel_names(session) and "ecg" not in channel_names(session)


def test_sessions_cached_before_roles_still_load():
    session = load(DATA / "GR4T02.evt")
    state = dict(session.__dict__)
    del state["signal_map"]                                   # an old pickle's contents
    old = object.__new__(type(session))
    old.__setstate__(state)
    assert old.signal_map == {}
    adopted = reselect_signals(old, SignalSelection())        # its beats adopted as they are
    assert np.array_equal(adopted.hrv.times, session.hrv.times)


def test_the_design_stores_only_what_differs(record):
    design = StudyDesign.load(record.parent)
    entry = design.entry("rec.hea")
    assert entry.signals == {}
    entry.selection = SignalSelection(ecg="v5", beats="detect")
    design.save()
    again = StudyDesign.load(record.parent).entry("rec.hea")
    assert again.signals == {"ecg": "v5", "beats": "detect"}
    assert again.selection.ecg == "v5"


def test_a_study_run_follows_the_selection(record, tmp_path_factory):
    folder = tmp_path_factory.mktemp("study")
    for ext in (".hea", ".dat", ".atr"):
        shutil.copy(record.with_suffix(ext), folder / f"rec{ext}")
    design = StudyDesign.load(folder)
    design.entry("rec.hea").selection = SignalSelection(ecg="v5", beats="detect")
    results = run_study(design)
    assert results.recordings[0].status == "ok"

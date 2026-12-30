# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The RR-interval text loader and the WFDB (PhysioNet) loader."""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np
import pytest

from spectHR.dataset.loaders import load, readable_files
from spectHR.dataset.loaders.rr_text import read_rr_intervals
from spectHR.dataset.loaders.wfdb_loader import read_annotations, read_header, read_signals

DATA = Path(__file__).resolve().parents[1] / "ExampleData" / "data"
POLAR = DATA / "RAWPOLAR TXT file example.txt"


# --- RR-interval text ---------------------------------------------------------

@pytest.mark.parametrize("content, expected_first", [
    ("812\n798\n805\n790\n", 0.812),                       # ms, one per line
    ("0.812\n0.798\n0.805\n", 0.812),                      # seconds
    ("RR (ms)\n812\n798\n805\n", 0.812),                   # a header line
    ("# exported\n0.0, 812\n0.812, 798\n1.610, 805\n", 0.812),   # time, interval
    ("812;798;805\n", None),                               # one row of three: refused
])
def test_rr_text_formats(tmp_path, content, expected_first):
    path = tmp_path / "rr.txt"
    path.write_text(content, encoding="utf-8")
    if expected_first is None:
        with pytest.raises(ValueError):
            read_rr_intervals(path)
        return
    rr = read_rr_intervals(path)
    assert rr[0] == pytest.approx(expected_first)


def test_rr_text_rejects_what_is_not_a_heart_rhythm(tmp_path):
    path = tmp_path / "numbers.txt"
    path.write_text("\n".join(["15000"] * 10), encoding="utf-8")   # 15 s "intervals"
    with pytest.raises(ValueError, match="not a heart rhythm"):
        read_rr_intervals(path)


def test_rr_text_becomes_classified_beats(tmp_path):
    rr = np.full(120, 800.0)
    rr[60] = 1600.0                                     # a missed beat
    path = tmp_path / "rr.txt"
    path.write_text("\n".join(f"{x:.0f}" for x in rr), encoding="utf-8")
    session = load(path)
    assert session.hrv.times.size == rr.size + 1 and session.hrv.times[0] == 0.0
    assert session.hrv.times[-1] == pytest.approx(rr.sum() / 1000.0)
    assert session.hrv.labels[60] != "N"                # flagged for review
    assert "experiment" in session.epochs


def test_txt_still_opens_polar_ecg():
    session = load(POLAR)
    assert any(k.startswith("ecg") for k in session.samples) and session.hrv is None


# --- WFDB --------------------------------------------------------------------

def _write_record(folder: Path, name: str, fmt: int, fs: float, signals: dict[str, np.ndarray],
                  gain: float = 200.0) -> None:
    """A minimal WFDB writer (one signal file, interleaved) for the tests."""
    digital = np.column_stack([np.round(v * gain).astype(np.int64) for v in signals.values()])
    n, k = digital.shape
    if fmt == 16:
        raw = digital.astype("<i2").tobytes()
    elif fmt == 212:
        flat = (digital.ravel() & 0xFFF)
        if flat.size % 2:
            flat = np.append(flat, 0)
        a, b = flat[0::2], flat[1::2]
        raw = np.column_stack([a & 0xFF, ((a >> 8) & 0x0F) | ((b >> 8) << 4), b & 0xFF]) \
            .astype(np.uint8).tobytes()
    (folder / f"{name}.dat").write_bytes(raw)
    lines = [f"{name} {k} {fs:g} {n}"]
    lines += [f"{name}.dat {fmt} {gain:g}(0)/mV 12 0 0 0 0 {label}" for label in signals]
    (folder / f"{name}.hea").write_text("\n".join(lines) + "\n", encoding="latin-1")


def _write_annotations(path: Path, samples, codes) -> None:
    """MIT-format annotations, with the long-skip code for gaps over 1023."""
    out, previous = bytearray(), 0
    for sample, code in zip(samples, codes):
        gap = int(sample) - previous
        if gap > 1023:
            out += struct.pack("<H", 59 << 10)
            out += struct.pack("<HH", (gap >> 16) & 0xFFFF, gap & 0xFFFF)
            gap = 0
        out += struct.pack("<H", (code << 10) | gap)
        previous = int(sample)
    out += b"\x00\x00"
    path.write_bytes(bytes(out))


@pytest.fixture
def record(tmp_path) -> Path:
    fs = 360.0
    t = np.arange(int(fs * 60)) / fs
    ecg = np.exp(-((t % 0.8) - 0.1) ** 2 / 0.0002)
    resp = np.sin(2 * np.pi * 0.25 * t)
    _write_record(tmp_path, "rec", 212, fs, {"RESP": resp, "MLII": ecg})
    beats = (np.arange(0.1, 60, 0.8) * fs).astype(int)
    codes = [1] * beats.size
    codes[10] = 5                                       # one V
    samples = list(beats) + [beats[-1] + 4000]          # a long gap, a rhythm change
    _write_annotations(tmp_path / "rec.atr", samples, codes + [14])   # ends with '~'
    return tmp_path / "rec.hea"


def test_header_and_signals(record):
    header = read_header(record)
    assert header.fs == 360.0 and [s.description for s in header.signals] == ["RESP", "MLII"]
    signals = read_signals(record, header)
    assert signals[1].max() == pytest.approx(1.0, abs=1 / 200)    # gain 200: 0.005 steps


def test_annotations_with_a_long_gap(record):
    samples, symbols = read_annotations(record.with_suffix(".atr"))
    assert symbols[10] == "V" and symbols[-1] == "~"
    assert samples[-1] - samples[-2] == 4000


def test_wfdb_session(record):
    session = load(record)
    assert set(session.samples) == {"resp", "mlii", "ecg"}  # own names, plus the role
    assert session.samples["ecg"] is session.samples["mlii"]   # chosen by name
    assert session.events["annotations"].times.size == 76
    assert session.hrv.times.size == 75                 # beats only, the '~' left out
    assert session.hrv.times[0] == pytest.approx(0.1, abs=1 / 360)


def test_wfdb_lists_only_the_header(record):
    assert [p.name for p in readable_files(record.parent)] == ["rec.hea"]


def test_matches_the_reference_wfdb_package(record):
    wfdb = pytest.importorskip("wfdb")
    ref = wfdb.rdrecord(str(record.with_suffix("")))
    mine = read_signals(record)
    assert np.allclose(mine[0], ref.p_signal[:, 0]) and np.allclose(mine[1], ref.p_signal[:, 1])
    ann = wfdb.rdann(str(record.with_suffix("")), "atr")
    samples, symbols = read_annotations(record.with_suffix(".atr"))
    assert np.array_equal(samples, ann.sample) and list(symbols) == list(ann.symbol)

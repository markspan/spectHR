# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The BIOPAC AcqKnowledge and BrainVision loaders."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from spectHR.dataset.loaders import load, readable_files
from spectHR.dataset.loaders.acq_loader import channel_key
from spectHR.dataset.loaders.brainvision_loader import read_markers, read_vhdr

ACQ = Path(__file__).resolve().parent / "data" / "acq" / "r42_test.acq"


# --- AcqKnowledge ---------------------------------------------------------------

@pytest.mark.parametrize("name, units, key", [
    ("EKG - ERS100C", "mV", "ecg"),
    ("ECG (.05 - 150 Hz)", "mV", "ecg"),
    ("RESP - RSP100C", "Volts", "resp"),
    ("dZ/dt - NICO100C", "Ohms/s", "icg"),
    ("NIBP100D", "mmHg", "bp"),
    ("Blood pressure", "Volts", "blood_pressure"),     # uncalibrated: not processed
    ("EDA - GSR100C", "microsiemens", "eda_gsr100c"),
    ("Débit", "l/s", "débit"),
])
def test_acq_channel_names(name, units, key):
    assert channel_key(name, units, set()) == key


def test_second_ecg_keeps_its_own_name():
    assert channel_key("ECG lead II", "mV", {"ecg"}) == "ecg_lead_ii"


def test_acq_recording():
    pytest.importorskip("bioread")
    session = load(ACQ)
    assert list(session.samples)[0] == "ecg"
    ecg = session.samples["ecg"]
    assert ecg.times.size == 7901 and ecg.times[1] == pytest.approx(0.001)
    markers = session.events["markers"]
    assert list(markers.labels) == ["Segment 1", "Segment 2"]
    assert markers.times[1] == pytest.approx(3.881)
    assert "experiment" in session.epochs


# --- BrainVision -----------------------------------------------------------------

def _write_brainvision(folder: Path, stem: str, orientation: str, binary_format: str,
                       names, resolutions, physical: np.ndarray, fs: float,
                       markers: list[str]) -> Path:
    dtype = {"INT_16": "<i2", "IEEE_FLOAT_32": "<f4"}[binary_format]
    digital = physical / np.asarray(resolutions)
    if dtype == "<i2":
        digital = np.round(digital)
    arr = digital.astype(dtype)
    (arr if orientation == "MULTIPLEXED" else arr.T).tofile(folder / f"{stem}.eeg")
    channels = "\n".join(f"Ch{i + 1}={n},,{r},µV" for i, (n, r) in enumerate(zip(names,
                                                                                    resolutions)))
    (folder / f"{stem}.vhdr").write_text(
        "Brain Vision Data Exchange Header File Version 1.0\n; test\n\n"
        f"[Common Infos]\nCodepage=UTF-8\nDataFile={stem}.eeg\nMarkerFile={stem}.vmrk\n"
        f"DataFormat=BINARY\nDataOrientation={orientation}\nNumberOfChannels={len(names)}\n"
        f"SamplingInterval={1e6 / fs:g}\n\n[Binary Infos]\nBinaryFormat={binary_format}\n\n"
        f"[Channel Infos]\n{channels}\n", encoding="utf-8")
    (folder / f"{stem}.vmrk").write_text(
        "Brain Vision Data Exchange Marker File, Version 1.0\n\n[Common Infos]\n"
        f"DataFile={stem}.eeg\n\n[Marker Infos]\n" + "\n".join(markers) + "\n", encoding="utf-8")
    return folder / f"{stem}.vhdr"


@pytest.fixture(params=[("MULTIPLEXED", "INT_16"), ("VECTORIZED", "IEEE_FLOAT_32")])
def vhdr(tmp_path, request):
    fs = 500.0
    t = np.arange(int(fs * 30)) / fs
    rng = np.random.default_rng(0)
    physical = np.column_stack([
        rng.normal(0, 20, t.size), 800 * np.exp(-((t % 0.85) - 0.2) ** 2 / 0.0002),
        200 * np.sin(2 * np.pi * 0.25 * t), rng.normal(0, 20, t.size)])
    path = _write_brainvision(
        tmp_path, "rec", *request.param, ["Fp1", "EKG", "Resp", "Oz"], [0.1, 0.5, 1.0, 0.1],
        physical, fs, ["Mk1=New Segment,,1,1,0", "Mk2=Stimulus,S  1,2501,1,0",
                       "Mk3=Comment,start task,5001,1,0", "Mk4=Comment,stop task,10001,1,0"])
    return path, physical


def test_vhdr_header(vhdr):
    header = read_vhdr(vhdr[0])
    assert header.fs == 500.0 and [c.name for c in header.channels][:2] == ["Fp1", "EKG"]
    assert read_markers(header.marker_file)[1] == (2500, "Stimulus/S  1")


def test_brainvision_loads_only_the_physiological_channels(vhdr):
    path, physical = vhdr
    session = load(path)
    assert set(session.samples) == {"ecg", "resp"}            # the EEG stays on disk
    assert np.allclose(session.samples["ecg"].values, physical[:, 1], atol=0.5)
    assert np.allclose(session.samples["resp"].values, physical[:, 2], atol=1.0)
    assert session.events["markers"].labels[1] == "Stimulus/S  1"
    task = session.epochs["task"]
    assert (task.start, task.end) == (10.0, 20.0)              # from start/stop comments


def test_extra_channels_on_request(vhdr):
    assert "oz" in load(vhdr[0], channels=("Oz",)).samples


def test_brainvision_without_ecg_is_refused(tmp_path):
    path = _write_brainvision(tmp_path, "eeg", "MULTIPLEXED", "INT_16", ["Fp1", "Cz"],
                              [0.1, 0.1], np.zeros((100, 2)), 500.0, [])
    with pytest.raises(ValueError, match="no ECG"):
        load(path)


def test_only_the_header_is_listed(vhdr):
    assert [p.name for p in readable_files(vhdr[0].parent)] == ["rec.vhdr"]


def test_matches_mne(vhdr):
    mne = pytest.importorskip("mne")
    path, _ = vhdr
    raw = mne.io.read_raw_brainvision(str(path), preload=True, verbose="error")
    ours = load(path)
    assert np.allclose(ours.samples["ecg"].values, raw.get_data(picks=["EKG"])[0] * 1e6)

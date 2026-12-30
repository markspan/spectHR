# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
from __future__ import annotations

from collections import Counter
from pathlib import Path

import numpy as np
import pyxdf

from spectHR.dataset.loaders._shared import build_epochs, rebased, recording_end
from spectHR.dataset.loaders.registry import register_loader
from spectHR.logger import logger
from spectHR.session import Samples, Session
from spectHR.signal.respiration import accel_to_respiration

# ------------------------------------------------------------
# XDF LOADER
# ------------------------------------------------------------


def _is_marker_stream(stype: str, name: str) -> bool:
    """An LSL event / marker stream (a camera's frame markers excepted)."""
    kind = stype.lower()
    return ("event" in kind or "marker" in kind) and not name.lower().startswith("cam")


def _markers(stream) -> list[tuple[float, str]]:
    """A marker stream's ``(time, label)`` pairs; ``"end X"`` reads ``"stop X"``."""
    out = []
    for t, row in zip(np.asarray(stream["time_stamps"], dtype=float), stream["time_series"]):
        label = str(row[0])
        if label.lower().startswith("end "):
            label = "stop " + label[4:]
        out.append((float(t), label))
    return out


def _polar_channel(stream, name: str):
    """A Polar H10 stream as ``(key, Samples)``: the ECG, or respiration
    derived from the 3-axis accelerometer (``*_ACC``); ``None`` when unusable.
    Keys carry the device id, e.g. ``ecg-[ABCD1234]``."""

    times = np.asarray(stream["time_stamps"], dtype=float)
    data = np.asarray(stream["time_series"], dtype=float)
    if data.ndim == 1:
        data = data[:, None]
    suffix = f"-[{name.rsplit('_', 1)[0][-8:]}]"
    if not name.lower().endswith("_acc"):
        key = f"ecg{suffix}"
        logger.info(f"Loaded ECG → {key}")
        return key, Samples(times, data[:, 0], name=key)
    if data.shape[1] != 3:
        logger.warning(f"ACC stream {name} does not have 3 channels. Skipped.")
        return None
    steps = np.diff(times)
    steps = steps[steps > 0]
    if steps.size == 0:
        logger.warning(f"ACC stream {name} has invalid timestamps.")
        return None
    key = f"RSP{suffix}"
    logger.info(f"Loaded RSP → {key}")
    return key, Samples(times, accel_to_respiration(data, 1.0 / np.mean(steps)), name=key)


def _keyboard_epochs(presses: list[tuple[float, str]], t_end: float | None):
    """Epoch markers from keyboard presses, when a recording has no others.

    Each ``"<name> pressed"`` opens an epoch that runs to the next press (the
    last to *t_end*, or to itself when the recording has no samples); a name
    pressed more than once is numbered ``name#k``.
    """
    pressed = [(t, label) for t, label in presses if label.lower().endswith(" pressed")]
    if pressed and t_end is None:
        t_end = pressed[-1][0]
    names = [label[:label.lower().rfind(" pressed")].strip() for _, label in pressed]
    counts = Counter(names)
    seen: dict[str, int] = {}
    marker_times: list[float] = []
    marker_labels: list[str] = []
    for i, ((t_press, _), base) in enumerate(zip(pressed, names)):
        t_stop = pressed[i + 1][0] if i + 1 < len(pressed) else t_end
        if counts[base] == 1:
            epoch = base
        else:
            seen[base] = seen.get(base, 0) + 1
            epoch = f"{base}#{seen[base]}"
        marker_times += [t_press, t_stop]
        marker_labels += [f"start {epoch}", f"stop {epoch}"]
    return marker_times, marker_labels


@register_loader(".xdf", label="XDF (Lab Streaming Layer)")
def load_xdf(path: Path, **kwargs) -> Session:
    """Load a Polar/LSL .xdf file as a Session.

    The Polar H10 ECG and accelerometer streams become channels, every
    marker stream becomes epoch markers; a recording with no start / stop
    markers takes its epochs from keyboard presses (:func:`_keyboard_epochs`).
    """

    logger.info(f"Loading XDF: {path}")
    streams, _ = pyxdf.load_xdf(str(path))

    samples = {}
    markers: list[tuple[float, str]] = []
    keyboard: list[tuple[float, str]] = []
    for stream in streams:
        info = stream.get("info", {})
        name = str(info.get("name", [""])[0])
        stype = str(info.get("type", [""])[0])
        if _is_marker_stream(stype, name):
            found = _markers(stream)
            markers += found
            if name.lower() == "keyboard":
                keyboard += found
            continue
        try:
            srate = float(info.get("nominal_srate", [0])[0])
        except (IndexError, TypeError, ValueError):
            srate = 0.0
        if stype.upper() in ("ECG", "ACCELEROMETER") and srate > 0:
            channel = _polar_channel(stream, name)
            if channel is not None:
                key, channel_samples = channel
                samples[key] = channel_samples
    if not samples:
        logger.warning("No usable Polar time series found.")

    samples, t_min = rebased(samples)
    marker_times = [t - t_min for t, _ in markers]
    marker_labels = [label for _, label in markers]
    if keyboard and not any(lbl.lower().startswith(("start ", "stop ")) for lbl in marker_labels):
        presses = [(t - t_min, label) for t, label in keyboard]
        times, labels = _keyboard_epochs(presses, recording_end(samples, default=None))
        marker_times += times
        marker_labels += labels

    epochs = build_epochs(marker_times, marker_labels, t_start=0.0, t_end=recording_end(samples))
    return Session(name=Path(path).stem, samples=samples, epochs=epochs)

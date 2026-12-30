# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Helpers shared by the loaders: the common time base and the epochs."""
from __future__ import annotations

import csv
import re
from collections.abc import Iterable, Mapping
from pathlib import Path

import numpy as np

from spectHR.session import Epoch, Samples, Session


def read_csv_columns(path: Path, columns: Iterable[str], *, delimiter: str,
                     format_name: str) -> dict[str, np.ndarray]:
    """The named numeric *columns* of a delimited text export, as float arrays.

    Raises :class:`IOError` when the file cannot be read and
    :class:`ValueError` when a column is missing (it is not a *format_name*
    export).
    """
    try:
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f, delimiter=delimiter)
            header = reader.fieldnames or []
            rows = list(reader)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise OSError(f"Failed to read {format_name} file: {path}") from exc
    columns = list(columns)
    if not set(columns) <= set(header):
        raise ValueError(f"{Path(path).name} does not look like a {format_name} export")
    return {c: np.array([row[c] for row in rows], dtype=float) for c in columns}


def channel_key(name: str, taken: Iterable[str] = (), fallback: str = "channel") -> str:
    """A recorded channel's session key: its name in lower case, runs of
    anything but letters and digits joined by ``_`` (``"ECG (.05 - 150 Hz)"``
    becomes ``ecg_05_150_hz``), made unique against *taken* by appending ``_``.
    """
    key = re.sub(r"\W+", "_", name.strip().lower()).strip("_") or fallback
    taken = set(taken)
    while key in taken:
        key += "_"
    return key


def rebased(samples: Mapping[str, Samples]) -> tuple[dict[str, Samples], float]:
    """The channels shifted so the earliest sample is at t = 0, and the shift.

    A device clock rarely starts at zero; every loader presents its recording
    from zero, and shifts its events by the same amount.  Keys sharing one
    channel object (a role alias) still share one afterwards.
    """
    shift = min((float(s.times[0]) for s in samples.values() if s.times.size), default=0.0)
    if shift == 0.0:
        return dict(samples), 0.0
    moved: dict[int, Samples] = {}
    out = {}
    for key, s in samples.items():
        if id(s) not in moved:
            moved[id(s)] = Samples(s.times - shift, s.values, s.name)
        out[key] = moved[id(s)]
    return out, shift


def recording_end(samples: Mapping[str, Samples], default: float | None = 0.0) -> float | None:
    """The time of the last sample of any channel (*default* when there is none)."""
    return max((float(s.times[-1]) for s in samples.values() if s.times.size), default=default)


def ecg_session(path: Path, key: str, times: np.ndarray, values: np.ndarray):
    """A session holding one ECG channel *key*, from t = 0, with the whole
    recording as its only epoch (a raw ECG export without markers)."""

    samples, _shift = rebased({key: Samples(times, values, name=key)})
    epochs = build_epochs([], [], t_start=0.0, t_end=recording_end(samples))
    return Session(name=Path(path).stem, samples=samples, epochs=epochs)


def build_epochs(
    marker_times: list[float],
    marker_labels: list[str],
    *,
    t_start: float,
    t_end: float,
) -> dict[str, Epoch]:
    """Build a ``{label: Epoch}`` dict from start/stop marker pairs.

    Conventions:
    - ``"start <name>"`` opens an epoch.
    - ``"stop <name>"`` or ``"end <name>"`` closes it.
    - Unclosed epochs run to ``t_end``.
    - Always produces an ``"experiment"`` epoch spanning ``[t_start, t_end]``.
    """
    epochs: dict[str, Epoch] = {
        "experiment": Epoch("experiment", t_start, t_end),
    }
    ongoing: dict[str, float] = {}

    paired = sorted(zip(marker_times, marker_labels), key=lambda x: x[0])
    for t, raw in paired:
        text = str(raw).strip().lower()
        if text.startswith("end "):
            text = "stop " + text[4:]
        if text.startswith("start "):
            name = text[6:].strip()
            ongoing[name] = float(t)
        elif text.startswith("stop "):
            name = text[5:].strip()
            start = ongoing.pop(name, t_start)
            epochs[name] = Epoch(name, start, float(t))

    for name, start in ongoing.items():
        epochs[name] = Epoch(name, float(start), t_end)

    return epochs

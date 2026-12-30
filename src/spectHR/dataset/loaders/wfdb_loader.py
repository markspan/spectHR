# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""PhysioNet WFDB records: a ``.hea`` header, its signal file(s) and beat annotations.

The format of PhysioNet (Goldberger et al., 2000), the open reference data of
HRV research (Fantasia, the MIT-BIH databases).  Open the ``.hea`` file; the
signal file it names and the annotation file next to it are read with it.
A small reader of its own, so the library needs no extra dependency:

* **Header**: record line (name, signal count, sampling frequency, length)
  and one line per signal (file, format, gain, baseline, units, description).
  Single-segment records only; multi-segment (layout) records are refused.
* **Signal formats**: 16 and 61 (16-bit, little / big endian), 80 (8-bit
  offset), 212 (two 12-bit samples in three bytes, the MIT-BIH format), 24
  and 32; several signals interleaved in one file, as WFDB writes them.
  Physical value = (digital - baseline) / gain.
* **Annotations**: the MIT binary format of the first of ``.atr``, ``.ecg``,
  ``.qrs`` or ``.ann`` that exists.  Beat annotations become the recording's
  beats (expert annotations are authoritative, as CARSPAN's ``.evt`` beats
  are, so the R-peaks are not re-detected), classified with spectHR's default
  interval classifier so suspect intervals are flagged; every annotation,
  with its original symbol, is kept as the ``annotations`` event channel.
  Without an annotation file the beats are detected from the ECG as usual.

Every signal keeps its own (lower-case) name (``mlii``, ``v5``, ``resp``); the
first ECG lead and respiration signal are also the ``ecg`` and ``resp`` roles,
which the signal selection can point elsewhere
(:mod:`spectHR.dataset.signals`).  Other signals are shown but not
processed (an uncalibrated pressure signal, as in Fantasia, is not mistaken
for a calibrated one).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from spectHR.dataset.loaders._epochs import build_epochs
from spectHR.dataset.loaders.registry import register_loader
from spectHR.logger import logger

if TYPE_CHECKING:
    from spectHR.session import Session

__all__ = ["WfdbHeader", "WfdbSignal", "load_wfdb", "read_annotations", "read_header",
           "read_signals"]

#: Annotation files looked for next to the header, in order.
ANNOTATION_EXTENSIONS = ("atr", "ecg", "qrs", "ann")

#: Signal names taken as the ECG lead, in order of preference.
_ECG_NAMES = ("ECG", "MLII", "ECG1", "II", "V5", "ECG2", "V1", "I")

#: MIT annotation codes to symbols (WFDB ``ecgcodes.h``).
_SYMBOLS = {
    1: "N", 2: "L", 3: "R", 4: "a", 5: "V", 6: "F", 7: "J", 8: "A", 9: "S", 10: "E",
    11: "j", 12: "/", 13: "Q", 14: "~", 16: "|", 18: "s", 19: "T", 20: "*", 21: "D",
    22: '"', 23: "=", 24: "p", 25: "B", 26: "^", 27: "t", 28: "+", 29: "u", 30: "?",
    31: "!", 32: "[", 33: "]", 34: "e", 35: "n", 36: "@", 37: "x", 38: "f", 39: "(",
    40: ")", 41: "r",
}
#: Symbols that mark a beat (WFDB ``isqrs``).
BEAT_SYMBOLS = frozenset("NLRBAaJSVrFejnE/fQ?")

_SKIP, _NUM, _SUB, _CHN, _AUX = 59, 60, 61, 62, 63


@dataclass(frozen=True)
class WfdbSignal:
    """One signal line of a header."""

    file: str
    fmt: int
    gain: float
    baseline: int
    units: str
    description: str


@dataclass(frozen=True)
class WfdbHeader:
    """A single-segment record header."""

    name: str
    fs: float
    n_samples: int
    signals: tuple[WfdbSignal, ...]


def read_header(path: str | Path) -> WfdbHeader:
    """Parse the ``.hea`` file at *path*."""
    lines = [ln.split("#", 1)[0].strip() for ln in
             Path(path).read_text(encoding="latin-1").splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        raise ValueError(f"{path}: empty WFDB header")
    record = lines[0].split()
    if "/" in record[0]:
        raise ValueError(f"{path}: multi-segment WFDB records are not supported")
    n_sig = int(record[1])
    fs = float(record[2].split("/")[0].split("(")[0]) if len(record) > 2 else 250.0
    n_samples = int(record[3]) if len(record) > 3 else 0
    signals = []
    for line in lines[1:1 + n_sig]:
        parts = line.split()
        fmt = int(parts[1].split("x")[0].split(":")[0].split("+")[0])
        gain, baseline, units = 200.0, None, "mV"
        if len(parts) > 2:
            spec = parts[2]
            if "/" in spec:
                spec, units = spec.split("/", 1)
            if "(" in spec:
                spec, base = spec.split("(", 1)
                baseline = int(base.rstrip(")"))
            gain = float(spec) or 200.0
        adc_zero = int(parts[4]) if len(parts) > 4 else 0
        description = " ".join(parts[8:]) if len(parts) > 8 else f"signal {len(signals)}"
        signals.append(WfdbSignal(parts[0], fmt, gain,
                                  adc_zero if baseline is None else baseline, units, description))
    return WfdbHeader(record[0], fs, n_samples, tuple(signals))


def _decode(raw: bytes, fmt: int) -> np.ndarray:
    """Digital samples (interleaved over signals) from the bytes of one file."""
    if fmt == 16:
        return np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.int64)
    if fmt == 61:
        return np.frombuffer(raw[: len(raw) // 2 * 2], dtype=">i2").astype(np.int64)
    if fmt == 80:
        return np.frombuffer(raw, dtype=np.uint8).astype(np.int64) - 128
    if fmt == 32:
        return np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<i4").astype(np.int64)
    if fmt == 24:
        b = np.frombuffer(raw[: len(raw) // 3 * 3], dtype=np.uint8).reshape(-1, 3).astype(np.int64)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        return np.where(v >= 1 << 23, v - (1 << 24), v)
    if fmt == 212:
        b = np.frombuffer(raw[: len(raw) // 3 * 3], dtype=np.uint8).reshape(-1, 3).astype(np.int64)
        first = b[:, 0] | ((b[:, 1] & 0x0F) << 8)
        second = b[:, 2] | ((b[:, 1] & 0xF0) << 4)
        v = np.column_stack([first, second]).ravel()
        return np.where(v >= 2048, v - 4096, v)
    raise ValueError(f"WFDB signal format {fmt} is not supported (16, 61, 80, 212, 24, 32 are)")


def read_signals(path: str | Path, header: WfdbHeader | None = None) -> dict[int, np.ndarray]:
    """Physical values of every signal, keyed by signal index."""
    path = Path(path)
    header = header or read_header(path)
    by_file: dict[str, list[int]] = {}
    for i, sig in enumerate(header.signals):
        by_file.setdefault(sig.file, []).append(i)
    out: dict[int, np.ndarray] = {}
    for file, indices in by_file.items():
        fmt = header.signals[indices[0]].fmt
        digital = _decode((path.parent / file).read_bytes(), fmt)
        n = len(indices)
        frames = digital.size // n
        if header.n_samples:
            frames = min(frames, header.n_samples)
        digital = digital[: frames * n].reshape(frames, n)
        for column, i in enumerate(indices):
            sig = header.signals[i]
            out[i] = (digital[:, column] - sig.baseline) / sig.gain
    return out


def read_annotations(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """``(samples, symbols)`` of an MIT-format annotation file."""
    data = np.frombuffer(Path(path).read_bytes(), dtype=np.uint8)
    samples, symbols = [], []
    t, i = 0, 0
    while i + 1 < data.size:
        word = int(data[i]) | (int(data[i + 1]) << 8)
        i += 2
        code, value = word >> 10, word & 0x3FF
        if code == 0 and value == 0:
            break
        if code == _SKIP:
            if i + 3 >= data.size:
                break
            high = int(data[i]) | (int(data[i + 1]) << 8)
            low = int(data[i + 2]) | (int(data[i + 3]) << 8)
            skip = (high << 16) | low
            t += skip - (1 << 32) if skip >= 1 << 31 else skip
            i += 4
        elif code == _AUX:
            i += value + (value & 1)
        elif code in (_NUM, _SUB, _CHN):
            continue
        else:
            t += value
            samples.append(t)
            symbols.append(_SYMBOLS.get(code, "?"))
    return np.asarray(samples, dtype=np.int64), np.asarray(symbols, dtype=object)


def _channel_key(description: str, taken: set[str]) -> str:
    """The channel's own session key: its description, lower case."""
    key = re.sub(r"\W+", "_", description.strip().lower()).strip("_") or "signal"
    while key in taken:
        key += "_"
    return key


def _role_of(description: str) -> str | None:
    """The role a signal serves automatically: ``ecg``, ``resp`` or none."""
    upper = description.strip().upper()
    if upper in _ECG_NAMES or "ECG" in upper:
        return "ecg"
    if upper.startswith("RESP"):
        return "resp"
    return None


@register_loader(".hea", label="WFDB (PhysioNet)")
def load_wfdb(path: str | Path, **_kwargs) -> "Session":
    """A session from a WFDB record: its signals, and its beats when annotated."""
    from spectHR.config import CardioParams
    from spectHR.session import Events, Samples, Session

    path = Path(path)
    header = read_header(path)
    values = read_signals(path, header)
    n = min((v.size for v in values.values()), default=0)
    times = np.arange(n, dtype=float) / header.fs
    samples: dict[str, Samples] = {}
    for i, sig in enumerate(header.signals):
        key = _channel_key(sig.description, set(samples))
        samples[key] = Samples(times=times, values=values[i][:n], name=key)
        role = _role_of(sig.description)
        if role and role not in samples:      # the role key aliases the first match
            samples[role] = samples[key]

    events: dict[str, Events] = {}
    annotation = next((path.with_suffix(f".{ext}") for ext in ANNOTATION_EXTENSIONS
                       if path.with_suffix(f".{ext}").is_file()), None)
    if annotation is not None:
        positions, symbols = read_annotations(annotation)
        at = positions / header.fs
        events["annotations"] = Events(times=at, labels=symbols)
        is_beat = np.isin(symbols, list(BEAT_SYMBOLS))
        if is_beat.sum() >= 3:
            beats = Events(times=at[is_beat],
                           labels=np.full(int(is_beat.sum()), "N", dtype=object))
            events["hrv"] = beats.reclassified(**CardioParams().classify_kwargs)
        logger.info(f"{path.name}: {int(is_beat.sum())} annotated beats ({annotation.name})")
    t_end = float(times[-1]) if n else 0.0
    return Session(name=header.name, samples=samples, events=events,
                   epochs=build_epochs([], [], t_start=0.0, t_end=t_end))

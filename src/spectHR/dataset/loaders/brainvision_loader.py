# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""BrainVision recordings: ``.vhdr`` header, ``.vmrk`` markers, binary data.

The Brain Products format most EEG labs record in, including the sister
project Alakazam; the ECG is often recorded alongside the EEG.  Open the
``.vhdr`` file; the data and marker files it names are read with it.

Only the physiological channels are loaded: the ECG (a channel named ``ECG``
or ``EKG``) and respiration (``RESP``, ``Resp``, ``Breath``), plus any channel
named in *channels*.  The EEG channels, often 32 to 64 of them, are left on
disk: spectHR does not use them, and reading them would cost gigabytes for an
hour of recording.  The data file is memory-mapped, so only the selected
channels are read.

Supported: binary data (``INT_16``, ``UINT_16``, ``INT_32``,
``IEEE_FLOAT_32``), multiplexed or vectorised.  Each value is multiplied by
its channel's resolution (physical unit per bit, ``µV`` unless stated).
Markers become the ``markers`` event channel (``Stimulus/S  1``-style
labels, as BrainVision writes them); start/stop markers become epochs, as for
every loader.  The beats are detected from the ECG.
"""
from __future__ import annotations

import configparser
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

__all__ = ["VhdrHeader", "load_brainvision", "read_markers", "read_vhdr"]

_DTYPES = {"INT_16": "<i2", "UINT_16": "<u2", "INT_32": "<i4", "IEEE_FLOAT_32": "<f4"}
_ECG = re.compile(r"^(ECG|EKG)", re.IGNORECASE)
_RESP = re.compile(r"^(RESP|BREATH|RSP)", re.IGNORECASE)


@dataclass(frozen=True)
class VhdrChannel:
    name: str
    resolution: float
    unit: str


@dataclass(frozen=True)
class VhdrHeader:
    """What a ``.vhdr`` file says about its data."""

    data_file: Path
    marker_file: Path | None
    fs: float
    orientation: str
    dtype: str
    channels: tuple[VhdrChannel, ...]


def _text(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _sections(path: Path) -> configparser.ConfigParser:
    """The header's INI sections (its first line is a format banner, not INI)."""
    text = _text(path)
    body = text[text.index("["):] if "[" in text else ""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str          # keep key case (Ch1, DataFile)
    parser.read_string(body)
    return parser


def read_vhdr(path: str | Path) -> VhdrHeader:
    """Parse a ``.vhdr`` header."""
    path = Path(path)
    ini = _sections(path)
    common = ini["Common Infos"]
    if common.get("DataFormat", "BINARY").strip().upper() != "BINARY":
        raise ValueError(f"{path.name}: only binary BrainVision data is supported")
    binary = ini["Binary Infos"] if ini.has_section("Binary Infos") else {}
    fmt = binary.get("BinaryFormat", "INT_16").strip().upper()
    if fmt not in _DTYPES:
        raise ValueError(f"{path.name}: binary format {fmt} is not supported")
    n = int(common["NumberOfChannels"])
    channels = []
    for i in range(1, n + 1):
        fields = ini["Channel Infos"].get(f"Ch{i}", f"Ch{i}").split(",")
        name = fields[0].replace(r"\1", ",").strip() or f"Ch{i}"
        resolution = float(fields[2]) if len(fields) > 2 and fields[2].strip() else 1.0
        unit = fields[3].strip() if len(fields) > 3 and fields[3].strip() else "µV"
        channels.append(VhdrChannel(name, resolution, unit))
    marker = common.get("MarkerFile")
    return VhdrHeader(
        data_file=path.parent / common["DataFile"].strip(),
        marker_file=path.parent / marker.strip() if marker else None,
        fs=1e6 / float(common["SamplingInterval"]),
        orientation=common.get("DataOrientation", "MULTIPLEXED").strip().upper(),
        dtype=_DTYPES[fmt],
        channels=tuple(channels),
    )


def read_markers(path: str | Path) -> list[tuple[int, str]]:
    """``(sample, "Type/Description")`` of every marker (sample 0-based)."""
    ini = _sections(Path(path))
    if not ini.has_section("Marker Infos"):
        return []
    out = []
    for key, value in ini["Marker Infos"].items():
        if not key.lower().startswith("mk"):
            continue
        fields = value.split(",")
        if len(fields) < 3:
            continue
        kind, description = fields[0].strip(), fields[1].replace(r"\1", ",").strip()
        out.append((int(fields[2]) - 1, f"{kind}/{description}" if description else kind))
    return sorted(out)


def _wanted(header: VhdrHeader, extra: tuple[str, ...]) -> dict[int, str]:
    """``{channel index: session key}`` for the channels to load."""
    keys: dict[int, str] = {}
    taken: set[str] = set()
    for i, ch in enumerate(header.channels):
        if _ECG.match(ch.name) and "ecg" not in taken:
            key = "ecg"
        elif _RESP.match(ch.name) and "resp" not in taken:
            key = "resp"
        elif ch.name in extra:
            key = re.sub(r"[^a-z0-9]+", "_", ch.name.lower()).strip("_") or f"ch{i + 1}"
        else:
            continue
        keys[i] = key
        taken.add(key)
    return keys


@register_loader(".vhdr", label="BrainVision")
def load_brainvision(path: str | Path, *, channels: tuple[str, ...] = (), **_kwargs) -> "Session":
    """A session from a BrainVision recording's physiological channels.

    *channels* names extra channels to load beside the ECG and respiration.
    """
    from spectHR.session import Events, Samples, Session

    path = Path(path)
    header = read_vhdr(path)
    wanted = _wanted(header, tuple(channels))
    if not wanted:
        raise ValueError(f"{path.name}: no ECG or respiration channel among "
                         f"{[c.name for c in header.channels]}")
    n_ch = len(header.channels)
    flat = np.memmap(header.data_file, dtype=header.dtype, mode="r")
    n = flat.size // n_ch
    data = (flat[: n * n_ch].reshape(n, n_ch) if header.orientation == "MULTIPLEXED"
            else flat[: n * n_ch].reshape(n_ch, n).T)
    times = np.arange(n, dtype=float) / header.fs
    samples = {}
    for i, key in wanted.items():
        values = np.asarray(data[:, i], dtype=float) * header.channels[i].resolution
        samples[key] = Samples(times=times, values=values, name=key)
    del data, flat

    markers = read_markers(header.marker_file) if header.marker_file and \
        header.marker_file.is_file() else []
    events: dict[str, Events] = {}
    if markers:
        events["markers"] = Events(
            times=np.array([s / header.fs for s, _ in markers], dtype=float),
            labels=np.array([label for _, label in markers], dtype=object))
    t_end = float(times[-1]) if n else 0.0
    epochs = build_epochs([s / header.fs for s, _ in markers],
                          [label.split("/", 1)[-1] for _, label in markers],
                          t_start=0.0, t_end=t_end)
    logger.info(f"Loaded {path.name}: {', '.join(samples)} "
                f"({n_ch - len(wanted)} other channels left on disk)")
    return Session(name=path.stem, samples=samples, events=events, epochs=epochs)

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""BIOPAC AcqKnowledge recordings (``.acq``).

AcqKnowledge's binary format has many versions and optional compression, so
it is read with `bioread <https://github.com/uwmadison-chm/bioread>`_ (MIT
licence), the established reader, rather than a reader of our own.  It is
imported only when an ``.acq`` file is opened.

Channels are recognised by name, as BIOPAC modules label them:

=====================================  ==========  ============================
Channel name contains                  Key         Example
=====================================  ==========  ============================
``ECG`` or ``EKG``                     ``ecg``     ``EKG - ERS100C``
``RSP`` or ``RESP``                    ``resp``    ``RESP - RSP100C``
``dZ/dt``                              ``icg``     ``dZ/dt - NICO100C``
``BP``/``blood pressure`` in mmHg      ``bp``      ``NIBP100D``
=====================================  ==========  ============================

Every channel keeps its own name (``ekg_ers100c``); the first match for a
role is also that role's key, which the signal selection can point elsewhere
(:mod:`spectHR.dataset.signals`).  Other channels (EDA, EMG, …) are kept but
not processed.  Each channel keeps its own sampling rate.  Event markers become
the ``markers`` event channel, and start/stop markers become epochs (as for
every loader); the beats are detected from the ECG.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from spectHR.dataset.loaders._epochs import build_epochs
from spectHR.dataset.loaders.registry import register_loader
from spectHR.logger import logger

if TYPE_CHECKING:
    from spectHR.session import Session

__all__ = ["channel_key", "load_acq", "role_of"]

_PRESSURE_UNITS = ("mmhg",)


def role_of(name: str, units: str) -> str | None:
    """The role an AcqKnowledge channel serves automatically, or ``None``."""
    upper = name.upper()
    canonical = None
    if "ECG" in upper or "EKG" in upper:
        canonical = "ecg"
    elif "DZ/DT" in upper:
        canonical = "icg"
    elif re.search(r"\bRSP|\bRESP", upper):
        canonical = "resp"
    elif (re.search(r"NIBP|\bBP\b|BLOOD PRESSURE|ARTERIAL", upper)
          and units.strip().lower() in _PRESSURE_UNITS):
        canonical = "bp"
    return canonical


def channel_key(name: str, taken: set[str]) -> str:
    """The channel's own session key: its name, lower case, words joined by ``_``."""
    key = re.sub(r"\W+", "_", name.lower()).strip("_") or "channel"
    while key in taken:
        key += "_"
    return key


@register_loader(".acq", label="BIOPAC AcqKnowledge")
def load_acq(path: str | Path, **_kwargs) -> "Session":
    """A session from an AcqKnowledge file: its channels and event markers."""
    try:
        import bioread
    except ImportError as exc:   # a broken installation, not a bad file
        raise ImportError("Reading .acq files needs the 'bioread' package "
                          "(pip install bioread)") from exc
    from spectHR.session import Events, Samples, Session

    path = Path(path)
    data = bioread.read_file(str(path))
    samples: dict[str, Samples] = {}
    t_end = 0.0
    for channel in data.channels:
        key = channel_key(channel.name, set(samples))
        values = np.asarray(channel.data, dtype=float)
        # sample / rate, not bioread's time_index: that spreads N samples over
        # N / rate seconds inclusive, stretching every interval by 1 / (N - 1).
        times = np.arange(values.size, dtype=float) / float(channel.samples_per_second)
        samples[key] = Samples(times=times, values=values, name=key)
        role = role_of(channel.name, channel.units or "")
        if role and role not in samples:       # the role key aliases the first match
            samples[role] = samples[key]
        if times.size:
            t_end = max(t_end, float(times[-1]))
    if "ecg" not in samples:
        logger.warning(f"{path.name}: no ECG channel recognised among "
                       f"{[c.name for c in data.channels]}")

    rate = float(data.samples_per_second)
    markers = [(m.sample_index / rate, str(m.text)) for m in data.event_markers]
    events: dict[str, Events] = {}
    if markers:
        events["markers"] = Events(times=np.array([t for t, _ in markers], dtype=float),
                                   labels=np.array([s for _, s in markers], dtype=object))
    epochs = build_epochs([t for t, _ in markers], [s for _, s in markers],
                          t_start=0.0, t_end=t_end)
    logger.info(f"Loaded {path.name}: {', '.join(samples)}")
    return Session(name=path.stem, samples=samples, events=events, epochs=epochs)

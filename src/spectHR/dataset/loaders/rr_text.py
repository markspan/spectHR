# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Plain-text recordings: RR-interval lists, and Polar's raw ECG export.

Both arrive as ``.txt``, so this module owns the extension and looks at the
content:

* a semicolon-separated header with ``timestamp [ms]`` and ``ecg [uV]`` is a
  Polar raw ECG export (:func:`~spectHR.dataset.loaders.polar_csv.load_polar_raw_csv`);
* otherwise the file is read as **RR intervals**, the plain format Kubios HRV
  and most heart-rate monitors export: one interval per line, or two columns
  (beat time, interval), separated by spaces, tabs, commas or semicolons.
  Blank lines, ``#`` comments and a non-numeric header line are skipped.

Units follow Kubios' rule: intervals with a median above 10 are milliseconds,
otherwise seconds.  The beats are the running sum of the intervals from 0 s,
classified with the application's default interval classifier so suspect
intervals are flagged for review as for any other recording; the R-peaks are
not re-detected (there is no ECG).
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

__all__ = ["load_rr_text", "load_text", "read_rr_intervals"]

#: Above this median an interval list is in milliseconds (Kubios' rule).
_MS_THRESHOLD = 10.0
#: Plausible median interval (s): 20 to 300 beats per minute.
_PLAUSIBLE_S = (0.2, 3.0)
_SPLIT = re.compile(r"[\s,;]+")


def _is_polar_ecg(path: Path) -> bool:
    with open(path, encoding="utf-8", errors="replace") as fh:
        first = fh.readline().lower()
    return "ecg [uv]" in first and "timestamp [ms]" in first


def read_rr_intervals(path: str | Path) -> np.ndarray:
    """The RR intervals in *path*, in seconds (``ValueError`` when it is not RR data)."""
    rows: list[list[float]] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            text = line.split("#", 1)[0].strip()
            if not text:
                continue
            try:
                rows.append([float(x) for x in _SPLIT.split(text) if x])
            except ValueError:
                if rows:   # a header is allowed only before the data
                    raise ValueError(f"{path}: non-numeric line in the data: {line!r}") from None
    widths = {len(r) for r in rows}
    if not rows or widths - {1, 2} or len(widths) != 1:
        raise ValueError(f"{path}: expected one interval per line, or beat time and interval")
    rr = np.array([r[-1] for r in rows], dtype=float)
    if rr.size < 3:
        raise ValueError(f"{path}: fewer than three intervals")
    if np.median(rr) > _MS_THRESHOLD:
        rr = rr / 1000.0
    median = float(np.median(rr))
    if not _PLAUSIBLE_S[0] <= median <= _PLAUSIBLE_S[1]:
        raise ValueError(f"{path}: median interval {median:.3f} s is not a heart rhythm")
    return rr


def load_rr_text(path: str | Path, **_kwargs) -> "Session":
    """A session whose beats are the running sum of the intervals in *path*."""
    from spectHR.config import CardioParams
    from spectHR.session import Events, Session

    path = Path(path)
    rr = read_rr_intervals(path)
    times = np.concatenate([[0.0], np.cumsum(rr)])
    beats = Events(times=times, labels=np.full(times.size, "N", dtype=object))
    beats = beats.reclassified(**CardioParams().classify_kwargs)
    logger.info(f"Loaded {rr.size} RR intervals from {path.name}")
    return Session(name=path.stem, events={"hrv": beats},
                   epochs=build_epochs([], [], t_start=0.0, t_end=float(times[-1])))


@register_loader(".txt", label="Text (RR intervals or Polar ECG)")
def load_text(path: str | Path, **kwargs) -> "Session":
    """A ``.txt`` recording: Polar's raw ECG export, or an RR-interval list."""
    from spectHR.dataset.loaders.polar_csv import load_polar_raw_csv

    path = Path(path)
    if _is_polar_ecg(path):
        return load_polar_raw_csv(path, **kwargs)
    return load_rr_text(path, **kwargs)

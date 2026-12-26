# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Display formatting for plot axes (display-only, no analysis).

Spectral power runs to six digits (``150000`` mMI²/Hz), which crowds a small
tile's y-axis and is slow to read.  :func:`compact_number` writes such values
with an SI-style suffix (``150k``), keeping three significant figures, and
:func:`use_compact_ticks` installs it on an axis.
"""
from __future__ import annotations

import math

from matplotlib.ticker import FuncFormatter

#: Thousands suffixes, smallest first.
_SUFFIXES = ((1e9, "G"), (1e6, "M"), (1e3, "k"))


def compact_number(value: float) -> str:
    """``value`` in at most three significant figures with a k / M / G suffix.

    ``150000 → "150k"``, ``2500 → "2.5k"``, ``0.25 → "0.25"``, ``0 → "0"``.
    Values below 1000 are written as they are (``:g``).
    """
    if not math.isfinite(value):
        return ""
    magnitude = abs(value)
    for scale, suffix in _SUFFIXES:
        if magnitude >= scale:
            return f"{value / scale:.3g}{suffix}"
    return f"{value:.3g}"


#: A matplotlib tick formatter writing :func:`compact_number`.
COMPACT_FORMATTER = FuncFormatter(lambda value, _pos: compact_number(value))


def use_compact_ticks(axis) -> None:
    """Label *axis* (``ax.yaxis``, a colour bar's ``ax.yaxis``…) compactly."""
    axis.set_major_formatter(COMPACT_FORMATTER)

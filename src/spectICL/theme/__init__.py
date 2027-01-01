# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
spectHR's visual theme: colours, Qt styling and matplotlib defaults.

Every colour in ``spectICL`` comes from here, by role::

    from spectICL.theme import PALETTE, SIGNALS
    ax.plot(t, hr, color=SIGNALS.heart_rate)
    label.setStyleSheet(f"color:{PALETTE.text_muted};")

Call :func:`apply_theme` once at start-up, before the main window exists.
``tests/test_theme_colours.py`` fails on a colour literal anywhere else in
``spectICL``, so new code has to go through a palette role.

Submodules
----------
* :mod:`~spectICL.theme.palette`, the colour roles (pure data, no Qt).
* :mod:`~spectICL.theme.qt_style`, ``QPalette`` and stylesheets.
* :mod:`~spectICL.theme.mpl_style`, matplotlib ``rcParams``.
"""
from __future__ import annotations

from spectICL.theme.palette import (
    CATEGORICAL,
    GRAND_AVERAGE,
    PALETTE,
    SIGNALS,
    Palette,
    SignalColours,
    categorical,
    contrast_text,
    epoch_colours,
    grand_average_colour,
    log_level_colours,
    rgba,
)

__all__ = [
    "CATEGORICAL",
    "GRAND_AVERAGE",
    "PALETTE",
    "SIGNALS",
    "Palette",
    "SignalColours",
    "apply_theme",
    "categorical",
    "contrast_text",
    "epoch_colours",
    "grand_average_colour",
    "log_level_colours",
    "rgba",
]


def apply_theme(app) -> None:
    """Apply the full spectHR theme: Qt style, palette, stylesheet, plot style.

    Qt and matplotlib are imported here rather than at module level, so code
    that only needs a colour role does not pay for (or depend on) either.
    """
    from spectICL.theme.mpl_style import apply_matplotlib_style
    from spectICL.theme.qt_style import apply_app_theme

    apply_app_theme(app)
    apply_matplotlib_style()

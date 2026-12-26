# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Matplotlib defaults built from :mod:`spectUI.theme.palette`.

Applied once at start-up (:func:`apply_matplotlib_style`), so every figure the
docks draw, and every figure the plot export writes, shares the same text and
axis colours, one typographic scale (:data:`FONT_SIZES`), the same
qualitative line cycle as Alakazam's plots, and the same faint dotted grid
style.

Deliberately *not* set here:

* ``axes.grid``: the grid docks have their own *Grid* toggle, a global default
  would fight it.  Only the grid's *appearance* is themed.
* ``axes.spines.top`` / ``right``: several docks draw a twin y-axis on the
  right (respiration over ECG), which a global spine rule would strip.  Docks
  drop the spines they do not want with ``style_axis_clean``.
"""
from __future__ import annotations

from typing import Any

from spectUI.theme.palette import CATEGORICAL, PALETTE, SIGNALS

#: The typographic scale (points): one size per role, so every dock's text
#: reads at the same weight.  Ticks a step below labels, titles a step above.
FONT_SIZES: dict[str, float] = {
    "base": 9.0,
    "label": 9.0,
    "tick": 8.0,
    "legend": 8.0,
    "title": 10.0,
    "note": 7.5,
}


def matplotlib_rc() -> dict[str, Any]:
    """The ``rcParams`` overrides that make up the spectHR plot style."""
    from cycler import cycler

    return {
        "axes.prop_cycle": cycler(color=list(CATEGORICAL)),
        "axes.edgecolor": PALETTE.axis,
        "axes.labelcolor": PALETTE.text,
        "axes.titlecolor": PALETTE.text,
        "axes.facecolor": PALETTE.surface,
        "xtick.color": PALETTE.axis,
        "ytick.color": PALETTE.axis,
        "xtick.labelcolor": PALETTE.text,
        "ytick.labelcolor": PALETTE.text,
        "text.color": PALETTE.text,
        "font.size": FONT_SIZES["base"],
        "axes.labelsize": FONT_SIZES["label"],
        "axes.titlesize": FONT_SIZES["title"],
        "xtick.labelsize": FONT_SIZES["tick"],
        "ytick.labelsize": FONT_SIZES["tick"],
        "legend.fontsize": FONT_SIZES["legend"],
        "axes.labelpad": 3.0,
        "figure.facecolor": PALETTE.surface,
        "savefig.facecolor": PALETTE.surface,
        "grid.color": SIGNALS.grid,
        "grid.linestyle": ":",
        "grid.linewidth": 0.6,
        "grid.alpha": 0.8,
        "legend.frameon": False,
    }


def style_title_chip(ax) -> None:
    """Draw *ax*'s title as a chip in Alakazam's tile-title colour.

    Alakazam heads every plot tile with a lavender strip naming it; on a
    matplotlib figure the equivalent is a rounded box behind the title.  The
    box is part of the figure, so exported plots carry it too.  Axes without
    a title are left alone.
    """
    title = ax.title
    if title.get_text():
        title.set_bbox({
            "boxstyle": "round,pad=0.3",
            "facecolor": PALETTE.tile_title,
            "edgecolor": "none",
        })


def apply_matplotlib_style() -> None:
    """Install :func:`matplotlib_rc` into the global ``rcParams``."""
    import matplotlib

    matplotlib.rcParams.update(matplotlib_rc())

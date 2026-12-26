# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Matplotlib rendering of the Poincaré plot.

Pure drawing, no Qt and no analysis: every number (cloud, SD1/SD2 geometry,
density contours) arrives precomputed from :mod:`spectHR.analysis.poincare`
as one :class:`EpochLayer` per epoch, and :func:`draw_poincare` turns them
into artists on an ``Axes``.  What is drawn, and how:

* **Framing**: a square, equal-aspect window fitted tightly around all the
  points (not anchored at the origin, which wastes most of the plot), with the
  identity line across it.  Optionally only the central 99 % of the values are
  framed, so a few artefacts cannot squeeze the cloud; the number of points
  left outside is then stated on the plot.
* **Points**: size and transparency adapt to the number of beats, so a 2-hour
  recording reads as a density rather than a solid blob; very large clouds are
  rasterised so exported PDFs stay light.
* **Non-normal beats**: pairs involving a beat the classifier did not call
  normal get a red ring, so ectopy and missed beats stand out.
* **Geometry**: the SD1/SD2 ellipse with its two axes and centroid, each line
  lifted off the cloud by a white halo.
* **Density** (optional): the 50 % and 90 % highest-density contours.
* **Asymmetry** (optional): the deceleration half-plane shaded, each half
  labelled in its own (naturally empty) corner.

Keys and notes (the legend, the count of points outside a zoomed view) sit
just above the axes, so they never cover data.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from matplotlib import patheffects
from matplotlib.lines import Line2D
from matplotlib.patches import Ellipse

from spectHR.analysis.poincare import DensityGrid, PoincareCloud, PoincareGeometry
from spectUI.theme import PALETTE, SIGNALS

#: Smallest window side (ms), so a near-constant rhythm still gets a readable plot.
MIN_SPAN_MS = 60.0
#: Margin around the points, as a fraction of their extent.
FRAME_PAD = 0.08
#: Line style per highest-density mass.
DENSITY_STYLES = {0.5: "solid", 0.9: "dashed"}
#: Above this many points a cloud is rasterised in vector exports.
RASTERISE_ABOVE = 4000
#: Central fraction of the values framed by the "zoom to core" view.
CORE_FRACTION = 0.99

_SUBSCRIPT = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_U_SD2 = np.array([1.0, 1.0]) / np.sqrt(2.0)    # along the identity line
_U_SD1 = np.array([-1.0, 1.0]) / np.sqrt(2.0)   # perpendicular to it


@dataclass(frozen=True)
class PoincareView:
    """What the plot shows (the dock's display options)."""

    lag: int = 1
    show_points: bool = True
    show_geometry: bool = True
    highlight_abnormal: bool = True
    show_density: bool = False
    show_asymmetry: bool = False
    zoom_to_core: bool = False


@dataclass(frozen=True)
class EpochLayer:
    """One epoch's precomputed Poincaré data and its colour."""

    name: str
    colour: str
    cloud: PoincareCloud
    geometry: PoincareGeometry | None = None
    density: DensityGrid | None = None


def lag_label(lag: int) -> str:
    """Axis label of the lagged interval, e.g. ``IBIₙ₊₁ (ms)``."""
    return f"IBIₙ₊{str(lag).translate(_SUBSCRIPT)} (ms)"


def square_limits(layers: list[EpochLayer], core: bool = False) -> tuple[float, float]:
    """A square window ``(lo, hi)`` (ms) around the points, with a margin.

    Frames every point, or with *core* only the central :data:`CORE_FRACTION`
    of the interval values.
    """
    values = [v for layer in layers for v in (layer.cloud.x, layer.cloud.y) if v.size]
    if not values:
        return 0.0, 1000.0
    data = np.concatenate(values)
    if core:
        tail = 0.5 * (1.0 - CORE_FRACTION)
        lo, hi = (float(q) for q in np.quantile(data, [tail, 1.0 - tail]))
    else:
        lo, hi = float(data.min()), float(data.max())
    span = max(hi - lo, MIN_SPAN_MS)
    centre = 0.5 * (lo + hi)
    half = 0.5 * span * (1.0 + 2.0 * FRAME_PAD)
    return centre - half, centre + half


def marker_style(n_points: int) -> tuple[float, float]:
    """``(size, alpha)`` for a scatter of *n_points*: smaller, fainter as it grows.

    Scales with ``1/√n`` so the ink per unit of density stays roughly constant,
    clamped so a short epoch stays visible and a long one never vanishes.
    """
    root = np.sqrt(max(n_points, 1))
    return float(np.clip(900.0 / root, 6.0, 36.0)), float(np.clip(12.0 / root, 0.12, 0.7))


def draw_poincare(ax, layers: list[EpochLayer], view: PoincareView) -> dict:
    """Draw *layers* on *ax* (cleared first); return ``{epoch: scatter}``.

    The returned scatters are the point clouds, for hit-testing and cursors.
    """
    ax.clear()
    lo, hi = square_limits(layers, core=view.zoom_to_core)
    if view.show_asymmetry:
        _draw_half_planes(ax, lo, hi)
    ax.plot([lo, hi], [lo, hi], linestyle=":", color=SIGNALS.reference,
            linewidth=1.0, zorder=1)

    size, alpha = marker_style(sum(layer.cloud.n for layer in layers))
    scatters: dict = {}
    abnormal_drawn = density_drawn = False
    for layer in layers:
        cloud = layer.cloud
        if view.show_points and cloud.n:
            scatter = ax.scatter(
                cloud.x, cloud.y, s=size, color=layer.colour, alpha=alpha,
                edgecolors="none", zorder=2, rasterized=cloud.n > RASTERISE_ABOVE,
            )
            scatter.epoch = layer.name
            scatters[layer.name] = scatter
            if view.highlight_abnormal and cloud.abnormal.any():
                ax.scatter(
                    cloud.x[cloud.abnormal], cloud.y[cloud.abnormal], s=size * 2.2,
                    facecolors="none", edgecolors=SIGNALS.abnormal_beat,
                    linewidths=0.9, zorder=4,
                )
                abnormal_drawn = True
        if view.show_density and layer.density is not None:
            _draw_density(ax, layer)
            density_drawn = True
        if view.show_geometry and layer.geometry is not None:
            _draw_geometry(ax, layer, label_axes=len(layers) == 1)

    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("IBIₙ (ms)")
    ax.set_ylabel(lag_label(view.lag))
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    note = _outside_note(layers, lo, hi) if view.zoom_to_core else None
    _draw_key(ax, abnormal_drawn, density_drawn, note)
    return scatters


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------


def _halo(width: float) -> list:
    """A soft white outline under a line, so it stays legible over a dense cloud."""
    return [patheffects.Stroke(linewidth=width + 1.6, foreground=SIGNALS.halo, alpha=0.7),
            patheffects.Normal()]


def _outside_note(layers: list[EpochLayer], lo: float, hi: float) -> str | None:
    """How many points a zoomed view leaves outside the frame (``None`` if none)."""
    outside = sum(
        int(np.count_nonzero((layer.cloud.x < lo) | (layer.cloud.x > hi)
                             | (layer.cloud.y < lo) | (layer.cloud.y > hi)))
        for layer in layers
    )
    if not outside:
        return None
    return f"{outside} {'point' if outside == 1 else 'points'} outside the view"


def _draw_geometry(ax, layer: EpochLayer, *, label_axes: bool) -> None:
    """The SD1/SD2 ellipse, its two axes and the centroid."""
    g, colour = layer.geometry, layer.colour
    centre = np.array([g.cx, g.cy])
    ax.add_patch(Ellipse(
        tuple(centre), width=2.0 * g.sd2, height=2.0 * g.sd1, angle=45.0,
        fill=False, edgecolor=colour, linewidth=1.8, zorder=5, path_effects=_halo(1.8),
    ))
    for unit, sd, name in ((_U_SD2, g.sd2, "SD2"), (_U_SD1, g.sd1, "SD1")):
        a, b = centre - sd * unit, centre + sd * unit
        ax.plot([a[0], b[0]], [a[1], b[1]], color=colour, linewidth=1.3,
                solid_capstyle="round", zorder=6, path_effects=_halo(1.3))
        if label_axes:
            ax.annotate(
                f"{name} {sd:.1f}", xy=tuple(b), xytext=tuple(14.0 * unit),
                textcoords="offset points", ha="center", va="center", fontsize=8,
                color=colour, zorder=8,
                bbox={"boxstyle": "round,pad=0.2", "facecolor": SIGNALS.annotation_bg,
                      "edgecolor": "none", "alpha": 0.85},
            )
    ax.plot(g.cx, g.cy, marker="+", markersize=9, markeredgewidth=1.6, color=colour,
            zorder=7, path_effects=_halo(1.6))


def _draw_density(ax, layer: EpochLayer) -> None:
    """The highest-density contours (50 % solid, 90 % dashed)."""
    grid = layer.density
    styles = [DENSITY_STYLES.get(m, "solid") for m in grid.masses]
    ax.contour(grid.x, grid.y, grid.z, levels=list(grid.levels), colors=[layer.colour],
               linestyles=styles, linewidths=1.3, zorder=3)


def _draw_half_planes(ax, lo: float, hi: float) -> None:
    """Shade the deceleration half-plane and label each half in its corner.

    Points cluster along the identity line, so the top-left (decelerations)
    and bottom-right (accelerations) corners are where a label stays clear.
    """
    ax.fill([lo, lo, hi], [lo, hi, hi], color=SIGNALS.deceleration_region,
            linewidth=0, zorder=0)
    for (x, y, ha, va), text in (((0.03, 0.97, "left", "top"),
                                  "decelerations\n(IBI lengthens)"),
                                 ((0.97, 0.03, "right", "bottom"),
                                  "accelerations\n(IBI shortens)")):
        ax.text(x, y, text, transform=ax.transAxes, ha=ha, va=va, fontsize=8,
                style="italic", color=PALETTE.text_muted, zorder=1)


def _draw_key(ax, abnormal: bool, density: bool, note: str | None = None) -> None:
    """One row above the axes: the non-colour encodings, then any *note*.

    The note is a text-only legend entry, so key and note share one layout and
    cannot overlap whatever the font size.
    """
    handles = []
    if abnormal:
        handles.append(Line2D([], [], linestyle="none", marker="o", markersize=7,
                              markerfacecolor="none", markeredgecolor=SIGNALS.abnormal_beat,
                              label="non-normal beat"))
    if density:
        handles.append(Line2D([], [], color=PALETTE.text, linestyle="solid",
                              label="50 % density"))
        handles.append(Line2D([], [], color=PALETTE.text, linestyle="dashed",
                              label="90 % density"))
    if note:
        handles.append(Line2D([], [], linestyle="none", label=note))
    if handles:
        legend = ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.0, 1.01),
                           ncol=min(len(handles), 2), fontsize=8, frameon=False,
                           borderaxespad=0.0, handlelength=1.8, columnspacing=1.2)
        if note:   # the note reads as a remark, not a key entry
            legend.get_texts()[-1].set_color(PALETTE.text_muted)

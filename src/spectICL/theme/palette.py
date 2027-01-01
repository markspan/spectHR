# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
The spectHR colour palette: every colour the UI uses, by role.

This module is the single source of truth for colour in ``spectICL``.  Widgets
never write a colour literal; they ask for a *role* (``PALETTE.primary``,
``SIGNALS.heart_rate``) so the whole application can be restyled here, and so
two docks drawing the same thing (inhalation shading, say) cannot drift apart.
``tests/test_theme_colours.py`` enforces this by failing on any colour literal
outside the :mod:`spectICL.theme` package.

The look follows the sister project *Alakazam* (github.com/markspan/alakazam):
a family of blues on a light-grey window, one-colour line icons, and red kept
for the rare accent that signals rejection or a warning.

Pure data with no Qt or matplotlib imports, so it is cheap to import from any
drawing code.  The Qt side (``QPalette`` and stylesheets) lives in
:mod:`spectICL.theme.qt_style`, the matplotlib side in
:mod:`spectICL.theme.mpl_style`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, TypeVar

_K = TypeVar("_K")


def _frozen(mapping: dict[_K, str]) -> Mapping[_K, str]:
    """A read-only copy, so a shared colour table cannot be mutated at runtime."""
    return MappingProxyType(dict(mapping))


@dataclass(frozen=True)
class Palette:
    """Interface ("chrome") colours: window, panels, ribbon, controls and text.

    The four blues are Alakazam's ribbon shades, darkest last; each ribbon tab
    takes one of them, so the tab strip reads as one family.
    """

    # -- Brand blues -------------------------------------------------------
    primary: str = "#4a7fc9"         #: icons, first ribbon tab, selection
    primary_light: str = "#6fa8dc"   #: second ribbon tab, raw-data accents
    primary_mid: str = "#3f6fa8"     #: third ribbon tab
    primary_dark: str = "#2e5c8a"    #: group title bars, emphasis, last tab
    focus: str = "#4472c4"           #: underline of the active tab

    # -- Status accents ----------------------------------------------------
    danger: str = "#d0454a"          #: rejection, errors, destructive actions
    success: str = "#2f9e6e"         #: confirmations, time-domain accents
    warning: str = "#c07000"         #: warnings (log, soft failures)
    critical: str = "#a2142f"        #: critical log records

    # -- Surfaces ----------------------------------------------------------
    window: str = "#f5f5f5"          #: window background (Alakazam uifigure)
    surface: str = "#ffffff"         #: plot canvases, inputs, menus
    header: str = "#e6e6e6"          #: panel headers, table header sections
    alt_row: str = "#f0f4fa"         #: alternate rows in tables
    tile_title: str = "#d9d9ed"      #: title strip above a grid tile
    selection: str = "#99bfff"       #: selected tile / pressed control
    checked: str = "#dbe6f5"         #: a toggled-on ribbon button (open dock)

    # -- Lines and borders -------------------------------------------------
    border: str = "#cccccc"          #: group frames, separators
    border_strong: str = "#999999"   #: tab strip baseline, splitters
    hover: str = "#e0e0ff"           #: hover background
    hover_border: str = "#9999aa"    #: hover outline
    axis: str = "#555555"            #: plot spines and tick marks

    # -- Text --------------------------------------------------------------
    text: str = "#333333"            #: body text
    text_muted: str = "#999999"      #: placeholders, status lines
    text_disabled: str = "#a0a0a0"   #: disabled controls
    text_on_primary: str = "#ffffff"  #: text on any of the brand blues
    placeholder: str = "#bbbbbb"     #: big grey label of an empty dock

    # -- Icons -------------------------------------------------------------
    #: The single stroke colour every SVG icon is drawn in.  The icon loader
    #: recolours this exact value (and :attr:`icon_accent`) for other states.
    icon: str = "#4a7fc9"
    #: The red accent a few icons carry (reject, remove, quality).
    icon_accent: str = "#d0454a"
    #: Both icon colours become this in the disabled state.
    icon_disabled: str = "#b4b4b4"


@dataclass(frozen=True)
class SignalColours:
    """Plot colours, by what is being drawn rather than by hue.

    Cardiac signals use Alakazam's red, respiration its green and pressure its
    dark blue; spectra and transfer functions are drawn near-black so the
    user-configured band fills behind them stay legible.
    """

    ecg: str = "#d0454a"             #: raw ECG (clinical convention: red)
    heart_rate: str = "#d0454a"      #: HR tachogram
    respiration: str = "#2f9e6e"     #: respiration trace and overlays
    inhalation: str = "#cfe0f5"      #: shading of inhalation phases
    blood_pressure: str = "#2e5c8a"  #: calibrated BP waveform
    ibi: str = "#333333"             #: inter-beat-interval arrows and labels
    overview: str = "#4a7fc9"        #: overview strip trace and zoom window
    epoch_marker: str = "#2e5c8a"    #: epoch start/end arrows on timelines
    trace: str = "#1a1a1a"           #: PSD, transfer modulus and coherence
    reference: str = "#8a8a8a"       #: identity lines, zero lines, CI band
    threshold: str = "#d0454a"       #: a decision threshold (min coherence)
    marker: str = "#d0454a"          #: draggable vertical marker lines
    grid: str = "#b8bec7"            #: faint dotted background grid
    annotation_bg: str = "#ffffff"   #: box behind in-plot labels
    edge: str = "#333333"            #: outlines of filled shapes
    unknown_band: str = "#8a8a8a"    #: a band with no configured colour
    abnormal_beat: str = "#d0454a"   #: ring around a Poincaré point with a non-normal beat
    deceleration_region: str = "#eaf1fa"  #: Poincaré half-plane above the identity line
    halo: str = "#ffffff"            #: outline that lifts a line off a dense point cloud

    #: R-peak classification colours (labels from the beat classifier).
    #: Normal beats stay quiet grey; abnormal beats escalate in salience.
    rr_class: Mapping[str, str] = field(default_factory=lambda: _frozen({
        "N": "#8a8a8a",     # normal
        "L": "#4a7fc9",     # long
        "S": "#7e2f8e",     # short
        "TL": "#d95319",    # too long
        "SL": "#2b9fcf",    # short-then-long
        "SNS": "#2f9e6e",   # short-normal-short
        "T": "#c8c8c8",     # degenerate
    }))


#: Qualitative colours cycled across epochs (Poincaré clouds, the epoch
#: editor) and used as matplotlib's default line cycle.  MATLAB's default
#: line order, which is what Alakazam's plots show, with the yellow and cyan
#: deepened so they stay legible as text on the light window background.
CATEGORICAL: tuple[str, ...] = (
    "#0072bd",  # blue
    "#d95319",  # orange
    "#c9970d",  # amber (MATLAB yellow, deepened)
    "#7e2f8e",  # purple
    "#77ac30",  # green
    "#2b9fcf",  # cyan (deepened)
    "#a2142f",  # dark red
)


#: Line colours for grand averages (study results): a warm, red-led set, so a
#: study-level plot is recognisable at a glance and never mistaken for one
#: recording's plot (those use :data:`CATEGORICAL`).  Starts with the accent
#: red of the icons; light and dark steps alternate so neighbours stay apart.
GRAND_AVERAGE: tuple[str, ...] = (
    "#d0454a",  # accent red
    "#7a1f2b",  # deep wine
    "#e8875a",  # coral
    "#a8323e",  # brick
    "#c9970d",  # amber
    "#5e2a4f",  # plum
    "#e0a3a6",  # rose
)


#: The shared instances every widget reads from.
PALETTE = Palette()
SIGNALS = SignalColours()


def categorical(index: int) -> str:
    """The *index*-th qualitative colour, cycling when it runs out."""
    return CATEGORICAL[index % len(CATEGORICAL)]


def grand_average_colour(index: int) -> str:
    """The *index*-th grand-average line colour, cycling when it runs out."""
    return GRAND_AVERAGE[index % len(GRAND_AVERAGE)]


def epoch_colours(epoch_names) -> dict[str, str]:
    """``{epoch: colour}``, by each epoch's position in the recording.

    Every dock colours an epoch through this one mapping (pass the session's
    ``epochs`` in their stored order), so "epoch #1" has the same colour in the
    Epochs editor, the Poincaré plot and on the timelines, however a dock
    happens to sort its own rows.
    """
    return {name: categorical(i) for i, name in enumerate(epoch_names)}


def log_level_colours() -> Mapping[int, str]:
    """Text colour per :mod:`logging` level, for the log dock."""
    import logging

    return _frozen({
        logging.DEBUG: PALETTE.text_muted,
        logging.INFO: PALETTE.text,
        logging.WARNING: PALETTE.warning,
        logging.ERROR: PALETTE.danger,
        logging.CRITICAL: PALETTE.critical,
    })


def contrast_text(red: int, green: int, blue: int) -> str:
    """Readable text colour (dark or light) on a background of the given RGB.

    Uses the ITU-R BT.601 luma, the same weighting the colour-picker buttons in
    the settings editor have always used, so swatch labels look unchanged.
    """
    luma = 0.299 * red + 0.587 * green + 0.114 * blue
    return PALETTE.text if luma > 128 else PALETTE.text_on_primary


def rgba(colour: str, alpha: float) -> str:
    """A ``#rrggbb`` colour with *alpha* (0..1) as a stylesheet ``rgba()``."""
    value = colour.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"expected #rrggbb, got {colour!r}")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {round(alpha * 255)})"

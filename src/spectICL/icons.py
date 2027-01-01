# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
spectHR's icon set: SVG line icons in the style of the sister project Alakazam.

Every icon is a 24×24 SVG in ``resources/icons/``, drawn in one stroke colour
(:attr:`~spectICL.theme.palette.Palette.icon`) with an occasional red accent
(:attr:`~spectICL.theme.palette.Palette.icon_accent`).  Because the colours are
known exactly, the loader can recolour an icon by substitution: the disabled
state is the same drawing in grey, and callers may ask for any other colour.

Usage::

    from spectICL.icons import Icon, load_icon
    action.setIcon(load_icon(Icon.SETTINGS_SAVE))

Icons are named by :class:`Icon`, a ``StrEnum`` whose members map one-to-one
onto the SVG files (``tests/test_icons_qt.py`` enforces that), so a typo fails
at import time rather than as a blank button.

Rendering goes through ``QtSvg``'s ``QSvgRenderer`` into a ladder of pixmaps
(several sizes, at 1× and 2× device-pixel ratio) instead of relying on Qt's
SVG *icon-engine plugin*: the plugin is a separate shared library a frozen
build can silently omit, whereas ``QtSvg`` is an ordinary imported module.
"""
from __future__ import annotations

import re
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from spectICL.theme import PALETTE

#: Directory holding the SVG files (shipped as package data).
ICON_DIR = Path(__file__).resolve().parent / "resources" / "icons"

#: Logical sizes (px) pre-rendered per icon; Qt picks the nearest for a widget.
RENDER_SIZES: tuple[int, ...] = (16, 20, 24, 32, 48, 64)

#: Device-pixel ratios rendered per size, so icons stay sharp on HiDPI screens.
RENDER_RATIOS: tuple[float, ...] = (1.0, 2.0)


class Icon(StrEnum):
    """Every icon in the set; the value is the SVG file's stem."""

    # Docks
    WORKSPACE = "directories"
    ECG = "ecg"
    HEART_RATE = "heart_rate"
    BLOOD_PRESSURE = "blood_pressure"
    POINCARE = "poincare"
    EPOCHS = "epochs"
    PSD = "psd"
    SPECTROGRAM = "spectrogram"
    SPECTROGRAM_3D = "spectrogram_3d"
    TRANSFER = "transfer"
    TRANSFER_PROFILE = "transfer_profile"
    PROFILES = "profiles"
    RESULTS = "results"
    LOG = "log"
    # Settings and files
    SETTINGS_LOAD = "settings_load"
    SETTINGS_SAVE = "settings_save"
    SETTINGS_EDIT = "settings_edit"
    DIRECTORIES = "directories"
    EXPORT_RESULTS = "export_results"
    EXPORT_PLOTS = "export_plots"
    STUDY_DESIGN = "study_design"
    SIGNALS = "signals"
    QUALITY_REPORT = "quality_report"
    GRAND_AVERAGE_REPORT = "grand_average_report"
    STUDY_EXPORT = "study_export"
    LAYOUT = "layout"
    # Preprocessing
    RELOAD = "reload"
    INVERT_ECG = "invert_ecg"
    RETRIGGER = "retrigger"
    RETRIGGER_EPOCH = "retrigger_epoch"
    # Help
    HELP = "help"
    ABOUT = "about"
    RELEASES = "releases"
    # Timeline navigation
    NAV_FIRST = "nav_first"
    NAV_BACK = "nav_back"
    NAV_PREV = "nav_prev"
    NAV_NEXT = "nav_next"
    NAV_FORWARD = "nav_forward"
    NAV_LAST = "nav_last"
    ZOOM_IN = "zoom_in"
    ZOOM_OUT = "zoom_out"


def icon_path(name: Icon | str) -> Path:
    """Path of the SVG file for *name* (raises ``FileNotFoundError``)."""
    path = ICON_DIR / f"{Icon(name).value}.svg"
    if not path.is_file():
        raise FileNotFoundError(f"icon {name!r} has no SVG at {path}")
    return path


def recolour(svg: str, colour: str, accent: str | None = None) -> str:
    """*svg* with the icon colour replaced by *colour* (and accent by *accent*).

    Matching is case-insensitive on the exact palette values, the only colours
    the icon files may use (enforced by the icon tests).
    """
    out = re.sub(re.escape(PALETTE.icon), colour, svg, flags=re.IGNORECASE)
    if accent is not None:
        out = re.sub(re.escape(PALETTE.icon_accent), accent, out, flags=re.IGNORECASE)
    return out


def render_pixmap(svg: str, size: int, ratio: float = 1.0) -> QPixmap:
    """Render *svg* to a transparent ``size``×``size`` pixmap at *ratio*."""
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        raise ValueError("invalid SVG icon data")
    side = round(size * ratio)
    image = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def load_icon(name: Icon | str, colour: str | None = None) -> QIcon:
    """A ``QIcon`` for *name*, with a grey disabled state.

    *colour* recolours the icon's main stroke (the red accent is kept); omit
    it for the standard blue.  Results are cached, an icon is rendered once per
    colour for the life of the process.  Needs a ``QGuiApplication``.
    Raises ``ValueError`` for a name that is not an :class:`Icon`.
    """
    # Normalise to the plain file stem first: lru_cache keys a str subclass
    # (the enum member) differently from an equal plain str.
    return _load_icon(Icon(name).value, colour)


@lru_cache(maxsize=None)
def _load_icon(stem: str, colour: str | None) -> QIcon:
    svg = icon_path(stem).read_text(encoding="utf-8")
    states = {
        QIcon.Normal: recolour(svg, colour) if colour else svg,
        QIcon.Disabled: recolour(svg, PALETTE.icon_disabled, PALETTE.icon_disabled),
    }
    qicon = QIcon()
    for mode, text in states.items():
        for size in RENDER_SIZES:
            for ratio in RENDER_RATIOS:
                qicon.addPixmap(render_pixmap(text, size, ratio), mode)
    return qicon

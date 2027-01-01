# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Offscreen tests for :mod:`spectICL.theme` (palette, stylesheets, plot style).

Runs in a fresh subprocess: importing ``spectICL`` pulls Qt, which must not enter
the shared pytest process (see ``test_headless_imports``).
"""
from __future__ import annotations

import os
import subprocess
import sys

_DRIVER = r"""
import dataclasses

from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6QtAds import CDockManager

from spectICL import theme
from spectICL.theme import CATEGORICAL, PALETTE, SIGNALS, contrast_text, rgba
from spectICL.theme.qt_style import app_stylesheet, dock_stylesheet, style_dock_manager

# --- palette data ------------------------------------------------------------
for obj in (PALETTE, SIGNALS):
    for f in dataclasses.fields(obj):
        value = getattr(obj, f.name)
        values = value.values() if hasattr(value, "values") else [value]
        for v in values:
            assert v.startswith("#") and len(v) == 7, (f.name, v)
try:
    PALETTE.primary = "#000000"
    raise AssertionError("Palette must be frozen")
except dataclasses.FrozenInstanceError:
    pass
try:
    SIGNALS.rr_class["N"] = "#000000"
    raise AssertionError("rr_class must be read-only")
except TypeError:
    pass
assert theme.categorical(0) == CATEGORICAL[0]
assert theme.categorical(len(CATEGORICAL)) == CATEGORICAL[0]
assert contrast_text(255, 255, 255) == PALETTE.text
assert contrast_text(0, 0, 0) == PALETTE.text_on_primary
assert rgba("#ff0080", 0.5) == "rgba(255, 0, 128, 128)"

# --- Qt application theme ------------------------------------------------------
app = QApplication.instance() or QApplication([])
theme.apply_theme(app)
pal = app.palette()
assert pal.color(QPalette.Highlight).name() == PALETTE.primary
assert pal.color(QPalette.Window).name() == PALETTE.window
assert pal.color(QPalette.Disabled, QPalette.Text).name() == PALETTE.text_disabled
assert app.styleSheet() == app_stylesheet()
assert PALETTE.hover in app.styleSheet()
# While a stylesheet is installed Qt wraps the style (QStyleSheetStyle, whose
# name() is empty); clear it to see the base style underneath.
app.setStyleSheet("")
assert app.style().name().lower() == "fusion", app.style().name()

# --- dock styling extends (not replaces) QtAds' own stylesheet ---------------
win = QMainWindow()
mgr = CDockManager(win)
before = mgr.styleSheet()
style_dock_manager(mgr)
assert mgr.styleSheet().startswith(before)
assert mgr.styleSheet().endswith(dock_stylesheet())
assert PALETTE.focus in dock_stylesheet()

# --- matplotlib defaults -------------------------------------------------------
import matplotlib
cycle = [c["color"] for c in matplotlib.rcParams["axes.prop_cycle"]]
assert cycle == list(CATEGORICAL), cycle
assert matplotlib.rcParams["grid.color"] == SIGNALS.grid
assert matplotlib.rcParams["axes.grid"] is False   # docks own the grid toggle

# Tile titles become Alakazam-style chips; untitled axes are left alone.
from matplotlib.colors import to_hex
from matplotlib.figure import Figure
from spectICL.theme.mpl_style import style_title_chip
fig = Figure()
titled, untitled = fig.add_subplot(121), fig.add_subplot(122)
titled.set_title("epoch #1")
style_title_chip(titled)
style_title_chip(untitled)
patch = titled.title.get_bbox_patch()
assert patch is not None and to_hex(patch.get_facecolor()) == PALETTE.tile_title
assert untitled.title.get_bbox_patch() is None
print("THEME_OK")
"""


def test_theme_offscreen():
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    proc = subprocess.run(
        [sys.executable, "-c", _DRIVER], capture_output=True, text=True, env=env
    )
    assert proc.returncode == 0 and "THEME_OK" in proc.stdout, (
        f"theme checks failed\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr}"
    )

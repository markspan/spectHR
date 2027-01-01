# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Offscreen tests for the ribbon (``spectICL.ribbon``) and the command layout
(``spectICL.actions`` / ``spectICL.commands``) in the main window.

Subprocess-isolated (Qt must not enter the shared pytest process), with
``HOME`` / ``USERPROFILE`` pointed at a temp dir so the default settings file
the window creates never lands in the real home directory.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

_DRIVER = r"""
import sys
import tempfile
import numpy as np
from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QToolButton

cfg = tempfile.mkdtemp()
QCoreApplication.setApplicationName("spectHR_test")
QCoreApplication.setOrganizationName("spectHR_test")
QStandardPaths.setTestModeEnabled(True)
QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, cfg)
app = QApplication.instance() or QApplication([])

from spectICL.ribbon import Ribbon, RibbonButton

# --- the generic widget ------------------------------------------------------
r = Ribbon()
seen = []
r.currentChanged.connect(seen.append)
page_a = r.add_tab("a", "First", "#4a7fc9")
page_b = r.add_tab("b", "Second", "#2e5c8a")
assert r.keys() == ["a", "b"] and r.current() == "a"
assert r.tab_button("a").text() == "FIRST"          # upper-case, as in Alakazam
r.set_current("b")
assert r.current() == "b" and seen == ["b"]
r.set_current("b")
assert seen == ["b"], "re-selecting the current tab must not re-emit"
try:
    r.add_tab("a", "Again", "#000000")
    raise AssertionError("duplicate tab key must raise")
except ValueError:
    pass

act = QAction("Do it")
act.setIconText("Do\nit")
group = page_a.add_group("Things")
button = group.add_action(act)
assert isinstance(button, RibbonButton) and button.text() == "Do\nit"
assert group.title == "Things" and page_a.groups() == [group]
act.setEnabled(False)
assert not button.isEnabled(), "button follows its action's enabled state"

# --- the main window -----------------------------------------------------------
import spectICL.main_window as mw
from spectHR.session import Epoch, Events, Samples, Session
from spectICL.actions import ACTIONS
from spectICL.commands import RIBBON
from spectICL.docks import DOCK_LOG, DOCK_PSD

w = mw.MainWindow()
assert w._ribbon.keys() == [tab.key for tab in RIBBON]
assert w._ribbon.tab_button("home").text() == "SPECTHR"

# Every registered command exists, is a window slot, and is placed somewhere.
assert set(w._actions) == {a.key for a in ACTIONS}
for spec in ACTIONS:
    assert callable(getattr(w, spec.slot)), spec.slot
placed = {item for tab in RIBBON for g in tab.groups for item in g.items}
for key, action in w._actions.items():
    # On the ribbon, or at least reachable through its shortcut (Quit).
    assert key in placed or not action.shortcut().isEmpty(), f"{key} is unreachable"
    assert action in w.actions(), f"{key}: its shortcut would not fire"

# No menu bar off macOS: the ribbon carries every command.
from spectICL.commands import NATIVE_MENU_BAR
assert NATIVE_MENU_BAR == (sys.platform == "darwin")
if not NATIVE_MENU_BAR:
    assert not w.menuBar().actions()
assert w._actions["settings_save"].shortcut() == QKeySequence("Ctrl+S")
assert "Ctrl+S" in w._actions["settings_save"].toolTip()

# Ribbon buttons are the very actions (one QAction, every place).
ribbon_actions = {b.defaultAction() for b in w._ribbon.findChildren(RibbonButton)
                  if b.defaultAction() is not None}
assert w._actions["retrigger"] in ribbon_actions
assert w._view_actions[DOCK_PSD] in ribbon_actions

# Recording commands wait for a recording.
session_keys = {a.key for a in ACTIONS if a.needs_session}
assert session_keys and all(not w._actions[k].isEnabled() for k in session_keys)
t = np.arange(0.0, 30.0, 0.01)
peaks = np.arange(0.5, 30.0, 0.8)
session = Session(
    name="s", samples={"ecg": Samples(t, np.sin(t), "ecg")},
    events={"hrv": Events(peaks, np.full(peaks.shape, "N", dtype=object))},
    epochs={"whole": Epoch("whole", 0.0, 30.0, True)},
)
w._on_session_loaded(session, 0.1)
assert all(w._actions[k].isEnabled() for k in session_keys)

# A View button toggles its dock.
log_button = next(b for b in w._ribbon.findChildren(RibbonButton)
                  if b.defaultAction() is w._view_actions[DOCK_LOG])
assert w._docks[DOCK_LOG].isClosed()
log_button.click()
assert not w._docks[DOCK_LOG].isClosed() and log_button.isChecked()
log_button.click()
assert w._docks[DOCK_LOG].isClosed() and not log_button.isChecked()

# The Layouts button drops down the perspective menu.
layouts = [b for b in w._ribbon.findChildren(QToolButton) if b.text() == "Layouts"]
assert len(layouts) == 1 and layouts[0].menu() is not None
assert layouts[0].menu().actions(), "layout menu is populated"

# Dock toggles carry the dock's icon (ribbon button and View menu).
assert not w._view_actions[DOCK_PSD].icon().isNull()
print("RIBBON_OK")
"""


def test_ribbon_offscreen():
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    with tempfile.TemporaryDirectory() as tmp:
        env["HOME"] = tmp
        env["USERPROFILE"] = tmp
        env["XDG_CONFIG_HOME"] = os.path.join(tmp, ".config")
        proc = subprocess.run(
            [sys.executable, "-c", _DRIVER], capture_output=True, text=True, env=env
        )
    assert proc.returncode == 0 and "RIBBON_OK" in proc.stdout, (
        f"ribbon checks failed\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr}"
    )

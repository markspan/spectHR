# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Offscreen tests for the Poincaré dock: the renderer and the widget's options.

Subprocess-isolated (importing ``spectUI`` pulls Qt, which must not enter the
shared pytest process).
"""
from __future__ import annotations

import os
import subprocess
import sys

_DRIVER = r"""
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

from matplotlib.contour import ContourSet
from matplotlib.figure import Figure
from matplotlib.patches import Ellipse, Polygon

from spectHR.analysis import ecg_metrics
from spectHR.analysis.poincare import poincare_cloud, poincare_geometry
from spectHR.session import Epoch, Events, Session
from spectUI.widgets.poincare import PoincareWidget
from spectUI.widgets.poincare.drawing import (
    EpochLayer, PoincareView, draw_poincare, lag_label, marker_style, square_limits,
)

rng = np.random.default_rng(1)
ibi = 800.0 + rng.normal(0.0, 30.0, 600)
ibi[100] = 1600.0                                  # one far-out beat
times = np.concatenate([[0.0], np.cumsum(ibi / 1000.0)])
labels = np.full(times.shape, "N", dtype=object)
labels[200] = "S"                                  # one non-normal beat
events = Events(times, labels)

# --- renderer helpers --------------------------------------------------------------
assert lag_label(1) == "IBIₙ₊₁ (ms)" and lag_label(10) == "IBIₙ₊₁₀ (ms)"
small, big = marker_style(100), marker_style(10000)
assert small[0] > big[0] and small[1] > big[1]     # larger clouds: smaller, fainter
cloud = poincare_cloud(events)
layer = EpochLayer("e", "#0072bd", cloud, poincare_geometry(events, cloud))
lo, hi = square_limits([layer])
assert lo < cloud.x.min() and hi > 1600.0          # frames every point
clo, chi = square_limits([layer], core=True)
assert chi < 1200.0                                # the far-out beat no longer sets it

fig = Figure()
ax = fig.add_subplot(111)
scatters = draw_poincare(ax, [layer], PoincareView())
assert set(scatters) == {"e"}
assert any(isinstance(p, Ellipse) for p in ax.patches)          # SD1/SD2 ellipse
assert len(ax.collections) == 2, "points + non-normal rings"
rings = ax.collections[1].get_offsets()
assert len(rings) == int(cloud.abnormal.sum()) > 0
assert ax.get_ylabel() == "IBIₙ₊₁ (ms)"
texts = [t.get_text() for t in ax.texts]
assert any(t.startswith("SD1") for t in texts) and any(t.startswith("SD2") for t in texts)

draw_poincare(ax, [layer], PoincareView(show_points=False, show_geometry=False))
assert not ax.collections and not ax.patches                    # just the identity line

draw_poincare(ax, [layer], PoincareView(show_asymmetry=True, zoom_to_core=True))
assert any(isinstance(p, Polygon) for p in ax.patches)          # deceleration half-plane
legend_texts = [t.get_text() for t in ax.get_legend().get_texts()]
assert any("outside the view" in t for t in legend_texts), legend_texts

# --- the widget ----------------------------------------------------------------------
session = Session(
    name="s", samples={}, events={"hrv": events},
    epochs={"first": Epoch("first", 0.0, 250.0, True),
            "second": Epoch("second", 250.0, float(times[-1]), True)},
)
w = PoincareWidget()
w.show()
w.set_session(session, None)
assert set(w._scatters) == {"first", "second"}

# Table: one row per epoch; SD1/SD2 equal the Results-table metrics at lag 1.
first = session.hrv.window(0.0, 250.0)
assert w._table.rowCount() == 2
assert w._table.item(0, 2).text() == f"{ecg_metrics.sd1(first):.1f}"
assert w._table.item(0, 3).text() == f"{ecg_metrics.sd2(first):.1f}"
assert w._table.item(0, 5).text() == f"{ecg_metrics.hra_gi(first):.1f}"

# Lag: the axis label and the point count follow.
n1 = w._layers["first"].cloud.n
w._lag.setValue(3)
assert w.ax.get_ylabel() == "IBIₙ₊₃ (ms)"
assert w._layers["first"].cloud.n == n1 - 2
assert w._table.item(0, 1).text() == str(n1 - 2)
w._lag.setValue(1)

# Density contours appear only when asked for.
assert not any(isinstance(c, ContourSet) for c in w.ax.collections)
w._toggles["show_density"].setChecked(True)
assert any(isinstance(c, ContourSet) for c in w.ax.collections)
w._toggles["show_density"].setChecked(False)

# Unticking a row removes that epoch from the plot but keeps its statistics.
w._table.item(1, 0).setCheckState(Qt.Unchecked)
assert set(w._scatters) == {"first"} and session.epochs["second"].active is False
assert w._table.item(1, 2).text() != ""
w._table.item(1, 0).setCheckState(Qt.Checked)

# Annotation text names a non-normal beat.
cloud = w._layers["first"].cloud
idx = int(np.flatnonzero(cloud.abnormal)[0])
assert "non-normal beat" in w._annotation_text("first", idx)
print("POINCARE_OK")
"""


def test_poincare_dock_offscreen():
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    proc = subprocess.run(
        [sys.executable, "-c", _DRIVER], capture_output=True, text=True, env=env
    )
    assert proc.returncode == 0 and "POINCARE_OK" in proc.stdout, (
        f"Poincaré dock checks failed\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr}"
    )

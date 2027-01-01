# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Offscreen regression tests for plot layout and legibility.

Each check pins a defect that was visible on screen: clipped tick labels on
the timelines, a misaligned breathing axis, epoch colours that differed
between docks, a Bode title pushed out of its tile, a gain axis set by a
spike outside every band, a spectrogram without a colour bar.

Subprocess-isolated (importing ``spectICL`` pulls Qt, which must not enter the
shared pytest process).
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

_DRIVER = r"""
import types
import numpy as np
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
from spectICL.theme import apply_theme
apply_theme(app)

from matplotlib.figure import Figure
from spectHR.session import Epoch, Events, Samples, Session
from spectICL.common.axis_format import compact_number
from spectICL.parameters import Parameters
from spectICL.theme import epoch_colours, categorical

# --- compact tick labels ---------------------------------------------------------
assert compact_number(150000) == "150k" and compact_number(2500) == "2.5k"
assert compact_number(1.25e6) == "1.25M" and compact_number(0.25) == "0.25"
assert compact_number(0) == "0" and compact_number(float("nan")) == ""

# --- one colour per epoch, by session order ----------------------------------------
names = ["experiment", "late", "early"]
assert epoch_colours(names) == {n: categorical(i) for i, n in enumerate(names)}

# --- a session with ECG, respiration, BP and three overlapping epochs --------------
fs = 100.0
t = np.arange(0.0, 300.0, 1.0 / fs)
peaks = np.arange(0.5, 299.5, 0.8)
labels = np.full(peaks.shape, "N", dtype=object)
session = Session(
    name="s",
    samples={"ecg": Samples(t, np.sin(2 * np.pi * 1.25 * t), "ecg"),
             "resp": Samples(t, 400.0 * np.sin(2 * np.pi * 0.25 * t), "resp"),
             "bp": Samples(t, 100.0 + 20.0 * np.sin(2 * np.pi * 1.25 * t), "bp")},
    events={"hrv": Events(peaks, labels)},
    epochs={"experiment": Epoch("experiment", 0.0, 300.0, True),
            "late": Epoch("late", 150.0, 290.0, True),
            "early": Epoch("early", 10.0, 140.0, True)},
)
params = Parameters.default()

# --- timelines: tick labels inside the figure, twin axis aligned ---------------------
from spectICL.widgets import HRSeriesWidget, PrepPlotWidget, EpochEditorWidget
hr = HRSeriesWidget()
hr.resize(700, 400)
hr.show()
hr.set_session(session, params)
app.processEvents()
hr.canvas.draw()
renderer = hr.canvas.get_renderer()
for label in hr.ax_main.get_yticklabels():
    if label.get_text():
        assert label.get_window_extent(renderer).x0 >= 0, f"HR tick {label.get_text()} clipped"
ylabel_box = hr.ax_main.yaxis.label.get_window_extent(renderer)
assert ylabel_box.x0 >= 0, "HR axis label clipped"
assert hr.ax_main.get_xlabel() == "" and hr.ax_overview.get_xlabel() == "Time (s)"
# Overlapping epochs get separate, stable lanes.
lanes = dict(hr._epoch_lanes)
assert len(set(lanes.values())) == 2 and lanes["early"] == lanes["late"]
hr.apply_window(20.0, 40.0)
app.processEvents()
assert hr._epoch_lanes == lanes, "lanes must not change while scrolling"

prep = PrepPlotWidget()
prep.resize(700, 400)
prep.show()
prep.set_session(session, params)
app.processEvents()
prep.canvas.draw()
twin = prep._ax_br_twin
assert twin is not None
assert np.allclose(twin.get_position().bounds, prep.ax_main.get_position().bounds), \
    "breathing axis must line up with the ECG panel"
renderer = prep.canvas.get_renderer()
fig_w = prep.fig.get_window_extent().x1
for label in twin.get_yticklabels():
    if label.get_text():
        assert label.get_window_extent(renderer).x1 <= fig_w + 0.5, "breathing tick clipped"

# --- epochs editor uses the shared epoch colours -----------------------------------------
from matplotlib.colors import to_hex
from matplotlib.patches import Rectangle
ed = EpochEditorWidget()
ed.show()
ed.set_session(session, params)
colours = epoch_colours(session.epochs)
bars = [p for p in ed.ax.patches if isinstance(p, Rectangle)]
rows = ed._rows
for name, bar in zip(rows, bars):
    assert to_hex(bar.get_facecolor()) == colours[name], name

# --- Bode tile: one-line title with the epoch, gain scaled to the bands --------------
from spectICL.widgets.grid.transfer import TransferPlotWidget
tw = TransferPlotWidget()
tw._session = session
tw._resolve(params)
f = np.linspace(0.0, 0.5, 251)
modulus = 5.0 + np.sin(20 * f)
modulus[-3:] = 500.0                            # spike beyond every band
result = types.SimpleNamespace(
    freqs=f, modulus=modulus, phase_wrapped=np.zeros_like(f),
    phase_unwrapped=np.zeros_like(f), coherence=np.full_like(f, 0.8))
fig = Figure(layout="constrained")
tw._render_tile(fig, "early", result)
ax_m = fig.axes[0]
assert ax_m.get_title().startswith("early") and "\n" not in ax_m.get_title()
assert ax_m.get_ylim()[1] < 100.0, "gain axis must ignore the out-of-band spike"
assert fig.get_supxlabel(), "open-loop caveat is a figure footnote"
assert fig.get_layout_engine() is not None

# --- grid tiles use the constrained layout engine --------------------------------------
from spectICL.widgets.grid.base import EpochGridView
from spectICL.widgets.grid.spectrogram import Spectrogram3DPlotWidget, SpectrogramPlotWidget
assert EpochGridView.TILE_LAYOUT == "constrained"
assert Spectrogram3DPlotWidget.TILE_LAYOUT is None

# --- spectrogram tile: colour bar, band edges, grey "no data" --------------------------
from spectHR.analysis.spectrogram import SpectrogramData
from spectICL.theme import PALETTE
sw = SpectrogramPlotWidget()
sw._resolve(params)
grid = np.random.default_rng(0).random((60, 40))
grid[:, 5] = np.nan
data = SpectrogramData(
    label="early", timestamps=np.linspace(30.0, 120.0, 40), freqs=np.linspace(0.0, 0.5, 60),
    power_grid=grid, unit="mMI²/Hz", method="welch", window_s=60.0, step_s=5.0,
    resp_freqs=np.full(40, 0.25))
fig = Figure(layout="constrained")
sw._render_tile(fig, "early", data)
assert len(fig.axes) == 2, "heat map plus colour bar"
assert fig.axes[1].get_ylabel() == "mMI²/Hz"
ax = fig.axes[0]
assert to_hex(ax.get_facecolor()) == PALETTE.header
assert any(ln.get_linestyle() == ":" for ln in ax.get_lines()), "band edges drawn"
print("QUALITY_OK")
"""


def test_plot_quality_offscreen():
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    with tempfile.TemporaryDirectory() as tmp:
        env["HOME"] = tmp
        env["USERPROFILE"] = tmp
        proc = subprocess.run(
            [sys.executable, "-c", _DRIVER], capture_output=True, text=True, env=env
        )
    assert proc.returncode == 0 and "QUALITY_OK" in proc.stdout, (
        f"plot quality checks failed\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr}"
    )

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
:class:`PoincareWidget`, the Poincaré dock.

A Qt shell around :func:`~spectUI.widgets.poincare.drawing.draw_poincare`: the
plot on the left, and on the right

* **Display** controls: the lag *m* of the ``(IBIₙ, IBIₙ₊ₘ)`` plot, and toggles
  for the points, the SD1/SD2 geometry, non-normal-beat rings, density
  contours and the asymmetry half-planes;
* an **Epochs** table, one row per epoch with its colour, N, SD1, SD2,
  SD1/SD2, Guzik's index and C1d.  Ticking a row toggles the epoch, which
  sets ``epoch.active`` and emits :attr:`epochsChanged` so every other dock
  follows (the "epoch scheduling" of earlier versions).

Every number comes from :mod:`spectHR.analysis.poincare`, the same functions
the Results table uses, so at lag 1 the SD1/SD2 here equal the table's.

Interaction
-----------
* Left-click a point: annotate it (epoch, IBI pair, time).  The annotation is
  draggable and removed by right-clicking it, both handled by
  :mod:`mplcursors` (``multiple=True``).
* Double-click a point: :attr:`annotationActivated` carries the beat time,
  which the host uses to jump to the pre-processing dock zoomed on that beat.
"""
from __future__ import annotations

import mplcursors
import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from spectHR.analysis.poincare import (
    MAX_LAG,
    heart_rate_asymmetry,
    poincare_cloud,
    poincare_density,
    poincare_geometry,
)
from spectHR.session import Session
from spectUI.theme import PALETTE, categorical
from spectUI.theme.qt_style import PANEL_HEADER
from spectUI.widgets.poincare.drawing import EpochLayer, PoincareView, draw_poincare

_PICK_PX = 12.0      # click tolerance for the double-click jump (screen px)
_PANEL_WIDTH = 410   # width of the controls + table column (px)

#: Epoch-table columns: (header, tooltip).
COLUMNS: tuple[tuple[str, str], ...] = (
    ("Epoch", "Tick to include the epoch in every analysis"),
    ("N", "Number of points (interval pairs) in the plot"),
    ("SD1", "Short-term variability (ms): spread perpendicular to the identity line"),
    ("SD2", "Long-term variability (ms): spread along the identity line"),
    ("SD1/SD2", "Ratio of short- to long-term variability"),
    ("GI %", "Guzik's index (lag 1): decelerations' share of the distance to the "
             "identity line; above 50 % is the usual pattern"),
    ("C1d", "Deceleration share of SD1² (lag 1, Piskorski & Guzik); "
            "above 0.5 is the usual pattern"),
)


class PoincareWidget(QWidget):
    """Lagged, multi-epoch Poincaré plot with per-epoch statistics."""

    annotationActivated = Signal(float)   # beat time (s) of a double-clicked point
    epochsChanged = Signal()              # an epoch's active state was toggled

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session: Session | None = None
        self._config = None
        self._view = PoincareView()
        #: Drawn epochs: name -> EpochLayer; their scatters: name -> artist.
        self._layers: dict[str, EpochLayer] = {}
        self._scatters: dict[str, object] = {}
        self._cursor = None     # the active mplcursors.Cursor

        self.fig = Figure(facecolor=PALETTE.surface)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvas(self.fig)
        self.canvas.mpl_connect("button_press_event", self._on_press)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.canvas, stretch=1)
        layout.addWidget(self._build_panel())
        self.setVisible(False)

    # ------------------------------------------------------------------
    # Panel: display controls + epoch table
    # ------------------------------------------------------------------

    def _build_panel(self) -> QWidget:
        panel = QWidget()
        panel.setFixedWidth(_PANEL_WIDTH)
        column = QVBoxLayout(panel)
        column.setContentsMargins(4, 4, 4, 4)
        column.setSpacing(6)

        display = QGroupBox("Display")
        form = QFormLayout(display)
        form.setContentsMargins(8, 4, 8, 6)
        self._lag = QSpinBox()
        self._lag.setRange(1, MAX_LAG)
        self._lag.setPrefix("m = ")
        self._lag.setToolTip("Lag of the plot: IBIₙ against IBIₙ₊ₘ (1 is the classic plot)")
        self._lag.valueChanged.connect(self._on_view_changed)
        form.addRow("Lag", self._lag)

        self._toggles: dict[str, QCheckBox] = {}
        for key, text, tip in (
            ("show_points", "Points", "Draw every interval pair"),
            ("show_geometry", "Ellipse with SD1 / SD2 axes",
             "The SD1/SD2 ellipse, its axes and centroid"),
            ("highlight_abnormal", "Ring non-normal beats",
             "Mark pairs involving a beat the classifier did not call normal"),
            ("show_density", "Density contours (50 %, 90 %)",
             "Highest-density regions holding half and nine tenths of the points"),
            ("show_asymmetry", "Asymmetry half-planes",
             "Shade decelerations (above the line) vs accelerations (below)"),
            ("zoom_to_core", "Zoom to central 99 %",
             "Frame the central 99 % of the intervals so a few artefacts cannot "
             "squeeze the cloud; the points left outside are counted on the plot"),
        ):
            box = QCheckBox(text)
            box.setToolTip(tip)
            box.setChecked(getattr(self._view, key))
            box.toggled.connect(self._on_view_changed)
            form.addRow(box)
            self._toggles[key] = box
        column.addWidget(display)

        header = QLabel("Epochs")
        header.setObjectName(PANEL_HEADER)
        column.addWidget(header)
        self._table = QTableWidget(0, len(COLUMNS))
        self._table.setHorizontalHeaderLabels([name for name, _ in COLUMNS])
        for i, (_name, tip) in enumerate(COLUMNS):
            self._table.horizontalHeaderItem(i).setToolTip(tip)
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionMode(QAbstractItemView.NoSelection)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        hdr = self._table.horizontalHeader()
        hdr.setStretchLastSection(False)
        for i in range(len(COLUMNS)):     # every column fits its contents
            hdr.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        self._table.itemChanged.connect(self._on_item_changed)
        column.addWidget(self._table, stretch=1)
        return panel

    # ------------------------------------------------------------------
    # Dock contract
    # ------------------------------------------------------------------

    def set_session(self, session: Session, config=None) -> None:
        self._session = session
        self._config = config
        self.setVisible(True)
        self.refresh()

    def apply_config(self, config) -> None:
        """Adopt new analysis parameters (the coordinator triggers any refresh)."""
        self._config = config

    def set_epoch(self, name: str) -> None:  # noqa: ARG002, all epochs shown at once
        """No-op: every epoch has its own row in the table."""

    def refresh(self) -> None:
        if self._session is None:
            return
        rows = self._compute()
        self._populate_table(rows)
        self._draw([layer for layer, active, _hra in rows if active])
        self.canvas.draw_idle()

    # ------------------------------------------------------------------
    # Computation (all numbers from spectHR.analysis.poincare)
    # ------------------------------------------------------------------

    def _compute(self) -> list[tuple[EpochLayer, bool, object]]:
        """``(layer, active, asymmetry)`` per epoch, in session order."""
        hrv = self._session.hrv if self._session else None
        if hrv is None:
            return []
        lag, view = self._view.lag, self._view
        rows = []
        for i, (name, ep) in enumerate(self._session.epochs.items()):
            active = bool(getattr(ep, "active", True))
            events = hrv.window(float(ep.start), float(ep.end))
            cloud = poincare_cloud(events, lag)
            lag1 = cloud if lag == 1 else poincare_cloud(events, 1)
            density = poincare_density(cloud) if (active and view.show_density) else None
            layer = EpochLayer(name=name, colour=self._color(i), cloud=cloud,
                               geometry=poincare_geometry(events, cloud), density=density)
            rows.append((layer, active, heart_rate_asymmetry(lag1)))
        return rows

    # ------------------------------------------------------------------
    # Table
    # ------------------------------------------------------------------

    def _populate_table(self, rows) -> None:
        table = self._table
        table.blockSignals(True)
        table.setRowCount(len(rows))
        for r, (layer, active, hra) in enumerate(rows):
            g = layer.geometry
            name_item = QTableWidgetItem(_swatch(layer.colour), layer.name)
            name_item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            name_item.setCheckState(Qt.Checked if active else Qt.Unchecked)
            name_item.setData(Qt.UserRole, layer.name)
            table.setItem(r, 0, name_item)
            values = (
                str(layer.cloud.n),
                _fmt(g.sd1 if g else None, 1),
                _fmt(g.sd2 if g else None, 1),
                _fmt(g.ratio if g else None, 2),
                _fmt(hra.gi if hra else None, 1),
                _fmt(hra.c1d if hra else None, 2),
            )
            for c, text in enumerate(values, start=1):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                item.setFlags(Qt.ItemIsEnabled)
                if not active:
                    item.setForeground(QBrush(QColor(PALETTE.text_disabled)))
                table.setItem(r, c, item)
        table.blockSignals(False)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        """A row's tick box changed: toggle that epoch everywhere."""
        if item.column() != 0 or self._session is None:
            return
        ep = self._session.epochs.get(item.data(Qt.UserRole))
        if ep is None:
            return
        ep.active = item.checkState() == Qt.Checked
        self.refresh()
        self.epochsChanged.emit()

    # ------------------------------------------------------------------
    # Display options
    # ------------------------------------------------------------------

    def _on_view_changed(self) -> None:
        self._view = PoincareView(
            lag=self._lag.value(),
            **{key: box.isChecked() for key, box in self._toggles.items()},
        )
        self.refresh()

    # ------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------

    def _draw(self, layers: list[EpochLayer]) -> None:
        self._layers = {layer.name: layer for layer in layers}
        if self._session is None or self._session.hrv is None:
            self._teardown_cursor()
            self.ax.clear()
            self.ax.text(0.5, 0.5, "No R-peaks", ha="center", va="center",
                         transform=self.ax.transAxes, color=PALETTE.text_muted)
            self.ax.set_xticks([])
            self.ax.set_yticks([])
            self._scatters = {}
            return
        self._scatters = draw_poincare(self.ax, layers, self._view)
        self.fig.tight_layout()
        self._setup_cursor()

    # ------------------------------------------------------------------
    # Annotations, delegated to mplcursors (draggable, right-click removes)
    # ------------------------------------------------------------------

    def _setup_cursor(self) -> None:
        """(Re)create the mplcursors cursor over the current point clouds.

        Rebuilt on every redraw because clearing the axes discards the scatter
        artists it was bound to.
        """
        self._teardown_cursor()
        artists = list(self._scatters.values())
        if not artists:
            return
        self._cursor = mplcursors.cursor(artists, hover=False, multiple=True)
        self._cursor.connect("add", self._on_cursor_add)

    def _teardown_cursor(self) -> None:
        if self._cursor is not None:
            try:
                self._cursor.remove()
            except Exception:       # pragma: no cover - already-dead artists
                pass
            self._cursor = None

    def _on_cursor_add(self, sel) -> None:
        """Fill a freshly-added mplcursors selection with the point's details."""
        name = getattr(sel.artist, "epoch", None)
        if name is None or name not in self._layers:
            return
        idx = int(np.round(np.ravel(sel.index)[0])) if np.ndim(sel.index) else int(sel.index)
        sel.annotation.set_text(self._annotation_text(name, idx))
        bbox = sel.annotation.get_bbox_patch()
        if bbox is not None:
            bbox.set_alpha(0.85)

    def _annotation_text(self, name: str, idx: int) -> str:
        cloud = self._layers[name].cloud
        idx = max(0, min(int(idx), cloud.n - 1))
        text = (f"{name}\nIBI {cloud.x[idx]:.0f} → {cloud.y[idx]:.0f} ms"
                f"\nt = {cloud.t[idx]:.1f} s")
        if cloud.abnormal[idx]:
            text += "\nnon-normal beat"
        return text

    # ------------------------------------------------------------------
    # Double-click → jump to the pre-processing dock
    # ------------------------------------------------------------------

    def _on_press(self, event) -> None:
        if event.inaxes is not self.ax or event.xdata is None:
            return
        if event.dblclick and event.button == 1:
            hit = self._nearest_point(event)
            if hit is not None:
                name, idx = hit
                self.annotationActivated.emit(float(self._layers[name].cloud.t[idx]))

    def _nearest_point(self, event) -> "tuple[str, int] | None":
        """The drawn point nearest the click, within :data:`_PICK_PX`."""
        best: tuple[str, int] | None = None
        best_d = _PICK_PX
        for name in self._scatters:
            cloud = self._layers[name].cloud
            px = self.ax.transData.transform(np.column_stack([cloud.x, cloud.y]))
            d = np.hypot(px[:, 0] - event.x, px[:, 1] - event.y)
            i = int(np.argmin(d))
            if d[i] < best_d:
                best_d, best = d[i], (name, i)
        return best

    @staticmethod
    def _color(i: int) -> str:
        """The qualitative theme colour of the *i*-th epoch."""
        return categorical(i)


def _fmt(value, decimals: int) -> str:
    """*value* to *decimals* places, or blank when missing / not finite."""
    if value is None or not np.isfinite(value):
        return ""
    return f"{value:.{decimals}f}"


def _swatch(colour: str, side: int = 12) -> QIcon:
    """A small square icon filled with *colour*, the epoch's key in the table."""
    pixmap = QPixmap(side, side)
    pixmap.fill(QColor(colour))
    return QIcon(pixmap)

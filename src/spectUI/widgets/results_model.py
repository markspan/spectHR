# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
:class:`MetricsTableModel`, the Qt model behind the Results table.

Presents a :class:`~spectHR.session.MetricsTable` in one of two layouts:

``Layout.METRICS_AS_ROWS`` (default)
    One row per metric, one column per epoch, metrics grouped under family
    section rows ("Time-domain variability", "Poincaré" …).  Reads like a
    report: sixty metrics run down the page instead of off the right edge.
``Layout.EPOCHS_AS_ROWS``
    One row per epoch, one column per metric: the shape of the CSV export.

Labels, units, families and precision come from
:mod:`spectHR.analysis.metric_info`; the model only formats.  Missing values
show as an en dash, a metric that raised shows the error marker in the
danger colour, so "could not be computed" and "failed" stay distinct.

The vertical and horizontal headers carry the row and column names, so they
stay in view while the table scrolls in either direction.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QFont

from spectHR.analysis.metric_info import MetricInfo, metric_info, presentation_key
from spectUI.theme import PALETTE

#: Shown for a value that could not be computed (NaN).
MISSING = "–"


class Layout(Enum):
    """Which way round the table is presented."""

    METRICS_AS_ROWS = "Metrics as rows"
    EPOCHS_AS_ROWS = "Epochs as rows"


@dataclass(frozen=True)
class _Line:
    """One metric line (``column`` is its index in the table) or a section."""

    info: MetricInfo | None = None
    column: int = -1
    family: str = ""

    @property
    def is_section(self) -> bool:
        return self.info is None


def format_value(info: MetricInfo, value: float) -> str:
    """*value* formatted for display: fixed decimals, thousands separators."""
    if value is None or not np.isfinite(value):
        return MISSING
    if info.boolean:
        return "yes" if value else "no"
    return f"{value:,.{info.decimals}f}"


class MetricsTableModel(QAbstractTableModel):
    """Read-only model presenting a metrics table in either layout."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._table = None
        self._layout = Layout.METRICS_AS_ROWS
        self._filter = ""
        self._power_unit = "mMI²"
        self._error_text = "error"
        self._tooltip_for = lambda key: None     # metric key -> description
        self._lines: list[_Line] = []            # metrics (+ sections), in order
        self._metrics: list[_Line] = []          # metric lines only

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def set_table(self, table) -> None:
        """Present *table* (a ``MetricsTable``, or ``None`` to clear)."""
        self.beginResetModel()
        self._table = table
        self._rebuild()
        self.endResetModel()

    def set_layout(self, layout: Layout) -> None:
        if layout is not self._layout:
            self.beginResetModel()
            self._layout = layout
            self._rebuild()
            self.endResetModel()

    def layout_mode(self) -> Layout:
        return self._layout

    def set_filter(self, text: str) -> None:
        """Show only metrics whose label, key or family contains *text*."""
        text = text.strip().lower()
        if text != self._filter:
            self.beginResetModel()
            self._filter = text
            self._rebuild()
            self.endResetModel()

    def set_power_unit(self, unit: str) -> None:
        """Band-power unit for headings (``"mMI²"`` or ``"ms²"``)."""
        self._power_unit = unit or "mMI²"
        if self._table is not None:
            self.headerDataChanged.emit(Qt.Horizontal, 0, max(self.columnCount() - 1, 0))
            self.headerDataChanged.emit(Qt.Vertical, 0, max(self.rowCount() - 1, 0))

    def set_tooltip_provider(self, provider) -> None:
        """*provider(key) -> str | None*: the description of a metric."""
        self._tooltip_for = provider

    def set_error_text(self, text: str) -> None:
        self._error_text = text

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    def metric_at(self, orientation: Qt.Orientation, section: int) -> str | None:
        """The metric key shown at header *section*, or ``None``."""
        if self._table is None:
            return None
        metric_axis = Qt.Vertical if self._layout is Layout.METRICS_AS_ROWS else Qt.Horizontal
        if orientation != metric_axis:
            return None
        lines = self._lines if self._layout is Layout.METRICS_AS_ROWS else self._metrics
        if 0 <= section < len(lines) and not lines[section].is_section:
            return lines[section].info.key
        return None

    def section_rows(self) -> list[int]:
        """Rows that are family section headings (metrics-as-rows only)."""
        if self._layout is not Layout.METRICS_AS_ROWS:
            return []
        return [i for i, line in enumerate(self._lines) if line.is_section]

    def epoch_labels(self) -> list[str]:
        return [] if self._table is None else [str(v) for v in self._table.labels]

    # ------------------------------------------------------------------
    # Qt model interface
    # ------------------------------------------------------------------

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802, B008
        if parent.isValid() or self._table is None:
            return 0
        if self._layout is Layout.METRICS_AS_ROWS:
            return len(self._lines)
        return len(self._table.labels)

    def columnCount(self, parent=QModelIndex()) -> int:  # noqa: N802, B008
        if parent.isValid() or self._table is None:
            return 0
        if self._layout is Layout.METRICS_AS_ROWS:
            return len(self._table.labels)
        return len(self._metrics)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid() or self._table is None:
            return None
        line, epoch = self._cell(index.row(), index.column())
        if line.is_section:
            return self._section_data(line, index.column(), role)

        value = self._value(epoch, line.column)
        failed = self._failed(epoch, line.column)
        if role == Qt.DisplayRole:
            return self._error_text if failed else format_value(line.info, value)
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ForegroundRole:
            if failed:
                return QBrush(QColor(PALETTE.danger))
            if not np.isfinite(value):
                return QBrush(QColor(PALETTE.text_muted))
            return None
        if role == Qt.ToolTipRole:
            heading = line.info.heading(self._power_unit)
            label = self._table.labels[epoch]
            if failed:
                return f"{heading}, {label}: the calculation failed (see the log)"
            if not np.isfinite(value):
                return f"{heading}, {label}: not computable for this epoch"
            return f"{heading}, {label}: {value!r}"
        if role == Qt.UserRole:
            return value
        return None

    def headerData(self, section: int, orientation: Qt.Orientation,  # noqa: N802
                   role: int = Qt.DisplayRole):
        if self._table is None:
            return None
        epochs_axis = Qt.Horizontal if self._layout is Layout.METRICS_AS_ROWS else Qt.Vertical
        if orientation == epochs_axis:
            if role == Qt.DisplayRole and 0 <= section < len(self._table.labels):
                return str(self._table.labels[section])
            return None

        lines = self._lines if self._layout is Layout.METRICS_AS_ROWS else self._metrics
        if not 0 <= section < len(lines):
            return None
        line = lines[section]
        if line.is_section:
            return "" if role == Qt.DisplayRole else None
        if role == Qt.DisplayRole:
            heading = line.info.heading(self._power_unit)
            if self._layout is Layout.EPOCHS_AS_ROWS and line.info.unit:
                # Two lines keep the wide layout's columns narrow.
                return heading.replace(" (", "\n(", 1)
            return heading
        if role == Qt.ToolTipRole:
            return self._header_tooltip(line.info)
        return None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _rebuild(self) -> None:
        """Order (family, then registration order), filter and group the metrics."""
        self._lines, self._metrics = [], []
        if self._table is None:
            return
        infos = [(i, metric_info(key)) for i, key in enumerate(self._table.columns)]
        if self._filter:
            infos = [(i, info) for i, info in infos
                     if self._filter in f"{info.label} {info.key} {info.family}".lower()]
        infos.sort(key=lambda item: presentation_key(item[1].key, item[0]))
        family = None
        for col, info in infos:
            if self._layout is Layout.METRICS_AS_ROWS and info.family != family:
                self._lines.append(_Line(family=info.family))
                family = info.family
            line = _Line(info=info, column=col)
            self._lines.append(line)
            self._metrics.append(line)

    def _cell(self, row: int, column: int) -> tuple[_Line, int]:
        """``(line, epoch index)`` at a model cell."""
        if self._layout is Layout.METRICS_AS_ROWS:
            return self._lines[row], column
        return self._metrics[column], row

    def _value(self, epoch: int, column: int) -> float:
        values = self._table.values
        if not values.size:
            return float("nan")
        value = values[epoch, column]
        return float(value) if value is not None else float("nan")

    def _failed(self, epoch: int, column: int) -> bool:
        mask = self._table.error_mask
        return bool(mask is not None and mask.size and mask[epoch, column])

    def _section_data(self, line: _Line, column: int, role: int):
        """A family heading row: title in the first cell, tinted across."""
        if role == Qt.DisplayRole:
            return line.family if column == 0 else ""
        if role == Qt.FontRole:
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.BackgroundRole:
            return QBrush(QColor(PALETTE.header))
        if role == Qt.ForegroundRole:
            return QBrush(QColor(PALETTE.primary_dark))
        return None

    def _header_tooltip(self, info: MetricInfo) -> str:
        description = self._tooltip_for(info.key)
        lines = [info.heading(self._power_unit), f"Column: {info.key} · {info.family}"]
        if description:
            lines += ["", description]
        lines += ["", "Right-click for the description and source"]
        return "\n".join(lines)

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
:class:`ResultsTableWidget`, the per-epoch metrics table.

One row per active epoch, one column per registered ``@epoch_metric``,
time-domain HRV, frequency-domain band powers, blood-pressure, respiration,
RSA and ICG.  The whole table comes from :meth:`Session.epochs_table`, which
takes an :class:`~spectHR.session.AnalysisConfig` built from the *workspace*,
so every analysis setting (PSD method, bands, RSA rejection, BP calibration,
B-point guard) flows straight into the numbers, the widget computes nothing
itself.

Presentation (:class:`~spectUI.widgets.results_model.MetricsTableModel`):
metrics as rows grouped by family (default) or epochs as rows (the CSV's
shape), labelled headings with units, per-metric precision, a metric filter,
and Ctrl+C to copy the selection with its headings as tab-separated text.
Right-click a metric heading for its description and source.
"""
from __future__ import annotations

import re
from pathlib import Path

from platformdirs import user_documents_dir
from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from spectHR.session import AnalysisConfig, Session
from spectUI.icons import Icon, load_icon
from spectUI.plot_worker import DockScheduler
from spectUI.widgets.results_model import Layout, MetricsTableModel


class ResultsTableWidget(QWidget):
    """Per-epoch metrics table driven by :meth:`Session.epochs_table`."""

    #: Emitted after a results export, carrying the chosen directory, so the
    #: host can offer to export the plots into the same folder.
    plotsExportRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._session: Session | None = None
        self._config = None
        # The table is heavy (PEP ensemble + RSA + PSD per epoch), so it is
        # computed off the UI thread; a stale generation is discarded when a
        # newer edit supersedes it.
        self._scheduler = DockScheduler()
        self._last_table = None

        self.model = MetricsTableModel(self)
        self.model.set_tooltip_provider(self._metric_description)
        from spectHR.analysis.exporter import ERROR_CELL_TEXT
        self.model.set_error_text(ERROR_CELL_TEXT)
        self.model.modelReset.connect(self._after_reset)

        # ---- toolbar: layout, filter, export --------------------------------
        self._layout_box = QComboBox()
        self._layout_box.addItems([mode.value for mode in Layout])
        self._layout_box.setToolTip("Metrics down the side (report) or across (as in the CSV)")
        self._layout_box.currentIndexChanged.connect(
            lambda i: self.model.set_layout(list(Layout)[i]))
        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Filter metrics…")
        self._filter.setClearButtonEnabled(True)
        self._filter.setMaximumWidth(240)
        self._filter.textChanged.connect(self.model.set_filter)
        self._export_btn = QPushButton(load_icon(Icon.EXPORT_RESULTS), "Export…")
        self._export_btn.setToolTip("Write the table (CSV) and all per-epoch data (HDF5)")
        self._export_btn.clicked.connect(self.export)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 0)
        bar.addWidget(QLabel("Layout"))
        bar.addWidget(self._layout_box)
        bar.addSpacing(12)
        bar.addWidget(self._filter)
        bar.addStretch()
        bar.addWidget(self._export_btn)

        # ---- the table -------------------------------------------------------
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        # Row headings are metric names: regular weight, left-aligned (the app
        # stylesheet makes headings bold, which is too heavy for 60 rows).
        self.table.verticalHeader().setStyleSheet(
            "QHeaderView::section { font-weight: normal; padding: 2px 8px; }")
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        # Right-click a metric heading to open its description / source.
        for header, orientation in ((self.table.horizontalHeader(), Qt.Horizontal),
                                    (self.table.verticalHeader(), Qt.Vertical)):
            header.setContextMenuPolicy(Qt.CustomContextMenu)
            header.customContextMenuRequested.connect(
                lambda pos, h=header, o=orientation: self._header_menu(h, o, pos))
        copy = QShortcut(QKeySequence.Copy, self.table)
        copy.setContext(Qt.WidgetWithChildrenShortcut)
        copy.activated.connect(self.copy_selection)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.table)
        self.setVisible(False)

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

    def set_epoch(self, name: str) -> None:  # noqa: ARG002, table shows all epochs
        """No-op: the table always shows every active epoch."""

    def refresh(self) -> None:
        """Recompute the metrics table off-thread, then repopulate.

        Evaluating every metric per epoch (PEP ensemble, RSA, PSD, …) can take
        many seconds for a long recording with many epochs, so it runs on a
        pool thread via :class:`DockScheduler`; the table fills in when the
        result arrives instead of freezing the UI.
        """
        session = self._session
        if session is None:
            return
        config = self._analysis_config()          # build on the UI thread

        def compute():
            return session.epochs_table(config)   # pool thread; pure / headless

        self._scheduler.submit("results", compute, self._on_table, self._on_error)

    def _on_table(self, table) -> None:
        self._last_table = table
        self.model.set_power_unit(self._power_unit())
        self.model.set_table(table)

    @staticmethod
    def _on_error(exc: Exception) -> None:
        from spectHR.logger import logger
        logger.exception("epochs_table failed", exc_info=exc)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def _workspace_dict(self):
        cfg = self._config
        if cfg is not None and hasattr(cfg, "to_dict"):
            return cfg.to_dict()
        return cfg if isinstance(cfg, dict) else None

    def export(self) -> None:
        """Write the table as CSV and all per-epoch data as HDF5, then offer plots."""
        if self._session is None:
            return
        cfg = self._config
        out_default = (str(cfg.output_dir)
                       if cfg is not None and hasattr(cfg, "output_dir")
                       else user_documents_dir())
        directory = QFileDialog.getExistingDirectory(
            self, "Export results to…", out_default)
        if not directory:
            return

        from spectHR.analysis.exporter import (
            EpochExporter,
            write_results_csv,
            write_results_h5,
        )
        base = re.sub(r"[^\w.-]+", "_", self._session.name or "results") or "results"
        try:
            table = self._session.epochs_table(self._analysis_config())
            write_results_csv(Path(directory) / f"{base}.csv", table)
            data = EpochExporter(self._workspace_dict(), table.contexts).collect()
            write_results_h5(Path(directory) / f"{base}.h5", table, data)
        except Exception as exc:  # noqa: BLE001, report, never crash the UI
            QMessageBox.critical(self, "Export error",
                                 f"Could not export results:\n{exc}")
            return

        if QMessageBox.question(
            self, "Export plots?",
            f"Saved {base}.csv and {base}.h5.\n\nExport the plots as well?",
        ) == QMessageBox.StandardButton.Yes:
            self.plotsExportRequested.emit(directory)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _analysis_config(self) -> AnalysisConfig:
        """Build an :class:`AnalysisConfig` from the workspace parameters."""
        cfg = self._config
        if cfg is None:
            return AnalysisConfig()
        workspace = cfg.to_dict() if hasattr(cfg, "to_dict") else (
            cfg if isinstance(cfg, dict) else None
        )
        return AnalysisConfig.from_workspace(workspace)

    @staticmethod
    def _metric_docs() -> dict[str, str]:
        """Map each registered metric name to its docstring (first paragraph).

        Used to restore the V2 behaviour of showing the calculation's
        docstring as the column-header tooltip.
        """
        from spectHR.analysis.registry import get_metric_groups, get_metrics

        docs: dict[str, str] = {}
        for src in (get_metrics(), get_metric_groups()):
            for name, fn in src.items():
                doc = (fn.__doc__ or "").strip()
                if doc:
                    docs[name] = doc.split("\n\n")[0].strip()
        return docs

    @staticmethod
    def _column_tooltip(col: str, docs: dict[str, str]) -> str | None:
        """Return the hover tooltip for column *col*.

        A single metric uses its own docstring.  A data-driven group column
        (``{band}_power`` / ``{band}_pct`` / ``{band}_peak_hz``) resolves to the
        ``@epoch_metric_group`` that emits it and uses *that* function's
        docstring, so the help comes from one source.  The transfer group is the
        exception: it emits three distinct scalars from one function, so a single
        docstring cannot describe each column and per-suffix text is used.
        """
        if col in docs:
            return docs[col]
        from spectHR.analysis.transfer_metrics import TRANSFER_COLUMN_TOOLTIPS
        for suffix, tip in TRANSFER_COLUMN_TOOLTIPS.items():
            if col.endswith(suffix):
                return tip
        from spectUI.metric_links import resolve_metric_function
        resolved = resolve_metric_function(col)
        if resolved is not None:
            return docs.get(resolved[0])
        return None

    def _header_menu(self, header, orientation, pos) -> None:
        """Right-click a metric heading: open its description / source on GitHub."""
        col = self.model.metric_at(orientation, header.logicalIndexAt(pos))
        if not col:
            return
        from spectUI.metric_links import (
            metric_algorithm_chain,
            metric_doc_url,
            metric_source_url,
        )

        doc_url = metric_doc_url(col)
        src_url = metric_source_url(col)
        if not doc_url and not src_url:
            return
        # "Algorithm" when the metric delegates to a deeper function; otherwise
        # the wrapper is the calculation, so "source" reads more honestly.
        chain = metric_algorithm_chain(col) or []
        src_label = (
            "View algorithm on GitHub…" if len(chain) > 1 else "View source on GitHub…"
        )
        menu = QMenu(self)
        if doc_url:
            menu.addAction(
                f"What '{col}' measures (docs)…",
                lambda: QDesktopServices.openUrl(QUrl(doc_url)),
            )
        if src_url:
            menu.addAction(
                src_label,
                lambda: QDesktopServices.openUrl(QUrl(src_url)),
            )
        menu.exec(header.mapToGlobal(pos))

    # ------------------------------------------------------------------
    # Presentation helpers
    # ------------------------------------------------------------------

    def _metric_description(self, key: str) -> str | None:
        """Docstring-based description of a metric (header tooltips)."""
        return self._column_tooltip(key, self._metric_docs())

    def _power_unit(self) -> str:
        """Band-power unit from the PSD unit setting, without the ``/Hz``."""
        method = getattr(self._config, "psd_method", None)
        unit = str(getattr(method, "plot_units", "mMI²/Hz") or "mMI²/Hz")
        return unit.replace("/Hz", "").strip() or "mMI²"

    def _after_reset(self) -> None:
        """Span the family section rows and size the columns to their content."""
        self.table.clearSpans()
        columns = self.model.columnCount()
        for row in self.model.section_rows():
            if columns > 1:
                self.table.setSpan(row, 0, 1, columns)
        self.table.resizeColumnsToContents()
        header = self.table.horizontalHeader()
        for i in range(columns):     # a floor, so short values still read as a grid
            header.resizeSection(i, max(header.sectionSize(i), 72))

    def copy_selection(self) -> None:
        """Copy the selected cells, with their headings, as tab-separated text."""
        indexes = self.table.selectionModel().selectedIndexes()
        if not indexes:
            return
        rows = sorted({i.row() for i in indexes})
        cols = sorted({i.column() for i in indexes})
        chosen = {(i.row(), i.column()) for i in indexes}
        model = self.model

        def heading(section, orientation) -> str:
            text = model.headerData(section, orientation, Qt.DisplayRole) or ""
            return str(text).replace("\n", " ")

        lines = ["\t".join([""] + [heading(c, Qt.Horizontal) for c in cols])]
        for r in rows:
            cells = [str(model.index(r, c).data(Qt.DisplayRole) or "")
                     if (r, c) in chosen else "" for c in cols]
            lines.append("\t".join([heading(r, Qt.Vertical)] + cells))
        QGuiApplication.clipboard().setText("\n".join(lines))

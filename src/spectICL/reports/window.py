# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The window a report opens in, with its exports.

Shows a :class:`~spectICL.reports.document.ReportDocument` and saves it as a
self-contained HTML page, as a PDF (A4, the same document as shown) or as
its CSV tables.  A *Layout* box, worded as the Results table's, turns the
epoch tables: metrics down the side with the epochs across, or the epochs
down the side; the exports follow it.  The window is not modal: the recording stays at hand while
the report is open.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMarginsF, QUrl
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from spectICL.reports.document import Layout, ReportDocument

__all__ = ["ReportWindow", "write_pdf"]


def _register_figures(document: QTextDocument, report: ReportDocument) -> None:
    for name, data in report.figures.items():
        document.addResource(QTextDocument.ResourceType.ImageResource, QUrl(name),
                             QImage.fromData(data, "PNG"))


def write_pdf(report: ReportDocument, path: str | Path) -> Path:
    """*report* as an A4 PDF at *path*."""
    path = Path(path)
    writer = QPdfWriter(str(path))
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4),
                                     QPageLayout.Orientation.Portrait,
                                     QMarginsF(15, 15, 15, 15), QPageLayout.Unit.Millimeter))
    writer.setResolution(150)
    writer.setTitle(report.title)
    document = QTextDocument()
    _register_figures(document, report)
    document.setHtml(report.html)
    document.print_(writer)
    return path


class ReportWindow(QDialog):
    """One report, with *Save HTML*, *Save PDF* and *Save CSV*."""

    def __init__(self, report: ReportDocument, folder: Path | None = None, parent=None) -> None:
        super().__init__(parent)
        self.report = report
        self._folder = Path(folder) if folder else Path.home()
        self.setWindowTitle(report.title)
        self.resize(1040, 820)

        self.browser = QTextBrowser(self)
        self.browser.setOpenExternalLinks(True)
        _register_figures(self.browser.document(), report)
        self.browser.setHtml(report.html)

        buttons = QHBoxLayout()
        self.layout_box: QComboBox | None = None
        if len(report.layouts) > 1:
            self.layout_box = QComboBox(self)
            self.layout_box.addItems([mode.value for mode in report.layouts])
            self.layout_box.setCurrentText(report.layout.value)
            self.layout_box.setToolTip("Metrics down the side with the epochs across, "
                                       "or the epochs down the side")
            self.layout_box.currentTextChanged.connect(lambda text: self.set_layout(Layout(text)))
            buttons.addWidget(QLabel("Layout", self))
            buttons.addWidget(self.layout_box)
            buttons.addSpacing(12)
        for text, slot, tip in (
                ("Save HTML…", self.save_html, "One self-contained page, figures included"),
                ("Save PDF…", self.save_pdf, "An A4 PDF of the report as shown"),
                ("Save CSV…", self.save_csv, "The report's tables, one CSV each")):
            button = QPushButton(text, self)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        buttons.addStretch(1)
        close = QPushButton("Close", self)
        close.clicked.connect(self.close)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addWidget(self.browser, 1)
        layout.addLayout(buttons)

    def set_layout(self, layout: Layout) -> None:
        """Show the report in *layout*, at the same place in the page."""
        if layout is self.report.layout:
            return
        bar = self.browser.verticalScrollBar()
        fraction = bar.value() / bar.maximum() if bar.maximum() else 0.0
        self.report.layout = layout
        self.browser.setHtml(self.report.html)
        bar.setValue(round(fraction * bar.maximum()))
        if self.layout_box is not None and self.layout_box.currentText() != layout.value:
            self.layout_box.setCurrentText(layout.value)

    def _ask(self, caption: str, suffix: str, file_filter: str) -> Path | None:
        default = self._folder / f"{self.report.stem}{suffix}"
        name, _ = QFileDialog.getSaveFileName(self, caption, str(default), file_filter)
        return Path(name) if name else None

    def save_html(self) -> None:
        path = self._ask("Save the report as HTML", ".html", "HTML (*.html)")
        if path is not None:
            self._done(self.report.write_html(path))

    def save_pdf(self) -> None:
        path = self._ask("Save the report as PDF", ".pdf", "PDF (*.pdf)")
        if path is not None:
            self._done(write_pdf(self.report, path))

    def save_csv(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Save the report's tables into…",
                                                  str(self._folder))
        if folder:
            written = self.report.write_csv(folder)
            self._done(*written)

    def _done(self, *paths: Path) -> None:
        self._folder = paths[0].parent if paths else self._folder
        QMessageBox.information(self, self.report.title,
                                "Saved:\n" + "\n".join(str(p) for p in paths))

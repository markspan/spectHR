# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The Study commands of the main window: edit the design, export the study,
report its grand averages.

The study is the data folder: every recording spectHR can read there, with
the design saved next to them (:mod:`spectHR.study.design`).  Exporting runs
every included recording through one set of settings on a worker thread (the
researcher's edited version of a recording where one is cached), then writes the
tables (:func:`spectHR.study.export_study`) and the grand-average plots
(:mod:`spectICL.study_plots`) into one new folder.  The window stays usable
and the run can be cancelled.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox, QProgressDialog

from spectHR.dataset import recording_choices
from spectHR.dataset.signals import SignalSelection, signal_choices
from spectHR.logger import logger
from spectHR.session import Session
from spectHR.study import (
    StudyDesign,
    export_study,
    grand_average_spectra,
    grand_averages,
    run_study,
)
from spectICL.widgets.signals_dialog import SignalSelectionDialog
from spectICL.widgets.study_dialog import StudyDesignDialog

__all__ = ["StudyController", "StudyWorker"]


class StudyWorker(QObject):
    """Runs a study on a worker thread and, given *out_dir*, exports it there.

    Emits :attr:`finished` with ``(out_dir, StudyResults)``, ``out_dir``
    ``None`` for a run without export (the grand-average report).
    """

    progress = Signal(int, int, str)        # (done, total, recording)
    finished = Signal(object, object)       # (out_dir or None, StudyResults)
    failed = Signal(str)

    def __init__(self, design: StudyDesign, workspace: dict, cache_dir: Path,
                 out_dir: Path | None = None) -> None:
        super().__init__()
        self._design = design
        self._workspace = workspace
        self._cache_dir = cache_dir
        self._out_dir = out_dir
        self._cancel = False

    def cancel(self) -> None:
        """Stop after the recording being analysed (thread-safe flag)."""
        self._cancel = True

    def run(self) -> None:
        try:
            results = run_study(self._design, self._workspace, cache_dir=self._cache_dir,
                                progress=self.progress.emit, cancelled=lambda: self._cancel)
            if self._out_dir is not None:
                export_study(results, self._out_dir)
                self._plots(results)
            self.finished.emit(self._out_dir, results)
        except Exception as exc:   # noqa: BLE001, reported to the user, never crash the thread
            logger.exception("Study run failed")
            self.failed.emit(f"{type(exc).__name__}: {exc}")

    def _plots(self, results) -> None:
        from spectICL.study_plots import plot_grand_average_metrics, plot_grand_average_spectra

        bands = (self._workspace.get("FrequencyAnalysis") or {}).get("bands")
        spectra = grand_average_spectra(results)
        plot_grand_average_spectra(spectra, self._out_dir / "grand_average_spectra.pdf",
                                   bands=bands)
        unit = spectra[0].unit.replace("/Hz", "").strip() if spectra else "mMI²"
        plot_grand_average_metrics(grand_averages(results), results.columns(),
                                   results.epochs(), self._out_dir / "grand_average_metrics.pdf",
                                   power_unit=unit)


class StudyController(QObject):
    """Owns the Study commands for one main window."""

    #: Emitted after the design is saved, so the workspace list can refresh.
    design_changed = Signal()

    def __init__(self, window, parameters: Callable[[], object]) -> None:
        """*parameters* returns the window's current settings (``Parameters``).

        A callable rather than the object, since the window replaces its
        settings when they are loaded or edited.
        """
        super().__init__(window)
        self._window = window
        self._parameters = parameters
        self._thread: QThread | None = None
        self._worker: StudyWorker | None = None
        self._on_done: Callable | None = None
        self._report_windows: list = []
        self._progress: QProgressDialog | None = None

    # -- design ------------------------------------------------------------

    def _design(self) -> StudyDesign | None:
        folder = self._parameters().data_dir
        if not folder.is_dir():
            QMessageBox.warning(self._window, "Study",
                                f"The data folder does not exist:\n{folder}")
            return None
        design = StudyDesign.load(folder)
        if not design.entries:
            QMessageBox.information(self._window, "Study",
                                    f"No recordings spectHR can read in\n{folder}")
            return None
        return design

    def edit_design(self) -> None:
        """Open the design dialog for the data folder; save on OK."""
        design = self._design()
        if design is None:
            return
        dialog = StudyDesignDialog(design, self._window)
        if dialog.exec():
            logger.info(f"Study design saved in {design.folder}")
            self.design_changed.emit()

    # -- signals -------------------------------------------------------------

    def selection_for(self, path: Path) -> SignalSelection:
        """The signal selection the study design records for the recording *path*."""
        try:
            entry = StudyDesign.load(path.parent).entry(path.name)
        except (OSError, ValueError):
            entry = None
        return entry.selection if entry is not None else SignalSelection()

    def edit_signals(self, path: Path, loaded: Session | None = None) -> SignalSelection | None:
        """Choose the signals of the recording *path*; save them in the study design.

        *loaded* is the open session when *path* is the open recording (its
        channels and remembered beats are offered); otherwise the file is read
        for its channels.  Returns the new selection, or ``None`` when cancelled
        or unchanged.
        """
        design = StudyDesign.load(path.parent)
        entry = design.entry(path.name)
        if entry is None:
            return None
        self._window.setCursor(Qt.CursorShape.WaitCursor)
        try:
            choices = (signal_choices(loaded) if loaded is not None
                       else recording_choices(path))
        except Exception as exc:   # noqa: BLE001, report, never crash the window
            self._window.unsetCursor()
            QMessageBox.critical(self._window, "Select signals",
                                 f"Could not read the channels of {path.name}:\n{exc}")
            return None
        self._window.unsetCursor()
        dialog = SignalSelectionDialog(path.name, choices, entry.selection, self._window)
        if not dialog.exec():
            return None
        selection = dialog.selection()
        if selection == entry.selection:
            return None
        entry.selection = selection
        design.save()
        logger.info(f"Signals of {path.name}: {selection.as_dict() or 'automatic'}")
        self.design_changed.emit()
        return selection

    # -- export ------------------------------------------------------------

    def is_running(self) -> bool:
        return self._thread is not None

    def export(self) -> None:
        """Ask for a folder, then analyse and export the whole study."""
        if self.is_running():
            return
        design = self._included_design("Export study")
        if design is None:
            return
        parent = QFileDialog.getExistingDirectory(
            self._window, "Export study into…", str(self._parameters().output_dir))
        if not parent:
            return
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
        self._run(design, "Export study", self._on_exported,
                  Path(parent) / f"study_{design.folder.name}_{stamp}")

    def report(self) -> None:
        """Analyse the study and open its grand-average report."""
        if self.is_running():
            return
        design = self._included_design("Grand-average report")
        if design is not None:
            self._run(design, "Grand-average report", self._on_report)

    def _included_design(self, title: str) -> StudyDesign | None:
        design = self._design()
        if design is not None and not design.included():
            QMessageBox.information(self._window, title,
                                    "No recording is included in the study design.")
            return None
        return design

    def _run(self, design: StudyDesign, title: str, on_done: Callable,
             out_dir: Path | None = None) -> None:
        """Run the study on a worker thread behind a cancellable progress dialog;
        *on_done* receives ``(out_dir, results)``."""
        n = len(design.included())
        self._progress = QProgressDialog(f"Analysing {n} recordings…", "Cancel", 0, n,
                                         self._window)
        self._progress.setWindowTitle(title)
        self._progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._progress.setMinimumDuration(0)

        self._on_done = on_done
        self._thread = QThread(self)
        settings = self._parameters()
        self._worker = StudyWorker(design, settings.to_dict(), settings.cache_dir, out_dir)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._progress.canceled.connect(self._worker.cancel)
        self._thread.start()

    def _on_progress(self, done: int, total: int, name: str) -> None:
        if self._progress is not None:
            self._progress.setMaximum(total)
            self._progress.setValue(done)
            self._progress.setLabelText(f"Analysing {name}…" if name
                                        else "Writing tables and plots…")

    def _finish(self) -> None:
        self._on_done = None
        if self._progress is not None:
            self._progress.reset()
            self._progress = None
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
            self._thread = None
        self._worker = None

    def _on_finished(self, out_dir: Path | None, results) -> None:
        on_done = self._on_done
        self._finish()
        if on_done is not None:
            on_done(out_dir, results)

    def _on_exported(self, out_dir: Path, results) -> None:
        warnings = results.warnings()
        text = (f"Analysed {len(results.ok)} of {len(results.design.included())} included "
                f"recordings.\nWritten to:\n{out_dir}")
        if warnings:
            text += "\n\nWarnings (also in design.json):\n" + "\n".join(
                f"• {w}" for w in warnings[:12])
            if len(warnings) > 12:
                text += f"\n… and {len(warnings) - 12} more."
        logger.info(f"Study exported to {out_dir}")
        QMessageBox.information(self._window, "Export study", text)

    def _on_report(self, _out_dir, results) -> None:
        from spectICL.reports.grand_average import grand_average_document
        from spectICL.reports.window import ReportWindow

        settings = self._parameters()
        document = grand_average_document(results, settings.to_dict())
        window = ReportWindow(document, settings.output_dir, self._window)
        self._report_windows = [w for w in self._report_windows if w.isVisible()] + [window]
        window.show()

    def _on_failed(self, message: str) -> None:
        self._finish()
        QMessageBox.critical(self._window, "Study", f"The study run failed:\n{message}")

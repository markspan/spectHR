# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The study design dialog: one row per recording in the data folder.

Each row says who a recording is: the **person** it belongs to (pre-filled
with the file name, so every recording is its own person until two are given
the same person), the **session** (visit or day, blank when not applicable),
the between-subjects **group** (blank when unassigned) and whether it is
**included**.  Leaving every group blank is a within-subjects study; an
unassigned group never excludes anyone.  These are the semantics of
Alakazam's subject table.  The design summary and its warnings update as you
type; the design is saved next to the recordings
(:data:`spectHR.study.DESIGN_FILE`).
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from spectHR.study import StudyDesign

__all__ = ["StudyDesignDialog"]

_COLUMNS = ("Include", "Recording", "Person", "Session", "Group")
_INCLUDE, _FILE, _PERSON, _SESSION, _GROUP = range(len(_COLUMNS))


class StudyDesignDialog(QDialog):
    """Edit the study design of one folder; :meth:`accept` saves it."""

    def __init__(self, design: StudyDesign, parent=None) -> None:
        super().__init__(parent)
        self._design = design
        self.setWindowTitle(f"Study design: {design.folder.name}")
        self.resize(720, 520)

        intro = QLabel(
            "Every recording spectHR can read in the data folder. Give recordings of "
            "the same participant the same <b>Person</b>; use <b>Session</b> for "
            "visits or days and <b>Group</b> for between-subjects groups (leave both "
            "blank when not applicable). Clear <b>Include</b> to leave a recording "
            "out of the study export. The epoch labels of the recordings form the "
            "within-subjects factor.")
        intro.setWordWrap(True)

        self.table = QTableWidget(len(design.entries), len(_COLUMNS), self)
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(_FILE, QHeaderView.ResizeMode.Stretch)
        for row, entry in enumerate(design.entries):
            include = QTableWidgetItem()
            include.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            include.setCheckState(Qt.CheckState.Checked if entry.included
                                  else Qt.CheckState.Unchecked)
            name = QTableWidgetItem(entry.file)
            name.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, _INCLUDE, include)
            self.table.setItem(row, _FILE, name)
            self.table.setItem(row, _PERSON, QTableWidgetItem(entry.person))
            self.table.setItem(row, _SESSION, QTableWidgetItem(entry.session))
            self.table.setItem(row, _GROUP, QTableWidgetItem(entry.group))
        self.table.resizeColumnToContents(_INCLUDE)
        self.table.itemChanged.connect(self._update_summary)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addWidget(buttons)
        self._update_summary()

    def _read_table(self) -> None:
        """Copy the table's contents into the design's entries."""
        for row, entry in enumerate(self._design.entries):
            checked = self.table.item(row, _INCLUDE).checkState() == Qt.CheckState.Checked
            entry.included = checked
            # A cleared Person falls back to the file name, as for a new recording.
            entry.person = self.table.item(row, _PERSON).text().strip() or Path(entry.file).stem
            entry.session = self.table.item(row, _SESSION).text().strip()
            entry.group = self.table.item(row, _GROUP).text().strip()

    def _update_summary(self, *_args) -> None:
        self._read_table()
        s = self._design.summary()
        parts = [f"{s.n_included} of {s.n_recordings} recordings included, "
                 f"{s.n_persons} person{'s' if s.n_persons != 1 else ''}"]
        if s.groups:
            parts.append("groups: " + ", ".join(s.groups))
        if s.sessions:
            parts.append("sessions: " + ", ".join(s.sessions))
        text = "<b>" + "; ".join(parts) + ".</b>"
        if s.warnings:
            text += "<ul>" + "".join(f"<li>{w}</li>" for w in s.warnings) + "</ul>"
        self.summary.setText(text)

    def design(self) -> StudyDesign:
        """The design as edited so far."""
        self._read_table()
        return self._design

    def accept(self) -> None:
        """Save the design next to the recordings, then close."""
        self.design().save()
        super().accept()

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Choose which recorded channel serves as ECG, respiration, blood pressure and
ICG, and where the beats come from (:mod:`spectHR.dataset.signals`).

One row per role.  Each offers *Automatic* (naming the channel the automatic
choice uses), every recorded channel by name, and *None* (switch the role
off).  When the file carries beats of its own, the Beats row chooses between
those and beats detected from the selected ECG.  Beat series are remembered
per source, so switching back restores earlier corrections.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)

from spectHR.dataset.signals import (
    AUTO,
    BEATS_FROM_FILE,
    DETECT,
    ROLE_TITLES,
    ROLES,
    SignalChoices,
    SignalSelection,
)

__all__ = ["SignalSelectionDialog"]

_NONE = ""


class SignalSelectionDialog(QDialog):
    """Edit one recording's signal selection; :meth:`selection` reads it."""

    def __init__(self, title: str, choices: SignalChoices, selection: SignalSelection,
                 parent=None, *, note: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Signals: {title}")
        self._choices = choices

        intro = QLabel(
            "Which recorded channel spectHR analyses for each role. <b>Automatic</b> "
            "takes the first suitable channel; <b>None</b> switches a role off. "
            "Beat series, with your corrections, are kept per ECG channel: "
            "switching back restores them." + (f"<br><br>{note}" if note else ""))
        intro.setWordWrap(True)

        form = QFormLayout()
        self.combos: dict[str, QComboBox] = {}
        for role in ROLES:
            combo = QComboBox(self)
            auto = choices.automatic.get(role)
            combo.addItem(f"Automatic ({auto})" if auto else "Automatic (none found)", AUTO)
            for channel in choices.channels:
                combo.addItem(channel, channel)
            combo.addItem("None", _NONE)
            current = selection.choice(role)
            index = combo.findData(current)
            if index < 0 and current not in (AUTO, _NONE):   # named but absent here
                combo.addItem(f"{current} (not in this recording)", current)
                index = combo.count() - 1
            combo.setCurrentIndex(max(index, 0))
            form.addRow(ROLE_TITLES[role], combo)
            self.combos[role] = combo

        self.beats = QComboBox(self)
        self.beats.addItem("Use the file's beats", BEATS_FROM_FILE)
        self.beats.addItem("Detect from the ECG", DETECT)
        self.beats.setCurrentIndex(self.beats.findData(selection.beats))
        if choices.has_file_beats or selection.beats == DETECT:
            form.addRow(ROLE_TITLES["beats"], self.beats)
        else:
            self.beats.hide()      # nothing to choose: beats are detected anyway

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.setMinimumWidth(460)

    def selection(self) -> SignalSelection:
        """The selection as chosen."""
        roles = {role: self.combos[role].currentData() for role in ROLES}
        return SignalSelection(**roles, beats=self.beats.currentData())

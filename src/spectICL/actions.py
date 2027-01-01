# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
The main window's commands, declared once.

Every command the user can give from the menus or the ribbon is an
:class:`ActionSpec`: its menu text, its short ribbon label, icon, shortcut,
tooltip, and the name of the ``MainWindow`` method it calls.
:func:`build_actions` turns the registry into one ``QAction`` per command,
and :mod:`spectICL.commands` places those same objects in the menus and on the
ribbon, so a command behaves identically wherever it is clicked, and its
shortcut works whether or not the ribbon is visible.

Commands that only make sense with a recording loaded set ``needs_session``;
the window enables them when a recording arrives.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QAction, QKeySequence

from spectICL.icons import Icon, load_icon


@dataclass(frozen=True)
class ActionSpec:
    """One command: what it says, where it points, and when it is available."""

    key: str                    #: registry key, used by the ribbon/menu layout
    text: str                   #: menu text, ``&`` marks the mnemonic
    label: str                  #: short ribbon label (``\\n`` for two lines)
    slot: str                   #: name of the ``MainWindow`` method to call
    tooltip: str                #: one-line description shown on hover
    icon: Icon | None = None
    shortcut: str | None = None
    needs_session: bool = False  #: disabled until a recording is loaded


#: Every main-window command.  Order is irrelevant; placement lives in
#: :mod:`spectICL.commands`.
ACTIONS: tuple[ActionSpec, ...] = (
    # -- Settings --------------------------------------------------------------
    ActionSpec("settings_load", "&Load settings…", "Load\nsettings", "open_workspace",
               "Load analysis settings from a workspace file",
               Icon.SETTINGS_LOAD, "Ctrl+O"),
    ActionSpec("settings_save", "&Save settings…", "Save\nsettings", "save_workspace",
               "Save the current analysis settings to a workspace file",
               Icon.SETTINGS_SAVE, "Ctrl+S"),
    ActionSpec("settings_edit", "&Edit settings…", "Edit\nsettings", "edit_workspace",
               "Edit the analysis settings", Icon.SETTINGS_EDIT, "Ctrl+E"),
    ActionSpec("directories", "&Directories…", "Directories", "open_directory_settings",
               "Choose the data, cache and output directories",
               Icon.DIRECTORIES, "Ctrl+Shift+S"),
    ActionSpec("quit", "&Quit", "Quit", "close", "Quit spectHR", shortcut="Ctrl+Q"),
    # -- Export ----------------------------------------------------------------
    ActionSpec("export_results", "Export &results…", "Export\nresults", "export_results",
               "Write the metrics table (CSV) and all per-epoch data (HDF5)",
               Icon.EXPORT_RESULTS, "Ctrl+Shift+E", needs_session=True),
    ActionSpec("export_plots", "Export &plots…", "Export\nplots", "export_plots",
               "Save the open plots as figure files",
               Icon.EXPORT_PLOTS, "Ctrl+Shift+P", needs_session=True),
    # -- Study ---------------------------------------------------------------------
    ActionSpec("study_design", "Study &design…", "Study\ndesign", "edit_study_design",
               "Who each recording in the data folder is: person, session, group, included",
               Icon.STUDY_DESIGN),
    ActionSpec("export_study", "Export &study…", "Export\nstudy", "export_study",
               "Analyse every included recording and write tables, grand averages and plots",
               Icon.STUDY_EXPORT, "Ctrl+Alt+E"),
    # -- Reports ----------------------------------------------------------------
    ActionSpec("quality_report", "Data &quality report…", "Data\nquality",
               "show_quality_report",
               "The open recording's data quality: flagged and excluded intervals, "
               "your corrections, gaps and channels, per epoch",
               Icon.QUALITY_REPORT, "Ctrl+Shift+Q", needs_session=True),
    ActionSpec("grand_average_report", "&Grand-average report…", "Grand\naverages",
               "show_grand_average_report",
               "Analyse the study and report its design, data quality and grand averages",
               Icon.GRAND_AVERAGE_REPORT, "Ctrl+Alt+G"),
    # -- Preprocessing -----------------------------------------------------------
    ActionSpec("reload_raw", "&Reload raw recording", "Reload\nraw", "reload_raw",
               "Discard the cached edits and re-read the raw recording",
               Icon.RELOAD, needs_session=True),
    ActionSpec("invert_ecg", "&Invert ECG polarity", "Invert\nECG", "invert_ecg_polarity",
               "Flip the ECG upside down and re-detect the R-tops",
               Icon.INVERT_ECG, needs_session=True),
    ActionSpec("retrigger", "Re&trigger R-tops", "Retrigger", "retrigger",
               "Re-detect the R-tops over the whole recording",
               Icon.RETRIGGER, needs_session=True),
    ActionSpec("retrigger_epoch", "Retrigger R-tops (per &epoch)", "Retrigger\nper epoch",
               "retrigger_per_epoch", "Re-detect the R-tops within the active epochs only",
               Icon.RETRIGGER_EPOCH, needs_session=True),
    # -- Help --------------------------------------------------------------------
    ActionSpec("docs", "&Documentation", "Docs", "open_docs",
               "Open the spectHR documentation", Icon.HELP, "Ctrl+D"),
    ActionSpec("releases", "&Releases…", "Releases", "open_releases",
               "Open the spectHR releases page (downloads and changelog)", Icon.RELEASES),
    ActionSpec("about", "&About spectHR", "About", "show_about",
               "Version, licence and credits", Icon.ABOUT),
)


def spec(key: str) -> ActionSpec:
    """The :class:`ActionSpec` registered under *key* (``KeyError`` if none)."""
    for item in ACTIONS:
        if item.key == key:
            return item
    raise KeyError(key)


def build_actions(window) -> dict[str, QAction]:
    """Create one ``QAction`` per :data:`ACTIONS` entry, wired to *window*.

    Each action is also added to *window* itself, so its shortcut fires even
    when no menu or toolbar holding it is visible.  Raises ``AttributeError``
    if a spec names a slot *window* does not have.
    """
    actions: dict[str, QAction] = {}
    for item in ACTIONS:
        slot = getattr(window, item.slot)
        act = QAction(item.text, window)
        if item.icon is not None:
            act.setIcon(load_icon(item.icon))
        act.setIconText(item.label)
        tip = item.tooltip
        if item.shortcut:
            act.setShortcut(QKeySequence(item.shortcut))
            native = act.shortcut().toString(QKeySequence.NativeText)
            tip = f"{tip} ({native})"
        act.setToolTip(tip)
        act.setStatusTip(item.tooltip)
        act.setEnabled(not item.needs_session)
        act.triggered.connect(lambda _checked=False, f=slot: f())
        window.addAction(act)
        actions[item.key] = act
    return actions

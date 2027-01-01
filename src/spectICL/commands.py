# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Where the main window's commands appear: the menus and the ribbon.

The commands themselves are declared in :mod:`spectICL.actions`; this module
only *places* them.  Both layouts below are plain data naming action keys,
dock object names (``"dock.psd"``, shown as that dock's open/close toggle) or
the special :data:`LAYOUTS` item (the saved-layout drop-down).  One ``QAction``
backs each command in every place it appears, so the menu entry, the ribbon
button and the keyboard shortcut can never disagree.

The ribbon follows Alakazam: the first tab carries the application's name and
holds the everyday commands, and every tab has its own shade of blue.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMenu, QToolBar, QToolButton

from spectICL.actions import build_actions, spec
from spectICL.docks import (
    DOCK_BP,
    DOCK_EPOCHS,
    DOCK_HR,
    DOCK_ICONS,
    DOCK_LOG,
    DOCK_POINCARE,
    DOCK_PREPROCESSING,
    DOCK_PROFILES,
    DOCK_PSD,
    DOCK_RESULTS,
    DOCK_SHORT_LABELS,
    DOCK_SPECTROGRAM,
    DOCK_SPECTROGRAM3D,
    DOCK_TRANSFER,
    DOCK_TRANSFERPROFILE,
    DOCK_WORKSPACE,
    VIEW_LABELS,
)
from spectICL.icons import Icon, load_icon
from spectICL.perspectives import PerspectiveMenu
from spectICL.ribbon import Ribbon, RibbonButton
from spectICL.theme import PALETTE

if TYPE_CHECKING:
    from spectICL.main_window import MainWindow

#: Layout item for the saved-layout (perspective) drop-down / submenu.
LAYOUTS = "layouts"
#: Menu layout item that expands to every dock's open/close toggle.
DOCKS = "docks"
#: Menu layout item for a separator.
SEPARATOR = "-"


@dataclass(frozen=True)
class RibbonGroupSpec:
    """A titled group of ribbon items."""

    title: str
    items: tuple[str, ...]


@dataclass(frozen=True)
class RibbonTabSpec:
    """A ribbon tab: key, title, accent (a :class:`~spectICL.theme.Palette`
    attribute name) and its groups, left to right."""

    key: str
    title: str
    accent: str
    groups: tuple[RibbonGroupSpec, ...]


#: The ribbon, tab by tab.  Accents run light to dark across Alakazam's blues.
RIBBON: tuple[RibbonTabSpec, ...] = (
    RibbonTabSpec("home", "spectHR", "primary", (
        RibbonGroupSpec("Settings", ("settings_load", "settings_save", "settings_edit")),
        RibbonGroupSpec("Data", ("directories",)),
        RibbonGroupSpec("Study", ("study_design", "export_study")),
        RibbonGroupSpec("Reports", ("quality_report", "grand_average_report")),
        RibbonGroupSpec("Export", ("export_results", "export_plots")),
    )),
    RibbonTabSpec("preprocess", "Preprocess", "primary_light", (
        RibbonGroupSpec("R-tops", ("retrigger", "retrigger_epoch", "invert_ecg")),
        RibbonGroupSpec("Recording", ("reload_raw",)),
    )),
    RibbonTabSpec("view", "View", "primary_mid", (
        RibbonGroupSpec("Signals", (DOCK_PREPROCESSING, DOCK_HR, DOCK_BP, DOCK_EPOCHS,
                                    DOCK_POINCARE)),
        RibbonGroupSpec("Spectral", (DOCK_PSD, DOCK_SPECTROGRAM, DOCK_SPECTROGRAM3D,
                                     DOCK_PROFILES)),
        RibbonGroupSpec("Coupling", (DOCK_TRANSFER, DOCK_TRANSFERPROFILE)),
        RibbonGroupSpec("Panels", (DOCK_RESULTS, DOCK_WORKSPACE, DOCK_LOG)),
        RibbonGroupSpec("Layout", (LAYOUTS,)),
    )),
    RibbonTabSpec("help", "Help", "primary_dark", (
        RibbonGroupSpec("Help", ("docs", "releases")),
        RibbonGroupSpec("About", ("about",)),
    )),
)

#: Whether to build a menu bar.  The ribbon carries every command, so on
#: Windows and Linux a menu bar would only repeat it and cost a row of window
#: space.  macOS keeps a native one: it lives in the system's global menu bar
#: (no window space) and is where Mac users look for Quit, About and the
#: window's commands.
NATIVE_MENU_BAR: bool = sys.platform == "darwin"

#: The menu bar (macOS), left to right: ``(title, items)``.
MENUS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("&Settings", ("settings_load", SEPARATOR, "settings_edit", "settings_save",
                   SEPARATOR, "directories", SEPARATOR, "quit")),
    ("&Data", ("export_results", "export_plots", SEPARATOR, "reload_raw",
               "invert_ecg", "retrigger", "retrigger_epoch")),
    ("S&tudy", ("study_design", "export_study")),
    ("&Reports", ("quality_report", "grand_average_report")),
    ("&View", (DOCKS, SEPARATOR, LAYOUTS)),
    ("&Help", ("docs", "releases", SEPARATOR, "about")),
)


def build_commands(window: MainWindow) -> None:
    """Create *window*'s actions, menu bar and ribbon.

    Stores on *window*:

    * ``_actions``: ``{key: QAction}`` for every registered command;
    * ``_session_actions``: those enabled only while a recording is loaded;
    * ``_view_actions``: ``{dock name: toggle action}`` (dock availability);
    * ``_perspective_menu``: the Layout menu controller;
    * ``_ribbon``: the :class:`~spectICL.ribbon.Ribbon`.
    """
    window._actions = build_actions(window)
    window._session_actions = [
        act for key, act in window._actions.items() if spec(key).needs_session
    ]
    window._view_actions = _prepare_dock_actions(window)

    layout_menu = QMenu("&Layout", window)
    window._perspective_menu = PerspectiveMenu(window, window._dock_manager, layout_menu)

    # Shortcuts work for every command whether or not a menu shows it (Quit,
    # Ctrl+Q, is on no ribbon tab): the window itself owns all the actions.
    window.addActions([*window._actions.values(), *window._view_actions.values()])
    if NATIVE_MENU_BAR:
        _build_menus(window, layout_menu)
    window._ribbon = _build_ribbon(window, layout_menu)


# ---------------------------------------------------------------------------
# Docks as commands
# ---------------------------------------------------------------------------


def _prepare_dock_actions(window: MainWindow) -> dict:
    """Give each dock's toggle action its label, ribbon label and icon."""
    actions = {}
    for obj_name, label in VIEW_LABELS.items():
        dock = window._docks.get(obj_name)
        if dock is None:
            continue
        act = dock.toggleViewAction()
        act.setText(label)
        act.setIconText(DOCK_SHORT_LABELS.get(obj_name, label))
        act.setToolTip(f"Show or hide the {label} panel")
        icon = DOCK_ICONS.get(obj_name)
        if icon is not None:
            act.setIcon(load_icon(icon))
        actions[obj_name] = act
    return actions


def _resolve(window: MainWindow, item: str):
    """The ``QAction`` behind a layout *item* (an action key or a dock name)."""
    if item in window._actions:
        return window._actions[item]
    if item in window._view_actions:
        return window._view_actions[item]
    raise KeyError(f"unknown command layout item {item!r}")


# ---------------------------------------------------------------------------
# Menu bar
# ---------------------------------------------------------------------------


def _build_menus(window: MainWindow, layout_menu: QMenu) -> None:
    layout_menu.setIcon(load_icon(Icon.LAYOUT))
    bar = window.menuBar()
    for title, items in MENUS:
        menu = bar.addMenu(title)
        for item in items:
            if item == SEPARATOR:
                menu.addSeparator()
            elif item == DOCKS:
                for act in window._view_actions.values():
                    menu.addAction(act)
            elif item == LAYOUTS:
                menu.addMenu(layout_menu)
            else:
                menu.addAction(_resolve(window, item))


# ---------------------------------------------------------------------------
# Ribbon
# ---------------------------------------------------------------------------


def _build_ribbon(window: MainWindow, layout_menu: QMenu) -> Ribbon:
    """Build the ribbon from :data:`RIBBON` inside a fixed, top toolbar."""
    ribbon = Ribbon()
    for tab in RIBBON:
        page = ribbon.add_tab(tab.key, tab.title, getattr(PALETTE, tab.accent))
        for group_spec in tab.groups:
            group = page.add_group(group_spec.title)
            for item in group_spec.items:
                if item == LAYOUTS:
                    group.add_widget(_layouts_button(layout_menu))
                else:
                    group.add_action(_resolve(window, item))

    bar = QToolBar("Ribbon", window)
    bar.setObjectName("toolbar.ribbon")
    bar.setMovable(False)
    bar.setFloatable(False)
    bar.toggleViewAction().setVisible(False)   # not hideable from a context menu
    bar.setStyleSheet(
        f"QToolBar {{ border: none; padding: 0px; spacing: 0px; background: {PALETTE.window}; }}"
    )
    bar.addWidget(ribbon)
    window.addToolBar(bar)
    return ribbon


def _layouts_button(layout_menu: QMenu) -> RibbonButton:
    """A ribbon button that drops down the saved-layout (perspective) menu."""
    button = RibbonButton()
    button.setText("Layouts")
    button.setIcon(load_icon(Icon.LAYOUT))
    button.setToolTip("Save, restore and manage dock layouts")
    button.setMenu(layout_menu)
    button.setPopupMode(QToolButton.InstantPopup)
    return button

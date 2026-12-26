# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
A ribbon command bar in the style of the sister project Alakazam.

Structure (outermost first)::

    Ribbon                 a strip of coloured tabs over a stack of pages
      └─ RibbonPage        one page per tab, groups laid out left to right
           └─ RibbonGroup  a framed row of buttons over a dark title bar
                └─ RibbonButton   a large icon with a short label under it

Each tab has its own *accent* colour (Alakazam gives every tab a different
shade of blue); the selected tab turns window-grey with bold text and a blue
underline, so it reads as part of the page beneath it.

The widgets are generic: they know nothing about spectHR.  Buttons are driven
by ordinary ``QAction`` objects (``RibbonButton.setDefaultAction``), so the
same action can sit in a menu and on the ribbon, and enabling, checking or
relabelling it updates both.  The button shows the action's ``iconText``,
set that to a short label (``"Save\\nsettings"``) while the menu keeps the
long ``text``.  What goes where is declared in :mod:`spectUI.commands`.

All colours come from :mod:`spectUI.theme`.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from spectUI.theme import PALETTE, rgba

#: Icon side (px) on a ribbon button, and the button's fixed size.
BUTTON_ICON_PX = 32
BUTTON_SIZE = QSize(68, 68)


def _lighter(colour: str, factor: int = 112) -> str:
    """*colour* brightened by *factor* percent (Alakazam's hover ``brightness``)."""
    return QColor(colour).lighter(factor).name()


def ribbon_stylesheet() -> str:
    """Stylesheet for the ribbon's pages, groups and buttons."""
    p = PALETTE
    return f"""
QWidget#ribbon {{ background: {p.window}; }}
QWidget#ribbonTabStrip {{
    background: {p.header}; border-bottom: 1px solid {p.border_strong};
}}
QStackedWidget#ribbonPages, QWidget#ribbonPage {{ background: {p.window}; }}
QFrame#ribbonGroup {{
    background: {p.window}; border: 1px solid {p.border}; border-radius: 3px;
}}
QLabel#ribbonGroupTitle {{
    color: {p.text_on_primary}; background: {p.primary_dark};
    font-size: 11px; padding: 1px 6px;
    border-bottom-left-radius: 2px; border-bottom-right-radius: 2px;
}}
QToolButton#ribbonButton {{
    color: {p.text}; font-size: 10px; background: transparent;
    border: 1px solid transparent; border-radius: 3px; padding: 2px 1px 1px 1px;
}}
QToolButton#ribbonButton:hover {{ background: {p.hover}; border-color: {p.hover_border}; }}
QToolButton#ribbonButton:pressed {{ background: {p.selection}; }}
QToolButton#ribbonButton:checked {{ background: {p.checked}; border-color: {p.primary_light}; }}
QToolButton#ribbonButton:checked:hover {{ background: {p.hover}; border-color: {p.hover_border}; }}
QToolButton#ribbonButton:disabled {{ color: {p.text_disabled}; }}
QToolButton#ribbonButton::menu-indicator {{
    subcontrol-origin: padding; subcontrol-position: bottom right; width: 8px; height: 8px;
}}
"""


def tab_stylesheet(accent: str) -> str:
    """Stylesheet of one tab button with the given *accent* colour.

    Set on the tab itself: a widget's own stylesheet wins over the ribbon's,
    which is what lets each tab carry a different colour.
    """
    p = PALETTE
    return f"""
QToolButton {{
    background: {accent}; color: {p.text_on_primary};
    border: none; border-right: 1px solid {rgba(p.surface, 0.35)};
    border-bottom: 2px solid transparent;
    padding: 6px 12px 5px 12px; font-size: 11px; letter-spacing: 0.3px;
}}
QToolButton:hover {{ background: {_lighter(accent)}; }}
QToolButton:checked {{
    background: {p.window}; color: {p.text}; font-weight: bold;
    border-bottom: 2px solid {p.focus};
}}
"""


class RibbonButton(QToolButton):
    """A large ribbon button: 32 px icon with a (up to two-line) label below.

    Drive it with :meth:`setDefaultAction`; the label is the action's
    ``iconText``.
    """

    def __init__(self, action: QAction | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonButton")
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(BUTTON_ICON_PX, BUTTON_ICON_PX))
        self.setFixedSize(BUTTON_SIZE)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.NoFocus)   # keyboard users have the menus
        if action is not None:
            self.setDefaultAction(action)


class RibbonGroup(QFrame):
    """A framed row of ribbon buttons with a title bar underneath."""

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonGroup")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(3, 3, 3, 0)
        outer.setSpacing(2)
        self._row = QHBoxLayout()
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(2)
        outer.addLayout(self._row)
        self._title = QLabel(title)
        self._title.setObjectName("ribbonGroupTitle")
        self._title.setAlignment(Qt.AlignCenter)
        outer.addWidget(self._title)

    @property
    def title(self) -> str:
        return self._title.text()

    def add_action(self, action: QAction) -> RibbonButton:
        """Add a button driven by *action* and return it."""
        button = RibbonButton(action, self)
        self._row.addWidget(button)
        return button

    def add_widget(self, widget: QWidget) -> QWidget:
        """Add an arbitrary widget (e.g. a button with a drop-down menu)."""
        self._row.addWidget(widget)
        return widget

    def buttons(self) -> list[RibbonButton]:
        return self.findChildren(RibbonButton)


class RibbonPage(QWidget):
    """The groups shown under one ribbon tab, left-aligned."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbonPage")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(5)
        self._layout.addStretch(1)

    def add_group(self, title: str) -> RibbonGroup:
        """Append a new, empty group and return it."""
        group = RibbonGroup(title, self)
        self._layout.insertWidget(self._layout.count() - 1, group)
        return group

    def groups(self) -> list[RibbonGroup]:
        return self.findChildren(RibbonGroup)


class Ribbon(QWidget):
    """Coloured tab strip over a stack of :class:`RibbonPage` pages."""

    #: Emitted with the key of the newly selected tab.
    currentChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ribbon")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(ribbon_stylesheet())
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._strip = QWidget(self)
        self._strip.setObjectName("ribbonTabStrip")
        self._strip.setAttribute(Qt.WA_StyledBackground, True)
        self._strip_layout = QHBoxLayout(self._strip)
        self._strip_layout.setContentsMargins(0, 0, 0, 0)
        self._strip_layout.setSpacing(0)
        self._strip_layout.addStretch(1)

        self._pages = QStackedWidget(self)
        self._pages.setObjectName("ribbonPages")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._strip)
        layout.addWidget(self._pages)

        self._tabs = QButtonGroup(self)
        self._tabs.setExclusive(True)
        self._keys: list[str] = []
        self._tab_buttons: dict[str, QToolButton] = {}
        self._page_by_key: dict[str, RibbonPage] = {}

    # ------------------------------------------------------------------
    # Building
    # ------------------------------------------------------------------

    def add_tab(self, key: str, title: str, accent: str) -> RibbonPage:
        """Add a tab (shown upper-case, as in Alakazam) and return its page."""
        if key in self._page_by_key:
            raise ValueError(f"duplicate ribbon tab {key!r}")
        button = QToolButton(self._strip)
        button.setObjectName(f"ribbonTab_{key}")
        button.setText(title.upper())
        button.setCheckable(True)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.NoFocus)
        button.setStyleSheet(tab_stylesheet(accent))
        button.toggled.connect(lambda on, k=key: on and self._show(k))
        self._strip_layout.insertWidget(self._strip_layout.count() - 1, button)
        self._tabs.addButton(button)

        page = RibbonPage(self._pages)
        self._pages.addWidget(page)
        self._keys.append(key)
        self._tab_buttons[key] = button
        self._page_by_key[key] = page
        if len(self._keys) == 1:
            button.setChecked(True)
        return page

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def keys(self) -> list[str]:
        """Tab keys in display order."""
        return list(self._keys)

    def page(self, key: str) -> RibbonPage:
        return self._page_by_key[key]

    def tab_button(self, key: str) -> QToolButton:
        return self._tab_buttons[key]

    def current(self) -> str | None:
        """Key of the selected tab (``None`` before any tab exists)."""
        widget = self._pages.currentWidget()
        for key, page in self._page_by_key.items():
            if page is widget:
                return key
        return None

    def set_current(self, key: str) -> None:
        """Select the tab *key*."""
        self._tab_buttons[key].setChecked(True)

    def _show(self, key: str) -> None:
        page = self._page_by_key[key]
        if self._pages.currentWidget() is not page:
            self._pages.setCurrentWidget(page)
            self.currentChanged.emit(key)

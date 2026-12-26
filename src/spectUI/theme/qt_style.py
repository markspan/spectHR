# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Qt styling built from :mod:`spectUI.theme.palette`.

Three layers, from broad to specific:

1. :func:`build_qpalette`, the ``QPalette`` behind the *Fusion* style.  Fusion
   is used on every platform because it honours the palette completely, so the
   same blues and greys appear on Windows, macOS and Linux (the native Windows
   style ignores most palette roles).
2. :func:`app_stylesheet`, a small application stylesheet for what the palette
   cannot express: hover colours, flat buttons, table headers, tooltips.  It
   deliberately leaves spin boxes, combo boxes and line edits alone, styling
   their frames from a stylesheet makes Qt drop Fusion's arrow sub-controls.
3. :func:`dock_stylesheet`, appended to Qt Advanced Docking's own default
   stylesheet (see :func:`style_dock_manager`), so its layout rules are kept and
   only the colours of tabs, splitters and title bars change.

The ribbon styles itself (``spectUI.ribbon``) from the same palette roles.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from spectUI.theme.palette import PALETTE, rgba

#: Qt object name of a panel header label (see :func:`app_stylesheet`).
PANEL_HEADER = "panelHeader"


def build_qpalette() -> QPalette:
    """The application ``QPalette`` (active, inactive and disabled groups)."""
    p = PALETTE
    pal = QPalette()
    roles = {
        QPalette.Window: p.window,
        QPalette.WindowText: p.text,
        QPalette.Base: p.surface,
        QPalette.AlternateBase: p.alt_row,
        QPalette.Text: p.text,
        QPalette.Button: p.window,
        QPalette.ButtonText: p.text,
        QPalette.BrightText: p.text_on_primary,
        QPalette.Highlight: p.primary,
        QPalette.HighlightedText: p.text_on_primary,
        QPalette.ToolTipBase: p.surface,
        QPalette.ToolTipText: p.text,
        QPalette.Link: p.primary,
        QPalette.LinkVisited: p.primary_dark,
        QPalette.PlaceholderText: p.text_muted,
        QPalette.Light: p.surface,
        QPalette.Midlight: p.header,
        QPalette.Mid: p.border,
        QPalette.Dark: p.border_strong,
        QPalette.Shadow: p.axis,
    }
    for role, colour in roles.items():
        pal.setColor(role, QColor(colour))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(p.text_disabled))
    pal.setColor(QPalette.Disabled, QPalette.Highlight, QColor(p.border_strong))
    return pal


def app_stylesheet() -> str:
    """Application-wide stylesheet: hover states, buttons, headers, menus."""
    p = PALETTE
    return f"""
QToolTip {{
    color: {p.text}; background: {p.surface};
    border: 1px solid {p.primary}; padding: 3px;
}}

QMenuBar {{ background: {p.window}; border-bottom: 1px solid {p.border}; }}
QMenuBar::item:selected {{ background: {p.hover}; color: {p.text}; }}
QMenu {{ background: {p.surface}; border: 1px solid {p.border}; }}
QMenu::item:selected {{ background: {p.hover}; color: {p.text}; }}
QMenu::item:disabled {{ color: {p.text_disabled}; }}
QMenu::separator {{ height: 1px; background: {p.border}; margin: 3px 6px; }}

QPushButton {{
    background: {p.surface}; color: {p.text};
    border: 1px solid {p.border}; border-radius: 3px;
    padding: 3px 12px; min-height: 18px;
}}
QPushButton:hover {{ background: {p.hover}; border-color: {p.hover_border}; }}
QPushButton:pressed, QPushButton:checked {{ background: {p.selection}; }}
QPushButton:default {{ border-color: {p.primary}; }}
QPushButton:disabled {{ color: {p.text_disabled}; background: {p.window}; }}
QPushButton:flat {{ background: transparent; border: 1px solid transparent; }}
QPushButton:flat:hover {{ background: {p.hover}; border-color: {p.hover_border}; }}

QHeaderView::section {{
    background: {p.header}; color: {p.text}; font-weight: bold;
    border: none; border-right: 1px solid {p.border};
    border-bottom: 1px solid {p.border}; padding: 3px 6px;
}}
QTableView {{ gridline-color: {p.border}; }}

QTabWidget::pane {{ border: 1px solid {p.border}; top: -1px; background: {p.surface}; }}
QTabBar::tab {{
    background: {p.primary}; color: {p.text_on_primary};
    padding: 5px 12px; border-right: 1px solid {rgba(p.surface, 0.35)};
}}
QTabBar::tab:hover {{ background: {p.primary_light}; }}
QTabBar::tab:selected {{
    background: {p.surface}; color: {p.text}; font-weight: bold;
    border-bottom: 2px solid {p.focus};
}}

QGroupBox {{
    border: 1px solid {p.border}; border-radius: 3px;
    margin-top: 1.2em; padding-top: 4px;
}}
QGroupBox::title {{
    subcontrol-origin: margin; left: 8px; padding: 0 3px;
    color: {p.primary_dark}; font-weight: bold;
}}

QLabel#{PANEL_HEADER} {{
    background: {p.header}; color: {p.text}; font-weight: bold;
    padding: 3px 6px; border-bottom: 1px solid {p.border};
}}
"""


def dock_stylesheet() -> str:
    """Colour overrides appended to Qt Advanced Docking's default stylesheet.

    Every dock tab sits on the header grey.  The current tab of each area
    turns white with a grey underline; the tab of the dock holding keyboard
    focus (QtAds' focus highlighting) gets Alakazam's blue underline and blue
    text.  Both stay white so the blue tab icons remain visible.
    """
    p = PALETTE
    return f"""
ads--CDockContainerWidget ads--CDockSplitter::handle {{ background: {p.border}; }}
ads--CDockAreaWidget {{ background: {p.window}; }}
ads--CDockAreaTitleBar {{
    background: {p.header}; border-bottom: 1px solid {p.border_strong};
}}
ads--CDockWidgetTab {{
    background: {p.header}; border-color: {p.border};
    border-style: solid; border-width: 0 1px 2px 0;
    border-bottom-color: transparent; padding: 0 4px;
}}
ads--CDockWidgetTab:hover {{ background: {p.hover}; }}
ads--CDockWidgetTab[activeTab="true"] {{
    background: {p.surface}; border-bottom-color: {p.border_strong};
}}
ads--CDockWidgetTab QLabel {{ color: {p.text}; }}
ads--CDockWidgetTab[activeTab="true"] QLabel {{ color: {p.text}; font-weight: bold; }}
ads--CDockWidgetTab[focused="true"] {{
    background: {p.surface}; border-bottom-color: {p.focus};
}}
ads--CDockWidgetTab[focused="true"] QLabel {{ color: {p.primary_dark}; }}
ads--CDockWidget {{ background: {p.surface}; border-color: {p.border}; }}
ads--CFloatingWidgetTitleBar {{ background: {p.header}; }}
"""


def apply_app_theme(app: QApplication) -> None:
    """Give *app* the Fusion style, the spectHR palette and stylesheet.

    Call once, before the main window is built, so every widget is created
    under the final style.
    """
    app.setStyle("Fusion")
    app.setPalette(build_qpalette())
    app.setStyleSheet(app_stylesheet())


def style_dock_manager(dock_manager) -> None:
    """Append :func:`dock_stylesheet` to a ``CDockManager``'s own stylesheet.

    QtAds installs a platform default stylesheet on the manager; extending it,
    rather than replacing it, keeps its layout rules (button icons, paddings)
    and swaps only the colours.
    """
    dock_manager.setStyleSheet(dock_manager.styleSheet() + dock_stylesheet())

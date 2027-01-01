# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
``spectICL.widgets``, docked plot widgets and utility dialogs.

``MainWindow`` imports widgets from this package only; it never reaches
into the sub-modules directly.

Plot widgets
------------
PrepPlotWidget
    Interactive ECG pre-processing and R-peak annotation (see the
    :mod:`spectICL.widgets.prep` package).
HRSeriesWidget
    Instantaneous heart-rate (tachogram) timeline.

Both are :class:`~spectICL.widgets.timeline.base.TimelineView` docks sharing
the scrolling-window / overview / navigation machinery.

Utility widgets
---------------
DirectorySelectorDialog, ParametersEditorDialog
    Workspace and directory configuration dialogs.
EventCodeWindow
    Code-selection dialog used by the CARSPAN ``.evt`` loader.
LogWidget
    Scrollable log output dock.
"""
from spectICL.widgets.bp import BPSeriesWidget
from spectICL.widgets.epochs import EpochEditorWidget
from spectICL.widgets.event_code_window import EventCodeWindow
from spectICL.widgets.grid import (
    ProfilePlotWidget,
    PSDPlotWidget,
    Spectrogram3DPlotWidget,
    SpectrogramPlotWidget,
    TransferPlotWidget,
    TransferProfilePlotWidget,
)
from spectICL.widgets.hr import HRSeriesWidget
from spectICL.widgets.log_widget import LogWidget
from spectICL.widgets.poincare import PoincareWidget
from spectICL.widgets.prep import PrepPlotWidget, RTopController
from spectICL.widgets.results import ResultsTableWidget
from spectICL.widgets.workspace_editor import DirectorySelectorDialog, ParametersEditorDialog

__all__ = [
    # plot widgets
    "PrepPlotWidget",
    "HRSeriesWidget",
    "BPSeriesWidget",
    "EpochEditorWidget",
    "PoincareWidget",
    "PSDPlotWidget",
    "ProfilePlotWidget",
    "SpectrogramPlotWidget",
    "Spectrogram3DPlotWidget",
    "TransferPlotWidget",
    "TransferProfilePlotWidget",
    "ResultsTableWidget",
    "RTopController",
    # utility widgets
    "DirectorySelectorDialog",
    "EventCodeWindow",
    "LogWidget",
    "ParametersEditorDialog",
]

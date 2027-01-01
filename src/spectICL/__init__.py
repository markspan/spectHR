# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The spectHR desktop interface (PySide6 + matplotlib).

Importing the package connects the headless library's one interactive hook:
the ``.evt`` loader asks for the start / stop codes of an epoch through
:func:`register_code_resolver`, and the interface answers with a dialog.
Everything else is imported from its own module (``spectICL.main_window``,
``spectICL.widgets``, ...).
"""
from spectHR.dataset.loaders.code_selection import register_code_resolver
from spectICL.gui_invoke import run_in_gui_thread
from spectICL.widgets import EventCodeWindow


def _evt_code_resolver(other_codes, rtop_code):
    """Dialog-backed resolver for the headless ``.evt`` loader hook.

    File loading runs on a worker ``QThread``, but Qt dialogs may only be
    created on the GUI thread, so the dialog is marshalled there via
    :func:`~spectICL.gui_invoke.run_in_gui_thread`, which blocks the
    loader until the user has chosen the start/stop codes.
    """
    # Materialise before crossing threads: numpy views may reference
    # loader-thread state.
    codes = [int(c) for c in other_codes]

    def ask() -> tuple[list[int], list[int]]:
        window = EventCodeWindow(codes, ignore=rtop_code)
        window.exec()
        return window.start_codes, window.stop_codes

    return run_in_gui_thread(ask)


register_code_resolver(_evt_code_resolver)

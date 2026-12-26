# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
The Poincaré dock.

* :mod:`~spectUI.widgets.poincare.widget`, :class:`PoincareWidget`: the Qt
  shell (display controls, per-epoch statistics table, interaction).
* :mod:`~spectUI.widgets.poincare.drawing`, the pure matplotlib renderer.

All Poincaré numbers come from :mod:`spectHR.analysis.poincare`.
"""
from spectUI.widgets.poincare.widget import PoincareWidget

__all__ = ["PoincareWidget"]

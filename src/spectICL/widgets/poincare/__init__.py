# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
The Poincaré dock.

* :mod:`~spectICL.widgets.poincare.widget`, :class:`PoincareWidget`: the Qt
  shell (display controls, per-epoch statistics table, interaction).
* :mod:`~spectICL.widgets.poincare.drawing`, the pure matplotlib renderer.

All Poincaré numbers come from :mod:`spectHR.analysis.poincare`.
"""
from spectICL.widgets.poincare.widget import PoincareWidget

__all__ = ["PoincareWidget"]

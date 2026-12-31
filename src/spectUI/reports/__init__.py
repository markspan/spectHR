# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The reports: the data-quality report of the open recording and the
grand-average report of the study.

Each builder (:mod:`~spectUI.reports.quality`,
:mod:`~spectUI.reports.grand_average`) turns headless results into a
:class:`~spectUI.reports.document.ReportDocument`;
:class:`~spectUI.reports.window.ReportWindow` shows it and saves it as HTML,
PDF or CSV.  The numbers all come from spectHR (:mod:`spectHR.quality`,
:mod:`spectHR.study`); this package only lays them out and draws them.
"""

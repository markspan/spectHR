# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The data-quality report of a recording: what the numbers rest on.

Not physiology but the record behind it: the channels and their gaps, how
many intervals the classifier flagged or excluded per epoch, how many beats
the researcher corrected, and a status that says where to look first.
:func:`quality_report` builds it from a session; the interface renders it
(``spectICL.reports``), and :func:`quality_rows` gives it as table rows.
"""
from spectHR.quality.report import (
    CHECK,
    GOOD,
    LABELS,
    POOR,
    ChannelQuality,
    EpochQuality,
    QualityReport,
    epoch_quality,
    quality_report,
    quality_rows,
)

__all__ = [
    "CHECK",
    "GOOD",
    "LABELS",
    "POOR",
    "ChannelQuality",
    "EpochQuality",
    "QualityReport",
    "epoch_quality",
    "quality_report",
    "quality_rows",
]

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""spectHR.study: analyse a whole study at once.

A study is a folder holding all of a study's recordings, plus a design file
(:data:`~spectHR.study.design.DESIGN_FILE`) saying who each recording belongs
to, in which session and group, and whether it is included.  Running a study
analyses every included recording with one set of settings (using the
researcher's edited version where one exists), and the export writes long and
wide tables, grand averages over persons and grand-average spectra::

    from spectHR.study import StudyDesign, export_study, run_study

    design = StudyDesign.load("D:/studies/stress2026")
    results = run_study(design, settings, cache_dir=cache)
    export_study(results, "D:/studies/stress2026/export")

* :mod:`~spectHR.study.design`: the design file and its derived summary.
* :mod:`~spectHR.study.run`: analysing the recordings.
* :mod:`~spectHR.study.aggregate`: tables and grand averages.
* :mod:`~spectHR.study.export`: writing them.
"""
from spectHR.study.aggregate import (
    GrandSpectrum,
    grand_average_spectra,
    grand_averages,
    long_rows,
    wide_rows,
)
from spectHR.study.design import DESIGN_FILE, DesignSummary, RecordingEntry, StudyDesign
from spectHR.study.export import export_study
from spectHR.study.run import RecordingResult, Spectrum, StudyResults, run_study

__all__ = [
    "DESIGN_FILE",
    "DesignSummary",
    "GrandSpectrum",
    "RecordingEntry",
    "RecordingResult",
    "Spectrum",
    "StudyDesign",
    "StudyResults",
    "export_study",
    "grand_average_spectra",
    "grand_averages",
    "long_rows",
    "run_study",
    "wide_rows",
]

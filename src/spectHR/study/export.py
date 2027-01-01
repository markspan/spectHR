# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Write a study's results to a folder.

=============================  ==============================================
File                           Contents
=============================  ==============================================
``metrics_long.csv``           one row per recording, epoch and metric
``metrics_wide.csv``           one row per recording and epoch
``grand_averages.csv``         per group, session, epoch and metric: n, mean,
                               SD, SEM, median, min, max over persons
``grand_average_spectra.csv``  per group, session and epoch: the mean and SEM
                               spectrum over persons, frequency by frequency
``columns.csv``                every metric's label, unit, family, required
                               channels and description
``recordings.csv``             every recording: design entry, status, whether
                               the edited version was used, any error
``design.json``                the design, its summary and its warnings
``provenance.json``            spectHR version, settings, start and end time
=============================  ==============================================

Plots are drawn by the interface (``spectICL``), which keeps matplotlib out of
this library.
"""
from __future__ import annotations

import csv
import json
import math
from dataclasses import asdict
from pathlib import Path

from spectHR.study.aggregate import (
    grand_average_spectra,
    grand_averages,
    long_rows,
    wide_rows,
)
from spectHR.study.run import StudyResults

__all__ = ["export_study"]


def _cell(value):
    """A CSV cell: blank for NaN, plain otherwise."""
    if isinstance(value, float) and math.isnan(value):
        return ""
    return value


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _cell(v) for k, v in row.items()})
    return path


def _columns_rows(columns: list[str], power_unit: str) -> list[dict]:
    from spectHR.analysis.metric_info import metric_info

    rows = []
    for column in columns:
        info = metric_info(column)
        rows.append({"column": column, "label": info.label,
                     "unit": info.unit_for(power_unit), "family": info.family,
                     "decimals": info.decimals,
                     "requires": ",".join(sorted(c.value for c in info.requires)),
                     "description": info.description})
    return rows


def _power_unit(results: StudyResults) -> str:
    for r in results.ok:
        for spectrum in r.spectra.values():
            if spectrum.unit:
                return spectrum.unit.replace("/Hz", "").strip()
    return "mMI²"


def export_study(results: StudyResults, out_dir: str | Path) -> list[Path]:
    """Write every study table to *out_dir* (created); return the files written."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    written.append(_write_csv(out / "metrics_long.csv",
                              ["recording", "person", "session", "group", "epoch", "metric",
                               "value"], long_rows(results)))
    header, rows = wide_rows(results)
    written.append(_write_csv(out / "metrics_wide.csv", header, rows))
    written.append(_write_csv(out / "grand_averages.csv",
                              ["group", "session", "epoch", "metric", "n", "mean", "sd", "sem",
                               "median", "min", "max"], grand_averages(results)))

    spectra_rows = []
    for gs in grand_average_spectra(results):
        for f, m, s in zip(gs.freqs, gs.mean, gs.sem):
            spectra_rows.append({"group": gs.group, "session": gs.session, "epoch": gs.epoch,
                                 "frequency_hz": float(f), "mean": float(m), "sem": float(s),
                                 "n": gs.n, "unit": gs.unit, "method": gs.method})
    written.append(_write_csv(out / "grand_average_spectra.csv",
                              ["group", "session", "epoch", "frequency_hz", "mean", "sem", "n",
                               "unit", "method"], spectra_rows))

    written.append(_write_csv(out / "columns.csv",
                              ["column", "label", "unit", "family", "decimals", "requires",
                               "description"], _columns_rows(results.columns(),
                                                             _power_unit(results))))
    written.append(_write_csv(
        out / "recordings.csv",
        ["recording", "person", "session", "group", "included", "status", "source", "epochs",
         "error"],
        [{**asdict(r.entry), "recording": r.entry.file, "status": r.status, "source": r.source,
          "epochs": ";".join(r.epochs), "error": r.error} for r in results.recordings]
        + [{**asdict(e), "recording": e.file, "status": "excluded"}
           for e in results.design.entries if not e.included]))

    design = results.design
    (out / "design.json").write_text(json.dumps({
        "folder": str(design.folder),
        "recordings": [asdict(e) for e in design.entries],
        "epochs": results.epochs(),
        "summary": design.summary().as_dict(),
        "run_warnings": results.warnings(),
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    written.append(out / "design.json")

    (out / "provenance.json").write_text(json.dumps({
        **results.settings, "started": results.started, "finished": results.finished,
        "cancelled": results.cancelled,
        "recordings": {"included": len(design.included()), "analysed": len(results.ok),
                       "failed": sum(r.status == "failed" for r in results.recordings)},
    }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    written.append(out / "provenance.json")
    return written

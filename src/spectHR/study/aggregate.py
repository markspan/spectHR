# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Study tables and grand averages.

* :func:`long_rows`: one row per recording, epoch and metric, the shape R,
  JASP and pandas expect for mixed models.
* :func:`wide_rows`: one row per recording and epoch, one column per metric.
* :func:`grand_averages`: per design cell (group, session) and epoch, the mean,
  SD, SEM, median and range of every metric over **persons**.
* :func:`grand_average_spectra`: the same for the per-epoch spectra, on a
  common frequency grid.

A person's recordings in one cell (two runs of the same session) are averaged
first, so each person counts once: a grand average summarises people, not
files.  SDs here are sample SDs (divisor n - 1), the between-person spread a
statistics package reports; they are a different quantity from the
within-recording SDs of the metrics themselves.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from spectHR.study.run import StudyResults

__all__ = [
    "DESIGN_COLUMNS",
    "GrandSpectrum",
    "grand_average_spectra",
    "grand_averages",
    "long_rows",
    "wide_rows",
]

#: The design columns every row carries.
DESIGN_COLUMNS = ("recording", "person", "session", "group", "epoch")

#: Points on the common frequency grid of a grand-average spectrum.
_GRID_POINTS = 512


def long_rows(results: StudyResults) -> list[dict]:
    """One row per recording, epoch and metric."""
    rows = []
    for r in results.ok:
        e = r.entry
        for epoch in r.epochs:
            for column in r.columns:
                rows.append({"recording": e.file, "person": e.person, "session": e.session,
                             "group": e.group, "epoch": epoch, "metric": column,
                             "value": r.value(epoch, column)})
    return rows


def wide_rows(results: StudyResults) -> tuple[list[str], list[dict]]:
    """``(header, rows)``: one row per recording and epoch, one column per metric."""
    columns = results.columns()
    rows = []
    for r in results.ok:
        e = r.entry
        for epoch in r.epochs:
            row = {"recording": e.file, "person": e.person, "session": e.session,
                   "group": e.group, "epoch": epoch}
            row.update({c: r.value(epoch, c) for c in columns})
            rows.append(row)
    return [*DESIGN_COLUMNS, *columns], rows


def _per_person(results: StudyResults):
    """``{(group, session, epoch): {person: [RecordingResult, ...]}}``."""
    cells: dict[tuple[str, str, str], dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in results.ok:
        for epoch in r.epochs:
            cells[(r.entry.group, r.entry.session, epoch)][r.entry.person].append(r)
    return cells


def _cell_order(results: StudyResults):
    epochs = results.epochs()
    return lambda key: (key[0], key[1], epochs.index(key[2]) if key[2] in epochs else 0)


def grand_averages(results: StudyResults) -> list[dict]:
    """Per (group, session, epoch, metric): n persons, mean, SD, SEM, median, range."""
    columns = results.columns()
    cells = _per_person(results)
    rows = []
    for key in sorted(cells, key=_cell_order(results)):
        group, session, epoch = key
        persons = cells[key]
        for column in columns:
            per_person = np.array([np.nanmean([r.value(epoch, column) for r in recs])
                                   if any(np.isfinite(r.value(epoch, column)) for r in recs)
                                   else np.nan
                                   for recs in persons.values()], dtype=float)
            values = per_person[np.isfinite(per_person)]
            n = int(values.size)
            sd = float(values.std(ddof=1)) if n > 1 else float("nan")
            rows.append({
                "group": group, "session": session, "epoch": epoch, "metric": column,
                "n": n,
                "mean": float(values.mean()) if n else float("nan"),
                "sd": sd,
                "sem": sd / np.sqrt(n) if n > 1 else float("nan"),
                "median": float(np.median(values)) if n else float("nan"),
                "min": float(values.min()) if n else float("nan"),
                "max": float(values.max()) if n else float("nan"),
            })
    return rows


@dataclass(frozen=True)
class GrandSpectrum:
    """The grand-average spectrum of one design cell and epoch."""

    group: str
    session: str
    epoch: str
    freqs: np.ndarray
    mean: np.ndarray
    sem: np.ndarray
    n: int
    unit: str
    method: str


def grand_average_spectra(results: StudyResults) -> list[GrandSpectrum]:
    """Per (group, session, epoch): the spectra averaged over persons.

    Each person's spectrum (their recordings in the cell averaged first) is
    interpolated onto a common grid spanning the frequencies every member
    covers.  Spectra in a unit other than the cell's majority unit are left
    out rather than mixed.
    """
    out = []
    cells = _per_person(results)
    for key in sorted(cells, key=_cell_order(results)):
        group, session, epoch = key
        spectra = [[r.spectra[epoch] for r in recs if epoch in r.spectra]
                   for recs in cells[key].values()]
        averaged = _person_spectra([m for m in spectra if m])
        if averaged is None:
            continue
        grid, per_person, unit, method = averaged
        n = per_person.shape[0]
        sem = per_person.std(axis=0, ddof=1) / np.sqrt(n) if n > 1 else np.full(grid.size, np.nan)
        out.append(GrandSpectrum(group, session, epoch, grid, per_person.mean(axis=0), sem, n,
                                 unit, method))
    return out


def _person_spectra(persons: list[list]):
    """``(grid, per-person power, unit, method)`` for one cell, or ``None``.

    *persons* holds each person's spectra (one per recording).  Only spectra
    in the majority unit are used; each person's are averaged on the grid
    spanning the frequencies every spectrum covers.
    """
    if not persons:
        return None
    units = [s.unit for spectra in persons for s in spectra]
    unit = max(set(units), key=units.count)
    persons = [kept for spectra in persons if (kept := [s for s in spectra if s.unit == unit])]
    lo = max(float(s.freqs.min()) for spectra in persons for s in spectra)
    hi = min(float(s.freqs.max()) for spectra in persons for s in spectra)
    if not hi > lo:
        return None
    grid = np.linspace(lo, hi, _GRID_POINTS)
    per_person = np.array([np.mean([np.interp(grid, s.freqs, s.power) for s in spectra], axis=0)
                           for spectra in persons])
    return grid, per_person, unit, persons[0][0].method

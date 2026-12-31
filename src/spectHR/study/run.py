# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Analyse every included recording of a study with one set of settings.

Each recording is loaded the way the interface opens it: the researcher's edited
session when one is cached (corrected beats, edited epochs), otherwise the raw
file through the full preprocessing pipeline.  Its metrics table and, per
epoch, its spectrum are kept for the grand averages.  A recording that fails
is reported, never allowed to stop the study.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from spectHR._version import __version__
from spectHR.quality import QualityReport, quality_report
from spectHR.session import AnalysisConfig
from spectHR.study.design import RecordingEntry, StudyDesign

__all__ = ["RecordingResult", "Spectrum", "StudyResults", "run_study"]


@dataclass(frozen=True)
class Spectrum:
    """One epoch's spectrum, as the PSD dock shows it."""

    freqs: np.ndarray
    power: np.ndarray
    unit: str
    method: str


@dataclass
class RecordingResult:
    """What became of one recording.

    ``status`` is ``"ok"``, ``"no epochs"`` (loaded, but no active epoch or no
    beats) or ``"failed"`` (``error`` says why); ``source`` is ``"edited"``
    when the researcher's cached session was used, else ``"raw"``.
    """

    entry: RecordingEntry
    status: str
    source: str = ""
    error: str = ""
    epochs: tuple[str, ...] = ()
    #: Start time (s) of each epoch, parallel to ``epochs``.
    starts: tuple[float, ...] = ()
    columns: tuple[str, ...] = ()
    values: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    spectra: dict[str, Spectrum] = field(default_factory=dict)
    #: The recording's data-quality report (:mod:`spectHR.quality`).
    quality: QualityReport | None = None

    def value(self, epoch: str, column: str) -> float:
        """The value of *column* in *epoch* (NaN when absent)."""
        if epoch not in self.epochs or column not in self.columns:
            return float("nan")
        return float(self.values[self.epochs.index(epoch), self.columns.index(column)])


@dataclass
class StudyResults:
    """Everything one study run produced."""

    design: StudyDesign
    recordings: list[RecordingResult]
    settings: dict
    started: str
    finished: str = ""
    cancelled: bool = False

    @property
    def ok(self) -> list[RecordingResult]:
        """The recordings that produced metrics."""
        return [r for r in self.recordings if r.status == "ok"]

    def epochs(self) -> list[str]:
        """Every epoch label, ordered by where it falls in the recordings.

        Sorted by the median start time over the recordings that have the
        epoch, so the within-subjects factor reads in recording order
        ("baseline, task, recovery") whatever order each file stores its epochs
        in; ties keep the order of first appearance.
        """
        first_seen = list(dict.fromkeys(e for r in self.ok for e in r.epochs))
        starts: dict[str, list[float]] = {e: [] for e in first_seen}
        for r in self.ok:
            for epoch, start in zip(r.epochs, r.starts):
                starts[epoch].append(start)
        def key(epoch: str):
            values = starts[epoch]
            return (float(np.median(values)) if values else float("inf"),
                    first_seen.index(epoch))
        return sorted(first_seen, key=key)

    def warnings(self) -> list[str]:
        """Things the run found that a reader of the grand averages must know."""
        out = [f"{r.entry.file}: failed ({r.error})" for r in self.recordings
               if r.status == "failed"]
        out += [f"{r.entry.file}: no active epochs or no beats" for r in self.recordings
                if r.status == "no epochs"]
        n = len(self.ok)
        for epoch in self.epochs():
            k = sum(epoch in r.epochs for r in self.ok)
            if k < n:
                out.append(f"Epoch '{epoch}' is in {k} of {n} recordings; its grand "
                           "average covers only those.")
        if self.cancelled:
            out.append("The run was cancelled; not every included recording was analysed.")
        return out

    def columns(self) -> list[str]:
        """Every metric column, in the Results table's presentation order."""
        from spectHR.analysis.metric_info import presentation_key

        seen = list(dict.fromkeys(c for r in self.ok for c in r.columns))
        return sorted(seen, key=lambda c: presentation_key(c, seen.index(c)))


ProgressCallback = Callable[[int, int, str], None]


def _spectra(table) -> dict[str, Spectrum]:
    """Each epoch's cached band-power spectrum, when one was computed."""
    out: dict[str, Spectrum] = {}
    for label, ctx in (table.contexts or {}).items():
        psd = getattr(ctx, "psd", None)
        if psd is None or getattr(psd, "freqs", None) is None or len(psd.freqs) == 0:
            continue
        out[str(label)] = Spectrum(np.asarray(psd.freqs, dtype=float),
                                   np.asarray(psd.power, dtype=float),
                                   str(getattr(psd, "unit", "")), str(getattr(psd, "method", "")))
    return out


def _analyse(design: StudyDesign, entry: RecordingEntry, workspace, cache_dir) -> RecordingResult:
    from spectHR.dataset import cache_path, load_recording

    path = design.path_of(entry)
    edited = cache_dir is not None and cache_path(cache_dir, path).is_file()
    try:
        session = load_recording(path, workspace, cache_dir=cache_dir,
                                 signals=entry.selection)
        table = session.epochs_table(AnalysisConfig.from_workspace(_as_dict(workspace)))
    except Exception as exc:   # noqa: BLE001, one recording must not stop the study
        return RecordingResult(entry, "failed", "edited" if edited else "raw",
                               f"{type(exc).__name__}: {exc}")
    source = "edited" if edited else "raw"
    if not len(table.labels) or not table.columns:
        return RecordingResult(entry, "no epochs", source)
    labels = tuple(str(label) for label in table.labels)
    return RecordingResult(
        entry, "ok", source,
        epochs=labels,
        starts=tuple(float(session.epochs[label].start) if label in session.epochs
                     else float("nan") for label in labels),
        columns=tuple(table.columns),
        values=np.asarray(table.values, dtype=float),
        spectra=_spectra(table),
        quality=quality_report(session, workspace),
    )


def _as_dict(workspace) -> dict | None:
    if workspace is None or isinstance(workspace, dict):
        return workspace
    to_dict = getattr(workspace, "to_dict", None)
    return to_dict() if callable(to_dict) else None


def run_study(design: StudyDesign, workspace=None, *, cache_dir: str | Path | None = None,
              progress: ProgressCallback | None = None,
              cancelled: Callable[[], bool] | None = None) -> StudyResults:
    """Analyse every included recording of *design*.

    Parameters
    ----------
    workspace
        The analysis settings: a workspace ``dict``, a
        :class:`~spectHR.config.WorkspaceView` or ``None`` (defaults).  One
        set of settings for every recording, so the study is consistent.
    cache_dir
        Where the interface keeps edited sessions; with it, a recording's
        edited version is used when it exists.
    progress
        ``progress(i, n, file)`` before each recording.
    cancelled
        Polled before each recording; when it returns True the run stops and
        the results so far are returned, marked cancelled.
    """

    settings = _as_dict(workspace) or {}
    results = StudyResults(design=design, recordings=[],
                           settings={"spectHR_version": __version__, "workspace": settings},
                           started=_now())
    todo = design.included()
    for i, entry in enumerate(todo):
        if cancelled is not None and cancelled():
            results.cancelled = True
            break
        if progress is not None:
            progress(i, len(todo), entry.file)
        results.recordings.append(_analyse(design, entry, workspace, cache_dir))
    if progress is not None and not results.cancelled:
        progress(len(todo), len(todo), "")
    results.finished = _now()
    return results


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")

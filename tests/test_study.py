# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The headless study: design file, run, grand averages and export."""
from __future__ import annotations

import csv
import json
import pickle
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from spectHR.dataset import cache_path, load_recording
from spectHR.dataset.loaders import readable_files
from spectHR.study import (
    DESIGN_FILE,
    RecordingEntry,
    RecordingResult,
    Spectrum,
    StudyDesign,
    StudyResults,
    export_study,
    grand_average_spectra,
    grand_averages,
    run_study,
)

DATA = Path(__file__).resolve().parents[1] / "ExampleData" / "data"
CARSPAN = json.loads((Path(__file__).resolve().parents[1] / "presets" / "carspan.json")
                     .read_text(encoding="utf-8"))


@pytest.fixture
def study(tmp_path) -> Path:
    """A study folder with three CARSPAN recordings (EVT + NFF pairs)."""
    for stem in ("GR4T01", "GR4T02", "GR4T03"):
        for ext in (".evt", ".nff"):
            shutil.copy(DATA / f"{stem}{ext}", tmp_path / f"{stem}{ext}")
    return tmp_path


# --- the folder and the design file ------------------------------------------

def test_readable_files_hide_a_companion_nff(study):
    names = [p.name for p in readable_files(study)]
    assert names == ["GR4T01.evt", "GR4T02.evt", "GR4T03.evt"]
    (study / "GR4T01.evt").unlink()                 # an .nff on its own is listed
    assert "GR4T01.nff" in [p.name for p in readable_files(study)]


def test_new_recordings_get_the_defaults(study):
    design = StudyDesign.load(study)
    entry = design.entry("GR4T01.evt")
    assert (entry.person, entry.session, entry.group, entry.included) == ("GR4T01", "", "", True)


def test_design_round_trips_and_reports_missing_files(study):
    design = StudyDesign.load(study)
    design.entry("GR4T02.evt").group = "control"
    design.entry("GR4T03.evt").included = False
    design.save()
    assert (study / DESIGN_FILE).is_file()
    (study / "GR4T01.evt").unlink()
    (study / "GR4T01.nff").unlink()
    again = StudyDesign.load(study)
    assert again.entry("GR4T02.evt").group == "control"
    assert not again.entry("GR4T03.evt").included
    assert again.missing == ("GR4T01.evt",)
    assert any("no longer in the folder" in w for w in again.summary().warnings)


def test_summary_warns_about_the_design():
    design = StudyDesign(folder=Path("."), entries=[
        RecordingEntry("a.edf", person="P1", group="A"),
        RecordingEntry("b.edf", person="P1", group="B"),          # P1 in two groups
        RecordingEntry("c.edf", person="P2", group="A", session="1"),
        RecordingEntry("d.edf", person="P2", group="A", session="1"),  # twice in a session
        RecordingEntry("e.edf", included=False),
    ])
    s = design.summary()
    assert (s.n_recordings, s.n_included, s.n_persons) == (5, 4, 2)
    assert s.groups == ("A", "B") and s.sessions == ("1",)
    text = " ".join(s.warnings)
    assert "more than one group" in text and "2 recordings in session 1" in text


def test_a_blank_group_never_excludes():
    design = StudyDesign(folder=Path("."), entries=[RecordingEntry("a.edf")])
    assert design.included() == design.entries


# --- running a study -----------------------------------------------------------

def test_run_analyses_every_included_recording(study):
    design = StudyDesign.load(study)
    design.entry("GR4T03.evt").included = False
    seen = []
    results = run_study(design, CARSPAN, progress=lambda i, n, f: seen.append((i, n, f)))
    assert [r.entry.file for r in results.recordings] == ["GR4T01.evt", "GR4T02.evt"]
    assert all(r.status == "ok" and r.source == "raw" for r in results.recordings)
    assert seen[0] == (0, 2, "GR4T01.evt") and seen[-1] == (2, 2, "")
    assert "rmssd" in results.columns() and results.epochs()
    assert results.columns().index("mean") < results.columns().index("rmssd")   # presentation


def test_the_edited_session_is_used_when_cached(study, tmp_path_factory):
    cache = tmp_path_factory.mktemp("cache")
    edited = load_recording(study / "GR4T01.evt", CARSPAN)
    first = next(iter(edited.epochs))
    edited = replace(edited, epochs={first: edited.epochs[first]})   # the researcher's edit
    cache_path(cache, study / "GR4T01.evt").write_bytes(pickle.dumps(edited))
    design = StudyDesign.load(study)
    for e in design.entries[1:]:
        e.included = False
    result = run_study(design, CARSPAN, cache_dir=cache).recordings[0]
    assert result.source == "edited"
    assert result.epochs == (first,)


def test_a_failing_recording_does_not_stop_the_study(study):
    (study / "broken.edf").write_bytes(b"not an EDF file")
    results = run_study(StudyDesign.load(study), CARSPAN)
    broken = next(r for r in results.recordings if r.entry.file == "broken.edf")
    assert broken.status == "failed" and broken.error
    assert len(results.ok) == 3
    assert any("broken.edf: failed" in w for w in results.warnings())


def test_cancel_stops_before_the_next_recording(study):
    calls = iter([False, True, True, True])
    results = run_study(StudyDesign.load(study), CARSPAN, cancelled=lambda: next(calls))
    assert results.cancelled and len(results.recordings) == 1


# --- grand averages on known numbers --------------------------------------------

def _result(file, person, group, session, values, spectrum=None):
    entry = RecordingEntry(file, person=person, group=group, session=session)
    return RecordingResult(entry, "ok", "raw", epochs=("rest", "task"), starts=(0.0, 60.0),
                           columns=("rmssd",), values=np.array(values, dtype=float).reshape(2, 1),
                           spectra=spectrum or {})


def _results(recordings) -> StudyResults:
    design = StudyDesign(folder=Path("."), entries=[r.entry for r in recordings])
    return StudyResults(design=design, recordings=recordings, settings={}, started="")


def test_grand_averages_count_each_person_once():
    results = _results([
        _result("a1", "P1", "A", "", [10, 20]),
        _result("a2", "P1", "A", "", [30, 40]),     # P1 twice: averaged first (20, 30)
        _result("b", "P2", "A", "", [40, 50]),
        _result("c", "P3", "B", "", [7, np.nan]),
    ])
    rows = {(r["group"], r["epoch"]): r for r in grand_averages(results)}
    rest_a = rows[("A", "rest")]
    assert rest_a["n"] == 2 and rest_a["mean"] == pytest.approx(30.0)
    assert rest_a["sd"] == pytest.approx(np.std([20, 40], ddof=1))
    assert rest_a["sem"] == pytest.approx(rest_a["sd"] / np.sqrt(2))
    assert rows[("B", "rest")]["n"] == 1 and np.isnan(rows[("B", "rest")]["sd"])
    assert rows[("B", "task")]["n"] == 0


def test_grand_average_spectra_share_a_grid():
    f1, f2 = np.linspace(0.0, 0.5, 51), np.linspace(0.01, 0.4, 40)
    s1 = {"rest": Spectrum(f1, np.ones_like(f1), "ms²/Hz", "welch")}
    s2 = {"rest": Spectrum(f2, 3 * np.ones_like(f2), "ms²/Hz", "welch")}
    results = _results([_result("a", "P1", "", "", [1, 2], s1),
                        _result("b", "P2", "", "", [1, 2], s2)])
    (gs,) = grand_average_spectra(results)
    assert gs.freqs[0] == pytest.approx(0.01) and gs.freqs[-1] == pytest.approx(0.4)
    assert np.allclose(gs.mean, 2.0) and gs.n == 2 and gs.unit == "ms²/Hz"


def test_epochs_are_ordered_by_start_time():
    late_first = _result("a", "P1", "", "", [1, 2])
    late_first.epochs, late_first.starts = ("task", "rest"), (60.0, 0.0)
    assert _results([late_first]).epochs() == ["rest", "task"]


# --- export ----------------------------------------------------------------------

def test_export_writes_every_table(study, tmp_path_factory):
    design = StudyDesign.load(study)
    design.entry("GR4T03.evt").included = False
    out = tmp_path_factory.mktemp("export")
    written = {p.name for p in export_study(run_study(design, CARSPAN), out)}
    assert written == {"metrics_long.csv", "metrics_wide.csv", "grand_averages.csv",
                       "grand_average_spectra.csv", "columns.csv", "recordings.csv",
                       "design.json", "provenance.json"}
    with open(out / "recordings.csv", encoding="utf-8") as fh:
        status = {r["recording"]: r["status"] for r in csv.DictReader(fh)}
    assert status == {"GR4T01.evt": "ok", "GR4T02.evt": "ok", "GR4T03.evt": "excluded"}
    with open(out / "columns.csv", encoding="utf-8") as fh:
        labels = {r["column"]: r["label"] for r in csv.DictReader(fh)}
    assert labels["rmssd"] == "RMSSD"
    provenance = json.loads((out / "provenance.json").read_text(encoding="utf-8"))
    assert provenance["spectHR_version"] and provenance["recordings"]["analysed"] == 2

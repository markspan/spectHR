# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The researcher's R-peak edits, recorded on the beat series, and the
data-quality report built on them (spectHR.quality)."""
from __future__ import annotations

import pickle

import numpy as np
import pytest

from spectHR.quality import CHECK, GOOD, POOR, quality_report, quality_rows
from spectHR.session import Epoch, Events, Samples, Session


def _beats(n: int = 20) -> Events:
    return Events(np.arange(float(n)), np.full(n, "N", dtype=object))


def _session(beats: Events, samples: dict | None = None) -> Session:
    return Session(name="x", events={"hrv": beats}, samples=samples or {},
                   epochs={"first": Epoch("first", 0.0, 9.5, True),
                           "second": Epoch("second", 9.5, 19.0, True)})


def _epochs(beats: Events, **kwargs) -> dict:
    report = quality_report(_session(beats, **kwargs))
    return {q.label: q for q in report.epochs}


def test_unedited_beats_record_nothing():
    beats = _beats()
    assert beats.edits is None and beats.deleted is None
    assert beats.edit_counts() == {"added": 0, "moved": 0, "deleted": 0}


def test_edits_are_recorded_and_cancel_sensibly():
    beats = (_beats().added(2.5)          # added
             .moved(5.0, 5.2)             # moved
             .removed(7.0)                # deleted
             .added(8.5).moved(8.5, 8.6)  # added then moved: still one addition
             .added(12.5).removed(12.5))  # added then deleted: no trace
    assert beats.edit_counts() == {"added": 2, "moved": 1, "deleted": 1}


def test_edits_follow_the_beats_through_every_operation():
    beats = _beats().added(2.5).moved(5.0, 5.2).removed(7.0)
    counts = beats.edit_counts()
    assert beats.with_labels(beats.labels).edit_counts() == counts
    assert beats.reclassified().edit_counts() == counts
    assert pickle.loads(pickle.dumps(beats)).edit_counts() == counts
    assert beats.window(0.0, 4.0).edit_counts() == {"added": 1, "moved": 0, "deleted": 0}
    assert beats.window(6.0, 8.0).edit_counts() == {"added": 0, "moved": 0, "deleted": 1}


def test_re_detecting_a_window_discards_its_edits():
    beats = _beats().added(2.5).moved(5.0, 5.2).removed(7.0)
    fresh = Events(np.array([4.4, 5.4]), np.array(["N", "N"], dtype=object))
    assert beats.replace_window(4.0, 6.0, fresh).edit_counts() == {
        "added": 1, "moved": 0, "deleted": 1}


def test_a_session_saved_before_edits_were_recorded_reads_as_unedited():
    old = object.__new__(Events)
    old.__dict__.update({"times": np.arange(5.0), "labels": np.full(5, "N", dtype=object)})
    assert old.edits is None and old.edit_counts()["added"] == 0


def test_edits_per_epoch():
    beats = _beats().added(2.5).moved(5.0, 5.2).removed(14.0)
    epochs = _epochs(beats)
    first, second = epochs["first"], epochs["second"]
    assert (first.added, first.moved, first.deleted, first.edited) == (1, 1, 0, 2)
    assert (second.deleted, second.edited) == (1, 1)


def test_intervals_per_label_and_the_valid_flagged_excluded_split():
    labels = np.array(["N", "S", "L", "N", "SL", "SNS", "N", "TL", "N", "T",
                       "N", "N", "N", "N", "N", "N", "N", "N", "N", "N"], dtype=object)
    first = _epochs(Events(np.arange(20.0), labels))["first"]     # beats 0..9, intervals 0..8
    assert first.labels == {"N": 4, "S": 1, "L": 1, "SL": 1, "SNS": 1, "T": 0, "TL": 1}
    assert (first.intervals, first.valid, first.flagged, first.excluded) == (9, 8, 4, 1)
    assert first.flagged_share == 5 / 9


def test_status_and_its_reasons():
    clean = _epochs(Events(np.arange(0.0, 400.0, 0.8), np.full(500, "N", dtype=object)))
    assert clean["first"].status == CHECK                          # 9.5 s: too short
    assert any("LF power" in r for r in clean["first"].reasons)
    long_session = Session(
        name="y", events={"hrv": Events(np.arange(0.0, 400.0, 0.8), np.full(500, "N", object))},
        epochs={"long": Epoch("long", 0.0, 300.0, True)})
    assert quality_report(long_session).epochs[0].status == GOOD
    def one_epoch(times, labels):
        session = Session(name="s", events={"hrv": Events(times, labels)},
                          epochs={"e": Epoch("e", 0.0, 300.0, True)})
        return quality_report(session).epochs[0]

    flagged = np.full(500, "N", dtype=object)
    flagged[:100:2] = "S"                                          # 50 of the first 375
    assert one_epoch(np.arange(0.0, 400.0, 0.8), flagged).status == CHECK
    gap = np.delete(np.arange(0.0, 400.0, 0.8), range(100, 106))  # 5.6 s without a beat
    epoch = one_epoch(gap, np.full(gap.size, "N", dtype=object))
    assert epoch.status == CHECK and "gap" in epoch.reasons[0]
    assert _epochs(Events(np.array([1.0]), np.array(["N"], dtype=object)))["first"].status == POOR


def test_channels_and_their_missing_samples():
    t = np.arange(0.0, 20.0, 0.01)
    ecg = np.sin(t)
    ecg[500:520] = np.nan
    report = quality_report(_session(_beats(), {"ecg": Samples(t, ecg, "ecg")}))
    (channel,) = report.channels
    assert channel.role == "ecg" and channel.gaps == 1
    assert channel.missing_share == pytest.approx(20 / t.size)
    assert report.epochs[0].ecg_missing_share > 0 and report.epochs[1].ecg_missing_share == 0


def test_rows_for_the_csv():
    rows = quality_rows(quality_report(_session(_beats().added(2.5))))
    assert [r["epoch"] for r in rows] == ["whole recording", "first", "second"]
    assert rows[1]["beats_added"] == 1 and "intervals_SNS" in rows[1]


def test_the_r_peak_editor_records_its_edits():
    from spectICL.widgets.prep.rtop_controller import RTopController

    session = _session(_beats())
    controller = RTopController(session)
    controller.add(3.5)
    controller.move(6.0, 6.1)
    controller.delete(12.0)
    assert session.events["hrv"].edit_counts() == {"added": 1, "moved": 1, "deleted": 1}


def test_the_counts_are_not_results_table_metrics():
    from spectHR.analysis.registry import metric_specs

    assert not any(name.startswith(("beats_", "intervals_")) for name in metric_specs())

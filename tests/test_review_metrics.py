# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The researcher's R-peak edits, recorded on the beat series, and the Beat
review metrics: edits per epoch and intervals per classification label."""
from __future__ import annotations

import pickle

import numpy as np
import pytest

from spectHR.session import AnalysisConfig, Epoch, Events, Session


def _beats(n: int = 20) -> Events:
    return Events(np.arange(float(n)), np.full(n, "N", dtype=object))


def _session(beats: Events) -> Session:
    return Session(name="x", events={"hrv": beats},
                   epochs={"first": Epoch("first", 0.0, 9.5, True),
                           "second": Epoch("second", 9.5, 19.0, True)})


def _row(beats: Events) -> dict[str, dict[str, float]]:
    t = _session(beats).epochs_table(AnalysisConfig())
    v = np.asarray(t.values)
    return {label: {c: v[i, t.columns.index(c)] for c in t.columns}
            for i, label in enumerate(t.labels)}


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


def test_edit_metrics_per_epoch():
    beats = _beats().added(2.5).moved(5.0, 5.2).removed(14.0)
    rows = _row(beats)
    assert (rows["first"]["beats_added"], rows["first"]["beats_moved"],
            rows["first"]["beats_deleted"], rows["first"]["beats_edited"]) == (1, 1, 0, 2)
    assert (rows["second"]["beats_deleted"], rows["second"]["beats_edited"]) == (1, 1)


def test_interval_counts_per_label_add_up_to_the_valid_intervals():
    labels = np.array(["N", "S", "L", "N", "SL", "SNS", "N", "TL", "N", "T",
                       "N", "N", "N", "N", "N", "N", "N", "N", "N", "N"], dtype=object)
    rows = _row(Events(np.arange(20.0), labels))
    first = rows["first"]                      # beats 0..9, intervals 0..8
    assert {k: first[f"intervals_{k}"] for k in ("n", "s", "l", "sl", "sns", "tl", "t")} == {
        "n": 4, "s": 1, "l": 1, "sl": 1, "sns": 1, "tl": 1, "t": 0}
    valid = sum(first[f"intervals_{k}"] for k in ("n", "s", "l", "sl", "sns"))
    assert valid == first["count"]


def test_the_r_peak_editor_records_its_edits():
    from spectUI.widgets.prep.rtop_controller import RTopController

    session = _session(_beats())
    controller = RTopController(session)
    controller.add(3.5)
    controller.move(6.0, 6.1)
    controller.delete(12.0)
    assert session.events["hrv"].edit_counts() == {"added": 1, "moved": 1, "deleted": 1}


@pytest.mark.parametrize("metric", ["beats_added", "beats_moved", "beats_deleted",
                                    "beats_edited", "intervals_n", "intervals_tl"])
def test_the_metrics_are_declared_in_the_beat_review_family(metric):
    from spectHR.analysis.metric_info import metric_info

    assert metric_info(metric).family == "Beat review"

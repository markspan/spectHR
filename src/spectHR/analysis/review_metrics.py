# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""How much of an epoch's beat series the researcher corrected, and how the
classifier labelled its intervals.

These are not physiology but the record of the review behind the other
numbers, so a reader can see, per epoch, how much correction an analysis
needed and how many intervals were flagged.

Edits (:attr:`spectHR.session.Events.edits` / ``deleted``)
    ``beats_added``, ``beats_moved`` and ``beats_deleted`` count the
    researcher's corrections inside the epoch, ``beats_edited`` their total.
    A beat added and then moved counts once, as added; a beat added and then
    deleted not at all.  Re-detecting the beats of an epoch discards its
    corrections.  Beats saved before spectHR recorded edits count as
    unedited.

Labels (:func:`spectHR.signal.ibi_classification.classify_ibi`)
    ``intervals_*`` count the epoch's intervals per classification label:
    N (normal), S (short), L (long), SL (short-long), SNS
    (short-normal-short), T (degenerate) and TL (too long).  An interval
    belongs to the beat that opens it, so the epoch's last beat, whose
    interval leaves the epoch, is not counted.  T and TL intervals are
    excluded from every other metric; the others are flags for review.
"""
from __future__ import annotations

import numpy as np

from spectHR.analysis.registry import Family, epoch_metric


def _beats(series):
    """The epoch's beat series (the context's view, or the series itself)."""
    return getattr(series, "view", series)


def _edits(series, kind: str) -> float:
    return float(_beats(series).edit_counts()[kind])


def _intervals(series, label: str) -> float:
    labels = np.asarray(_beats(series).labels, dtype=object)[:-1]
    return float(np.sum(labels == label))


# --- the researcher's corrections ---------------------------------------------

@epoch_metric(label="Beats added", unit="", family=Family.REVIEW, decimals=0)
def beats_added(series) -> float:
    """R-peaks the researcher inserted in the epoch."""
    return _edits(series, "added")


@epoch_metric(label="Beats moved", unit="", family=Family.REVIEW, decimals=0)
def beats_moved(series) -> float:
    """Detected R-peaks the researcher moved in the epoch."""
    return _edits(series, "moved")


@epoch_metric(label="Beats deleted", unit="", family=Family.REVIEW, decimals=0)
def beats_deleted(series) -> float:
    """R-peaks the researcher removed from the epoch."""
    return _edits(series, "deleted")


@epoch_metric(label="Beats edited", unit="", family=Family.REVIEW, decimals=0)
def beats_edited(series) -> float:
    """All corrections in the epoch: added + moved + deleted."""
    return float(sum(_beats(series).edit_counts().values()))


# --- intervals per classification label -------------------------------------------

@epoch_metric(label="Normal intervals (N)", unit="", family=Family.REVIEW, decimals=0)
def intervals_n(series) -> float:
    """Intervals the classifier labelled N (normal)."""
    return _intervals(series, "N")


@epoch_metric(label="Short intervals (S)", unit="", family=Family.REVIEW, decimals=0)
def intervals_s(series) -> float:
    """Intervals below the rolling lower threshold (S)."""
    return _intervals(series, "S")


@epoch_metric(label="Long intervals (L)", unit="", family=Family.REVIEW, decimals=0)
def intervals_l(series) -> float:
    """Intervals above the rolling upper threshold (L)."""
    return _intervals(series, "L")


@epoch_metric(label="Short-long pairs (SL)", unit="", family=Family.REVIEW, decimals=0)
def intervals_sl(series) -> float:
    """Short-then-long patterns, the likely ectopic beats (SL)."""
    return _intervals(series, "SL")


@epoch_metric(label="Short-normal-short (SNS)", unit="", family=Family.REVIEW, decimals=0)
def intervals_sns(series) -> float:
    """Short-normal-short patterns, the likely compensatory pauses (SNS)."""
    return _intervals(series, "SNS")


@epoch_metric(label="Degenerate intervals (T)", unit="", family=Family.REVIEW, decimals=0)
def intervals_t(series) -> float:
    """Degenerate intervals, zero, negative or undefined (T); excluded from metrics."""
    return _intervals(series, "T")


@epoch_metric(label="Too-long intervals (TL)", unit="", family=Family.REVIEW, decimals=0)
def intervals_tl(series) -> float:
    """Intervals over the maximum (TL, 2.5 s by default); excluded from metrics."""
    return _intervals(series, "TL")

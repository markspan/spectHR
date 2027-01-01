# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Build the data-quality report of a session (:func:`quality_report`).

Per epoch, and for the whole recording:

* **Intervals per classification label** (:func:`spectHR.signal.ibi_classification.classify_ibi`):
  N (normal), S (short), L (long), SL (short-long), SNS (short-normal-short),
  T (degenerate) and TL (too long).  An interval belongs to the beat that
  opens it, so an epoch's last beat, whose interval leaves the epoch, is not
  counted.  N, S, L, SL and SNS are the *valid* intervals every metric uses;
  S, L, SL and SNS of them are *flagged* for review; T and TL are *excluded*
  from every metric.
* **The researcher's corrections** (:attr:`spectHR.session.Events.edits`):
  beats added, moved and deleted.  A beat added and then moved counts once,
  as added; one added and then deleted not at all; re-detecting an epoch's
  beats discards its corrections; beats saved before spectHR recorded edits
  count as unedited.
* **Gaps**: the longest interval, and the share of the ECG missing (NaN).

The **status** is a reading aid, not a standard: it says where to look
first.  An epoch is *poor* when more than :data:`POOR_SHARE` of its
intervals are flagged or excluded, or it has fewer than two; *check* when
more than :data:`CHECK_SHARE` are, when it contains a gap over
:data:`MAX_GAP_S`, when more than :data:`MAX_MISSING` of its ECG is missing,
or when it is shorter than :data:`MIN_SPECTRAL_S` (the Task Force's minimum
for LF power); *good* otherwise.  Every status comes with its reasons.
"""
from __future__ import annotations

import datetime
from dataclasses import dataclass, field

import numpy as np

from spectHR._version import __version__
from spectHR.config import WorkspaceView
from spectHR.dataset.preprocessing import resolve_bp, resolve_ecg, resolve_icg, resolve_resp
from spectHR.session import Events, Samples, Session
from spectHR.signal.ibi_classification import MIN_SD_SHARE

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

#: Classification labels, in reading order, with their meaning.
LABELS: dict[str, str] = {
    "N": "normal",
    "S": "short",
    "L": "long",
    "SL": "short-long (likely ectopic)",
    "SNS": "short-normal-short (likely compensatory pause)",
    "T": "degenerate (excluded)",
    "TL": "too long (excluded)",
}
_VALID = ("N", "S", "L", "SL", "SNS")
_FLAGGED = ("S", "L", "SL", "SNS")
_EXCLUDED = ("T", "TL")

GOOD, CHECK, POOR = "good", "check", "poor"

#: More than this share of the intervals flagged or excluded: check the epoch.
CHECK_SHARE = 0.05
#: More than this share: the epoch is poor.
POOR_SHARE = 0.20
#: A stretch without a beat longer than this (s) is a gap, not a heartbeat.
MAX_GAP_S = 3.0
#: More than this share of the ECG missing in an epoch: check it.
MAX_MISSING = 0.01
#: Shorter epochs give unreliable LF power (Task Force 1996: at least 2 min).
MIN_SPECTRAL_S = 120.0


@dataclass(frozen=True)
class ChannelQuality:
    """One signal role and the recorded channel behind it."""

    role: str
    channel: str
    sampling_hz: float
    duration_s: float
    missing_share: float
    gaps: int


@dataclass(frozen=True)
class EpochQuality:
    """The quality of one epoch's beat series (or of the whole recording)."""

    label: str
    start: float
    end: float
    beats: int
    labels: dict[str, int]
    added: int
    moved: int
    deleted: int
    longest_interval_s: float
    ecg_missing_share: float
    status: str
    reasons: tuple[str, ...]

    @property
    def duration_s(self) -> float:
        return self.end - self.start

    @property
    def intervals(self) -> int:
        return int(sum(self.labels.values()))

    @property
    def valid(self) -> int:
        return int(sum(self.labels[k] for k in _VALID))

    @property
    def flagged(self) -> int:
        return int(sum(self.labels[k] for k in _FLAGGED))

    @property
    def excluded(self) -> int:
        return int(sum(self.labels[k] for k in _EXCLUDED))

    @property
    def edited(self) -> int:
        return self.added + self.moved + self.deleted

    @property
    def flagged_share(self) -> float:
        """Share of the intervals flagged or excluded (NaN without intervals)."""
        return (self.flagged + self.excluded) / self.intervals if self.intervals else np.nan

    @property
    def edited_share(self) -> float:
        """Corrections per beat (NaN without beats)."""
        return self.edited / self.beats if self.beats else np.nan


@dataclass(frozen=True)
class QualityReport:
    """Everything the data-quality report shows for one recording."""

    recording: str
    created: str
    version: str
    duration_s: float
    beats_source: str
    channels: tuple[ChannelQuality, ...]
    settings: dict[str, str]
    whole: EpochQuality
    epochs: tuple[EpochQuality, ...]
    notes: tuple[str, ...] = field(default=())

    @property
    def status(self) -> str:
        """The worst status of the active epochs (of the recording without any)."""
        statuses = [e.status for e in self.epochs] or [self.whole.status]
        return max(statuses, key=(GOOD, CHECK, POOR).index)


def _missing(samples: Samples | None, start: float = -np.inf, end: float = np.inf):
    """``(share missing, number of gaps)`` of *samples* within ``[start, end]``."""
    if samples is None:
        return np.nan, 0
    i, j = np.searchsorted(samples.times, [start, end], side="left")
    values = np.asarray(samples.values[i:j], dtype=float)
    if values.size == 0:
        return np.nan, 0
    missing = ~np.isfinite(values)
    gaps = int(np.sum(np.diff(np.concatenate([[0], missing.astype(np.int8), [0]])) == 1))
    return float(missing.mean()), gaps


def _status(q: dict) -> tuple[str, tuple[str, ...]]:
    """The status of an epoch and the reasons for it (see the module docstring)."""
    intervals = q["intervals"]
    if intervals < 2:
        return POOR, ("fewer than two intervals",)
    share = (q["flagged"] + q["excluded"]) / intervals
    reasons: list[str] = []
    if share > CHECK_SHARE:
        reasons.append(f"{100 * share:.1f} % of the intervals flagged or excluded")
    if q["longest"] > MAX_GAP_S:
        reasons.append(f"a gap of {q['longest']:.1f} s without a beat")
    if np.isfinite(q["missing"]) and q["missing"] > MAX_MISSING:
        reasons.append(f"{100 * q['missing']:.1f} % of the ECG missing")
    if q["duration"] < MIN_SPECTRAL_S:
        reasons.append(f"shorter than {MIN_SPECTRAL_S:.0f} s: LF power is unreliable")
    if share > POOR_SHARE:
        return POOR, tuple(reasons)
    return (CHECK if reasons else GOOD), tuple(reasons)


def epoch_quality(beats: Events, label: str, start: float, end: float,
                  ecg: Samples | None = None) -> EpochQuality:
    """The quality of the beats in ``[start, end]`` (see the module docstring)."""
    view = beats.window(start, end)
    interval_labels = np.asarray(view.labels, dtype=object)[:-1]
    labels = {k: int(np.sum(interval_labels == k)) for k in LABELS}
    edits = view.edit_counts()
    longest = float(np.max(np.diff(view.times))) if view.times.size > 1 else np.nan
    missing, _gaps = _missing(ecg, start, end)
    status, reasons = _status({
        "intervals": int(sum(labels.values())),
        "flagged": sum(labels[k] for k in _FLAGGED),
        "excluded": sum(labels[k] for k in _EXCLUDED),
        "longest": longest if np.isfinite(longest) else 0.0,
        "missing": missing,
        "duration": end - start,
    })
    return EpochQuality(label=label, start=float(start), end=float(end),
                        beats=int(view.times.size), labels=labels,
                        added=edits["added"], moved=edits["moved"], deleted=edits["deleted"],
                        longest_interval_s=longest, ecg_missing_share=missing,
                        status=status, reasons=reasons)


def _channels(session: Session) -> tuple[ChannelQuality, ...]:
    out = []
    for role, resolve in (("ecg", resolve_ecg), ("resp", resolve_resp),
                          ("bp", resolve_bp), ("icg", resolve_icg)):
        samples = resolve(session)
        if samples is None or samples.times.size == 0:
            continue
        share, gaps = _missing(samples)
        out.append(ChannelQuality(
            role=role,
            channel=session.signal_map.get(role) or samples.name or role,
            sampling_hz=float(samples.srate) if samples.srate else np.nan,
            duration_s=float(samples.times[-1] - samples.times[0]),
            missing_share=share,
            gaps=gaps,
        ))
    return tuple(out)


def _settings(settings) -> dict[str, str]:
    """The settings a reader needs to judge the beats and the classification."""
    view = WorkspaceView.of(settings)
    cardio = view.cardio_params
    filter_text = (f"{cardio.ecg_filter_type} {cardio.ecg_filter_cutoff:g} Hz"
                   if cardio.ecg_filter_type else "none")
    return {
        "R-peak detection": "Pan & Tompkins QRS energy, R on the ECG maximum, sub-sample timing",
        "ECG prefilter": filter_text,
        "Refractory distance": f"{cardio.min_peak_distance_ms:g} ms",
        "Interval classification": (f"centred window of {cardio.window_length} beats, "
                                    f"tested interval left out, ±{cardio.n_std:g} SD "
                                    f"(SD at least {MIN_SD_SHARE:.0%} of the mean), "
                                    f"maximum {cardio.max_ibi_sec:g} s"),
        "SD divisor": "N − 1" if view.sd_ddof else "N",
    }


def quality_report(session: Session, settings=None) -> QualityReport:
    """The data-quality report of *session* under *settings* (a workspace view,
    a workspace dict or ``None`` for the defaults)."""
    beats = session.hrv if session.hrv is not None else Events(np.empty(0), np.empty(0, object))
    ecg = resolve_ecg(session)
    t = [float(s.times[-1]) for s in session.samples.values() if s.times.size]
    t0 = min((float(s.times[0]) for s in session.samples.values() if s.times.size),
             default=float(beats.times[0]) if beats.times.size else 0.0)
    t1 = max(t, default=float(beats.times[-1]) if beats.times.size else 0.0)
    whole = epoch_quality(beats, "whole recording", t0, t1, ecg)
    epochs = tuple(epoch_quality(beats, name, float(ep.start), float(ep.end), ecg)
                   for name, ep in session.epochs.items() if ep.active)
    notes = []
    if session.hrv is None:
        notes.append("The recording has no beats: nothing to review.")
    if beats.edits is None and beats.deleted is None:
        notes.append("No beat was corrected (or the corrections predate their recording).")
    source = session.signal_map.get("beats", "")
    settings_used = _settings(settings)
    if source == "file":   # the file's own beats: no detector, no prefilter was involved
        for key in ("R-peak detection", "ECG prefilter", "Refractory distance"):
            settings_used.pop(key)
    return QualityReport(
        recording=session.name,
        created=datetime.datetime.now().isoformat(timespec="seconds"),
        version=__version__,
        duration_s=t1 - t0,
        beats_source=("the file's own beats" if source == "file"
                      else f"detected from {source}" if source else "detected from the ECG"),
        channels=_channels(session),
        settings=settings_used,
        whole=whole,
        epochs=epochs,
        notes=tuple(notes),
    )


def quality_rows(report: QualityReport) -> list[dict]:
    """One row per epoch (and the whole recording first), for a CSV."""
    rows = []
    for q in (report.whole, *report.epochs):
        rows.append({
            "recording": report.recording, "epoch": q.label, "start_s": q.start,
            "end_s": q.end, "duration_s": q.duration_s, "beats": q.beats,
            "intervals": q.intervals, "valid": q.valid, "flagged": q.flagged,
            "excluded": q.excluded, **{f"intervals_{k}": v for k, v in q.labels.items()},
            "beats_added": q.added, "beats_moved": q.moved, "beats_deleted": q.deleted,
            "beats_edited": q.edited, "flagged_share": q.flagged_share,
            "longest_interval_s": q.longest_interval_s,
            "ecg_missing_share": q.ecg_missing_share,
            "status": q.status, "reasons": "; ".join(q.reasons),
        })
    return rows

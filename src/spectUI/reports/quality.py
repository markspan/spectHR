# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The data-quality report of the open recording, as a :class:`ReportDocument`.

Everything it states comes from :func:`spectHR.quality.quality_report`; this
module only lays it out and draws the two figures: the interval series with
its labels, corrections and epochs, and each epoch's share of flagged and
excluded intervals against the thresholds of the status.
"""
from __future__ import annotations

import matplotlib
import numpy as np
from matplotlib.figure import Figure

from spectHR.quality import LABELS, QualityReport
from spectHR.quality import report as rules
from spectHR.session import Session
from spectUI.reports.document import ReportDocument, chip, esc, fmt, png, table
from spectUI.theme import PALETTE, SIGNALS
from spectUI.theme.mpl_style import matplotlib_rc

__all__ = ["quality_document"]

_FLAG_LABELS = ("S", "L", "SL", "SNS", "T", "TL")


def quality_document(report: QualityReport, session: Session) -> ReportDocument:
    """The report for *session*, from its :class:`QualityReport`."""
    with matplotlib.rc_context(matplotlib_rc()):
        figures = {"tachogram.png": png(_tachogram(report, session)),
                   "flagged.png": png(_flagged_shares(report))}
    whole = report.whole
    body = [
        f"<h1>Data quality: {esc(report.recording)}</h1>",
        f'<p class="muted">spectHR {esc(report.version)} · {esc(report.created)} · '
        f"{fmt(report.duration_s / 60.0, 1)} min · beats {esc(report.beats_source)}</p>",
        f"<p>Overall: {chip(report.status)} &nbsp; the worst status of the active epochs.</p>",
        _summary(whole),
        "<h2>Epochs</h2>",
        _epochs_table(report),
        '<p><img src="flagged.png" width="900"></p>',
        "<h2>The interval series</h2>",
        '<p class="caption">Every interval, coloured by its classification label; corrected '
        "beats marked; active epochs shaded.</p>",
        '<p><img src="tachogram.png" width="900"></p>',
        "<h2>Intervals per label</h2>",
        _labels_table(report),
        "<h2>Channels</h2>",
        _channels_table(report),
        "<h2>Settings</h2>",
        table(["Setting", "Value"], [[esc(k), esc(v)] for k, v in report.settings.items()]),
        "<h2>How to read the status</h2>",
        _rules(),
    ]
    if report.notes:
        body.insert(5, "".join(f'<p class="note">&nbsp;{esc(n)}</p>' for n in report.notes))
    from spectHR.quality import quality_rows

    rows = quality_rows(report)
    return ReportDocument(
        title=f"Data quality: {report.recording}",
        body="\n".join(body),
        figures=figures,
        tables={"epochs": (list(rows[0]), rows)},
        stem=f"{report.recording}_quality",
    )


def _summary(whole) -> str:
    def share(count: int) -> str:
        return fmt(count / whole.intervals if whole.intervals else np.nan, 1, percent=True)

    return table(
        ["Beats", "Intervals", "Valid", "Flagged", "Excluded", "Corrections", "Longest interval"],
        [[fmt(whole.beats, 0), fmt(whole.intervals, 0),
          f"{fmt(whole.valid, 0)} ({share(whole.valid)})",
          f"{fmt(whole.flagged, 0)} ({share(whole.flagged)})",
          fmt(whole.excluded, 0),
          f"{whole.added} added, {whole.moved} moved, {whole.deleted} deleted",
          f"{fmt(whole.longest_interval_s, 2)} s"]],
        numeric=(0, 1, 2, 3, 4), caption="The whole recording")


def _epochs_table(report: QualityReport) -> str:
    rows = []
    for q in report.epochs:
        rows.append([
            f"<b>{esc(q.label)}</b>",
            f"{q.start:.0f}–{q.end:.0f}",
            fmt(q.beats, 0),
            fmt(q.flagged_share, 1, percent=True),
            f"{q.added} / {q.moved} / {q.deleted}",
            f"{fmt(q.longest_interval_s, 2)} s",
            fmt(q.ecg_missing_share, 1, percent=True),
            chip(q.status),
            esc("; ".join(q.reasons)) or '<span class="muted">–</span>',
        ])
    return table(["Epoch", "Span (s)", "Beats", "Flagged", "Edits +/~/−", "Longest",
                  "ECG gaps", "Status", "Why"], rows, numeric=(1, 2, 3, 4, 5, 6),
                 caption="Flagged: intervals flagged or excluded. Edits: beats added / "
                         "moved / deleted. Longest: the longest interval.")


def _labels_table(report: QualityReport) -> str:
    header = ["Epoch", *LABELS, "Valid"]
    rows = [[f"<b>{esc(q.label)}</b>", *(fmt(q.labels[k], 0) for k in LABELS), fmt(q.valid, 0)]
            for q in (report.whole, *report.epochs)]
    legend = " · ".join(f"<b>{esc(k)}</b> {esc(v)}" for k, v in LABELS.items())
    return (table(header, rows, numeric=tuple(range(1, len(header))))
            + f'<p class="caption">{legend}. Valid = N + S + L + SL + SNS, the intervals '
            "every metric uses; T and TL are excluded from all of them.</p>")


def _channels_table(report: QualityReport) -> str:
    rows = [[esc(c.role.upper()), esc(c.channel), f"{fmt(c.sampling_hz, 0)} Hz",
             f"{fmt(c.duration_s / 60.0, 1)} min", fmt(c.missing_share, 2, percent=True),
             fmt(c.gaps, 0)] for c in report.channels]
    if not rows:
        return '<p class="muted">No signal channels: the beats come from the file alone.</p>'
    return table(["Role", "Channel", "Sampling", "Duration", "Missing", "Gaps"], rows,
                 numeric=(2, 3, 4, 5))


def _rules() -> str:
    return (
        "<p>The status says where to look first; it is a reading aid, not a standard.</p><ul>"
        f"<li>{chip('poor')} more than {rules.POOR_SHARE:.0%} of the intervals flagged or "
        "excluded, or fewer than two intervals.</li>"
        f"<li>{chip('check')} more than {rules.CHECK_SHARE:.0%} flagged or excluded, a gap of "
        f"more than {rules.MAX_GAP_S:g} s without a beat, more than {rules.MAX_MISSING:.0%} of "
        f"the ECG missing, or an epoch shorter than {rules.MIN_SPECTRAL_S:.0f} s (too short "
        "for LF power, Task Force 1996).</li>"
        f"<li>{chip('good')} none of these.</li></ul>"
        "<p>Flagged intervals (S, L, SL, SNS) enter the metrics unless you correct the beats; "
        "excluded ones (T, TL) never do. Corrections are your additions, moves and deletions "
        "of R-peaks, recorded with the beats.</p>"
    )


# --- figures -----------------------------------------------------------------------

def _tachogram(report: QualityReport, session: Session) -> Figure:
    fig = Figure(figsize=(12.0, 3.4), layout="constrained")
    ax = fig.subplots()
    beats = session.hrv
    if beats is not None and beats.times.size > 1:
        t = beats.times[:-1]
        ibi = np.diff(beats.times) * 1000.0
        labels = np.asarray(beats.labels, dtype=object)[:-1]
        for label in LABELS:
            mask = labels == label
            if mask.any():
                ax.scatter(t[mask], ibi[mask], s=4 if label == "N" else 14,
                           color=SIGNALS.rr_class.get(label, SIGNALS.reference),
                           label=f"{label} ({int(mask.sum())})", zorder=3 if label != "N" else 2,
                           linewidths=0)
        marks = beats.edit_marks()[:-1]
        for kind, marker in (("added", "^"), ("moved", "D")):
            mask = marks == kind
            if mask.any():
                ax.scatter(t[mask], ibi[mask], s=34, marker=marker, facecolors="none",
                           edgecolors=SIGNALS.edge, linewidths=0.9, zorder=4,
                           label=f"{kind} ({int(mask.sum())})")
        deleted = beats.deleted_times()
        if deleted.size:   # a strip along the time axis: a deleted beat has no interval
            ax.scatter(deleted, np.full(deleted.size, 0.03), s=30, marker="x",
                       color=SIGNALS.edge, zorder=4, linewidths=0.9,
                       transform=ax.get_xaxis_transform(), label=f"deleted ({deleted.size})")
        # Robust to stray normal intervals, but every flagged or corrected one shows.
        shown = ibi[(labels != "N") | (marks != "")]
        low = min(np.nanpercentile(ibi, 0.5), np.nanmin(shown) if shown.size else np.inf)
        high = max(np.nanpercentile(ibi, 99.5), np.nanmax(shown) if shown.size else -np.inf)
        ax.set_ylim(max(0.0, low * 0.9), high * 1.15)
    span = max(report.duration_s, 1.0)
    for q in report.epochs:
        ax.axvspan(q.start, q.end, color=PALETTE.primary, alpha=0.08, zorder=0, linewidth=0)
        if q.duration_s > 0.06 * span and q.duration_s < 0.9 * span:   # room for a name
            ax.text(q.start, 1.0, f" {q.label}", transform=ax.get_xaxis_transform(),
                    va="top", fontsize="x-small", color=PALETTE.primary_dark)
    ax.set_xlabel("Time (s)")
    ax.set_ylabel("Interval (ms)")
    ax.legend(loc="upper right", fontsize="x-small", ncols=5, frameon=True, markerscale=1.2)
    return fig


def _flagged_shares(report: QualityReport) -> Figure:
    epochs = list(report.epochs) or [report.whole]
    fig = Figure(figsize=(12.0, min(1.0 + 0.2 * len(epochs), 7.5)), layout="constrained")
    ax = fig.subplots()
    y = np.arange(len(epochs))
    left = np.zeros(len(epochs))
    for label in _FLAG_LABELS:
        share = np.array([q.labels[label] / q.intervals if q.intervals else 0.0
                          for q in epochs]) * 100.0
        if share.any():
            ax.barh(y, share, left=left, color=SIGNALS.rr_class.get(label, SIGNALS.reference),
                    height=0.62, label=label)
            left += share
    for limit, status in ((rules.CHECK_SHARE, "check"), (rules.POOR_SHARE, "poor")):
        colour = PALETTE.warning if status == "check" else PALETTE.danger
        ax.axvline(100.0 * limit, color=colour, linestyle="--", linewidth=1.0)
        ax.text(100.0 * limit, 1.0, f" {status}", transform=ax.get_xaxis_transform(),
                color=colour, va="bottom", fontsize="x-small")
    ax.set_yticks(y, [q.label for q in epochs], fontsize="x-small" if len(epochs) > 15
                  else "small")
    ax.invert_yaxis()
    ax.set_xlim(0.0, max(25.0, float(left.max()) * 1.1 if left.size else 25.0))
    ax.set_xlabel("Intervals flagged or excluded (%)")
    if ax.get_legend_handles_labels()[0]:
        ax.legend(loc="lower right", fontsize="x-small", ncols=6, frameon=True)
    return fig

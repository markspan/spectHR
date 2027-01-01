# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The grand-average report of a study run, as a :class:`ReportDocument`.

From :func:`spectHR.study.run_study` results: what the design amounts to, the
warnings a reader of the grand averages must know, the data quality of every
recording (:mod:`spectHR.quality`), the key metrics per design cell and epoch
(mean ± SD over persons, with *n*), the grand-average spectra and the metric
plots.  The CSV export carries every metric, not only the key ones.
"""
from __future__ import annotations

from collections import defaultdict

import matplotlib

from spectHR.analysis.metric_info import metric_info
from spectHR.config import WorkspaceView
from spectHR.study import StudyResults, grand_average_spectra, grand_averages
from spectICL.reports.document import (
    Layout,
    ReportDocument,
    chip,
    epoch_table,
    esc,
    fmt,
    png,
    table,
)
from spectICL.study_plots import grand_average_metric_figures, grand_average_spectra_figure
from spectICL.theme.mpl_style import matplotlib_rc

__all__ = ["EPOCHS_PER_TABLE", "KEY_METRICS", "METRICS_PER_TABLE", "grand_average_document"]

#: The metrics the report tabulates, in this order, when the study has them;
#: every band power follows ``total_power``.  The CSV has all of them.
KEY_METRICS: tuple[str, ...] = (
    "mean_hr", "mean", "sdnn", "rmssd", "pnn50", "sd1", "sd2", "dfa_a1",
    "total_power", "lf_hf_ratio", "bp_sbp", "bp_dbp", "rsa", "pep",
)
#: Epoch columns per grand-average table (metrics as rows); more continue below.
EPOCHS_PER_TABLE = 6
#: Metric columns per grand-average table (epochs as rows); more continue below.
METRICS_PER_TABLE = 5


def _cell_name(group: str, session: str) -> str:
    return " / ".join(x for x in (group, session) if x) or "All recordings"


def _key_columns(results: StudyResults) -> list[str]:
    """:data:`KEY_METRICS` the study has, the band powers after total power."""
    present = results.columns()
    bands = [c for c in present if c.endswith("_power") and c != "total_power"]
    out = []
    for key in KEY_METRICS:
        if key in present:
            out.append(key)
        if key == "total_power":
            out.extend(bands)
    return out


def grand_average_document(results: StudyResults, workspace: dict | None = None,
                           layout: Layout = Layout.METRICS_AS_ROWS) -> ReportDocument:
    """The grand-average report of *results* (*workspace*: the settings of the
    run), in both layouts (*layout* shown first)."""
    rows = grand_averages(results)
    spectra = grand_average_spectra(results)
    power_unit = spectra[0].unit.replace("/Hz", "").strip() if spectra else "mMI²"
    keys = _key_columns(results)
    epochs = results.epochs()

    figures: dict[str, bytes] = {}
    with matplotlib.rc_context(matplotlib_rc()):
        bands = ((workspace or {}).get("FrequencyAnalysis") or {}).get("bands")
        spectra_fig = grand_average_spectra_figure(spectra, bands=bands)
        if spectra_fig is not None:
            figures["spectra.png"] = png(spectra_fig)
        for k, fig in enumerate(grand_average_metric_figures(rows, keys, epochs,
                                                             power_unit=power_unit)):
            figures[f"metrics-{k + 1}.png"] = png(fig)

    design = results.design
    summary = design.summary()
    folder = design.folder.name
    head = [
        f"<h1>Grand averages: {esc(folder)}</h1>",
        f'<p class="muted">spectHR · run {esc(results.started)}'
        f"{' to ' + esc(results.finished) if results.finished else ''} · "
        f"{len(results.ok)} of {summary.n_included} included recordings analysed · "
        f"{summary.n_persons} persons</p>",
        "<h2>Design</h2>",
        _design(summary),
        _warnings(results, summary),
        "<h2>Data quality</h2>",
        _quality(results),
        "<h2>Grand averages</h2>",
        '<p class="caption">Mean ± SD over persons (n); a person\'s recordings in one '
        "cell are averaged first. Every metric is in the CSV export.</p>",
    ]
    tail = []
    if "spectra.png" in figures:
        tail += ["<h2>Spectra</h2>", '<p><img src="spectra.png" width="900"></p>']
    metric_pages = [name for name in figures if name.startswith("metrics-")]
    if metric_pages:
        tail.append("<h2>Across epochs</h2>")
        tail += [f'<p><img src="{name}" width="900"></p>' for name in metric_pages]
    tail += ["<h2>Settings</h2>", _settings(workspace)]
    bodies = {mode: "\n".join([*head, _grand_tables(rows, keys, epochs, power_unit, mode),
                                *tail]) for mode in Layout}

    quality_rows = _quality_rows(results)
    return ReportDocument(
        title=f"Grand averages: {folder}",
        bodies=bodies,
        layout=layout,
        figures=figures,
        tables={"grand_averages": (["group", "session", "epoch", "metric", "n", "mean", "sd",
                                    "sem", "median", "min", "max"], rows),
                "quality": (list(quality_rows[0]) if quality_rows else ["file"], quality_rows)},
        stem=f"study_{folder}",
    )


def _design(summary) -> str:
    rows = [[esc(_cell_name(c.group, c.session)), fmt(len(c.persons), 0),
             fmt(len(c.recordings), 0)] for c in summary.cells]
    levels = []
    if summary.groups:
        levels.append("groups " + ", ".join(summary.groups))
    if summary.sessions:
        levels.append("sessions " + ", ".join(summary.sessions))
    caption = ("Between-subjects factors: " + "; ".join(levels) if levels
               else "No groups or sessions: one cell, a within-subjects design") + \
        ". The within-subjects factor is the epochs."
    return table(["Cell", "Persons", "Recordings"], rows, numeric=(1, 2), caption=caption)


def _warnings(results: StudyResults, summary) -> str:
    warnings = list(dict.fromkeys([*summary.warnings, *results.warnings()]))
    if not warnings:
        return ""
    return "<h3>Warnings</h3>" + "".join(f'<p class="note">&nbsp;{esc(w)}</p>' for w in warnings)


def _quality(results: StudyResults) -> str:
    rows, counts = [], defaultdict(int)
    for r in results.recordings:
        q = r.quality
        status = q.status if q is not None else ("failed" if r.status == "failed" else "–")
        counts[status] += 1
        whole = q.whole if q is not None else None
        rows.append([
            esc(r.entry.file), esc(r.entry.person), esc(r.entry.group or "–"),
            esc(r.entry.session or "–"), esc(r.source or "–"),
            chip(status) if q is not None else esc(r.error or r.status),
            fmt(whole.flagged_share, 1, percent=True) if whole else "–",
            f"{whole.added} / {whole.moved} / {whole.deleted}" if whole else "–",
            fmt(sum(e.status != "good" for e in q.epochs), 0) if q else "–",
        ])
    tally = ", ".join(f"{n} {s}" for s, n in sorted(counts.items()))
    return table(["Recording", "Person", "Group", "Session", "Source", "Status", "Flagged",
                  "Edits +/~/−", "Epochs to check"], rows, numeric=(6, 7, 8),
                 caption=f"Per recording, the worst status of its epochs ({tally}). Source: "
                         "the researcher's edited session or the raw file. Open a recording "
                         "and its data-quality report to see why.")


def _grand_cell(r: dict | None, decimals: int) -> str:
    """``mean ± SD (n)``; the mean alone for one person, a dash for none."""
    if r is None or not r["n"]:
        return '<span class="muted">–</span>'
    spread = f" ± {fmt(r['sd'], decimals)}" if r["n"] > 1 else ""
    return f'{fmt(r["mean"], decimals)}{spread} <span class="muted">({r["n"]})</span>'


def _grand_tables(rows: list[dict], keys: list[str], epochs: list[str], power_unit: str,
                  layout: Layout) -> str:
    """Per design cell, the key metrics by epoch, turned by *layout*; a metric
    without a value in the cell is left out."""
    by_cell: dict[tuple[str, str], dict[tuple[str, str], dict]] = defaultdict(dict)
    for r in rows:
        by_cell[(r["group"], r["session"])][(r["metric"], r["epoch"])] = r
    out = []
    for cell, values in by_cell.items():
        shown = [k for k in keys if any((values.get((k, e)) or {}).get("n") for e in epochs)]
        if not shown:
            continue
        infos = [metric_info(k) for k in shown]
        cells = [[_grand_cell(values.get((k, epoch)), info.decimals)
                  for k, info in zip(shown, infos)] for epoch in epochs]
        out.append(f"<h3>{esc(_cell_name(*cell))}</h3>")
        out.append(epoch_table(epochs, [info.heading(power_unit) for info in infos], cells,
                               layout, numeric=range(len(shown)),
                               max_epoch_columns=EPOCHS_PER_TABLE,
                               max_field_columns=METRICS_PER_TABLE))
    return "".join(out) or '<p class="muted">No grand averages: no recording was analysed.</p>'


def _quality_rows(results: StudyResults) -> list[dict]:
    out = []
    for r in results.recordings:
        q = r.quality
        whole = q.whole if q is not None else None
        out.append({
            "file": r.entry.file, "person": r.entry.person, "group": r.entry.group,
            "session": r.entry.session, "status": q.status if q else r.status,
            "source": r.source, "error": r.error,
            "flagged_share": whole.flagged_share if whole else "",
            "beats_added": whole.added if whole else "",
            "beats_moved": whole.moved if whole else "",
            "beats_deleted": whole.deleted if whole else "",
            "epochs_to_check": sum(e.status != "good" for e in q.epochs) if q else "",
        })
    return out


def _settings(workspace: dict | None) -> str:
    view = WorkspaceView.of(workspace)
    method = view.psd_method
    bands = ", ".join(f"{name} {b.low:g}–{b.high:g} Hz" for name, b in method.bands.items())
    return table(["Setting", "Value"], [
        ["Spectral estimator", esc(method.algorithm)],
        ["Bands", esc(bands)],
        ["SD divisor", "N − 1" if view.sd_ddof else "N"],
    ])

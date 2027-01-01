# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Plots of a study's grand averages (drawing only; the numbers come from
:mod:`spectHR.study`).

* :func:`plot_grand_average_spectra`: one panel per design cell (group and
  session), one line per epoch, the SEM over persons as a band.
* :func:`plot_grand_average_metrics`: every metric's mean ± SEM over persons
  across the epochs, one line per design cell, nine panels a page.

The ``*_figure(s)`` builders return matplotlib figures (the grand-average
report embeds them); the ``plot_*`` writers save them as a PDF and return its
path.  Lines use the theme's warm
grand-average colours (:data:`spectICL.theme.GRAND_AVERAGE`), so study-level
plots are told apart from single-recording plots at a glance.  Matplotlib is used through the Agg
canvas only, so this works on a worker thread and without a display.
"""
from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

from spectHR.analysis.metric_info import metric_info
from spectHR.study import GrandSpectrum
from spectICL.theme import SIGNALS, grand_average_colour
from spectICL.theme.mpl_style import matplotlib_rc

__all__ = ["plot_grand_average_metrics", "plot_grand_average_spectra"]

_PER_PAGE = (3, 3)              #: metric panels per page (rows, columns)
_A4_LANDSCAPE = (11.69, 8.27)   #: inches


def _cell_name(group: str, session: str) -> str:
    return " / ".join(x for x in (group, session) if x) or "All recordings"


def _rc():
    import matplotlib
    return matplotlib.rc_context(matplotlib_rc())


def plot_grand_average_spectra(spectra: list[GrandSpectrum], out_path: str | Path, *,
                               bands: dict | None = None) -> Path | None:
    """Write :func:`grand_average_spectra_figure` as a PDF; ``None`` without spectra."""
    with _rc():
        fig = grand_average_spectra_figure(spectra, bands=bands)
        if fig is None:
            return None
        out_path = Path(out_path)
        fig.savefig(out_path)
    return out_path


def grand_average_spectra_figure(spectra: list[GrandSpectrum], *,
                                 bands: dict | None = None) -> Figure | None:
    """Grand-average spectra, a panel per design cell; ``None`` when there are none.

    *bands* (``{name: {"low": .., "high": ..}}``, the workspace's
    ``FrequencyAnalysis.bands``) marks the band edges.  Draw it inside the
    theme's matplotlib settings (``matplotlib_rc``).
    """
    if not spectra:
        return None
    by_cell: dict[tuple[str, str], list[GrandSpectrum]] = defaultdict(list)
    for gs in spectra:
        by_cell[(gs.group, gs.session)].append(gs)
    epochs = list(dict.fromkeys(gs.epoch for gs in spectra))
    colour = {e: grand_average_colour(i) for i, e in enumerate(epochs)}

    n = len(by_cell)
    cols = min(n, 2)
    rows = math.ceil(n / cols)
    fig = Figure(figsize=(6.0 * cols, 4.0 * rows), layout="constrained")
    axes = np.atleast_1d(fig.subplots(rows, cols, squeeze=False)).ravel()
    for ax, ((group, session), members) in zip(axes, by_cell.items()):
        for gs in members:
            ax.plot(gs.freqs, gs.mean, color=colour[gs.epoch], linewidth=1.4,
                    label=f"{gs.epoch} (n={gs.n})")
            if np.isfinite(gs.sem).any():
                ax.fill_between(gs.freqs, gs.mean - gs.sem, gs.mean + gs.sem,
                                color=colour[gs.epoch], alpha=0.18, linewidth=0)
        for name, spec in (bands or {}).items():
            if name.lower() == "fullrange":
                continue
            for edge in (spec.get("low"), spec.get("high")):
                if edge is not None:
                    ax.axvline(float(edge), color=SIGNALS.grid, linewidth=0.8, zorder=0)
        unit = members[0].unit
        ax.set_title(_cell_name(group, session))
        ax.set_xlabel("Frequency (Hz)")
        ax.set_ylabel(f"Power ({unit})" if unit else "Power")
        ax.set_xlim(members[0].freqs[0], members[0].freqs[-1])
        ax.set_ylim(bottom=0)
        ax.legend(frameon=True, fontsize="small")
    for ax in axes[n:]:
        ax.set_visible(False)
    fig.suptitle(f"Grand-average spectra ({members[0].method or 'PSD'}), mean ± SEM "
                 "over persons")
    return fig


def plot_grand_average_metrics(rows: list[dict], columns: list[str], epochs: list[str],
                               out_path: str | Path, *, power_unit: str = "mMI²") -> Path | None:
    """Write :func:`grand_average_metric_figures` as a PDF, one page per figure;
    ``None`` when no metric has a value."""
    with _rc():
        figures = grand_average_metric_figures(rows, columns, epochs, power_unit=power_unit)
        if not figures:
            return None
        out_path = Path(out_path)
        with PdfPages(out_path) as pdf:
            for fig in figures:
                pdf.savefig(fig)
    return out_path


def grand_average_metric_figures(rows: list[dict], columns: list[str], epochs: list[str], *,
                                 power_unit: str = "mMI²") -> list[Figure]:
    """Every metric's grand average across epochs, nine panels a figure.

    *rows* is :func:`spectHR.study.grand_averages` output; *columns* gives the
    metrics in presentation order (pass a subset for fewer panels), *epochs*
    the x-axis order.  A metric with no finite value anywhere is skipped.
    Draw them inside the theme's matplotlib settings (``matplotlib_rc``).
    """
    by_metric: dict[str, dict[tuple[str, str], dict[str, tuple[float, float, int]]]] = \
        defaultdict(lambda: defaultdict(dict))
    for r in rows:
        by_metric[r["metric"]][(r["group"], r["session"])][r["epoch"]] = (r["mean"], r["sem"],
                                                                          r["n"])
    metrics = [c for c in columns if c in by_metric and any(
        np.isfinite(m) for cell in by_metric[c].values() for m, _, _ in cell.values())]
    cells = list(dict.fromkeys(cell for c in metrics for cell in by_metric[c]))
    colour = {cell: grand_average_colour(i) for i, cell in enumerate(cells)}
    x = np.arange(len(epochs))
    per_page = _PER_PAGE[0] * _PER_PAGE[1]
    figures = []
    for start in range(0, len(metrics), per_page):
        page = metrics[start:start + per_page]
        fig = Figure(figsize=_A4_LANDSCAPE, layout="constrained")
        axes = fig.subplots(*_PER_PAGE, squeeze=False).ravel()
        for ax, column in zip(axes, page):
            info = metric_info(column)
            for k, cell in enumerate(cells):
                points = by_metric[column].get(cell, {})
                mean = np.array([points.get(e, (np.nan,) * 3)[0] for e in epochs])
                sem = np.array([points.get(e, (np.nan,) * 3)[1] for e in epochs])
                if not np.isfinite(mean).any():
                    continue
                offset = (k - (len(cells) - 1) / 2) * 0.06   # keep error bars apart
                ax.errorbar(x + offset, mean, yerr=np.where(np.isfinite(sem), sem, 0),
                            color=colour[cell], marker="o", markersize=3.5,
                            linewidth=1.2, capsize=2.5, label=_cell_name(*cell))
            unit = info.unit_for(power_unit)
            ax.set_title(info.label + (f" ({unit})" if unit else ""), fontsize="medium")
            ax.set_xticks(x, epochs, rotation=30, ha="right", fontsize="small")
            ax.margins(x=0.08)
        for ax in axes[len(page):]:
            ax.set_visible(False)
        if len(cells) > 1:
            handles, labels = axes[0].get_legend_handles_labels()
            fig.legend(handles, labels, loc="outside lower center", ncols=len(cells),
                       frameon=False)
        fig.suptitle("Grand averages, mean ± SEM over persons")
        figures.append(fig)
    return figures

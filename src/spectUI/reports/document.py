# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""A report as the interface shows and exports it: HTML, its figures and its
tables, built from small, themed pieces.

:class:`ReportDocument` is what a report builder returns.  The HTML refers to
its figures by name (``<img src="figure-1.png">``): the report window registers
them as resources, the PDF export prints that same document, and the HTML
export embeds them, so one file carries the whole report.  The CSS uses the
theme's colours only (:mod:`spectUI.theme`) and stays within the subset of
CSS that Qt's rich-text engine renders.
"""
from __future__ import annotations

import base64
import csv
import html
import io
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from spectUI.theme import PALETTE

__all__ = [
    "ReportDocument",
    "chip",
    "esc",
    "fmt",
    "page",
    "png",
    "table",
]

#: Status colours (the data-quality report's good / check / poor).
STATUS_COLOURS = {"good": PALETTE.success, "check": PALETTE.warning, "poor": PALETTE.danger}


@dataclass
class ReportDocument:
    """One report: its title, HTML body, figures (PNG by name) and tables."""

    title: str
    body: str
    figures: dict[str, bytes] = field(default_factory=dict)
    #: CSV exports, ``name → (header, rows)``.
    tables: dict[str, tuple[list[str], list[dict]]] = field(default_factory=dict)
    #: The file name (without extension) the exports suggest.
    stem: str = "report"

    @property
    def html(self) -> str:
        """The complete page, figures referred to by name."""
        return page(self.title, self.body)

    def standalone_html(self) -> str:
        """The page with its figures embedded, readable on its own."""
        out = self.html
        for name, data in self.figures.items():
            uri = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
            out = out.replace(f'src="{name}"', f'src="{uri}"')
        return out

    def write_html(self, path: str | Path) -> Path:
        path = Path(path)
        path.write_text(self.standalone_html(), encoding="utf-8")
        return path

    def write_csv(self, folder: str | Path) -> list[Path]:
        """Every table as ``<stem>_<name>.csv`` in *folder*."""
        written = []
        for name, (header, rows) in self.tables.items():
            path = Path(folder) / f"{self.stem}_{name}.csv"
            with path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
            written.append(path)
        return written


def esc(text) -> str:
    """*text* safe inside HTML."""
    return html.escape(str(text), quote=True)


def fmt(value, decimals: int = 1, *, percent: bool = False) -> str:
    """A number for a table cell; an en dash for a missing value."""
    if value is None:
        return "–"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return esc(value)
    if math.isnan(number):
        return "–"
    if percent:
        return f"{100.0 * number:.{decimals}f} %"
    return f"{number:,.{decimals}f}".replace(",", " ")   # thin space groups thousands


def chip(status: str) -> str:
    """A coloured status label."""
    colour = STATUS_COLOURS.get(status, PALETTE.text_muted)
    return (f'<span style="color:{PALETTE.surface}; background-color:{colour};">'
            f"&nbsp;{esc(status.upper())}&nbsp;</span>")


def table(header: list[str], rows: list[list[str]], *, numeric: tuple[int, ...] = (),
          caption: str = "") -> str:
    """An HTML table; *rows* are already-formatted HTML cells, *numeric* the
    columns to right-align."""
    head = "".join(f'<th align="{"right" if i in numeric else "left"}" nowrap>{esc(h)}</th>'
                   for i, h in enumerate(header))
    body = []
    for k, row in enumerate(rows):
        shade = f' style="background-color:{PALETTE.alt_row};"' if k % 2 else ""
        cells = "".join(f'<td align="right" nowrap>{cell}</td>' if i in numeric
                        else f'<td align="left">{cell}</td>' for i, cell in enumerate(row))
        body.append(f"<tr{shade}>{cells}</tr>")
    cap = f'<p class="caption">{esc(caption)}</p>' if caption else ""
    return (f'{cap}<table cellspacing="0" cellpadding="4" width="100%">'
            f'<tr style="background-color:{PALETTE.header};">{head}</tr>{"".join(body)}</table>')


def png(fig: Figure, *, dpi: int = 150) -> bytes:
    """*fig* rendered as PNG."""
    FigureCanvasAgg(fig)          # an off-screen canvas, whatever the figure had
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=dpi)
    return buffer.getvalue()


def page(title: str, body: str) -> str:
    """A complete, themed HTML page around *body*."""
    css = f"""
body {{ font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif; font-size: 10pt;
        color: {PALETTE.text}; background-color: {PALETTE.surface}; }}
h1 {{ font-size: 17pt; color: {PALETTE.primary_dark}; margin-bottom: 2px; }}
h2 {{ font-size: 12.5pt; color: {PALETTE.primary_dark}; margin-top: 18px; margin-bottom: 4px; }}
h3 {{ font-size: 10.5pt; color: {PALETTE.primary_dark}; margin-top: 10px; margin-bottom: 2px; }}
th {{ color: {PALETTE.text}; font-weight: 600; }}
.muted {{ color: {PALETTE.text_muted}; }}
.caption {{ color: {PALETTE.text_muted}; font-size: 9pt; margin-bottom: 2px; }}
.note {{ color: {PALETTE.text}; background-color: {PALETTE.alt_row}; }}
"""
    clean = re.sub(r"\s+", " ", css).strip()
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{esc(title)}</title>"
            f"<style>{clean}</style></head><body>{body}</body></html>")

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Every colour in ``spectICL`` must come from :mod:`spectICL.theme`.

A static check over the source (``ast``, no imports, so it runs in-process
without pulling Qt into pytest).  It fails on:

* a hex colour (``#rgb`` / ``#rrggbb`` / ``#rrggbbaa``) inside any string,
  including stylesheet strings;
* a string that is exactly a named colour (``"red"``, ``"dimgray"`` ...);
* a matplotlib format string carrying a colour code (``ax.plot(x, y, "k")``).

Docstrings are ignored (they may *mention* colours).  The theme package itself
is exempt, and so is :data:`ALLOWED`: files whose colour strings are user data
rather than styling, each with the reason.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

SPECTICL = Path(__file__).resolve().parents[1] / "src" / "spectICL"

#: Files allowed to hold colour strings, and why.
ALLOWED: dict[str, str] = {
    # The default frequency bands are user-editable *settings* (written to
    # workspace.json and shown in the settings editor), not UI styling.
    "parameters.py": "default band colours are user configuration",
}

_HEX = re.compile(r"(?<![\w&])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![\w-])")
_NAMED = frozenset({
    "red", "blue", "green", "black", "white", "gray", "grey", "dimgray",
    "dimgrey", "darkgray", "darkgrey", "lightgray", "lightgrey", "darkgreen",
    "orange", "purple", "yellow", "magenta", "cyan", "navy", "teal",
    "lightblue", "darkblue", "darkred", "silver", "maroon", "olive",
})
_FMT_WITH_COLOUR = re.compile(r"^[.,:ov^<>sp*hH+xXDd|_\-]*[bgrcmykw][.,:ov^<>sp*hH+xXDd|_\-]*$")


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """ids of the Constant nodes that are module/class/function docstrings."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                ids.add(id(body[0].value))
    return ids


def _plot_format_args(tree: ast.AST) -> set[int]:
    """ids of positional string arguments to ``*.plot(...)`` calls."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "plot"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    ids.add(id(arg))
    return ids


def _violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    docstrings = _docstring_nodes(tree)
    plot_fmts = _plot_format_args(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        if id(node) in docstrings:
            continue
        text = node.value
        where = f"{path.relative_to(SPECTICL)}:{node.lineno}"
        if _HEX.search(text):
            found.append(f"{where}: hex colour in {text!r}")
        elif text.strip().lower() in _NAMED:
            found.append(f"{where}: named colour {text!r}")
        elif id(node) in plot_fmts and _FMT_WITH_COLOUR.match(text):
            found.append(f"{where}: colour in plot format {text!r}")
    return found


def test_no_colour_literals_outside_theme():
    problems: list[str] = []
    for path in sorted(SPECTICL.rglob("*.py")):
        rel = path.relative_to(SPECTICL)
        if rel.parts[0] == "theme" or rel.as_posix() in ALLOWED:
            continue
        problems.extend(_violations(path))
    assert not problems, (
        "Colour literals outside spectICL.theme; use a PALETTE / SIGNALS role:\n  "
        + "\n  ".join(problems)
    )


def test_checker_catches_each_kind(tmp_path):
    """The scanner itself: each forbidden form is reported, docstrings are not."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        '"""Docstring may say #ff0000 and red."""\n'
        'a = "#c0392b"\n'
        'b = "QLabel { color:#999; }"\n'
        'c = "dimgray"\n'
        'ax.plot(x, y, "k")\n'
        'ax.plot(x, y, ":")\n'
        'url = "README.md#csi"\n',
        encoding="utf-8",
    )
    global SPECTICL
    saved, SPECTICL = SPECTICL, tmp_path
    try:
        found = _violations(sample)
    finally:
        SPECTICL = saved
    kinds = [f.split(": ", 1)[1].split(" ")[0] for f in found]
    assert len(found) == 4, found
    assert kinds.count("hex") == 2 and kinds.count("named") == 1, found
    assert any("plot format" in f for f in found), found

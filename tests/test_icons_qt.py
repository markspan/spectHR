# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Tests for the icon set (``spectICL/resources/icons``) and its loader.

Two halves:

* static checks that run in-process (no Qt import): every SVG uses only the
  two palette icon colours, every ``Icon.X`` referenced in the source exists,
  and every Alakazam-derived icon is credited;
* an offscreen subprocess that renders every icon, since importing
  ``spectICL`` pulls Qt, which must not enter the shared pytest process.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "spectICL"
ICON_DIR = SRC / "resources" / "icons"

_ICON_COLOUR = "#4a7fc9"   # PALETTE.icon
_ACCENT_COLOUR = "#d0454a"  # PALETTE.icon_accent


def _enum_values() -> dict[str, str]:
    """``{member: value}`` of ``spectICL.icons.Icon``, read statically."""
    tree = ast.parse((SRC / "icons.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Icon":
            return {
                stmt.targets[0].id: stmt.value.value
                for stmt in node.body
                if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Constant)
            }
    raise AssertionError("Icon enum not found in spectICL/icons.py")


def test_icon_files_match_enum_one_to_one():
    files = {p.stem for p in ICON_DIR.glob("*.svg")}
    values = set(_enum_values().values())
    assert files == values, (
        f"SVGs without an Icon member: {sorted(files - values)}; "
        f"Icon members without an SVG: {sorted(values - files)}"
    )


def test_icons_use_only_palette_colours():
    colour = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
    for svg in sorted(ICON_DIR.glob("*.svg")):
        text = svg.read_text(encoding="utf-8")
        assert text.lstrip().startswith("<svg"), svg.name
        assert 'viewBox="0 0 24 24"' in text, f"{svg.name}: not on the 24x24 grid"
        found = {c.lower() for c in colour.findall(text)}
        stray = found - {_ICON_COLOUR, _ACCENT_COLOUR, "#ffffff"}
        assert not stray, f"{svg.name}: colours outside the icon palette: {stray}"


def test_palette_icon_colours_match():
    """The constants above mirror the palette the loader recolours."""
    text = (SRC / "theme" / "palette.py").read_text(encoding="utf-8")
    assert f'icon: str = "{_ICON_COLOUR}"' in text
    assert f'icon_accent: str = "{_ACCENT_COLOUR}"' in text


def test_every_referenced_icon_exists():
    members = set(_enum_values())
    missing: list[str] = []
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id == "Icon" and node.attr.isupper()
                    and node.attr not in members):
                missing.append(f"{path.relative_to(SRC)}:{node.lineno} Icon.{node.attr}")
    assert not missing, "Unknown icons referenced:\n  " + "\n  ".join(missing)


def test_alakazam_icons_are_credited():
    readme = (ICON_DIR / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| `([\w]+)\.svg` \| `(\w+)\.svg` \|$", readme, flags=re.M)
    assert rows, "credits table missing"
    for name, _original in rows:
        assert (ICON_DIR / f"{name}.svg").is_file(), f"credited icon {name} missing"


_DRIVER = r"""
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
from spectICL.icons import Icon, icon_path, load_icon, recolour, render_pixmap
from spectICL.theme import PALETTE

assert len(list(Icon)) == len({m.value for m in Icon})   # aliases collapse

for member in Icon:
    svg = icon_path(member).read_text(encoding="utf-8")
    image = render_pixmap(svg, 24).toImage()
    painted = sum(
        1 for x in range(24) for y in range(24) if image.pixelColor(x, y).alpha() > 0
    )
    assert painted > 20, f"{member.value}: renders (almost) empty ({painted} px)"

    qicon = load_icon(member)
    assert not qicon.isNull(), member
    assert qicon.availableSizes(QIcon.Normal), member
    assert qicon.availableSizes(QIcon.Disabled), member

# Disabled state is the grey recolouring, not Qt's generic dimming.
svg = icon_path(Icon.SETTINGS_SAVE).read_text(encoding="utf-8")
grey = recolour(svg, PALETTE.icon_disabled, PALETTE.icon_disabled)
assert PALETTE.icon not in grey and PALETTE.icon_disabled in grey

# Cached: one QIcon per (name, colour), str and enum share an entry.
assert load_icon(Icon.ECG) is load_icon("ecg")
assert load_icon(Icon.ECG) is not load_icon(Icon.ECG, PALETTE.primary_dark)

try:
    load_icon("no_such_icon")
    raise AssertionError("unknown icon name must raise")
except ValueError:
    pass
print("ICONS_OK")
"""


def test_icons_render_offscreen():
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    proc = subprocess.run(
        [sys.executable, "-c", _DRIVER], capture_output=True, text=True, env=env
    )
    assert proc.returncode == 0 and "ICONS_OK" in proc.stdout, (
        f"icon checks failed\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr}"
    )

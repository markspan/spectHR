# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The study in the interface: the workspace list, the design dialog, the
export worker and the grand-average plots (offscreen, in a subprocess)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "ExampleData" / "data"
PRESET = Path(__file__).resolve().parents[1] / "presets" / "carspan.json"

_DRIVER = r"""
import json, shutil, sys
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTreeWidget

data, preset, tmp = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
app = QApplication([])
from spectICL.parameters import populate_tree
from spectICL.study_controller import StudyWorker
from spectICL.widgets.study_dialog import StudyDesignDialog
from spectHR.study import DESIGN_FILE, StudyDesign

study = tmp / "study"
study.mkdir()
for stem in ("GR4T01", "GR4T02"):
    for ext in (".evt", ".nff"):
        shutil.copy(data / f"{stem}{ext}", study / f"{stem}{ext}")
(study / "notes.docx").write_bytes(b"not a recording")

# --- the workspace list: every readable file, flat, the .nff partners hidden ---
tree = QTreeWidget()
populate_tree(tree, study)
names = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
assert names == ["GR4T01.evt", "GR4T02.evt"], names
item = tree.topLevelItem(0)
assert item.data(0, Qt.UserRole) == {"type": "dataset", "filename": str(study / "GR4T01.evt")}
assert "CARSPAN events" in item.toolTip(0) and "person GR4T01" in item.toolTip(0)

# --- the design dialog edits and saves -------------------------------------
dialog = StudyDesignDialog(StudyDesign.load(study))
table = dialog.table
assert table.rowCount() == 2 and table.item(0, 1).text() == "GR4T01.evt"
table.item(0, 2).setText("P1")
table.item(1, 2).setText("P1")
table.item(1, 3).setText("post")
table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
assert "1 of 2 recordings included" in dialog.summary.text()
dialog.accept()
saved = StudyDesign.load(study)
assert [e.person for e in saved.entries] == ["P1", "P1"]
assert saved.entries[1].session == "post" and not saved.entries[1].included
assert (study / DESIGN_FILE).is_file()

# The Signals column says what differs from automatic.
assert dialog.table.horizontalHeaderItem(5).text() == "Signals"
assert dialog.table.item(0, 5).text() == "automatic"

# The signals dialog offers every channel and returns the choice.
from spectHR.dataset import recording_choices
from spectHR.dataset.signals import SignalSelection
from spectICL.widgets.signals_dialog import SignalSelectionDialog
choices = recording_choices(study / "GR4T01.evt")
sd = SignalSelectionDialog("GR4T01.evt", choices, SignalSelection())
ecg = sd.combos["ecg"]
assert ecg.itemText(0).startswith("Automatic (") and ecg.itemText(ecg.count() - 1) == "None"
ecg.setCurrentIndex(ecg.findData("card"))
sd.combos["resp"].setCurrentIndex(sd.combos["resp"].findData(""))
sd.beats.setCurrentIndex(sd.beats.findData("detect"))
assert sd.selection() == SignalSelection(ecg="card", resp="", beats="detect")

# An excluded recording is shown muted in the list.
populate_tree(tree, study)
assert tree.topLevelItem(1).font(0).italic()
assert "Excluded from the study" in tree.topLevelItem(1).toolTip(0)

# --- the export worker: tables, design and both plots ---------------------
saved.entries[1].included = True
saved.save()
out = tmp / "export"
done = []
worker = StudyWorker(StudyDesign.load(study), json.loads(preset.read_text("utf-8")),
                     tmp / "cache", out)
worker.finished.connect(lambda path, results: done.append((path, results)))
worker.failed.connect(lambda message: done.append(("failed", message)))
worker.run()                                   # synchronously, for the test
assert done and done[0][0] == out, done
files = {p.name for p in out.iterdir()}
for expected in ("metrics_wide.csv", "grand_averages.csv", "design.json",
                 "grand_average_spectra.pdf", "grand_average_metrics.pdf"):
    assert expected in files, (expected, files)
assert (out / "grand_average_metrics.pdf").read_bytes()[:4] == b"%PDF"

# --- the grand-average report: a run without export, then the document -----
results = done[0][1]
assert all(r.quality is not None for r in results.ok)
report_run = []
worker = StudyWorker(StudyDesign.load(study), json.loads(preset.read_text("utf-8")),
                     tmp / "cache")
worker.finished.connect(lambda path, res: report_run.append((path, res)))
worker.run()
assert report_run and report_run[0][0] is None
from spectICL.reports.grand_average import grand_average_document
from spectICL.reports.window import ReportWindow, write_pdf
document = grand_average_document(report_run[0][1], json.loads(preset.read_text("utf-8")))
assert "spectra.png" in document.figures and "metrics-1.png" in document.figures
assert "RMSSD" in document.body and "Data quality" in document.body
from spectICL.reports.document import Layout
assert set(document.layouts) == set(Layout)
assert "RMSSD" in document.bodies[Layout.EPOCHS_AS_ROWS]
window = ReportWindow(document, tmp)
window.show()
assert window.browser.toPlainText().startswith("Grand averages")
html_path = document.write_html(tmp / "ga.html")
assert "data:image/png;base64," in html_path.read_text("utf-8")
assert write_pdf(document, tmp / "ga.pdf").read_bytes()[:4] == b"%PDF"
names = {p.name for p in document.write_csv(tmp)}
assert names == {f"{document.stem}_grand_averages.csv", f"{document.stem}_quality.csv"}, names
print("STUDY_QT_OK")
"""


def test_study_in_the_interface():
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    with tempfile.TemporaryDirectory() as tmp:
        env["HOME"] = tmp
        env["USERPROFILE"] = tmp
        env["XDG_CONFIG_HOME"] = os.path.join(tmp, ".config")
        proc = subprocess.run(
            [sys.executable, "-c", _DRIVER, str(DATA), str(PRESET), tmp],
            capture_output=True, text=True, env=env, timeout=600,
        )
    assert proc.returncode == 0 and "STUDY_QT_OK" in proc.stdout, (
        f"study interface checks failed\n--- stdout ---\n{proc.stdout}\n"
        f"--- stderr ---\n{proc.stderr[-4000:]}"
    )

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The study design: which recordings form a study, and who and what each is.

A study is a folder.  The researcher puts every recording of the study in it;
spectHR lists the files it can read there (:func:`readable_files`), and a small
JSON file in the same folder (:data:`DESIGN_FILE`) records, per recording:

``person``
    The real person it belongs to.  Defaults to the file name without its
    extension, so every recording is its own person; give two recordings the
    same person to say they are the same participant measured twice.
``session``
    An optional label for the visit or day (``"pre"``, ``"post"``), blank when
    not applicable.
``group``
    The between-subjects group, blank when unassigned.
``included``
    Whether the recording is analysed.  True unless explicitly excluded: an
    unassigned group never excludes anyone, since "not assigned yet" and
    "do not analyse" are different decisions.
``signals``
    Which channel serves as ECG, respiration, blood pressure and ICG, and
    whether the beats come from the file or are detected
    (:class:`~spectHR.dataset.signals.SignalSelection`); only choices that
    differ from automatic are stored.  The interface and the study export
    both read it, so they analyse the same signals.

The within-subject factor is not authored either: it is the recordings' own
epoch labels, read when the study is run.  These are the semantics of the
sister project Alakazam's subject table, so the two tools describe a study
alike.  Keeping the file in the study folder makes the design travel with the
data.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from spectHR.dataset.loaders import readable_files
from spectHR.dataset.signals import SignalSelection

__all__ = ["DESIGN_FILE", "DesignSummary", "RecordingEntry", "StudyDesign"]

#: The design file, kept in the study folder.
DESIGN_FILE = "spectHR-study.json"
_FORMAT_VERSION = 1


@dataclass
class RecordingEntry:
    """One recording of the study and what it is."""

    file: str
    person: str = ""
    session: str = ""
    group: str = ""
    included: bool = True
    signals: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.person = (self.person or Path(self.file).stem).strip()
        self.session = (self.session or "").strip()
        self.group = (self.group or "").strip()
        self.included = bool(self.included)
        self.signals = SignalSelection.from_dict(self.signals).as_dict()

    @property
    def selection(self) -> SignalSelection:
        """The recording's signal selection."""
        return SignalSelection.from_dict(self.signals)

    @selection.setter
    def selection(self, value: SignalSelection) -> None:
        self.signals = value.as_dict()


@dataclass(frozen=True)
class DesignCell:
    """One combination of group and session, and who is in it."""

    group: str
    session: str
    persons: tuple[str, ...]
    recordings: tuple[str, ...]


@dataclass(frozen=True)
class DesignSummary:
    """What the design amounts to, before any recording is read.

    ``groups`` and ``sessions`` are the non-blank levels; ``cells`` partition
    the included recordings by group and session; ``warnings`` are things to
    see before trusting a grand average or running statistics.
    """

    n_recordings: int
    n_included: int
    n_persons: int
    groups: tuple[str, ...]
    sessions: tuple[str, ...]
    cells: tuple[DesignCell, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class StudyDesign:
    """The recordings in a study folder and the design recorded for them."""

    folder: Path
    entries: list[RecordingEntry]
    #: Design entries naming files no longer in the folder (kept for the report).
    missing: tuple[str, ...] = ()

    @classmethod
    def load(cls, folder: str | Path) -> StudyDesign:
        """The design of *folder*: every readable file, with its stored entry.

        A file with no stored entry gets the defaults (its own person, no
        session or group, included).  Stored entries for files that are gone
        are reported in :attr:`missing`, not silently kept.
        """
        folder = Path(folder)
        stored: dict[str, dict] = {}
        path = folder / DESIGN_FILE
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            stored = {e["file"]: e for e in data.get("recordings", []) if "file" in e}
        files = [p.name for p in readable_files(folder)]
        entries = [RecordingEntry(**{**{"file": name}, **_known(stored.get(name, {}))})
                   for name in files]
        missing = tuple(sorted(set(stored) - set(files)))
        return cls(folder=folder, entries=entries, missing=missing)

    def save(self) -> Path:
        """Write the design next to the recordings; return the file's path."""
        path = self.folder / DESIGN_FILE
        payload = {"version": _FORMAT_VERSION,
                   "recordings": [asdict(e) for e in self.entries]}
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
        return path

    def entry(self, file: str) -> RecordingEntry | None:
        """The entry for recording *file* (its name in the folder)."""
        return next((e for e in self.entries if e.file == file), None)

    def included(self) -> list[RecordingEntry]:
        """The recordings to analyse."""
        return [e for e in self.entries if e.included]

    def path_of(self, entry: RecordingEntry) -> Path:
        return self.folder / entry.file

    def summary(self) -> DesignSummary:
        """The design the entries amount to, with warnings."""
        included = self.included()
        warnings: list[str] = []

        groups_of: dict[str, set[str]] = defaultdict(set)
        for e in included:
            groups_of[e.person].add(e.group)
        for person, groups in sorted(groups_of.items()):
            if len(groups) > 1:
                shown = ", ".join(sorted(g or "(none)" for g in groups))
                warnings.append(f"Person {person} is in more than one group ({shown}).")

        twice = Counter((e.person, e.session) for e in included)
        for (person, session), n in sorted(twice.items()):
            if n > 1:
                where = f" in session {session}" if session else ""
                warnings.append(f"Person {person} has {n} recordings{where}; "
                                "they are averaged before the grand average.")

        groups = tuple(sorted({e.group for e in included} - {""}))
        sessions = tuple(sorted({e.session for e in included} - {""}))
        if len(groups) == 1:
            warnings.append(f"Only one group is named ({groups[0]}); there is no "
                            "between-subjects comparison.")
        if groups and any(not e.group for e in included):
            warnings.append("Some included recordings have no group.")

        cells_map: dict[tuple[str, str], list[RecordingEntry]] = defaultdict(list)
        for e in included:
            cells_map[(e.group, e.session)].append(e)
        cells = tuple(
            DesignCell(group=g, session=s,
                       persons=tuple(sorted({e.person for e in members})),
                       recordings=tuple(e.file for e in members))
            for (g, s), members in sorted(cells_map.items()))
        for cell in cells:
            if len(cell.persons) < 2:
                label = " / ".join(x for x in (cell.group, cell.session) if x) or "the study"
                warnings.append(f"Only {len(cell.persons)} person in {label}: "
                                "no spread to average over.")
        if self.missing:
            warnings.append(f"{len(self.missing)} recording(s) in the design file are "
                            "no longer in the folder: " + ", ".join(self.missing) + ".")
        return DesignSummary(
            n_recordings=len(self.entries), n_included=len(included),
            n_persons=len({e.person for e in included}), groups=groups, sessions=sessions,
            cells=cells, warnings=tuple(warnings))


def _known(entry: dict) -> dict:
    """The fields of a stored entry that :class:`RecordingEntry` knows."""
    return {k: entry[k] for k in ("person", "session", "group", "included", "signals")
            if k in entry}

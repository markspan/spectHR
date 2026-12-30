# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""spectHR.dataset, file loaders and pre-processing for physiological recordings.

This package turns files on disk into a :class:`~spectHR.session.Session`:

* :mod:`spectHR.dataset.loaders`, one parser per file format (registered by
  extension; :func:`load` dispatches on the suffix).
* :mod:`spectHR.dataset.preprocessing`, loader-agnostic ``Session -> Session``
  conditioning (channel canonicalisation, ECG polarity, R-peak detection,
  BP calibration, breath phases), chained by :data:`PIPELINE`.
* :func:`load_recording`, both in one call, exactly as the app loads a file.

**The data model itself lives in** :mod:`spectHR.session` (``Samples``,
``Events``, ``Intervals``, ``Session``, ``Epoch``, ``AnalysisConfig``,
``MetricsTable``).  They are re-exported here only as a convenience for callers
that ``import spectHR.dataset`` for both the loaders and the types; ``session``
is their single home.
"""
from pathlib import Path

from spectHR.dataset.loaders import load, register_loader
from spectHR.dataset.preprocessing import PIPELINE, preprocess
from spectHR.session import (
    AnalysisConfig,
    Epoch,
    Events,
    Intervals,
    MetricsTable,
    Samples,
    Session,
)

__all__ = [
    "Samples",
    "Events",
    "Intervals",
    "Epoch",
    "Session",
    "AnalysisConfig",
    "MetricsTable",
    "load",
    "register_loader",
    "PIPELINE",
    "preprocess",
    "load_recording",
]


#: Cached sessions: already conditioned when they were saved.
_PROCESSED_SUFFIXES = frozenset({".pkl"})


def load_recording(path: str | Path, params=None) -> Session:
    """Load *path* and condition it exactly as the app does.

    A raw recording goes through :data:`PIPELINE`; a cached ``.pkl`` session
    is returned as saved, since it already holds the derived data (and maybe
    the analyst's R-peak edits), and re-running the pipeline would, for one,
    flip an already-corrected ECG a second time.

    *params* is a :class:`~spectHR.config.WorkspaceView`, a workspace
    ``dict`` or ``None`` for the defaults.
    """
    path = Path(path)
    session = load(path)
    if path.suffix.lower() in _PROCESSED_SUFFIXES:
        return session
    return preprocess(session, params)

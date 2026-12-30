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
    "cache_path",
]


#: Cached sessions: already conditioned when they were saved.
_PROCESSED_SUFFIXES = frozenset({".pkl"})


def cache_path(cache_dir: str | Path, raw_path: str | Path) -> Path:
    """Where the analyst's edited session of *raw_path* is kept.

    ``<cache_dir>/<file name>.pkl``: the interface writes the processed
    session there whenever beats or epochs are edited, and loads it instead of
    the raw file next time.  One convention for the interface and for scripts
    (a study export uses the edited version of every recording).
    """
    return Path(cache_dir) / (Path(raw_path).name + ".pkl")


def load_recording(path: str | Path, params=None, *,
                   cache_dir: str | Path | None = None) -> Session:
    """Load *path* and condition it exactly as the app does.

    A raw recording goes through :data:`PIPELINE`; a cached ``.pkl`` session
    is returned as saved, since it already holds the derived data (and maybe
    the analyst's R-peak edits), and re-running the pipeline would, for one,
    flip an already-corrected ECG a second time.

    With *cache_dir*, the analyst's edited session of *path* (see
    :func:`cache_path`) is returned when one exists, exactly as the interface
    opens it.

    *params* is a :class:`~spectHR.config.WorkspaceView`, a workspace
    ``dict`` or ``None`` for the defaults.
    """
    path = Path(path)
    if cache_dir is not None:
        edited = cache_path(cache_dir, path)
        if edited.is_file():
            return load(edited)
    session = load(path)
    if path.suffix.lower() in _PROCESSED_SUFFIXES:
        return session
    return preprocess(session, params)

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
    "reselect_signals",
    "recording_channels",
    "recording_choices",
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


def reselect_signals(session: Session, selection, params=None) -> Session:
    """Apply a new :class:`~spectHR.dataset.signals.SignalSelection` to a
    processed (perhaps edited) session.

    Beat series are switched as :func:`~spectHR.dataset.signals.apply_signal_selection`
    describes: the active series, corrections included, is remembered under
    its source and the new source's series restored when it was seen before.
    Only what is missing is recomputed: a newly selected ECG is checked for
    polarity, beats are detected when the new source has none yet, and the
    breath phases follow a change of beats or respiration.
    """
    from spectHR.dataset.preprocessing import (
        apply_beat_detection,
        apply_ecg_polarity,
        recompute_breath_phases,
    )
    from spectHR.dataset.signals import apply_signal_selection

    before = dict(session.signal_map)
    adopt = None if not before else "file"
    out = apply_signal_selection(session, selection, existing_beats=adopt)
    after = out.signal_map
    if after.get("ecg") != before.get("ecg"):
        out = apply_ecg_polarity(out, params)
    if "hrv" not in out.events:
        out = apply_beat_detection(out, params)
    if (after.get("beats") != before.get("beats") or after.get("resp") != before.get("resp")
            or "hrv" not in session.events):
        out = recompute_breath_phases(out, params)
    return out


def recording_channels(path: str | Path) -> list[str]:
    """Every channel of the recording at *path* that a signal role can use.

    Read from the header when the format's loader says how (BrainVision),
    else by loading the file.
    """
    from spectHR.dataset.loaders import loader_for
    from spectHR.dataset.signals import channel_names

    spec = loader_for(path)
    if spec is not None and spec.channels is not None:
        return list(spec.channels(Path(path)))
    return channel_names(load(path))


def recording_choices(path: str | Path):
    """What the recording at *path* offers each signal role
    (:class:`~spectHR.dataset.signals.SignalChoices`), from the file itself."""
    from spectHR.dataset.signals import signal_choices

    return signal_choices(load(path), recording_channels(path))


def _extra_channels(selection) -> tuple[str, ...]:
    """Channels a selection names explicitly (a loader may read only those)."""
    if selection is None:
        return ()
    from spectHR.dataset.signals import AUTO, ROLES
    return tuple(c for r in ROLES if (c := selection.choice(r)) not in (AUTO, ""))


def load_recording(path: str | Path, params=None, *,
                   cache_dir: str | Path | None = None, signals=None) -> Session:
    """Load *path* and condition it exactly as the app does.

    A raw recording goes through :data:`PIPELINE`; a cached ``.pkl`` session
    is returned as saved, since it already holds the derived data (and maybe
    the analyst's R-peak edits), and re-running the pipeline would, for one,
    flip an already-corrected ECG a second time.

    With *cache_dir*, the analyst's edited session of *path* (see
    :func:`cache_path`) is returned when one exists, exactly as the interface
    opens it.

    *signals* is the recording's
    :class:`~spectHR.dataset.signals.SignalSelection` (which channel serves as
    ECG, respiration, blood pressure, ICG, and where the beats come from);
    ``None`` leaves every role automatic.  An edited session is brought in
    line with it by :func:`reselect_signals`, so remembered beat series are
    reused rather than re-detected.

    *params* is a :class:`~spectHR.config.WorkspaceView`, a workspace
    ``dict`` or ``None`` for the defaults.
    """
    from spectHR.dataset.signals import SignalSelection, apply_signal_selection

    path = Path(path)
    if cache_dir is not None:
        edited = cache_path(cache_dir, path)
        if edited.is_file():
            session = load(edited)
            return reselect_signals(session, signals, params) if signals is not None else session
    extra = _extra_channels(signals)
    session = load(path, channels=extra) if extra else load(path)
    if path.suffix.lower() in _PROCESSED_SUFFIXES:
        return reselect_signals(session, signals, params) if signals is not None else session
    # Always: records which channel each role uses and that any beats came
    # from the file, so a later reselection can remember them.
    session = apply_signal_selection(session, signals or SignalSelection())
    return preprocess(session, params)

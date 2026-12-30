# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Which recorded channel plays which part: signal roles and their selection.

A recording can hold several candidates for one job: two ECG leads (MLII and
V5), a respiration belt beside an impedance-derived respiration signal, beats
stored in the file beside an ECG to detect them from.  spectHR analyses one
signal per **role**:

=========  ======================================================  ===========
Role       Used for                                                Session key
=========  ======================================================  ===========
``ecg``    R-peak detection, T-wave amplitude, Q-onset for PEP     ``ecg``
``resp``   breath phases, breathing rate, RSA, respiration         ``resp``
           transfer function
``bp``     beat-by-beat blood pressure, baroreflex transfer        ``bp``
``icg``    pre-ejection period, B and C points, Heather index      ``icg``
``beats``  the beat series itself: the file's own beats, or        ``hrv``
           beats detected from the ECG
=========  ======================================================  ===========

Each recorded channel keeps its own name in the session; the role keys are
aliases of the channel chosen for them (:func:`normalise_channels`).  A role
is **automatic** (the first suitable channel, today's behaviour), set to a
named channel, or switched **off** (``""``).  The choice is a
:class:`SignalSelection`, stored per recording in the study design so the
interface and the study export analyse the same signals.

Beat series are remembered per source.  The active series is ``hrv``; when
the ECG (or the choice between the file's beats and detection) changes, the
active series, with all its corrections, is parked as ``hrv@<source>`` and the
series of the new source is restored if it was parked before, or detected
afresh.  Reselecting an ECG therefore brings back exactly the beats, and the
corrections, made on it.  The session's :attr:`~spectHR.session.Session.signal_map`
records the channel behind each role and the source of the active beats.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace

from spectHR.dataset.preprocessing import apply_canonical_channels
from spectHR.logger import logger
from spectHR.session import Session

__all__ = [
    "AUTO",
    "BEATS_FROM_FILE",
    "DETECT",
    "ROLES",
    "ROLE_TITLES",
    "SignalChoices",
    "SignalSelection",
    "apply_signal_selection",
    "automatic_pick",
    "signal_choices",
    "channel_names",
    "normalise_channels",
    "parked_sources",
]

#: The roles a channel can be selected for (each is also its session key).
ROLES: tuple[str, ...] = ("ecg", "resp", "bp", "icg")

#: Human-readable role names.
ROLE_TITLES = {"ecg": "ECG", "resp": "Respiration", "bp": "Blood pressure",
               "icg": "ICG (dZ/dt)", "beats": "Beats"}

#: A role left to the automatic choice.
AUTO = "auto"
#: Beats: use the beats stored in the file (EVT R-tops, WFDB annotations, RR
#: text), when the file has them.
BEATS_FROM_FILE = "file"
#: Beats: detect them from the ECG, even when the file has beats.
DETECT = "detect"

_PARKED = "hrv@"
_AUTO_PICK = "auto:"


@dataclass(frozen=True)
class SignalSelection:
    """One recording's choice of signal per role.

    ``ecg``, ``resp``, ``bp`` and ``icg`` are :data:`AUTO`, a channel name, or
    ``""`` (off); ``beats`` is :data:`BEATS_FROM_FILE` or :data:`DETECT`.
    """

    ecg: str = AUTO
    resp: str = AUTO
    bp: str = AUTO
    icg: str = AUTO
    beats: str = BEATS_FROM_FILE

    def choice(self, role: str) -> str:
        return getattr(self, role)

    def as_dict(self) -> dict[str, str]:
        """Only the choices that differ from automatic (compact in the design file)."""
        default = asdict(SignalSelection())
        return {k: v for k, v in asdict(self).items() if v != default[k]}

    @classmethod
    def from_dict(cls, data: dict | None) -> SignalSelection:
        known = {k: str(v) for k, v in (data or {}).items() if k in cls.__dataclass_fields__}
        return cls(**known)


def _recorded_key(role: str) -> str:
    return f"{role} (recorded)"


def _other_name(samples: dict, key: str) -> str | None:
    """Another key holding the very same channel object as *key*."""
    obj = samples[key]
    return next((k for k, v in samples.items() if k != key and v is obj), None)


def normalise_channels(session: Session) -> Session:
    """Give every channel a name of its own, so the role keys are only aliases.

    A loader that stored a channel directly under a role key (a CARSPAN file's
    ``ecg``) has it re-keyed ``"<role> (recorded)"``, with the role key still
    pointing at it.  The channel behind each role is recorded in
    ``signal_map``, and the first time also as the role's automatic pick.
    """
    samples = dict(session.samples)
    smap = dict(session.signal_map)
    changed = False
    for role in ROLES:
        if role not in samples:
            continue
        name = _other_name(samples, role)
        if name is None and smap.get(role) not in samples:
            name = _recorded_key(role)
            samples[name] = samples[role]
            changed = True
        name = name or smap.get(role)
        if name and smap.get(role) is None:
            smap[role] = name
            changed = True
        if name and _AUTO_PICK + role not in smap:
            smap[_AUTO_PICK + role] = name
            changed = True
    if not changed:
        return session
    return replace(session, samples=samples, signal_map=smap)


def channel_names(session: Session) -> list[str]:
    """The recorded channels a role can be set to, by their own names."""
    session = normalise_channels(session)
    return [k for k in session.samples if k not in ROLES]


def automatic_pick(session: Session, role: str) -> str | None:
    """The channel the automatic choice uses (or would use) for *role*."""
    return normalise_channels(session).signal_map.get(_AUTO_PICK + role)


def parked_sources(session: Session) -> list[str]:
    """The sources (``"file"`` or an ECG channel) with a remembered beat series."""
    return [k[len(_PARKED):] for k in session.events if k.startswith(_PARKED)]


def apply_signal_selection(session: Session, selection: SignalSelection, *,
                           existing_beats: str | None = BEATS_FROM_FILE) -> Session:
    """Point each role at its chosen channel and switch beat series to match.

    Rearranges only: no beats are detected here.  When the selected source has
    no beat series yet, ``hrv`` is left absent, so the preprocessing pipeline
    (or :func:`spectHR.dataset.reselect_signals` for an edited session)
    detects it.

    *existing_beats* names the source of the beats a session already holds
    when it has no record of it: ``"file"`` for a freshly loaded recording
    (the loader's beats), ``None`` to adopt them for whatever is now selected
    (a session cached before roles were recorded).
    """

    s = normalise_channels(session)
    samples, smap = dict(s.samples), dict(s.signal_map)
    for role in ROLES:
        _point_role(role, selection.choice(role), samples, smap, session.name)
    s = apply_canonical_channels(replace(s, samples=samples, signal_map=smap))
    return _switch_beats(s, selection.beats, existing_beats)


def _point_role(role: str, choice: str, samples: dict, smap: dict, name: str) -> None:
    """Point the alias *role* at *choice* (in place on *samples* / *smap*)."""
    if choice == AUTO:
        # Back to the automatic choice: its remembered pick, or (when the
        # role was set explicitly from the start) a fresh automatic match
        # by apply_canonical_channels.
        pick = smap.get(_AUTO_PICK + role)
        if smap.get(role) is not None and smap.get(role) != pick:
            samples.pop(role, None)
            smap.pop(role, None)
            if pick in samples:
                samples[role] = samples[pick]
                smap[role] = pick
    elif choice == "":
        samples.pop(role, None)
        smap[role] = ""
    elif choice in samples:
        samples[role] = samples[choice]
        smap[role] = choice
    else:
        logger.warning(f"{name}: no channel {choice!r} for {ROLE_TITLES[role]}; "
                       "keeping the automatic choice")


def _switch_beats(s: Session, beats: str, existing_beats: str | None) -> Session:
    """Make the active beat series (``hrv``) the one of the selected source.

    The source is the file when *beats* asks for it and the file has beats,
    else the ECG channel now selected.  The current series is parked under its
    own source, and the wanted one restored when it was parked before; when it
    was not, ``hrv`` is left absent, to be detected.
    """
    events, smap = dict(s.events), dict(s.signal_map)
    current = smap.get("beats")
    file_beats = (current == BEATS_FROM_FILE or _PARKED + BEATS_FROM_FILE in events
                  or (current is None and "hrv" in events and existing_beats == BEATS_FROM_FILE))
    wanted = BEATS_FROM_FILE if beats == BEATS_FROM_FILE and file_beats else smap.get("ecg") or None
    if current is None and "hrv" in events:     # beats of unrecorded origin
        current = existing_beats if existing_beats is not None else wanted
    if current != wanted:
        active = events.pop("hrv", None)
        if active is not None and current:
            events[_PARKED + current] = active
        if wanted and _PARKED + wanted in events:
            events["hrv"] = events.pop(_PARKED + wanted)
            logger.info(f"{s.name}: restored the beats of {wanted}")
    smap["beats"] = wanted or ""
    return replace(s, events=events, signal_map=smap)


@dataclass(frozen=True)
class SignalChoices:
    """What a recording offers each role, for choosing.

    ``channels`` lists every recorded channel by name; ``automatic`` gives the
    channel the automatic choice uses per role (absent when none fits);
    ``has_file_beats`` says whether the file carries beats of its own.
    """

    channels: tuple[str, ...]
    automatic: dict[str, str]
    has_file_beats: bool


def signal_choices(session: Session, channels: list[str] | None = None) -> SignalChoices:
    """The choices *session* offers (*channels* overrides the channel list).

    Works for a freshly loaded recording and for a processed one: automatic
    picks are resolved as the pipeline would resolve them.
    """

    s = apply_canonical_channels(normalise_channels(session))
    automatic = {role: s.signal_map[_AUTO_PICK + role] for role in ROLES
                 if s.signal_map.get(_AUTO_PICK + role)}
    has_file = (s.signal_map.get("beats") == BEATS_FROM_FILE
                or BEATS_FROM_FILE in parked_sources(s)
                or ("beats" not in s.signal_map and "hrv" in s.events))
    return SignalChoices(tuple(channels if channels is not None else channel_names(s)),
                         automatic, has_file)

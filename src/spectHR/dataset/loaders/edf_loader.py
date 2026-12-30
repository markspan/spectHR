# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""EDF / EDF+C loader, primary target is VU-AMS 5fs exports."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from spectHR.dataset.loaders._shared import build_epochs, rebased, recording_end
from spectHR.dataset.loaders.registry import register_loader
from spectHR.logger import logger
from spectHR.session import Samples, Session

# accelerometer -> respiration PCA (re-run per epoch for posture adaptivity)
from spectHR.signal.respiration import accel_to_respiration as _acc_to_rsp

# ---------------------------------------------------------------------------
# Low-level EDF / EDF+C binary parser
# ---------------------------------------------------------------------------

def _parse_edf_header(f):
    """Read global + per-signal EDF headers; return a header dict."""
    raw = f.read(256)
    if len(raw) < 256:
        raise IOError("File too short for EDF global header")

    n_header  = int(raw[184:192].decode("ascii").strip())
    reserved  = raw[192:236].decode("ascii").strip()
    n_records = int(raw[236:244].decode("ascii").strip())
    rec_dur   = float(raw[244:252].decode("ascii").strip())
    ns        = int(raw[252:256].decode("ascii").strip())

    FIELDS = [
        ("label",             16),
        ("transducer",        80),
        ("unit",               8),
        ("phys_min",           8),
        ("phys_max",           8),
        ("dig_min",            8),
        ("dig_max",            8),
        ("prefiltering",      80),
        ("n_samples_per_rec",  8),
        ("reserved",          32),
    ]
    sig_raw = f.read(ns * 256)
    sigs = [{} for _ in range(ns)]
    off = 0
    for fname, size in FIELDS:
        for i in range(ns):
            sigs[i][fname] = sig_raw[off:off+size].decode("ascii").strip()
            off += size

    for s in sigs:
        s["n_samples_per_rec"] = int(s["n_samples_per_rec"])
        s["phys_min"] = float(s["phys_min"])
        s["phys_max"] = float(s["phys_max"])
        s["dig_min"]  = float(s["dig_min"])
        s["dig_max"]  = float(s["dig_max"])
        dr = s["dig_max"] - s["dig_min"]
        pr = s["phys_max"] - s["phys_min"]
        s["gain"] = pr / dr if dr else 1.0
        # physical = gain * (digital - dig_min) + phys_min
        s["dc"]   = s["phys_min"] - s["gain"] * s["dig_min"]

    return {
        "n_header":  n_header,
        "reserved":  reserved,
        "n_records": n_records,
        "rec_dur":   rec_dur,
        "ns":        ns,
        "signals":   sigs,
    }


def _read_edf_data(filename: str):
    """
    Parse an EDF / EDF+C file.

    Returns
    -------
    hdr       : dict  (global header fields from _parse_edf_header)
    sigs      : list[dict]  per channel; each has label, unit, gain, dc,
                n_samples_per_rec, data (ndarray or None for ann channel)
    annotations : list[tuple(onset_s, duration_s, text)]
    """
    with open(filename, "rb") as f:
        hdr = _parse_edf_header(f)
        raw_data = f.read()  # all data records, starting at byte n_header

    sigs      = hdr["signals"]
    n_records = hdr["n_records"]

    spr          = [s["n_samples_per_rec"] for s in sigs]
    total_spr    = sum(spr)

    is_edf_plus  = hdr["reserved"].startswith("EDF+")
    ann_indices  = set()
    if is_edf_plus:
        for i, s in enumerate(sigs):
            if "EDF Annotations" in s["label"]:
                ann_indices.add(i)

    # Pre-allocate output buffers
    bufs     = [np.empty(n_records * n, dtype=np.float64) for n in spr]
    ann_recs = {i: [] for i in ann_indices}

    for rec in range(n_records):
        rec_byte = rec * total_spr * 2
        ch_byte  = 0
        for i, s in enumerate(sigs):
            n     = spr[i]
            start = rec_byte + ch_byte
            chunk = raw_data[start:start + n * 2]
            if i in ann_indices:
                ann_recs[i].append(chunk)
            else:
                dig = np.frombuffer(chunk, dtype="<i2").astype(np.float64)
                bufs[i][rec * n: rec * n + n] = s["gain"] * dig + s["dc"]
            ch_byte += n * 2

    for i, s in enumerate(sigs):
        s["data"] = None if i in ann_indices else bufs[i]

    annotations: list[tuple[float, float, str]] = []
    for i, recs in ann_recs.items():
        for chunk in recs:
            _parse_tals(chunk, annotations)

    return hdr, sigs, annotations


def _parse_tals(raw: bytes, out: list) -> None:
    """
    Parse EDF+C TAL records from one annotation-channel data block.

    Each TAL: ``+onset[\\x15duration]\\x14[text\\x14]*\\x00``
    Timekeeping TALs (no text) are silently skipped.
    """
    pos, n = 0, len(raw)
    while pos < n:
        end = raw.find(b"\x00", pos)
        if end == -1:
            end = n
        tal = raw[pos:end]
        pos = end + 1
        if not tal:
            continue
        parts = tal.split(b"\x14")
        if not parts:
            continue
        onset_dur = parts[0].decode("ascii", errors="replace")
        if "\x15" in onset_dur:
            onset_str, dur_str = onset_dur.split("\x15", 1)
        else:
            onset_str, dur_str = onset_dur, ""
        try:
            onset = float(onset_str)
        except ValueError:
            continue
        try:
            duration = float(dur_str) if dur_str else 0.0
        except ValueError:
            duration = 0.0
        for p in parts[1:]:
            text = p.decode("ascii", errors="replace").strip()
            if text:
                out.append((onset, duration, text))


# ---------------------------------------------------------------------------
# Channel identification
# ---------------------------------------------------------------------------

#: The VU-AMS channels spectHR uses, by role: role -> EDF labels (lower case).
_ROLE_LABELS = {
    "ecg": {"ecg"},
    "dz": {"dz"},
    "dzdt": {"dzdt", "dz/dt"},
    "z0": {"z0"},
    "mxr": {"mxr"},
    "myr": {"myr"},
    "mzr": {"mzr"},
}
_ANNOTATION_LABELS = {"edf annotations"}
_ACCEL = ("mxr", "myr", "mzr")
_DEVICE = "vuams"


def _key(name: str) -> str:
    """A VU-AMS channel's session key, e.g. ``ecg-[vuams]``."""
    return f"{name}-[{_DEVICE}]"


def _classify(sigs: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    """The EDF signals by role (:data:`_ROLE_LABELS`), and the others in file order."""
    by_role: dict[str, dict] = {}
    others: list[dict] = []
    for sig in sigs:
        if sig["data"] is None:
            continue
        label = sig["label"].lower()
        role = next((r for r, labels in _ROLE_LABELS.items() if label in labels), None)
        if role is not None:
            by_role[role] = sig
        elif label not in _ANNOTATION_LABELS:
            others.append(sig)
    return by_role, others


def _sample_rate(sig: dict, rec_dur: float) -> float:
    """Samples per second of an EDF signal (records of *rec_dur* seconds)."""
    return sig["n_samples_per_rec"] / rec_dur if rec_dur > 0 else float(sig["n_samples_per_rec"])


def _samples(sig: dict, key: str, rec_dur: float, values=None) -> Samples:
    """The EDF signal *sig* (or *values* sampled like it) as a channel *key*."""
    values = sig["data"].copy() if values is None else values
    times = np.arange(len(values), dtype=float) / _sample_rate(sig, rec_dur)
    return Samples(times, values, name=key)


def _respiration(by_role: dict[str, dict], rec_dur: float, requested: str) -> dict[str, Samples]:
    """Both respiration candidates, and the active ``rsp-[vuams]`` channel.

    VU-AMS / VU-DAMS scores respiration and RSA from the thoracic impedance
    (dZ): the physiological respiration signal, independent of posture.  The
    accelerometer-PCA surrogate (chest-wall motion) depends on posture (the
    gravity vector and the axis capturing chest expansion change between
    supine, standing and sitting) and picks up body motion; it is useful for
    ambulatory recordings or devices without an impedance channel.

    Both candidates are stored so the choice can change after load (workspace
    ``RespirationAnalysis.rsp_source``, applied by
    :func:`spectHR.dataset.preprocessing.apply_rsp_source`).  The active
    channel is the impedance signal (dZ, else dZ/dt), unless *requested* is
    ``"accelerometer"`` and that candidate could be built, or there is no
    impedance signal.
    """
    out: dict[str, Samples] = {}
    impedance = by_role.get("dz") or by_role.get("dzdt")
    if impedance is not None:
        out[_key("rsp_icg")] = _samples(impedance, _key("rsp_icg"), rec_dur)
    if all(axis in by_role for axis in _ACCEL):
        try:
            axes = [by_role[axis]["data"] for axis in _ACCEL]
            n = min(len(a) for a in axes)
            fs = _sample_rate(by_role["mxr"], rec_dur) if rec_dur > 0 else 1000.0
            surrogate = _acc_to_rsp(np.column_stack([a[:n] for a in axes]), fs)
            out[_key("rsp_acc")] = _samples(by_role["mxr"], _key("rsp_acc"), rec_dur, surrogate)
        except Exception as exc:   # noqa: BLE001, the impedance candidate still serves
            logger.warning(f"ACC→RSP failed: {exc}")

    icg, acc = out.get(_key("rsp_icg")), out.get(_key("rsp_acc"))
    if requested == "accelerometer" and acc is not None:
        chosen, source = acc, "accelerometer-PCA"
    elif icg is not None:
        chosen, source = icg, "ICG (DZ thoracic impedance)"
    elif acc is not None:
        chosen, source = acc, "accelerometer-PCA (no ICG channel)"
    else:
        return out
    out[_key("rsp")] = Samples(chosen.times.copy(), chosen.values.copy(), name=_key("rsp"))
    logger.info(f"Loaded RSP ({source}) → {_key('rsp')}  ({chosen.times.size} samples)")
    return out


def _annotation_markers(annotations, cfg: dict[str, str]) -> tuple[list[float], list[str]]:
    """EDF+C annotations as time-ordered epoch markers.

    An annotation with a duration becomes a ``"start <label>"`` /
    ``"stop <label>"`` pair, so the epoch builder derives the epoch; one
    without is a plain marker.  *cfg* maps VU-AMS condition codes to labels.
    """
    events: list[tuple[float, str]] = []
    for onset, duration, text in annotations:
        label = _vuams_label(text, cfg)
        if duration > 0:
            events += [(onset, f"start {label}"), (onset + duration, f"stop {label}")]
        else:
            events.append((onset, label))
    order = np.argsort([t for t, _ in events])
    return [events[i][0] for i in order], [events[i][1] for i in order]


# ---------------------------------------------------------------------------
# VU-AMS .cfg condition-label parser
# ---------------------------------------------------------------------------

def _load_vuams_cfg(edf_path: str) -> dict[str, str]:
    """
    Look for a VU-AMS condition-label file (.cfg) alongside the EDF file and
    return a mapping from condition number string to human-readable label.

    Search order
    ------------
    1. ``<same_stem>.cfg`` in the same directory (exact name match)
    2. Any single ``*.cfg`` file in the same directory (fallback for the
       common case where VU-AMS exports the cfg under a different base name)
    3. Nothing found → return empty dict (labels stay as raw codes)

    Format expected
    ---------------
    Lines are ``<number> <label>``; lines starting with ``#`` are comments.
    """
    edf_path_obj = Path(edf_path)
    candidates: list[Path] = []

    # 1. exact stem match
    exact = edf_path_obj.with_suffix(".cfg")
    if exact.exists():
        candidates = [exact]
    else:
        # 2. any .cfg in the same directory
        candidates = list(edf_path_obj.parent.glob("*.cfg"))

    if not candidates:
        return {}
    if len(candidates) > 1:
        logger.warning(
            "EDF loader: multiple .cfg files found; skipping condition-label "
            "lookup. Place a single .cfg next to the .edf to enable labeling."
        )
        return {}

    cfg_path = candidates[0]
    mapping: dict[str, str] = {}
    try:
        with open(cfg_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split(None, 1)
                if len(parts) == 2:
                    mapping[parts[0]] = parts[1]
        logger.info(
            f"EDF loader: loaded {len(mapping)} condition labels from {cfg_path.name}"
        )
    except OSError as exc:
        logger.warning(f"EDF loader: could not read {cfg_path}: {exc}")

    return mapping


def _vuams_label(code: str, cfg: dict[str, str]) -> str:
    """Resolve a VU-AMS annotation code (e.g. '10_') to a human label."""
    key = code.rstrip("_")
    return cfg.get(key, code)


# ---------------------------------------------------------------------------

@register_loader(".edf", label="EDF (VU-AMS)")
def load_edf(path: Path, **kwargs) -> Session:
    """
    Load a VU-AMS EDF / EDF+C export.

    Channel mapping
    ---------------
    ECG               → ``ecg-[vuams]``      (primary ECG for HRV)
    DZ                → ``rsp_icg-[vuams]``   (ICG / thoracic-impedance
                                              respiration candidate, what
                                              VU-AMS scores RSA from)
    MXR + MYR + MZR   → ``rsp_acc-[vuams]``   (PCA respiration-surrogate candidate)
    one of the above  → ``rsp-[vuams]``       (the *active* respiration channel)
    DZ, DZDT, Z0      → also stored as ``dz-[vuams]`` etc. for inspection
    MXR, MYR, MZR     → also stored as ``mxr-[vuams]`` etc.
    SCL, BAT, MYA     → auxiliary time series

    Both respiration candidates are stored so the active ``rsp-[vuams]``
    channel can be switched after load (workspace
    ``RespirationAnalysis.rsp_source`` = ``"icg"`` | ``"accelerometer"``,
    applied by ``spectHR.dataset.preprocessing.apply_rsp_source``).  The
    ``rsp_source`` keyword argument overrides the default at load time for
    headless use.  The default is ICG / thoracic impedance (matches VU-AMS).

    EDF+C annotations with duration ``onset\x15dur\x14label`` are converted
    to ``"start <label>"`` / ``"stop <label>"`` events so spectHR's epoch
    builder can derive epochs automatically.
    """
    logger.info(f"Loading EDF: {path}")

    hdr, sigs, annotations = _read_edf_data(str(path))
    rec_dur = hdr["rec_dur"]
    by_role, others = _classify(sigs)

    samples: dict[str, Samples] = {}
    if "ecg" in by_role:
        ecg = samples[_key("ecg")] = _samples(by_role["ecg"], _key("ecg"), rec_dur)
        fs = _sample_rate(by_role["ecg"], rec_dur) if rec_dur > 0 else 1000.0
        logger.info(f"Loaded ECG → {_key('ecg')}  ({ecg.values.size} samples @ {fs:.0f} Hz)")
    samples.update(_respiration(by_role, rec_dur, str(kwargs.get("rsp_source", "icg")).lower()))

    # The raw physiological channels, for inspection, and every other signal.
    for role in ("dz", "dzdt", "z0", *(r for r in by_role if r in _ACCEL)):
        if role in by_role and _key(role) not in samples:
            samples[_key(role)] = _samples(by_role[role], _key(role), rec_dur)
    for sig in others:
        key = _key(sig["label"].lower())
        samples[key] = _samples(sig, key, rec_dur)

    if annotations:
        marker_times, marker_labels = _annotation_markers(annotations, _load_vuams_cfg(str(path)))
        logger.info(f"Loaded {len(annotations)} EDF annotations → {len(marker_times)} events")
    else:   # always at least one epoch: the whole recording
        marker_times, marker_labels = [], []
        first = next(iter(samples.values()), None)
        if first is not None and first.times.size:
            marker_times = [float(first.times[0]), float(first.times[-1])]
            marker_labels = ["start experiment", "stop experiment"]

    samples, t_min = rebased(samples)
    marker_times = [t - t_min for t in marker_times]
    epochs = build_epochs(marker_times, marker_labels, t_start=0.0, t_end=recording_end(samples))
    return Session(name=Path(path).stem, samples=samples, epochs=epochs)

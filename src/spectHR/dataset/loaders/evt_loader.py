# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from spectHR.dataset.loaders._shared import build_epochs, rebased, recording_end
from spectHR.dataset.loaders.code_selection import resolve_epoch_codes
from spectHR.dataset.loaders.nff_loader import _load_nff_samples
from spectHR.dataset.loaders.registry import register_loader
from spectHR.logger import logger
from spectHR.session import Events, Samples, Session

_IBI_SCALE_TO_SECONDS = 10_000.0
_BP_SCALE_TO_MMHG = 10.0


@register_loader(".evt", label="CARSPAN events")
def load_evt(path: Path, **kwargs: Any) -> Session:
    """Load a CARSPAN .evt file (+ paired .nff if present) as a Session."""

    evt_path = Path(path)
    logger.info(f"Loading EVT: {evt_path}")

    rtop_times, marker_times, marker_labels = _parse_evt(evt_path)

    # ---- paired NFF? -------------------------------------------------------
    #
    # The NFF sample clock and the EVT event clock share one absolute time
    # base (e.g. both start at ~286.7 s for example1).  We rebase the whole
    # recording to start at 0 for display, which means shifting the NFF
    # samples *and the EVT events by the same offset*, shifting only the
    # samples (as an earlier version did) left the R-tops ~t_min_nff seconds
    # adrift of the ECG.
    samples: dict[str, Samples] = {}
    t_shift = 0.0
    nff_path = evt_path.with_suffix(".nff")
    if nff_path.exists():
        raw_samples, _cal = _load_nff_samples(nff_path)
        samples, t_shift = rebased(raw_samples)
        logger.info(f"Loaded paired NFF: {nff_path.name}")

    # Rebase the EVT events into the same 0-based frame as the NFF samples.
    if t_shift:
        rtop_times = rtop_times - t_shift
        marker_times = [t - t_shift for t in marker_times]

    # ---- R-peak events -----------------------------------------------------
    labels = np.full(rtop_times.shape, "N", dtype=object)
    hrv = Events(rtop_times, labels)

    # ---- time bounds -------------------------------------------------------
    all_times = rtop_times.tolist() + marker_times
    t_start = float(min(all_times)) if all_times else 0.0
    t_end   = float(max(all_times)) if all_times else 0.0

    t_end = max(t_end, recording_end(samples, default=t_end))

    # ---- epochs -------------------------------------------------------------
    epochs = build_epochs(marker_times, marker_labels, t_start=t_start, t_end=t_end)

    return Session(
        name=evt_path.stem,
        samples=samples,
        events={"hrv": hrv},
        epochs=epochs,
    )


def _read_evt(filename: Path) -> tuple[dict[str, list[int]], np.ndarray, np.ndarray]:
    """The declared event codes and the ``(code, time)`` data rows of an EVT file.

    Returns ``(declared, codes, times)``: *declared* maps ``"rpeak"``,
    ``"begin"`` and ``"end"`` to the codes the ``[Events]`` section gives for
    them, in declaration order (``BeginBlock``/``EndBlock``,
    ``Beginperiod``/``Endperiod``, ...).  A file without a ``[Data`` header
    is all data.
    """
    lines = filename.read_text().splitlines()
    declared: dict[str, list[int]] = {"rpeak": [], "begin": [], "end": []}
    codes: list[int] = []
    times: list[float] = []
    section = "" if any(ln.strip().lower().startswith("[data") for ln in lines) else "[data"
    for line in lines:
        stripped = line.strip()
        low = stripped.lower()
        if low.startswith("[end"):
            break
        if low.startswith("["):
            section = low
            continue
        if section.startswith("[events") and "=" in stripped:
            key, _, value = stripped.partition("=")
            kind = next((k for k in declared if key.strip().lower().startswith(k)), None)
            try:
                if kind is not None:
                    declared[kind].append(int(value))
            except ValueError:
                pass
        elif section.startswith("[data"):
            parts = stripped.split()
            try:
                code, t = int(parts[0]), float(parts[1])
            except (IndexError, ValueError):
                continue
            codes.append(code)
            times.append(t)
    return declared, np.asarray(codes), np.asarray(times)


def _paired_markers(pairs, codes: np.ndarray, times: np.ndarray):
    """One epoch per declared Begin/End *couple*, numbered across all pairs
    in declaration order, then time order: one Block couple (11/12) then two
    period couples (21/22) give epochs #1, #2 and #3."""
    marker_times: list[float] = []
    marker_labels: list[str] = []
    k = 0
    for begin, end in pairs:
        starts, stops = sorted(times[codes == begin].tolist()), sorted(times[codes == end].tolist())
        for bt, et in zip(starts, stops):
            k += 1
            marker_times += [float(bt), float(et)]
            marker_labels += [f"start epoch #{k}", f"stop epoch #{k}"]
    logger.info("EVT: %d epoch couple(s) from [Events] declarations", k)
    return marker_times, marker_labels


def _inferred_markers(codes: np.ndarray, times: np.ndarray, rtop_code: int):
    """Epoch markers from the non-R-top codes when none are declared.

    Two distinct codes alternate start, stop; with more, the code-selection
    hook (a dialog in the interface) says which codes start and stop epochs.
    """
    marker_times: list[float] = []
    marker_labels: list[str] = []
    other = codes != rtop_code
    other_codes, other_times = codes[other], times[other]
    distinct = np.unique(other_codes).size
    if distinct > 2:
        start_codes, stop_codes = resolve_epoch_codes(other_codes, rtop_code)
        if start_codes and stop_codes:
            for t in other_times[np.isin(other_codes, start_codes)]:
                marker_times.append(float(t))
                marker_labels.append("start epoch")
            for t in other_times[np.isin(other_codes, stop_codes)]:
                marker_times.append(float(t))
                marker_labels.append("stop epoch")
    elif distinct == 2:
        for i in range(min(other_times[::2].size, other_times[1::2].size)):
            marker_times += [float(other_times[2 * i]), float(other_times[2 * i + 1])]
            marker_labels += [f"start epoch #{i + 1}", f"stop epoch #{i + 1}"]
    return marker_times, marker_labels


def _parse_evt(filename: Path):
    """Return ``(rtop_times, marker_times, marker_labels)``."""
    declared, codes, times = _read_evt(filename)
    if not times.size:
        raise ValueError("EVT file contains no valid data.")

    if declared["rpeak"]:
        rtop_code = declared["rpeak"][-1]
        logger.info(f"RTop event code from [Events] section: {rtop_code}")
    else:
        rtop_code = int(Counter(codes.tolist()).most_common(1)[0][0])
        logger.info(f"RTop event code inferred by frequency: {rtop_code}")
    rtop_times = times[codes == rtop_code]
    if rtop_times.size == 0:
        raise ValueError("No RTops found in EVT file.")

    pairs = list(zip(declared["begin"], declared["end"]))
    marker_times, marker_labels = (_paired_markers(pairs, codes, times) if pairs
                                   else _inferred_markers(codes, times, rtop_code))

    # An epoch starts at the last R-peak before its marker (CARSPAN convention).
    for i, (t, label) in enumerate(zip(marker_times, marker_labels)):
        preceding = rtop_times[rtop_times < t]
        if label.startswith("start") and preceding.size:
            marker_times[i] = float(preceding[-1])

    logger.info("EVT: loaded %d R-tops and %d epoch marker(s)",
                rtop_times.size, len(marker_times) // 2)
    return rtop_times, marker_times, marker_labels

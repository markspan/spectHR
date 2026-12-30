# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from spectHR.dataset.loaders._shared import ecg_session, read_csv_columns
from spectHR.dataset.loaders.registry import register_loader
from spectHR.logger import logger

if TYPE_CHECKING:
    from spectHR.session import Session

_MISSING_SENTINEL = -1
_ECG_SCALE = 40.0


@register_loader("._csv", label="Harness CSV")
def load_harness_raw_csv(path: Path, **kwargs) -> Session:
    """Load raw ECG data from the Harness CSV format as a Session.

    Expected columns:
        - ``ms``        - timestamp in milliseconds, ``-1`` for missing
        - ``ECG Data``  - raw ECG amplitude, ``-1`` for missing; scaled by 40
    """

    logger.info(f"Loading raw Harness CSV: {path}")

    data = read_csv_columns(path, ("ms", "ECG Data"), delimiter=",", format_name="Harness CSV")
    ms_raw, ecg_raw = data["ms"], data["ECG Data"]

    ecg = np.where(ecg_raw == _MISSING_SENTINEL, np.nan, ecg_raw) * _ECG_SCALE
    ms  = np.where(ms_raw  == _MISSING_SENTINEL, np.nan, ms_raw)

    sample_indices = np.arange(ms.size)
    valid = np.isfinite(ms)
    if not valid.any():
        raise ValueError("Harness CSV contains no valid timestamps")

    from scipy.interpolate import interp1d
    ms_filled = interp1d(
        sample_indices[valid],
        ms[valid],
        kind="linear",
        bounds_error=False,
        fill_value=np.nan,
    )(sample_indices)

    times_seconds = ms_filled / 1000.0
    finite_diffs  = np.diff(times_seconds[np.isfinite(times_seconds)])
    if finite_diffs.size == 0:
        raise ValueError("Invalid timestamps in Harness CSV")

    dt    = float(np.median(finite_diffs))
    times = np.arange(ecg.size, dtype=float) * dt
    ecg   = ecg - np.nanmean(ecg)

    return ecg_session(path, "ecg-[harness_raw]", times, ecg)

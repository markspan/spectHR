# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from spectHR.dataset.loaders._shared import ecg_session, read_csv_columns
from spectHR.logger import logger

if TYPE_CHECKING:
    from spectHR.session import Session


def load_polar_raw_csv(path: Path, **kwargs) -> Session:
    """Load a raw Polar ECG CSV export as a Session.

    Expected columns (semicolon-separated):
        - 'timestamp [ms]'
        - 'ecg [uV]'
    """

    logger.info(f"Loading Polar raw CSV: {path}")

    data = read_csv_columns(path, ("timestamp [ms]", "ecg [uV]"), delimiter=";",
                            format_name="Polar raw ECG")
    return ecg_session(path, "ecg-[polar_raw]", data["timestamp [ms]"] / 1000.0,
                       data["ecg [uV]"])

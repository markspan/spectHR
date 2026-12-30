# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Recording loaders.  Each module registers its formats with
:func:`register_loader` when imported, so every one is imported here."""
from __future__ import annotations

import spectHR.dataset.loaders.acq_loader  # noqa: F401
import spectHR.dataset.loaders.brainvision_loader  # noqa: F401
import spectHR.dataset.loaders.edf_loader  # noqa: F401
import spectHR.dataset.loaders.evt_loader  # noqa: F401
import spectHR.dataset.loaders.harness_csv  # noqa: F401
import spectHR.dataset.loaders.nff_loader  # noqa: F401
import spectHR.dataset.loaders.pkl_loader  # noqa: F401
import spectHR.dataset.loaders.rr_text  # noqa: F401  (also reads Polar raw ECG)
import spectHR.dataset.loaders.wfdb_loader  # noqa: F401
import spectHR.dataset.loaders.xdf_loader  # noqa: F401
from spectHR.dataset.loaders.registry import (
    LoaderSpec,
    load,
    loader_for,
    readable_files,
    register_loader,
    supported_extensions,
)

__all__ = [
    "LoaderSpec",
    "load",
    "loader_for",
    "readable_files",
    "register_loader",
    "supported_extensions",
]

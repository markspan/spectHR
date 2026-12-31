# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The divisor of every standard deviation over a beat series.

CARSPAN divides by the count *N* (``T_EventFile.pas`` ``GetSampMeanAndStdDev``,
``T_DataCorrect.pas``, ``T_AnaFunctions.pas``); the Task Force (1996)
definition, and with it Kubios, pyHRV and NeuroKit2, by *N* − 1.  The choice
is the workspace setting ``Statistics.sd_divisor`` (:attr:`AnalysisConfig.sd_ddof`
in the metrics): ``"N"`` in the default and CARSPAN presets, ``"N-1"`` in the
Task Force and VU-DAMS presets.  The two differ by the factor √(N / (N − 1)):
0.2 % for a 5-min epoch of 300 beats, 1.4 % for 30 s of 35.

It applies to SDNN, SDSD, SD1, SD2, the SD of heart rate, CVNN, CVSD and the
blood-pressure and respiration-period SDs, so they stay mutually consistent
(``cvnn == 100 · sdnn / mean`` either way).
"""
from __future__ import annotations

import numpy as np

__all__ = ["ddof_of", "sd", "var"]


def ddof_of(source, ddof: int | None = None) -> int:
    """The delta degrees of freedom to use: *ddof* when given, else the
    ``sd_ddof`` of *source*'s analysis config (an epoch context), else 0
    (CARSPAN's divisor *N*) for a plain beat series."""
    if ddof is not None:
        return int(ddof)
    return int(getattr(getattr(source, "config", None), "sd_ddof", 0))


def sd(values, ddof: int) -> float:
    """Standard deviation with divisor ``N - ddof``; NaN when ``N <= ddof``."""
    values = np.asarray(values, dtype=float)
    return float(np.std(values, ddof=ddof)) if values.size > ddof else float("nan")


def var(values, ddof: int) -> float:
    """Variance with divisor ``N - ddof``; NaN when ``N <= ddof``."""
    values = np.asarray(values, dtype=float)
    return float(np.var(values, ddof=ddof)) if values.size > ddof else float("nan")

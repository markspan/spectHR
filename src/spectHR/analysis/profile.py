# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
# spectHR/analysis/profile.py
"""
Sliding-window band-power profile computation.

Standalone implementation of the CARSPAN ``RunProfileSommation`` pipeline
(``T_AnaFunctions.pas`` 2888-3056).

Public surface
--------------
compute_band_power_profile(series, *, window_s, step_s, ...) -> ProfileResult
"""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

import numpy as np

from spectHR.analysis.psd._band_power import band_power_rectangular
from spectHR.analysis.psd._config import (
    _DEFAULT_PSD_METHOD,
    PsdMethod,
    respiration_max,
    respiration_min,
)
from spectHR.analysis.psd._utils import ProfileResult
from spectHR.analysis.sliding import (
    breathing_frequencies,
    smoothed_ignoring_nan,
    window_grid,
    window_psds,
)
from spectHR.logger import logger

__all__ = [
    "compute_band_power_profile",
    "summarize_profile_band",
    "profile_band_data",
    "profile_summary_scalars",
]


def summarize_profile_band(
    power: np.ndarray, t_rel: np.ndarray
) -> dict[str, float]:
    """Scalar summary of one band's sliding-window power profile.

    Returns ``mean`` / ``std`` (population, ``ddof=0``) / ``min`` / ``max``
    over the finite windows, plus ``t_max``, the epoch-relative time (read
    from ``t_rel``) of the window holding the maximum power. Returns an
    empty dict when no window is finite, so callers can splat it directly.
    """
    power = np.asarray(power, dtype=float)
    finite_mask = np.isfinite(power)
    finite = power[finite_mask]
    if finite.size == 0:
        return {}
    fi = np.where(finite_mask)[0]
    return {
        "mean":  float(np.mean(finite)),
        "std":   float(np.std(finite, ddof=0)),
        "min":   float(np.min(finite)),
        "max":   float(np.max(finite)),
        "t_max": float(np.asarray(t_rel)[fi[int(np.argmax(finite))]]),
    }





def profile_band_data(
    prof_res,
    t_rel: np.ndarray,
    *,
    emit_bands: Optional[list] = None,
) -> dict:
    """Per-band data dict: ``{band_name: {"power": array, **stats}}``.

    Calls :func:`summarize_profile_band` once per band and bundles the raw
    power array with the scalar stats.  Used by both :func:`profile_summary_scalars`
    (flat CSV columns) and the HDF5 writer (array + attributes), so
    ``summarize_profile_band`` is never called more than once per band per epoch.
    """
    out: dict = {}
    names_in = list(prof_res.band_names)
    for bname in (emit_bands or names_in):
        if bname not in names_in:
            continue
        power = prof_res.band_power[names_in.index(bname)]
        out[bname] = {"power": power, **summarize_profile_band(power, t_rel)}
    return out


def profile_summary_scalars(
    prof_res,
    t_rel: np.ndarray,
    *,
    emit_bands: Optional[list] = None,
    window_s: float,
    step_s: float,
    adaptive_band_name: Optional[str] = None,
    adaptive_source: Optional[str] = None,
) -> dict:
    """Flatten a :class:`ProfileResult` into the named scalar columns the
    parameters export writes.

    Produces, for each emitted band, ``{band}_prof_{mean,std,min,max,t_max}``
    (via :func:`profile_band_data`), plus the run-level metadata columns
    ``prof_method``, ``prof_unit``, ``prof_window_s``, ``prof_step_s``,
    ``prof_n_windows`` and, when an adaptive band was used,
    ``prof_adaptive_band`` / ``prof_adaptive_source``.

    Centralising the column-naming here keeps the CSV/HDF5 column set defined in
    the analysis layer rather than in the UI export code.

    Parameters
    ----------
    prof_res
        The ``ProfileResult`` from :func:`compute_band_power_profile`.
    t_rel
        Epoch-relative window-centre times (used for ``t_max``).
    emit_bands
        Band names to emit, in order; ``None`` emits every band in *prof_res*.
        Names absent from *prof_res* are skipped.
    window_s, step_s
        The sliding-window settings, echoed into the metadata columns.
    adaptive_band_name, adaptive_source
        When set, recorded as ``prof_adaptive_band`` / ``prof_adaptive_source``.
    """
    scalars: dict = {}
    for bname, bd in profile_band_data(prof_res, t_rel, emit_bands=emit_bands).items():
        for stat in ("mean", "std", "min", "max", "t_max"):
            if stat in bd:
                scalars[f"{bname}_prof_{stat}"] = bd[stat]

    scalars["prof_method"]    = prof_res.method or ""
    scalars["prof_unit"]      = prof_res.unit or ""
    scalars["prof_window_s"]  = window_s
    scalars["prof_step_s"]    = step_s
    scalars["prof_n_windows"] = int(np.asarray(prof_res.timestamps).size)
    if adaptive_band_name:
        scalars["prof_adaptive_band"]   = adaptive_band_name
        scalars["prof_adaptive_source"] = adaptive_source
    return scalars


def _strip_hz(unit_str: str) -> str:
    """Remove a trailing '/Hz' suffix from a unit label."""
    raw = str(unit_str).strip()
    for suffix in ("/Hz", "/hz", " /Hz", " /hz"):
        if raw.endswith(suffix):
            return raw[: -len(suffix)].rstrip()
    return raw


def _band_power_grid(psds, bands, resp_freqs: np.ndarray | None) -> np.ndarray:
    """``(n_bands, n_windows)`` band powers; an adaptive band follows the
    window's breathing frequency when one was found, else its default edges."""
    grid = np.full((len(bands), len(psds)), np.nan, dtype=np.float64)
    for i, psd in enumerate(psds):
        if psd is None:
            continue
        breath = resp_freqs[i] if resp_freqs is not None else np.nan
        top = float(psd.freqs[-1]) if psd.freqs.size else float("inf")
        for b, band in enumerate(bands):
            if band.respiration_band and np.isfinite(breath):
                lo = respiration_min(band, float(breath), top)
                hi = respiration_max(band, float(breath), top)
            else:
                lo, hi = band.low, band.high
            if hi > lo:
                grid[b, i] = band_power_rectangular(psd.freqs, psd.power, lo, hi)
    return grid


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_band_power_profile(
    series,
    *,
    window_s: float,
    step_s: float,
    psd_method: Optional[PsdMethod] = None,
    rsp_phases=None,
    adaptive_source: str = "respiration_channel",
    smooth_breath_freq: bool = False,
) -> ProfileResult:
    """Sliding-window band-power profile (CARSPAN ``RunProfileSommation``).

    Faithful port of CARSPAN's ``RunAnalysis(Tag=1)`` profile pipeline
    from ``T_AnaFunctions.pas`` (``RunDFT`` 2032, ``RunPDS`` 2152,
    ``RunResample`` 2320, ``RunMAW`` 2421, ``RunProfileSommation``
    2888-3056).

    Parameters
    ----------
    series : series-like
        An ``Events`` (or compatible object) exposing ``.times``, ``.ibi``,
        ``.labels`` and ``.window()``.
    window_s : float
        Window length in seconds.
    step_s : float
        Step between successive windows in seconds.  Must be < ``window_s``.
    psd_method : PsdMethod, optional
        Explicit PSD configuration override.
    rsp_phases : IntervalsLike, optional
        Respiration phase intervals (INH/EXH) used when ``adaptive_source``
        is ``"respiration_channel"`` (the epoch's ``breath`` Intervals).
    adaptive_source : {"respiration_channel", "psd_peak"}
        Where per-window breathing frequency comes from when an adaptive
        band is configured.
    smooth_breath_freq : bool
        Apply a 3-point MA to the breathing-frequency sequence before
        computing adaptive band edges.  Requires a two-pass run.

    Returns
    -------
    ProfileResult
        ``timestamps`` (window centres in s), ``band_names``,
        ``band_power`` of shape ``(n_bands, n_windows)``, ``unit``,
        ``method``, ``window_s``, ``step_s``, ``resp_freqs``.
    """
    # Validate parameters and build the time axis (delegates to the helper
    # shared with spectHR.analysis.transfer.compute_transfer_profile).
    n_windows, timestamps, t0 = window_grid(
        series, window_s=window_s, step_s=step_s, context="profile",
    )

    method = psd_method if psd_method is not None else _DEFAULT_PSD_METHOD

    # Pascal calls Resample for profiles too but with OldRes = 1/WindowLength
    # (native DFT resolution), so the display grid matches the native grid and
    # no actual bin-averaging occurs. Setting freq_resolution=1/window_s with
    # resample_to_display_grid=True mirrors this: the resample step is invoked
    # but is a no-op because display_resolution == delta_f.
    profile_method = replace(
        method,
        carspan=replace(method.carspan,
                       freq_resolution=1.0 / window_s,
                       resample_to_display_grid=True),
    )

    bands = list(method.bands.values())
    adaptive = next((band for band in bands if band.respiration_band), None)
    if adaptive is not None and adaptive_source == "respiration_channel" and rsp_phases is None:
        logger.warning(
            "compute_band_power_profile: adaptive_source='respiration_channel' "
            "but no respiration channel is loaded in this dataset. "
            "Falling back to psd_peak for every window."
        )

    starts = t0 + np.arange(n_windows) * step_s
    psds = window_psds(series, starts, window_s, profile_method, smooth=True)
    unit = next((_strip_hz(psd.unit) for psd in psds if psd is not None), "")

    resp_freqs = None
    if adaptive is not None:
        resp_freqs = breathing_frequencies(
            psds, starts, window_s, (adaptive.low, adaptive.high),
            rsp_phases if adaptive_source == "respiration_channel" else None,
            from_psd_peak=adaptive_source in ("respiration_channel", "psd_peak"))
        if smooth_breath_freq:
            resp_freqs = smoothed_ignoring_nan(resp_freqs)

    grid = _band_power_grid(psds, bands, resp_freqs)
    return ProfileResult(
        timestamps=timestamps,
        band_names=list(method.bands),
        band_power=grid,
        unit=unit,
        method=method.algorithm,
        window_s=float(window_s),
        step_s=float(step_s),
        resp_freqs=resp_freqs,
    )

# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Sliding-window PSD grid (spectrogram) computation.

The 2-D heat-map and 3-D surface renderers both need exactly the same
sliding-window PSD grid: a matrix of shape ``(n_freqs, n_windows)``
together with its frequency and time axes and an optional per-window
breathing-frequency overlay.

This is the algorithm half of that pipeline and lives in ``spectHR`` so it
shares the same window arithmetic as :mod:`spectHR.analysis.profile` and
stays usable headlessly. The display-only helpers (grid normalisation,
epoch-relative time axis, surface downsampling) live with the renderers in
``spectICL``.

Public surface
--------------
``SpectrogramData``            - the compute → render exchange container.
``fetch_spectrogram(...)``     - compute one epoch's grid; never raises.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from spectHR.analysis.psd._config import _DEFAULT_PSD_METHOD, PsdMethod
from spectHR.analysis.sliding import breathing_frequencies, window_psds

__all__ = ["SpectrogramData", "fetch_spectrogram"]

#: The PSD-peak search range for the breathing frequency when no band
#: follows respiration: the standard HF band (Hz).
_HF_DEFAULT = (0.15, 0.40)


# ---------------------------------------------------------------------------
# Data container
# ---------------------------------------------------------------------------


@dataclass
class SpectrogramData:
    """All data needed to render one epoch spectrogram tile.

    This is the only object exchanged between the compute layer and the
    rendering layer.  Renderers must not call ``PSDEngine`` themselves;
    all spectral computation belongs here.

    Attributes
    ----------
    label : str
        Human-readable epoch name, used as the tile title.
    timestamps : ndarray, shape (n_windows,)
        Absolute time of each window centre in seconds.  Convert to
        epoch-relative seconds with the renderer's ``epoch_relative_times``.
    freqs : ndarray, shape (n_freqs,)
        Frequency axis in Hz, common to every column of ``power_grid``.
    power_grid : ndarray, shape (n_freqs, n_windows)
        Per-window PSD power.  ``NaN`` where a window could not be
        computed (too few beats, engine failure).  Not normalised.
    unit : str
        Physical unit of the power values (e.g. ``"mMI²"`` or ``"ms²"``).
    method : str
        Name of the PSD method used (e.g. ``"carspan_strict"``).
    window_s : float
        Analysis window length in seconds.
    step_s : float
        Window slide step in seconds.
    resp_freqs : ndarray or None, shape (n_windows,)
        Per-window breathing frequency in Hz, ``NaN`` where unavailable.
        ``None`` when no finite value was recovered for any window.
    error : str or None
        Non-``None`` when the epoch could not be computed.  All array
        fields are empty in that case.  Renderers should draw a
        placeholder tile when ``error`` is set.
    """

    label:       str
    timestamps:  np.ndarray          # (n_windows,)   absolute window centres
    freqs:       np.ndarray          # (n_freqs,)     Hz
    power_grid:  np.ndarray          # (n_freqs, n_windows)   raw PSD power
    unit:        str
    method:      str
    window_s:    float
    step_s:      float
    resp_freqs:  np.ndarray | None = None   # (n_windows,) or None
    error:       str | None        = None


# ---------------------------------------------------------------------------
# Main compute function
# ---------------------------------------------------------------------------


def _on_common_grid(psds: list, freqs: np.ndarray) -> np.ndarray:
    """``(n_freqs, n_windows)`` power, every window on the frequency grid *freqs*.

    A window on another grid (a shorter window at an epoch's tail) is
    interpolated onto it; bins outside its own range, and windows without a
    spectrum, are NaN.
    """
    grid = np.full((freqs.size, len(psds)), np.nan, dtype=np.float64)
    for i, psd in enumerate(psds):
        if psd is None or psd.freqs.size == 0:
            continue
        if np.array_equal(psd.freqs, freqs):
            grid[:, i] = psd.power
        else:
            grid[:, i] = np.interp(freqs, psd.freqs, psd.power, left=np.nan, right=np.nan)
    return grid


def fetch_spectrogram(
    series,
    label: str,
    *,
    window_s: float,
    step_s: float,
    psd_method: PsdMethod | None = None,
    adaptive_source: str = "respiration_channel",
    rsp_phases=None,
) -> SpectrogramData:
    """Compute the sliding-window PSD grid for one cardio series.

    This function never raises.  All failures produce a
    :class:`SpectrogramData` with ``error`` set and empty array fields,
    so renderers can draw a labelled placeholder tile without any
    ``try/except`` boilerplate of their own.

    Parameters
    ----------
    series
        An ``Events`` (or compatible) object exposing ``.times`` and
        ``.window(t_start, t_end)``.
    label : str
        Epoch name, stored verbatim in the returned ``SpectrogramData``.
    window_s : float
        Length of each analysis window in seconds.
    step_s : float
        Slide step in seconds.  Must be less than ``window_s``.
    psd_method : PsdMethod or None
        PSD configuration dataclass.  When ``None`` the module-level
        ``_DEFAULT_PSD_METHOD`` is used.
    adaptive_source : str
        Controls how the per-window breathing frequency is estimated.

        ``"respiration_channel"``
            Stage 1: ``mean_breath_frequency_hz`` on *rsp_phases* sliced to
            the window.  Stage 2 (PSD peak in the HF band) runs as a fallback
            for windows where Stage 1 produces no result.

        ``"psd_peak"``
            Stage 1 is skipped; every window uses the PSD-peak
            fallback.  Chosen when no respiration channel is loaded,
            or when the Profile settings select this source.

    Returns
    -------
    SpectrogramData
        On success all fields are populated.
        On failure ``error`` is set and array fields are empty.

    Notes
    -----
    The CARSPAN display-grid resample step (interpolation to 0.01 Hz)
    is disabled per-window, matching the profile-widget convention.
    This preserves the native frequency resolution inside each window
    and avoids aliasing when windows are short.

    The common frequency grid is taken from the first successfully
    computed window.  Subsequent windows that land on a different grid
    (e.g. slightly shorter windows at the tail of an epoch) are
    interpolated onto the common grid; extrapolated bins are set to
    ``NaN``.
    """
    # ---- sentinel value returned on any early exit -------------------
    empty = SpectrogramData(
        label=label,
        timestamps=np.array([]),
        freqs=np.array([]),
        power_grid=np.empty((0, 0)),
        unit="",
        method="",
        window_s=window_s,
        step_s=step_s,
    )

    try:
        method = psd_method if psd_method is not None else _DEFAULT_PSD_METHOD

        # Disable the CARSPAN display-grid resample per window so the
        # native frequency resolution survives.  This mirrors exactly
        # what the band-power profile does for its per-window integrals.
        per_window_method = replace(
            method,
            carspan=replace(method.carspan, resample_to_display_grid=False),
        )

        if series.times.size == 0:
            return replace(empty, error="Empty series")

        t0       = float(series.times[0])
        duration = float(series.times[-1]) - t0

        if duration < window_s:
            return replace(empty, error="Epoch shorter than window")

        n_windows = int((duration - window_s) / step_s) + 1
        if n_windows < 1:
            return replace(empty, error="No window fits in epoch")

        # Each window's breathing frequency: from the respiration phases
        # (when chosen and loaded), else the PSD peak inside the first
        # respiration-following band (standard HF when there is none).
        hf = next((band for band in method.bands.values() if band.respiration_band), None)
        peak_range = (hf.low, hf.high) if hf is not None else _HF_DEFAULT
        starts = t0 + np.arange(n_windows) * step_s
        psds = window_psds(series, starts, window_s, per_window_method, smooth=False)
        resp_freqs = breathing_frequencies(
            psds, starts, window_s, peak_range,
            rsp_phases if adaptive_source == "respiration_channel" else None)

        # The first window with a spectrum defines the common frequency grid.
        first = next((psd for psd in psds if psd is not None and psd.freqs.size), None)
        if first is None:
            return replace(empty, error="No spectra could be computed")

        return SpectrogramData(
            label=label,
            timestamps=starts + window_s / 2.0,          # window centres (s)
            freqs=first.freqs.copy(),
            power_grid=_on_common_grid(psds, first.freqs),
            unit=first.unit or "",
            method=first.method or "",
            window_s=window_s,
            step_s=step_s,
            # Only carried when at least one window yielded a value.
            resp_freqs=resp_freqs if np.isfinite(resp_freqs).any() else None,
        )

    except Exception as exc:
        return replace(empty, error=f"Spectrogram compute failed: {exc}")

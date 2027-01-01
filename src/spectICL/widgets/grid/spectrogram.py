# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Spectrogram docks: :class:`SpectrogramPlotWidget` (2-D heat map) and
:class:`Spectrogram3DPlotWidget` (interactive 3-D surface).

Both show the per-epoch sliding-window PSD grid (:func:`fetch_spectrogram`):
time on x, frequency on y, power as colour (2-D) or height (3-D).  When a
respiration channel is loaded the per-window breathing frequency is overlaid
(green dashed) so the user can see the HF peak track the breathing rate, as in
V2.  Window/step, colormap and the overlay toggle come from the workspace;
the widgets only draw.

The 2-D tile carries a colour bar in the power unit, dotted lines at the
frequency-band edges (labelled on the right), and shows windows without an
estimate in neutral grey rather than white, so "no data" never reads as
"low power".
"""
from __future__ import annotations

import numpy as np
from matplotlib import patheffects
from matplotlib.figure import Figure

# Registers the "3d" projection as a side effect of import.
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401

from spectHR.analysis.spectrogram import fetch_spectrogram
from spectHR.session import Session
from spectICL.common.axis_format import use_compact_ticks
from spectICL.common.spectral_plots import band_x_range
from spectICL.theme import PALETTE, SIGNALS
from spectICL.widgets._spectrogram_compute import (
    MAX_SURFACE_BINS,
    downsample_for_surface,
    epoch_relative_times,
    normalise_grid,
)
from spectICL.widgets.grid.base import EpochGridView


class _SpectrogramBase(EpochGridView):
    """Shared settings + per-epoch compute for the 2-D and 3-D spectrograms."""

    def _resolve(self, config) -> None:
        view = self._view(config)
        self._psd_method = view.psd_method
        self._ss = view.spectrogram_settings
        self._bands = view.display_bands

    def _compute_epoch(self, events, scoped: Session):
        return fetch_spectrogram(
            events, "epoch",
            window_s=self._ss["window_s"],
            step_s=self._ss["step_s"],
            psd_method=self._psd_method,
            adaptive_source=self._ss["adaptive_source"],
            rsp_phases=scoped.intervals.get("breath"),
        )


class SpectrogramPlotWidget(_SpectrogramBase):
    """Per-epoch HRV spectrograms (2-D heat map)."""

    DOCK_NAME = "spectrogram"

    def _render_tile(self, fig: Figure, label: str, result) -> None:
        ax = fig.add_subplot(111)
        if result.error or result.power_grid.size == 0:
            ax.text(0.5, 0.5, f"{label}\n{result.error or 'no data'}",
                    ha="center", va="center", transform=ax.transAxes,
                    fontsize=8, color=PALETTE.text_muted)
            ax.set_xticks([])
            ax.set_yticks([])
            return

        # Epoch-relative time on x, frequency on y, power as colour.  Windows
        # with no estimate (NaN) show the grey axes background: "no data".
        ax.set_facecolor(PALETTE.header)
        t = epoch_relative_times(result)
        mesh = ax.pcolormesh(t, result.freqs, result.power_grid,
                             cmap=self._ss["colormap"], shading="nearest",
                             rasterized=True)
        bar = fig.colorbar(mesh, ax=ax, fraction=0.045, pad=0.02)
        bar.set_label(result.unit or "power", fontsize=7)
        bar.ax.tick_params(labelsize=6)
        bar.outline.set_linewidth(0.5)
        use_compact_ticks(bar.ax.yaxis)

        lo, hi = band_x_range(self._bands)
        f = np.asarray(result.freqs, dtype=float)
        if f.size:
            ax.set_ylim(max(lo, float(f.min())), min(hi, float(f.max())))
        _draw_band_edges(ax, self._bands)

        # Breathing-frequency overlay (per-window), V2-style, with a light halo
        # so it reads on dark and bright parts of the map alike.
        if self._ss.get("show_respiration_overlay", True) and result.resp_freqs is not None:
            rf = np.asarray(result.resp_freqs).ravel()
            if rf.size == t.size and np.any(np.isfinite(rf)):
                ax.plot(t, rf, color=SIGNALS.respiration, ls="--", lw=1.4,
                        label="breathing frequency", path_effects=[
                            patheffects.Stroke(linewidth=3.0, foreground=SIGNALS.halo,
                                               alpha=0.8),
                            patheffects.Normal()])
                # Framed (the theme's default is frameless): it sits on the map.
                ax.legend(fontsize=6, loc="upper right", frameon=True, framealpha=0.85,
                          facecolor=PALETTE.surface, edgecolor="none", borderpad=0.3,
                          handlelength=2.0)

        ax.set_title(label, fontsize=9)
        ax.set_xlabel("Time (s)", fontsize=8)
        ax.set_ylabel("Frequency (Hz)", fontsize=8)
        ax.tick_params(labelsize=7)


def _draw_band_edges(ax, bands: dict) -> None:
    """Dotted lines at the named bands' edges, each band labelled on the right."""
    named = [(n, s) for n, s in bands.items()
             if n != "FullRange" and "low" in s and "high" in s]
    y0, y1 = ax.get_ylim()
    edges = sorted({float(s[k]) for _n, s in named for k in ("low", "high")})
    for edge in edges:
        if y0 < edge < y1:
            ax.axhline(edge, color=SIGNALS.halo, linestyle=":", linewidth=0.8,
                       alpha=0.85, zorder=2)
    halo = [patheffects.Stroke(linewidth=2.0, foreground=PALETTE.text, alpha=0.6),
            patheffects.Normal()]
    for name, spec in named:
        mid = 0.5 * (float(spec["low"]) + float(spec["high"]))
        if y0 < mid < y1:
            ax.text(0.99, mid, name, transform=ax.get_yaxis_transform(), ha="right",
                    va="center", fontsize=6, color=PALETTE.text_on_primary,
                    path_effects=halo, zorder=3)


class Spectrogram3DPlotWidget(_SpectrogramBase):
    """Per-epoch HRV spectrograms as 3-D surfaces (V2)."""

    DOCK_NAME = "spectrogram3d"
    #: Two tiles per row, but each twice the usual height, the 3-D surface
    #: needs vertical room yet leaves whitespace at the sides, so a tall,
    #: half-width tile reads better than one stretched full-width.
    TILE_HEIGHT_FACTOR = 2.0
    #: The 3-D axes fill the figure by hand (set_position), no layout engine.
    TILE_LAYOUT = None

    def _render_tile(self, fig: Figure, label: str, result) -> None:
        ax = fig.add_subplot(111, projection="3d")
        # Let the cube use most of the figure (Axes3D otherwise leaves a wide
        # margin), keeping a strip on the right for the z-axis ticks and label.
        ax.set_position([0.0, 0.0, 0.89, 1.0])
        if result.error or result.power_grid.size == 0:
            ax.text2D(0.5, 0.5, f"{label}\n{result.error or 'no data'}",
                      ha="center", va="center", transform=ax.transAxes,
                      fontsize=8, color=PALETTE.text_muted)
            return

        # Normalise to [0, 1] per epoch, then downsample so the surface stays
        # inside the polygon budget (MAX_SURFACE_BINS per axis).
        norm = normalise_grid(result.power_grid)
        t_rel = epoch_relative_times(result)
        ds_grid, ds_freqs, ds_t = downsample_for_surface(norm, result.freqs, t_rel)
        T, F = np.meshgrid(ds_t, ds_freqs)
        Z = np.where(np.isfinite(ds_grid), ds_grid, 0.0)

        ax.plot_surface(T, F, Z, cmap=self._ss["colormap"], vmin=0.0, vmax=1.0,
                        rstride=1, cstride=1, linewidth=0, antialiased=True,
                        alpha=0.9)
        # text2D (not set_title) so the label is not clipped by the full-figure axes.
        ax.text2D(0.5, 0.98, label, transform=ax.transAxes,
                  ha="center", va="top", fontsize=9)
        ax.set_xlabel("Time (s)", fontsize=7, labelpad=2)
        ax.set_ylabel("Hz", fontsize=7, labelpad=2)
        ax.set_zlabel("relative power", fontsize=7, labelpad=4)
        ax.set_zlim(0.0, 1.0)
        ax.view_init(elev=35.0, azim=-60.0)
        ax.tick_params(labelsize=6)

        # Breathing-frequency overlay, floating just above the surface (on the
        # z = 0 floor the surface hid it).
        if self._ss.get("show_respiration_overlay", True) and result.resp_freqs is not None:
            rf = np.asarray(result.resp_freqs).ravel()
            stride = max(1, len(t_rel) // MAX_SURFACE_BINS)
            rf_ds = rf[::stride]
            if rf_ds.size == ds_t.size and np.any(np.isfinite(rf_ds)):
                rf_clean = np.where(np.isfinite(rf_ds), rf_ds, 0.0)
                ax.plot(ds_t, rf_clean, np.full_like(rf_clean, 1.02),
                        color=SIGNALS.respiration, ls="--", lw=1.6, alpha=0.95,
                        label="breathing frequency", zorder=10)
                ax.legend(fontsize=6, loc="upper right", frameon=True, framealpha=0.85,
                          facecolor=PALETTE.surface, edgecolor="none")

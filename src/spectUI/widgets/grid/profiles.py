# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-3.0-or-later
"""
:class:`ProfilePlotWidget`, per-epoch band-power profile dock.

One tile per active epoch showing the sliding-window band-power profile
(:func:`compute_band_power_profile`), one coloured line per frequency band.
A row of band checkboxes (like the Poincaré epoch selector) picks which bands
are drawn; toggling re-renders the tiles without recomputing.  Window/step,
adaptive source and the PSD method come from the workspace; the widget
computes nothing.
"""
from __future__ import annotations

from matplotlib.figure import Figure

from spectHR.analysis._smoothing import smooth3 as _smooth3
from spectHR.analysis.profile import compute_band_power_profile
from spectHR.session import Session
from spectUI.common.axis_format import use_compact_ticks
from spectUI.common.spectral_plots import band_color, strip_per_hz
from spectUI.widgets.grid.band_select import BandSelectorMixin
from spectUI.widgets.grid.base import EpochGridView


class ProfilePlotWidget(BandSelectorMixin, EpochGridView):
    """Per-epoch sliding-window band-power profiles with band selection."""

    DOCK_NAME = "profiles"
    Y_ZOOM = True
    SHOW_GRID_TOGGLE = True

    def _build_toolbar(self) -> None:
        self._build_band_selector()

    def _resolve(self, config) -> None:
        view = self._view(config)
        self._psd_method = view.psd_method
        self._ps = view.profile_settings
        self._bands = view.display_bands
        self._refresh_band_selector(self._bands)

    def _compute_epoch(self, events, scoped: Session):
        return compute_band_power_profile(
            events,
            window_s=self._ps["window_s"],
            step_s=self._ps["step_s"],
            psd_method=self._psd_method,
            rsp_phases=scoped.intervals.get("breath"),
            adaptive_source=self._ps["adaptive_source"],
            smooth_breath_freq=self._ps["smooth_breath_freq"],
        )

    def _render_tile(self, fig: Figure, label: str, result) -> None:
        ax = fig.add_subplot(111)
        # Epoch-relative time so every tile starts at 0.
        t = result.timestamps - (float(result.timestamps[0]) if result.timestamps.size else 0.0)
        drawn = 0
        smooth = bool(self._ps.get("smooth_for_display", False))
        for i, name in enumerate(result.band_names):
            if not self._band_selected(name):
                continue
            power = _smooth3(result.band_power[i]) if smooth else result.band_power[i]
            color = band_color(self._bands, name)
            # Translucent fill under the curve (down to y=0); the per-band alpha
            # keeps overlapping bands all visible.  The solid line sits on top.
            alpha = float((self._bands.get(name) or {}).get("alpha", 0.25))
            ax.fill_between(t, power, color=color, alpha=alpha, zorder=1)
            ax.plot(t, power, linewidth=1.2, color=color, label=name, zorder=2)
            drawn += 1
        ax.set_title(label, fontsize=9)
        ax.set_xlabel("Time (s)", fontsize=8)
        ax.set_ylabel(strip_per_hz(result.unit) or "power", fontsize=8)
        ax.set_ylim(bottom=0.0)
        use_compact_ticks(ax.yaxis)
        if t.size:                       # hug the data: no margins before/after
            ax.set_xlim(float(t[0]), float(t[-1]))
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.tick_params(labelsize=7)
        if drawn:
            ax.legend(fontsize=6, loc="upper right", frameon=True, framealpha=0.85,
              edgecolor="none", borderpad=0.3,
                      handlelength=1.2, ncol=min(drawn, 4))

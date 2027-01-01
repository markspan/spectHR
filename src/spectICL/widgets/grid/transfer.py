# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
Transfer-function docks: :class:`TransferPlotWidget` and
:class:`TransferProfilePlotWidget`.

Both compute an input→HR transfer function per epoch (input = respiration or
blood pressure, selectable in the workspace).  ``TransferPlotWidget`` shows
the spectrum (``|H|`` + coherence vs frequency); ``TransferProfilePlotWidget``
shows the per-band modulus over time.  All settings come from the workspace's
``TransferAnalysis`` chapter and the band table; the widgets only draw.
"""
from __future__ import annotations

import numpy as np
from matplotlib.figure import Figure

from spectHR.analysis._smoothing import smooth3 as _smooth3
from spectHR.analysis.transfer import (
    compute_transfer,
    compute_transfer_profile,
    input_signal_label,
    modulus_unit,
)
from spectHR.session import Session
from spectICL.common.axis_format import use_compact_ticks
from spectICL.common.spectral_plots import band_color, draw_band_fills, scale_ymax
from spectICL.theme import PALETTE, SIGNALS
from spectICL.widgets.grid.band_select import BandSelectorMixin
from spectICL.widgets.grid.base import EpochGridView


def _shade_bands(ax, bands: dict) -> None:
    """Vertical band shading (V2 ``axvspan``) across a Bode sub-panel."""
    for name, spec in bands.items():
        if name == "FullRange" or "low" not in spec or "high" not in spec:
            continue
        lo, hi = float(spec["low"]), float(spec["high"])
        if hi <= lo:
            continue
        ax.axvspan(lo, hi, color=spec.get("color", SIGNALS.unknown_band),
                   alpha=float(spec.get("alpha", 0.18)), zorder=0)


class _TransferBase(EpochGridView):
    """Shared settings resolution and input-channel selection."""

    def _resolve(self, config) -> None:
        view = self._view(config)
        self._ts = view.transfer_settings
        self._smooth_display: bool = bool(self._ts.get("smooth_for_display", True))
        self._display_bands = view.display_bands     # {name: {low, high, color}}
        self._bands = {
            name: (float(s["low"]), float(s["high"]))
            for name, s in self._display_bands.items()
            if "low" in s and "high" in s
        }
        # The effective input channel: the configured signal, but reverting to
        # respiration when a BP input is requested on a recording without BP.
        self._sig = self._effective_input_signal()

    def _effective_input_signal(self) -> str:
        """Configured input signal, falling back to ``rsp`` when BP is absent.

        Blood pressure is the default input (baroreflex), but many recordings
        carry no BP channel, there we revert to respiration so the dock still
        produces a transfer function instead of an empty tile.
        """
        sig = str(self._ts["input_signal"]).lower()
        session = self._session
        if (sig.startswith("bp") and session is not None
                and session.bp is None and session.resp is not None):
            return "rsp"
        return self._ts["input_signal"]

    def _input_series(self, scoped: Session):
        """Resolve the effective input channel (respiration or BP)."""
        sig = self._sig.lower()
        if sig.startswith(("rsp", "resp")):
            return scoped.resp
        if sig.startswith("bp"):
            return scoped.bp
        return scoped.resp or scoped.bp


class TransferPlotWidget(_TransferBase):
    """Per-epoch input→HR transfer spectrum (|H| and coherence)."""

    DOCK_NAME = "transfer"
    #: The modulus panel carries a linkable / zoomable magnitude y-axis.
    Y_ZOOM = True
    #: Three stacked panels (gain, phase, coherence) plus title and footnote
    #: need more height than a single-panel tile to stay legible.
    TILE_HEIGHT_FACTOR = 1.6

    def _compute_epoch(self, events, scoped: Session):
        inp = self._input_series(scoped)
        if inp is None:
            raise ValueError(f"no '{self._sig}' channel")
        return compute_transfer(
            events, inp,
            input_signal=self._sig,
            bands=self._bands,
            min_coherence=self._ts["min_coherence"],
            f_max=self._ts["f_max"],
        )

    def _render_tile(self, fig: Figure, label: str, result) -> None:
        # V2 Bode triple: |H| (PSD-style under-curve band fills) / phase /
        # coherence, sharing the frequency x-axis.  The phase and coherence
        # panels carry vertical band shading; the phase axis reads in π.
        gs = fig.add_gridspec(3, 1, height_ratios=[3, 2, 2])
        ax_m = fig.add_subplot(gs[0])
        ax_p = fig.add_subplot(gs[1], sharex=ax_m)
        ax_c = fig.add_subplot(gs[2], sharex=ax_m)
        f = result.freqs
        f_min, f_max = float(self._ts["f_min"]), float(self._ts["f_max"])
        min_coh = float(self._ts["min_coherence"])

        # ---- modulus: black line + under-curve band fills ----------------
        mod = _smooth3(result.modulus) if self._smooth_display else result.modulus
        draw_band_fills(ax_m, f, mod, self._display_bands)
        ax_m.plot(f, mod, color=SIGNALS.trace, linewidth=1.0, alpha=0.85, zorder=3)
        unit = modulus_unit(self._sig)
        ax_m.set_ylabel(f"|H| [{unit}]" if unit else "|H|", fontsize=7)
        # Scale to the analysis bands (as the PSD does): an estimation spike
        # near the frequency limit, outside every band, otherwise sets the
        # axis and flattens the curve where it matters.
        top = scale_ymax(f, mod, self._display_bands)
        ax_m.set_ylim(0.0, top * 1.15 if top > 0 else None)
        use_compact_ticks(ax_m.yaxis)
        sig_label = input_signal_label(self._sig)
        # One line: a two-line title was pushed out of the top of the tile.
        ax_m.set_title(f"{label} · input {sig_label}", fontsize=9)
        # Beside the gain panel, not inside it: the band list would otherwise
        # take the panel's height (the layout engine reserves the width).
        ax_m.legend(fontsize=6, loc="upper left", bbox_to_anchor=(1.01, 1.0),
                    frameon=False, borderaxespad=0.0, handlelength=1.2)

        # ---- phase: points gated by coherence, y-axis in π ---------------
        _shade_bands(ax_p, self._display_bands)
        wrapped = self._ts.get("phase_view", "wrapped") != "unwrapped"
        phase = result.phase_wrapped if wrapped else result.phase_unwrapped
        coh = np.asarray(result.coherence)
        coherent = coh >= min_coh
        ax_p.plot(f[coherent], phase[coherent], ".", color=SIGNALS.trace,
                  markersize=3, zorder=3)
        mask_alpha = float(self._ts.get("coherence_mask_alpha", 0.2))
        if mask_alpha > 0.0 and (~coherent).any():
            ax_p.plot(f[~coherent], phase[~coherent], ".", color=SIGNALS.trace,
                      markersize=3, alpha=mask_alpha, zorder=2)
        ax_p.axhline(0.0, color=SIGNALS.reference, lw=0.6, zorder=1)
        if wrapped:
            ax_p.set_ylim(-np.pi - 0.2, np.pi + 0.2)
            ax_p.set_yticks([-np.pi, -np.pi / 2, 0.0, np.pi / 2, np.pi])
            ax_p.set_yticklabels(
                [r"$-\pi$", r"$-\pi/2$", "0", r"$\pi/2$", r"$\pi$"], fontsize=7)
        ax_p.set_ylabel("∠H [rad]", fontsize=7)

        # ---- coherence: line + threshold + band shading ------------------
        _shade_bands(ax_c, self._display_bands)
        ax_c.plot(f, coh, color=SIGNALS.trace, linewidth=1.0, zorder=3)
        if self._ts.get("show_coherence_threshold", True):
            ax_c.axhline(min_coh, ls="--", color=SIGNALS.threshold, linewidth=1.0,
                         alpha=0.7, zorder=2)
        ax_c.set_ylim(0.0, 1.05)
        ax_c.set_yticks([0.0, 0.5, 1.0])
        ax_c.set_ylabel(r"$|C(f)|^2$", fontsize=7)
        ax_c.set_xlabel("Frequency (Hz)", fontsize=7)

        for ax in (ax_m, ax_p, ax_c):
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
        for ax in (ax_m, ax_p):
            ax.tick_params(labelbottom=False, labelsize=6)
        ax_c.tick_params(labelsize=6)
        ax_m.set_xlim(f_min, f_max)

        # Open-loop caveat: the transfer estimate uses spontaneous fluctuations
        # in a closed-loop system.  The wording differs by input channel.
        sig_lower = self._sig.lower()
        if sig_lower.startswith("bp"):
            caveat = "Open-loop estimate, BP and HR are mutually coupled."
        else:
            caveat = "Open-loop estimate, respiration and HR are mutually coupled."
        fig.align_ylabels([ax_m, ax_p, ax_c])   # stacked panels: labels in one column
        # A figure-level footnote: the layout engine reserves its own strip, so
        # it never overprints the frequency ticks.
        fig.supxlabel(caveat, fontsize=6, color=PALETTE.text_muted, style="italic")


class TransferProfilePlotWidget(BandSelectorMixin, _TransferBase):
    """Per-epoch transfer modulus per band over time, with band selection."""

    DOCK_NAME = "transferprofile"
    Y_ZOOM = True
    SHOW_GRID_TOGGLE = True

    def _build_toolbar(self) -> None:
        self._build_band_selector()

    def _resolve(self, config) -> None:
        super()._resolve(config)
        # Only the named (non-FullRange) bands appear in the profile lines.
        self._refresh_band_selector(self._display_bands, names=list(self._bands))

    def _compute_epoch(self, events, scoped: Session):
        inp = self._input_series(scoped)
        if inp is None:
            raise ValueError(f"no '{self._sig}' channel")
        return compute_transfer_profile(
            events, inp,
            input_signal=self._sig,
            bands=self._bands,
            window_s=self._ts["window_s"],
            step_s=self._ts["step_s"],
            min_coherence=self._ts["min_coherence"],
            f_max=self._ts["f_max"],
        )

    def _render_tile(self, fig: Figure, label: str, result) -> None:
        # Two stacked panels sharing the time axis, like the Transfer Bode tile:
        # modulus over time on top, the matching phase over time below.
        gs = fig.add_gridspec(2, 1, height_ratios=[3, 2])
        ax_m = fig.add_subplot(gs[0])
        ax_p = fig.add_subplot(gs[1], sharex=ax_m)

        drawn = 0
        for i, name in enumerate(result.band_names):
            if not self._band_selected(name):
                continue
            color = band_color(self._display_bands, name)
            # Translucent fill under the modulus curve (per-band alpha) so
            # overlapping bands stay visible; the solid line sits on top.
            alpha = float((self._display_bands.get(name) or {}).get("alpha", 0.25))
            ax_m.fill_between(result.timestamps, result.modulus[i],
                              color=color, alpha=alpha, zorder=1)
            ax_m.plot(result.timestamps, result.modulus[i], linewidth=1.0,
                      color=color, label=name, zorder=2)
            # Phase as a dot scatter (per-band colour), echoing the Bode tile.
            ax_p.plot(result.timestamps, result.phase[i], ".",
                      color=color, markersize=3, zorder=2)
            drawn += 1

        # ---- modulus panel ----
        unit = modulus_unit(self._sig)
        sig_label = input_signal_label(self._sig)
        ax_m.set_title(f"{label} · input {sig_label}", fontsize=9)
        ax_m.set_ylabel(f"|H| [{unit}]" if unit else "|H|", fontsize=8)
        ax_m.set_ylim(bottom=0.0)
        use_compact_ticks(ax_m.yaxis)
        if drawn:
            ax_m.legend(fontsize=6, loc="upper right", frameon=True, framealpha=0.85,
              edgecolor="none", borderpad=0.3,
                        handlelength=1.2, ncol=min(drawn, 4))

        # ---- phase panel: wrapped, y-axis in pi (as the Bode tile) ----
        ax_p.axhline(0.0, color=SIGNALS.reference, lw=0.6, zorder=1)
        ax_p.set_ylim(-np.pi - 0.2, np.pi + 0.2)
        ax_p.set_yticks([-np.pi, -np.pi / 2, 0.0, np.pi / 2, np.pi])
        ax_p.set_yticklabels(
            [r"$-\pi$", r"$-\pi/2$", "0", r"$\pi/2$", r"$\pi$"], fontsize=7)
        ax_p.set_ylabel("∠H [rad]", fontsize=8)
        ax_p.set_xlabel("Time (s)", fontsize=8)

        for ax in (ax_m, ax_p):
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.tick_params(labelsize=7)
        ax_m.tick_params(labelbottom=False)  # x labels only on the bottom panel
        ts = result.timestamps
        if ts.size:                          # hug the data: no margins before/after
            ax_m.set_xlim(float(ts[0]), float(ts[-1]))  # ax_p shares this x-axis
        fig.align_ylabels([ax_m, ax_p])

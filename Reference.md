# spectHR: an open-source, quality-control-first desktop tool for heart-rate variability and cardiovascular psychophysiology

**M. M. Span** — University of Groningen

> Draft manuscript modeled on the software-validation format of
> Djindot et al. (2026, arXiv:2608.24241). Validation numbers are
> placeholders to be filled from executed benchmarks.

## Summary

spectHR is a free, open-source (GPL-2.0) desktop application for heart rate
variability (HRV) analysis that moves from raw ECG to interpretable per-epoch
metrics while making every preprocessing decision visible and correctable. It
implements the CARSPAN (Groningen) analysis tradition alongside modern methods
(Lomb–Scargle and autoregressive spectra, PRSA, DFA, spectral baroreflex
sensitivity), reads XDF / Polar / CARSPAN recordings, and exports to CSV and
HDF5.

## Statement of need

HRV analysis reproducibility is limited by differences in preprocessing and
computational conventions across software platforms. Existing options are
either commercial and partly opaque (Kubios HRV), code-only libraries
(NeuroKit2, hrv-analysis, pyHRV), or tied to acquisition hardware (BIOPAC,
Mindware). spectHR targets researchers in cardiovascular psychophysiology who
need an inspectable, CARSPAN-faithful desktop tool: every step that can go
wrong — R-peak detection, noisy intervals, epoch boundaries — is shown
visually and corrected before any metric is computed, and the analysis library
is usable headless from Python.

## Software architecture

Two packages:

- **`spectHR`** — headless analysis core: signal processing, dataset loaders,
  metric registry, session/epoch model, exporters.
- **`spectUI`** — PySide6 GUI with dockable panels, ribbon, themes, persisted
  perspectives.

Metrics are plain functions registered with `@epoch_metric`; each epoch
receives a lazily cached `EpochContext`, so expensive passes (PSD, per-beat
BP/respiration, RSA, PEP) run once per epoch no matter how many result columns
read them. Closed docks cost nothing until opened. Quality control: ~40 pytest
modules, ruff lint, GitHub Actions CI on Python 3.14.

## Analysis methods

- **R-peak detection:** `scipy.signal.find_peaks` on prefiltered ECG with
  physiological refractory gating, plus sub-sample timing interpolation
  (fractional-sample refinement from neighbour amplitude asymmetry) to avoid
  sampling jitter in the IBI series; mandatory manual correction workflow.
- **IBI classification:** centred rolling window (default 51 beats, 4σ), T/TL
  beats excluded from their own statistics, morphology heuristics; **no silent
  interpolation**.
- **PSD:** 4 Hz cubic resampling → Welch; native-DFT CARSPAN variants on the
  event grid; Lomb–Scargle for uneven sampling; Burg AR(16). Optional Tarvainen
  smoothness-priors detrending (off by default). CARSPAN band convention
  (VLF 0.02–0.06, LF 0.07–0.14, HF 0.15–0.40 Hz), user-configurable; mMI²
  normalisation.
- **Time domain / non-linear:** count, mean, median, min/max, RMSSD, SDNN,
  SDSD, NN50/pNN50, HRV-TI/TINN; Poincaré SD1/SD2/ellipse area; DFA α1; PRSA
  DC/AC (Bauer 2006); stationarity (linear trend + reverse-arrangements z).
- **Coupling and other series:** spectral baroreflex sensitivity (BP→HR
  transfer with coherence gate), Grossman peak-to-valley RSA, beat-by-beat
  SBP/DBP/MAP/PP, PEP from ICG (Lozano 2007 B-point).

Reproducibility conventions are documented explicitly: population SD (ddof=0)
for CARSPAN parity; deliberate, argued-equivalent deviations from CARSPAN
(refractory period enforced at detection rather than classification; centred
rather than causal window).

## Validation

*Protocol — results to be inserted after execution; do not publish placeholder
numbers.*

1. Agreement with **Kubios HRV** and **NeuroKit2** on PhysioNet reference
   recordings (e.g. Fantasia, MIT-BIH normal sinus rhythm), 5-minute segments,
   matched preprocessing: report relative error and Pearson r for RMSSD, SDNN,
   LF, HF, LF/HF, SD1/SD2, DFA α1 — following the approach of hrv-analysis
   (JORS) and HRV Studio (arXiv:2608.24241).
2. **CARSPAN parity:** equivalence of the classified IBI series and metrics
   against original CARSPAN on the bundled `ExampleData/` using
   `presets/carspan.json`.
3. **Robustness:** synthetic ectopic / missed-beat perturbation tests
   quantifying metric stability with and without manual correction.
4. **Spectral-method comparison:** Welch vs Lomb–Scargle vs Burg AR vs
   CARSPAN DFT on the same epochs.

## Availability

Source: [github.com/MarkSpan/spectHR](https://github.com/MarkSpan/spectHR)
(v1.6.2 at time of writing), GPL-2.0, Python ≥ 3.12, installable via pip/uv,
archived DOI via Zenodo (to be added).

## Limitations

Work in progress; blood-pressure and respiration features are experimental; no
batch mode or wearable/PPG support yet; single-maintainer project; not a
clinical device and not intended for diagnosis.
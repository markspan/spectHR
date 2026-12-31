# `spectHR/analysis/`: metric reference

This package holds spectHR's **headless** analysis library (no Qt, no
matplotlib). It computes every per-epoch scalar shown in the Results dock and
written to the CSV / HDF5 export, plus the windowed/spectral series the plot
docks draw.

The modules are organised **by the physiological series the metrics come
from**, one module per series type. If you are looking for where a column in
the Results table or the CSV is calculated, find its series below.

---

## How the metric system works

* A metric is a plain function decorated with **`@epoch_metric(...)`** (one
  scalar → one column) or **`@epoch_metric_group(columns=...)`** (a dict →
  several data-driven columns, e.g. one per frequency band). The decorator
  registers it in [`registry.py`](registry.py); the **column name is the
  function name**.
* The decoration is the metric's whole declaration: its label, unit,
  `Family`, display precision and the `Channel`s it needs
  (`requires=Channel.ICG`). The Results table, its tooltips, the HDF5
  `_columns` group and the reference below all read it, so nothing about a
  metric is written down anywhere else. Within a family, metrics appear in the
  order they are declared. A group lists the `ColumnPattern`s its columns
  follow (`{band}_power`, …), each with its own label, unit and, where needed,
  help text.
* `Session.epochs_table(config)` evaluates every registered metric per active
  epoch, skipping (NaN, "not applicable") any whose required channel the
  epoch lacks. Each metric receives an
  **[`EpochContext`](epoch_context.py)**, the epoch's R-peak view plus the
  workspace settings (`psd_method`, RSA lag, …) and lazily-cached, shared
  intermediates: the PSD, the per-beat BP/respiration dicts, the per-breath RSA
  array and the PEP ensemble. Caching means the expensive passes run **once per
  epoch**, no matter how many columns read them.
* Importing `spectHR.analysis` imports every metric submodule, which is what
  populates the registry (see [`__init__.py`](__init__.py)).
* The [`exporter.py`](exporter.py) `EpochExporter` turns the table + the cached
  per-epoch arrays into the `<name>.csv` (scalars) and `<name>.h5` (all arrays
  and summary scalars) files.

**Convention, standard deviation.** Every SD / variance in this package uses the
**population estimator** (numpy default `ddof=0`, divide by N), not the N-1
sample estimator. This is CARSPAN parity, the original Pascal SD routines all
divide by the count (`T_EventFile.pas` `GetSampMeanAndStdDev`, `T_DataCorrect.pas`,
`T_AnaFunctions.pas`). It keeps the derived metrics mutually consistent (e.g.
`cvnn == 100·sdnn/mean`, `sd1 == sdsd/√2`). Do not switch any metric to `ddof=1`.

Scientific citations are not duplicated here, the algorithm docstrings and the
top-level [`readme.MD` § References](../../../readme.MD#references) carry the full
bibliography (Mulder, Grossman, Billman, Robbe, Riese, Lozano, Peng, Bauer, van
Roon, Task Force 1996, …).

---

## Series → module map

| Series (channel) | Module | Registered columns |
|---|---|---|
| **ECG → R-peaks → IBI** | [`ecg_metrics.py`](ecg_metrics.py) | `count` `mean` `median` `min` `max` `rmssd` `sdnn` `sdsd` `nn50` `pnn50` `nn20` `pnn20` `mean_hr` `sd_hr` `cvnn` `cvsd` `hrv_ti` `tinn` `sd1` `sd2` `sd_ratio` `ellipse_area` `csi` `cvi` `modified_csi` `stationarity` `stationarity_z` `dfa_a1` `dfa_a2` `dc` `ac` `lf_hf_ratio` `total_power` `lf_nu` `hf_nu` `ln_hf` `twave_amplitude` + `band_powers`/`band_rel`/`band_peak` groups (`{band}_power`/`_pct`/`_peak_hz`) |
| **Blood pressure** waveform | [`bp_metrics.py`](bp_metrics.py) | `bp_sbp` `bp_dbp` `bp_pp` `bp_map` `sbp_sd` `dbp_sd` |
| **Respiration** (+ RSA) | [`respiration_metrics.py`](respiration_metrics.py) | `resp_freq` `resp_rate_bpm` `rrv` `hf_resp_in_band` `resp_mvo` `resp_svo` `rsa` `rsa0` |
| **ICG** (`dZ/dt`, sympathetic) | [`icg_metrics.py`](icg_metrics.py) | `pep` `pep_b_ms` `pep_c_ms` `pep_q_ms` `pep_n_beats` `heather_index` |
| **input → HR coupling** (BP or resp) | [`transfer_metrics.py`](transfer_metrics.py) | `transfer_band_metrics` group (`{band}_tf_modulus`, `{band}_tf_coherence`, `{band}_tf_phase_w`) |
| **The review** (edits, labels) | [`review_metrics.py`](review_metrics.py) | `beats_added` `beats_moved` `beats_deleted` `beats_edited` `intervals_n` `intervals_s` `intervals_l` `intervals_sl` `intervals_sns` `intervals_t` `intervals_tl` |

---

## ECG / IBI series: [`ecg_metrics.py`](ecg_metrics.py)

Everything here is computed from the cleaned inter-beat intervals (artefact
beats dropped by [`ibi_helpers.py`](ibi_helpers.py)). Grouped by HRV method:

* **Time-domain**, `count`, `mean`, `median`, `min`, `max` (IBI magnitude);
  `rmssd` (RMS of successive differences), `sdnn` (SD of IBIs), `sdsd` (SD of
  successive differences), all in ms. `nn50`/`pnn50` and `nn20`/`pnn20` (count
  and % of successive differences exceeding 50 / 20 ms), `mean_hr`/`sd_hr`
  (mean and SD of the per-beat instantaneous heart rate, bpm), `cvnn`/`cvsd`
  (coefficients of variation `100·SDNN/mean` and `100·SDSD/mean`, %).
* **Geometric** (Task Force 1996, 1/128 s histogram bins), `hrv_ti` (triangular
  index, total IBIs / modal-bin height) and `tinn` (base width of the
  least-squares triangle fitted to the IBI histogram, ms).
* **Stationarity**, `stationarity` (IBI-vs-time linear correlation) and
  `stationarity_z` (reverse-arrangements z-score; `|z| > 1.96` flags a
  non-stationary epoch where whole-epoch spectra should be read with care).
* **Poincaré**, `sd1` (minor axis = `std(ΔIBI)/√2`), `sd2` (major axis via
  Brennan's identity `SD2² = 2·Var(IBI) − ½·Var(ΔIBI)`), `sd_ratio` (SD1/SD2),
  `ellipse_area` (`π·SD1·SD2`). `csi`/`cvi`/`modified_csi` (Toichi 1997 cardiac
  sympathetic `SD2/SD1`, vagal `log₁₀(16·SD1·SD2)` and modified `L²/T` indices).
* **Non-linear**, `dfa_a1` / `dfa_a2`: short- and long-term detrended-fluctuation
  scaling exponents (slope of `log F(n)` vs `log n`) over box sizes 4–16 and
  16–64 beats respectively, sharing one forward-segmentation implementation.
* **PRSA**, `dc` / `ac`: deceleration / acceleration capacity by phase-rectified
  signal averaging (anchor on IBI increases/decreases, average ±T beats, apply
  the four-point formula; `T = PrsaAnalysis.prsa_window`, default 30).
* **Frequency-domain**, `band_powers` emits one `{band}_power` column per
  configured band (rectangular integration of the IBI PSD); `band_rel`
  (`{band}_pct`, each band as % of the named-band total) and `band_peak`
  (`{band}_peak_hz`, frequency of the in-band PSD maximum). `total_power` (sum
  of the named non-FullRange bands), `lf_nu`/`hf_nu` (normalised units
  `100·LF/(LF+HF)` and `100·HF/(LF+HF)`), `ln_hf` (`ln` of HF power), and
  `lf_hf_ratio` the LF/HF quotient (report descriptively, not a clean
  sympatho-vagal index). The PSD itself is computed by the [`psd/`](psd/)
  sub-package (CARSPAN, Welch or Lomb-Scargle back-ends) and cached on the
  `EpochContext`.

## Blood-pressure series: [`bp_metrics.py`](bp_metrics.py)

CARSPAN-faithful beat-by-beat values, each gated on a cardiac interval
`[Rᵢ, Rᵢ₊₁]`, then averaged (`nanmean`) over the epoch:

* `bp_sbp` systolic (per-beat max), `bp_dbp` diastolic (foot minimum before the
  systolic peak), `bp_pp` pulse pressure (SBP − DBP), `bp_map` mean arterial
  pressure (true integral mean of the waveform between successive diastoles, not
  the `(SBP+2·DBP)/3` textbook form).
* `sbp_sd` / `dbp_sd` beat-to-beat BP variability (SD of the per-beat systolic /
  diastolic values over the epoch, mmHg).
* A scale-invariant **flat-line guard** (`is_flatline`) rejects beats from a
  clamped/disconnected transducer to `NaN`.

## Respiration series: [`respiration_metrics.py`](respiration_metrics.py)

All respiration-derived metrics, on the channel alone or coupled to the R-peaks:

* **Breathing-frequency context** (Grossman & Taylor 2007), `resp_freq` (mean
  breathing frequency, Hz), `resp_rate_bpm` (`60·resp_freq`, breaths per minute),
  `rrv` (respiration-rate variability, SD of the per-cycle breath durations, s)
  and `hf_resp_in_band` (True/False flag: is the mean breathing frequency inside
  the HF band? a False warns the epoch's HF power may not index RSA).
* **Respiratory volume** (CARSPAN), `resp_mvo` (mean respiration per cardiac
  interval) and `resp_svo` (mean over the half-window of samples ending at each
  R-peak).
* **Respiratory sinus arrhythmia** (Grossman 1990 peak-to-valley), `rsa` (mean
  over valid breath cycles, ms) and `rsa0` (VU-DAMS variant counting invalid
  breaths as zero over the total breath count). Per-breath shortest/longest IBI
  search with optional VU-DAMS code-5/-6 artefact guards.

## ICG series: [`icg_metrics.py`](icg_metrics.py)

Pre-ejection period from the impedance-cardiogram `dZ/dt`, R-peak-locked
ensemble averaging (integer indexing on a uniform grid):

* `pep` (ms, Q-onset → B-point), `pep_q_ms` / `pep_b_ms` / `pep_c_ms` (the scored
  landmark latencies) and `pep_n_beats` (beats in the ensemble). The B-point is
  the max upstroke acceleration before the C-point, searched within the
  `IcgAnalysis.b_point_guard_ms` window.
* `heather_index` contractility index, the peak `dZ/dt` at the C-point divided by
  the Q-to-C interval (s), read off the same ensemble.

## Coupling (transfer): [`transfer_metrics.py`](transfer_metrics.py)

`transfer_band_metrics` emits per-band modulus / phase / weighted-coherence
columns for the input→HR transfer function. The heavy computation lives in
[`transfer.py`](transfer.py); the default input is systolic BP (baroreflex),
falling back to respiration when no BP channel is present.

---

## Supporting modules (no registered metrics)

| Module | Role |
|---|---|
| [`registry.py`](registry.py) | the `@epoch_metric` / `@epoch_metric_group` decorators, `Family`, `Channel`, `ColumnPattern` and `resolve_column` |
| [`metric_info.py`](metric_info.py) | flattens the declarations into one `MetricInfo` (label, unit, family, order, needs) per column, for every front end |
| [`epoch_context.py`](epoch_context.py) | per-epoch evaluation context + cached shared intermediates |
| [`exporter.py`](exporter.py) | `EpochExporter` → CSV (scalars) + HDF5 (all arrays, plus each column's declaration) |
| [`ibi_helpers.py`](ibi_helpers.py) | artefact-aware IBI cleaning / successive-difference helpers |
| [`_beat_sampling.py`](_beat_sampling.py) | shared waveform-at-R-peak sampling helpers (BP + respiration) |
| [`psd/`](psd/) | registered PSD estimators (CARSPAN, CARSPAN strict, Welch, Lomb–Scargle, Burg AR) + band-power integration |
| [`sliding.py`](sliding.py) | the sliding-window steps the next three share: the window grid (CARSPAN `GetNrOfProfiles`), per-window spectra, per-window breathing frequency |
| [`profile.py`](profile.py) | sliding-window band-power profiles (Profiles dock) |
| [`spectrogram.py`](spectrogram.py) | time-frequency spectrogram (Spectrogram dock) |
| [`transfer.py`](transfer.py) | input→HR transfer-function and transfer-profile computation |
| [`derived_series.py`](derived_series.py) | HR / tachogram and other display-only derived series |
| [`detrend.py`](detrend.py) · [`_smoothing.py`](_smoothing.py) | detrending and the CARSPAN display smoother |

---

## Adding a metric

1. Decide which series it belongs to and open that module (create a new
   `*_metrics.py` only for a genuinely new series).
2. Declare and write it, where its family's other metrics are (declaration
   order is display order):

   ```python
   @epoch_metric(label="Pre-ejection period", unit="ms", family=Family.ICG,
                 decimals=1, requires=Channel.ICG)
   def pep(ctx) -> float:
       """Pre-ejection period from the ensemble-averaged complex."""
       ...
   ```

   Read cached intermediates off `ctx` rather than recomputing; return NaN
   (or `None`) when the epoch has too little data. For data-driven
   multi-column output use `@epoch_metric_group(columns=(ColumnPattern(...),))`.
3. List it in the module's header docstring and run
   `python -m spectUI.metric_docgen` to refresh the reference below.
4. It now appears automatically, labelled and grouped, in the Results table
   and the CSV/HDF5 export, no wiring needed. Add a test under `tests/`;
   `tests/test_registry.py` fails on a built-in metric left undeclared.

A quick experiment can use the bare `@epoch_metric`: it registers under its
own name in family *Other*.

## Adding a PSD estimator

Write a `PSDEngine` method in [`psd/_engine.py`](psd/_engine.py) and decorate
it with `@psd_algorithm("name", label="Label", options="section")`; add its
options dataclass to `PsdMethod` (and the `Algorithm` type, which a test keeps
equal to the registry). The engine dispatches to it, the settings dialog offers
it and plot titles use its label.

See the top-level [`roadmap.MD`](../../../roadmap.MD) for the metrics and
features still to come.

---

## Metric reference

One anchored section per registered metric: its docstring, the wrapper-to-
algorithm call chain (most metrics are thin wrappers that delegate to a helper or
a cached intermediate), and a link to the function that does the real
computation. So the Results dock can deep-link a column header straight to its
description, and from there to the maths. **This block is auto-generated** by the
spectUI help tooling (the source linking is a presentation concern, not
analysis): run `python -m spectUI.metric_docgen` to refresh it after changing a
metric docstring or its delegation; a test keeps it in sync. Do not edit between
the markers by hand.

<!-- METRIC-REFERENCE:START -->

### ac

**Acceleration capacity** (ms) · Phase-rectified signal averaging

Acceleration Capacity (AC) in ms, PRSA sympatho-vagal index.

Call chain: `ac` -> `_prsa`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_prsa`)

### band_peak

Group metric, one column per band: `{band}_peak_hz`.

``{band}_peak_hz``: frequency of the maximum PSD value inside each band.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`band_peak`)

### band_powers

Group metric, one column per band: `{band}_power`.

``{band}_power``: spectral power integrated over each configured band.

Call chain: `band_powers` -> `band_power_rectangular`

Algorithm: [`_band_power.py`](psd/_band_power.py) (`band_power_rectangular`)

### band_rel

Group metric, one column per band: `{band}_pct`.

``{band}_pct``: each configured band's % of the total (non-FullRange) power.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`band_rel`)

### beats_added

**Beats added** · Beat review

R-peaks the researcher inserted in the epoch.

Call chain: `beats_added` -> `_edits` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### beats_deleted

**Beats deleted** · Beat review

R-peaks the researcher removed from the epoch.

Call chain: `beats_deleted` -> `_edits` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### beats_edited

**Beats edited** · Beat review

All corrections in the epoch: added + moved + deleted.

Call chain: `beats_edited` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### beats_moved

**Beats moved** · Beat review

Detected R-peaks the researcher moved in the epoch.

Call chain: `beats_moved` -> `_edits` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### bp_dbp

**Diastolic BP** (mmHg) · Blood pressure · Needs blood pressure.

Diastolic blood pressure, epoch mean of the per-beat foot minima (CARSPAN).

Call chain: `bp_dbp` -> `_bp_metric` -> `bp_beat_parameters`

Algorithm: [`bp_metrics.py`](bp_metrics.py) (`bp_beat_parameters`)

### bp_map

**Mean arterial pressure** (mmHg) · Blood pressure · Needs blood pressure.

Mean arterial pressure, epoch mean of the waveform integral mean (CARSPAN).

Call chain: `bp_map` -> `_bp_metric` -> `bp_beat_parameters`

Algorithm: [`bp_metrics.py`](bp_metrics.py) (`bp_beat_parameters`)

### bp_pp

**Pulse pressure** (mmHg) · Blood pressure · Needs blood pressure.

Pulse pressure (SBP - DBP), epoch mean over beats (CARSPAN).

Call chain: `bp_pp` -> `_bp_metric` -> `bp_beat_parameters`

Algorithm: [`bp_metrics.py`](bp_metrics.py) (`bp_beat_parameters`)

### bp_sbp

**Systolic BP** (mmHg) · Blood pressure · Needs blood pressure.

Systolic blood pressure, epoch mean of the per-beat maxima (CARSPAN).

Call chain: `bp_sbp` -> `_bp_metric` -> `bp_beat_parameters`

Algorithm: [`bp_metrics.py`](bp_metrics.py) (`bp_beat_parameters`)

### count

**Valid intervals** · Heart rate and intervals

Total number of valid inter-beat intervals.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`count`)

### csi

**CSI** · Poincaré

Cardiac Sympathetic Index L/T (T = 4·SD1, L = 4·SD2; Toichi 1997).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`csi`)

### cvi

**CVI** · Poincaré

Cardiac Vagal Index log10(L·T) = log10(16·SD1·SD2) (Toichi 1997).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`cvi`)

### cvnn

**CVNN** (%) · Time-domain variability

Coefficient of variation of the IBIs: 100 * SDNN / mean (percent).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`cvnn`)

### cvsd

**CVSD** (%) · Time-domain variability

Coefficient of variation of successive differences: 100 * SDSD / mean (percent).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`cvsd`)

### dbp_sd

**SD of diastolic BP** (mmHg) · Blood pressure · Needs blood pressure.

Beat-to-beat diastolic BP variability: SD of the per-beat DBP (mmHg).

Call chain: `dbp_sd` -> `_bp_std` -> `bp_beat_parameters`

Algorithm: [`bp_metrics.py`](bp_metrics.py) (`bp_beat_parameters`)

### dc

**Deceleration capacity** (ms) · Phase-rectified signal averaging

Deceleration Capacity (DC) in ms, PRSA parasympathetic index.

Call chain: `dc` -> `_prsa`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_prsa`)

### dfa_a1

**DFA α1** · Non-linear and stationarity

DFA short-term scaling exponent α1 (Peng et al. 1995, box sizes 4-16 beats).

Call chain: `dfa_a1` -> `dfa_alpha1`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`dfa_alpha1`)

### dfa_a2

**DFA α2** · Non-linear and stationarity

DFA long-term scaling exponent α2 (Peng et al. 1995, box sizes 16-64 beats).

Call chain: `dfa_a2` -> `dfa_alpha1`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`dfa_alpha1`)

### ellipse_area

**Ellipse area** (ms²) · Poincaré

Area of the Poincaré ellipse, ``π · SD1 · SD2`` (ms²).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`ellipse_area`)

### heather_index

**Heather index** · Cardiac timing (ICG) · Needs ICG (dZ/dt).

Heather index of myocardial contractility (Q-onset from the ECG when present).

Source: [`icg_metrics.py`](icg_metrics.py) (`heather_index`)

### hf_nu

**HF** (n.u.) · Frequency domain

HF power in normalised units: 100 * HF / (LF + HF).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`hf_nu`)

### hf_resp_in_band

**Breathing within HF band** · Respiration and RSA · Needs breath phases.

True if mean breathing frequency lies inside the HF band, else False.

Call chain: `hf_resp_in_band` -> `_mean_breath_hz` -> `mean_breath_frequency_hz`

Algorithm: [`respiration.py`](../signal/respiration.py) (`mean_breath_frequency_hz`)

### hra_c1d

**C1d** · Poincaré

Deceleration share of SD1², 0..1 (Piskorski & Guzik 2007); C1a = 1 − C1d.

Call chain: `hra_c1d` -> `_asymmetry` -> `heart_rate_asymmetry`

Algorithm: [`poincare.py`](poincare.py) (`heart_rate_asymmetry`)

### hra_c2d

**C2d** · Poincaré

Deceleration share of SD2², 0..1 (Piskorski & Guzik 2011); C2a = 1 − C2d.

Call chain: `hra_c2d` -> `_asymmetry` -> `heart_rate_asymmetry`

Algorithm: [`poincare.py`](poincare.py) (`heart_rate_asymmetry`)

### hra_gi

**Guzik's index** (%) · Poincaré

Guzik's index (%): decelerations' share of the distance to the identity line.

Call chain: `hra_gi` -> `_asymmetry` -> `heart_rate_asymmetry`

Algorithm: [`poincare.py`](poincare.py) (`heart_rate_asymmetry`)

### hra_pi

**Porta's index** (%) · Poincaré

Porta's index (%): accelerations' share of the points off the identity line.

Call chain: `hra_pi` -> `_asymmetry` -> `heart_rate_asymmetry`

Algorithm: [`poincare.py`](poincare.py) (`heart_rate_asymmetry`)

### hrv_ti

**HRV triangular index** · Time-domain variability

HRV triangular index: total IBIs / height of the modal histogram bin (1/128 s bins).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`hrv_ti`)

### intervals_l

**Long intervals (L)** · Beat review

Intervals above the rolling upper threshold (L).

Call chain: `intervals_l` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### intervals_n

**Normal intervals (N)** · Beat review

Intervals the classifier labelled N (normal).

Call chain: `intervals_n` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### intervals_s

**Short intervals (S)** · Beat review

Intervals below the rolling lower threshold (S).

Call chain: `intervals_s` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### intervals_sl

**Short-long pairs (SL)** · Beat review

Short-then-long patterns, the likely ectopic beats (SL).

Call chain: `intervals_sl` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### intervals_sns

**Short-normal-short (SNS)** · Beat review

Short-normal-short patterns, the likely compensatory pauses (SNS).

Call chain: `intervals_sns` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### intervals_t

**Degenerate intervals (T)** · Beat review

Degenerate intervals, zero, negative or undefined (T); excluded from metrics.

Call chain: `intervals_t` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### intervals_tl

**Too-long intervals (TL)** · Beat review

Intervals over the maximum (TL, 2.5 s by default); excluded from metrics.

Call chain: `intervals_tl` -> `_intervals` -> `_beats`

Algorithm: [`review_metrics.py`](review_metrics.py) (`_beats`)

### lf_hf_ratio

**LF/HF** · Frequency domain

LF/HF ratio. Historically read as sympatho-vagal balance, but that interpretation is not supported by current evidence (Billman 2013; Reyes del Paso et al. 2013), LF reflects mixed autonomic influences, not a clean sympathetic index. Report the ratio descriptively.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`lf_hf_ratio`)

### lf_nu

**LF** (n.u.) · Frequency domain

LF power in normalised units: 100 * LF / (LF + HF).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`lf_nu`)

### ln_hf

**ln HF** (ln mMI² or ms²) · Frequency domain

Natural log of HF power, ln(HF).

Call chain: `ln_hf` -> `_band_power`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_band_power`)

### max

**Maximum IBI** (ms) · Heart rate and intervals

Maximum IBI (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`max`)

### mean

**Mean IBI** (ms) · Heart rate and intervals

Mean IBI (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`mean`)

### mean_hr

**Mean heart rate** (bpm) · Heart rate and intervals

Mean heart rate in bpm = 60000 / mean(IBI in ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`mean_hr`)

### median

**Median IBI** (ms) · Heart rate and intervals

Median IBI (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`median`)

### min

**Minimum IBI** (ms) · Heart rate and intervals

Minimum IBI (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`min`)

### modified_csi

**Modified CSI** (ms) · Poincaré

Modified Cardiac Sympathetic Index L²/T (Toichi 1997).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`modified_csi`)

### nn20

**NN20** · Time-domain variability

Number of successive IBI differences greater than 20 ms.

Call chain: `nn20` -> `_nn_pnn`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_nn_pnn`)

### nn50

**NN50** · Time-domain variability

Number of successive IBI differences greater than 50 ms.

Call chain: `nn50` -> `_nn_pnn`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_nn_pnn`)

### pep

**Pre-ejection period** (ms) · Cardiac timing (ICG) · Needs ICG (dZ/dt).

Pre-ejection period from the ensemble-averaged complex (ms; needs ICG dZ/dt).

Call chain: `pep` -> `pep_ensemble`

Algorithm: [`icg_metrics.py`](icg_metrics.py) (`pep_ensemble`)

### pep_b_ms

**B-point latency** (ms) · Cardiac timing (ICG) · Needs ICG (dZ/dt).

B-point (aortic-valve opening) latency relative to the R-peak, ms (needs ICG dZ/dt).

Call chain: `pep_b_ms` -> `_pep_detail_field` -> `pep_ensemble`

Algorithm: [`icg_metrics.py`](icg_metrics.py) (`pep_ensemble`)

### pep_c_ms

**C-point latency** (ms) · Cardiac timing (ICG) · Needs ICG (dZ/dt).

C-point (peak ejection velocity) latency relative to the R-peak, ms (needs ICG dZ/dt).

Call chain: `pep_c_ms` -> `_pep_detail_field` -> `pep_ensemble`

Algorithm: [`icg_metrics.py`](icg_metrics.py) (`pep_ensemble`)

### pep_n_beats

**PEP ensemble beats** · Cardiac timing (ICG) · Needs ICG (dZ/dt).

Number of beats in the PEP ensemble average for the epoch (needs ICG dZ/dt).

Call chain: `pep_n_beats` -> `_pep_detail_field` -> `pep_ensemble`

Algorithm: [`icg_metrics.py`](icg_metrics.py) (`pep_ensemble`)

### pep_q_ms

**Q-onset latency** (ms) · Cardiac timing (ICG) · Needs ICG (dZ/dt).

Q-onset latency relative to the R-peak, ms (≤ 0; from the ECG, 0 without it).

Call chain: `pep_q_ms` -> `_pep_detail_field` -> `pep_ensemble`

Algorithm: [`icg_metrics.py`](icg_metrics.py) (`pep_ensemble`)

### pnn20

**pNN20** (%) · Time-domain variability

Percentage of successive IBI differences greater than 20 ms.

Call chain: `pnn20` -> `_nn_pnn`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_nn_pnn`)

### pnn50

**pNN50** (%) · Time-domain variability

Percentage of successive IBI differences greater than 50 ms.

Call chain: `pnn50` -> `_nn_pnn`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_nn_pnn`)

### resp_freq

**Breathing frequency** (Hz) · Respiration and RSA · Needs breath phases.

Mean breathing frequency in Hz (blank when no respiration channel).

Call chain: `resp_freq` -> `_mean_breath_hz` -> `mean_breath_frequency_hz`

Algorithm: [`respiration.py`](../signal/respiration.py) (`mean_breath_frequency_hz`)

### resp_mvo

**Mean respiratory volume** · Respiration and RSA · Needs respiration.

Mean respiratory volume per cardiac interval, epoch mean (CARSPAN) (no unit!).

Call chain: `resp_mvo` -> `_resp_metric` -> `resp_beat_parameters`

Algorithm: [`respiration_metrics.py`](respiration_metrics.py) (`resp_beat_parameters`)

### resp_rate_bpm

**Breathing rate** (breaths/min) · Respiration and RSA · Needs breath phases.

Mean breathing rate in breaths per minute (60 * resp_freq).

Source: [`respiration_metrics.py`](respiration_metrics.py) (`resp_rate_bpm`)

### resp_svo

**Sampled respiratory volume** · Respiration and RSA · Needs respiration.

Sample respiratory volume at each R-peak, epoch mean (CARSPAN) (no unit!).

Call chain: `resp_svo` -> `_resp_metric` -> `resp_beat_parameters`

Algorithm: [`respiration_metrics.py`](respiration_metrics.py) (`resp_beat_parameters`)

### rmssd

**RMSSD** (ms) · Time-domain variability

Root mean square of successive differences (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`rmssd`)

### rrv

**Breath-duration SD** (s) · Respiration and RSA · Needs breath phases.

Respiration-rate variability: SD of the per-cycle breath durations (s).

Source: [`respiration_metrics.py`](respiration_metrics.py) (`rrv`)

### rsa

**RSA (valid breaths)** (ms) · Respiration and RSA · Needs breath phases.

Respiratory sinus arrhythmia: mean over valid breath cycles.

Call chain: `rsa` -> `_rsa_metric`

Algorithm: [`respiration_metrics.py`](respiration_metrics.py) (`_rsa_metric`)

### rsa0

**RSA (invalid as zero)** (ms) · Respiration and RSA · Needs breath phases.

RSA with every invalid breath (negative or undetectable) counted as zero over the total breath count; reduces over-estimation bias (VU-DAMS RSA0, ms).

Call chain: `rsa0` -> `_rsa_metric`

Algorithm: [`respiration_metrics.py`](respiration_metrics.py) (`_rsa_metric`)

### sbp_sd

**SD of systolic BP** (mmHg) · Blood pressure · Needs blood pressure.

Beat-to-beat systolic BP variability: SD of the per-beat SBP (mmHg).

Call chain: `sbp_sd` -> `_bp_std` -> `bp_beat_parameters`

Algorithm: [`bp_metrics.py`](bp_metrics.py) (`bp_beat_parameters`)

### sd1

**SD1** (ms) · Poincaré

Poincaré SD1 (minor axis, ms) = std(dIBI) / sqrt(2).

Call chain: `sd1` -> `sd1_ms`

Algorithm: [`poincare.py`](poincare.py) (`sd1_ms`)

### sd2

**SD2** (ms) · Poincaré

Poincaré SD2 (major axis, ms) via Brennan's identity: ``SD2² = 2·Var(IBI) − 0.5·Var(dIBI)``.

Call chain: `sd2` -> `sd2_ms`

Algorithm: [`poincare.py`](poincare.py) (`sd2_ms`)

### sd_hr

**SD of heart rate** (bpm) · Heart rate and intervals

SD of the per-beat instantaneous heart rate (bpm).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`sd_hr`)

### sd_ratio

**SD1/SD2** · Poincaré

SD1 / SD2 - short-term vs long-term variability balance.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`sd_ratio`)

### sdnn

**SDNN** (ms) · Time-domain variability

Standard deviation of all valid IBIs (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`sdnn`)

### sdsd

**SDSD** (ms) · Time-domain variability

Standard deviation of successive differences (ms).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`sdsd`)

### stationarity

**Drift (IBI–time r)** · Non-linear and stationarity

Correlation of IBI vs. time - drift indicator.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`stationarity`)

### stationarity_z

**Stationarity z** · Non-linear and stationarity

Reverse-arrangements stationarity test statistic (Bendat & Piersol).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`stationarity_z`)

### tinn

**TINN** (ms) · Time-domain variability

Triangular Interpolation of the NN histogram (ms): base width of the least-squares triangle fitted to the IBI histogram (Task Force 1996).

Source: [`ecg_metrics.py`](ecg_metrics.py) (`tinn`)

### total_power

**Total power** (mMI² or ms²) · Frequency domain

Total spectral power: sum of all configured bands except FullRange (mMI² by default).

Call chain: `total_power` -> `_total_power` -> `_band_power`

Algorithm: [`ecg_metrics.py`](ecg_metrics.py) (`_band_power`)

### transfer_band_metrics

Group metric, one column per band: `{band}_tf_modulus`, `{band}_tf_coherence`, `{band}_tf_phase_w`.

Per-band transfer-function scalars (modulus, coherence, phase).

Call chain: `transfer_band_metrics` -> `compute_transfer`

Algorithm: [`transfer.py`](transfer.py) (`compute_transfer`)

### twave_amplitude

**T-wave amplitude** · ECG waveform · Needs ECG.

Mean T-wave amplitude per beat (ECG channel), in ECG signal units.

Source: [`ecg_metrics.py`](ecg_metrics.py) (`twave_amplitude`)

<!-- METRIC-REFERENCE:END -->


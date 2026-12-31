# spectHR roadmap: metrics and features for psychophysiology research

Candidate metrics and features that would bring spectHR closer to what
researchers expect from established HRV / cardiovascular psychophysiology tools
(Kubios HRV Scientific, NeuroKit2 / pyHRV, BIOPAC and Mindware impedance
workflows, the PhysioNet / RHRV ecosystem), prioritised by value to the target
user: a scientist doing psychophysiology research.

This is a living wish list with rationale, not a commitment. Items move to
"Current state" when they ship; the last revision is for spectHR 1.7.0.

## How to read this

* **Effort** is a rough size:
  * **S**: a few lines, a self-contained `@epoch_metric(...)` (or a read of an
    already-cached value on the `EpochContext`).
  * **M**: a new calculator, a new `EpochContext` field, or a small UI surface.
  * **L**: a new preprocessing stage, a new dock / analysis mode, or work that
    needs external constants, calibration, or config.
* The analysis library is grouped by series (`ecg_metrics`, `bp_metrics`,
  `respiration_metrics`, `icg_metrics`, `transfer_metrics`; see
  [`src/spectHR/analysis/README.md`](src/spectHR/analysis/README.md)). A new
  per-epoch scalar is one declared `@epoch_metric(...)` and appears, labelled,
  in the Results table and the CSV / HDF5 export automatically, so most **S**
  items are nearly free.
* **Guiding principle:** spectHR reports descriptively and leaves inference to
  the researcher's statistics package, the stance it already takes for LF/HF
  (Billman 2013). Every new composite or "balance" index inherits that caveat:
  ship the number, document the limits, do not imply a clean autonomic readout.

## Current state (implemented, so not on the roadmap)

* **Time domain:** count, mean, median, min, max, RMSSD, SDNN, SDSD, NN50/pNN50,
  NN20/pNN20, mean and SD of heart rate, CVNN, CVSD, HRV triangular index, TINN.
* **Poincaré:** SD1, SD2, SD1/SD2, ellipse area, CSI / CVI / modified CSI
  (Toichi 1997), heart-rate asymmetry (Guzik's and Porta's indices, C1d/C2d),
  density contours.
* **Non-linear:** DFA α1 and α2; **PRSA** deceleration / acceleration capacity
  (DC/AC, Bauer 2006), which Kubios does not provide.
* **Stationarity:** linear drift correlation plus a reverse-arrangements
  z-score.
* **Frequency domain:** five registered estimators (CARSPAN, CARSPAN strict,
  Welch, Lomb–Scargle, Burg AR); smoothness-priors detrending (Tarvainen et al.
  2002); per-band absolute and relative power, peak frequency, total power,
  normalised units, ln HF, LF/HF; spectral profiles; 2-D and 3-D spectrogram.
* **Coupling:** input-to-HR transfer function with coherence (spectral
  baroreflex), per-band transfer profiles.
* **Respiration:** breathing frequency and rate, breath-duration variability, an
  HF-in-band validity flag, respiratory volume (MVO/SVO), and **Grossman
  peak-to-valley RSA + RSA0** with the VU-DAMS artefact guards.
* **Blood pressure:** beat-by-beat SBP / DBP / PP / MAP (CARSPAN-faithful) and
  their SDs.
* **ICG:** pre-ejection period with scored Q/B/C landmarks and a B-point guard;
  Heather index.
* **ECG waveform:** `twave_amplitude`.
* **Workflow / architecture:** R-peak detection, interval flagging and manual
  editing; epochs (including from EVT event codes); declared metrics
  (`@epoch_metric(label=, unit=, family=, requires=)`); lazy per-dock
  computation; CSV + HDF5 export with each column's declaration and the
  spectHR version; dock-figure PDF export; one workspace settings file;
  persisted dock perspectives; headless use through
  `spectHR.dataset.load_recording`.
* **Studies:** a study design (person, session, group, included per recording,
  epoch labels as the within factor) and a one-step study export with long
  and wide tables, grand averages over persons, grand-average spectra and
  plots.
* **Validation:** the `specthr-bench` package in the
  [spectHR-paper](https://github.com/markspan/spectHR-paper) repository
  (agreement with NeuroKit2 and Kubios, detection, flagging, robustness,
  spectral ground truth, duration).

---

## Tier 1: high value for psychophysiology

### 1.1 Automatic artefact correction *(foundational)*

spectHR flags suspect intervals for the researcher and never interpolates; only
degenerate (T) and too-long (TL) intervals are excluded automatically. Modern
pipelines also offer automatic correction, and it changes every downstream
number, so it must be an explicit, recorded choice:

* **Automatic beat correction:** the Lipponen and Tarvainen (2019)
  dRR-distribution method (Kubios's graded low/medium/strong correction), with
  the **percentage of beats corrected reported per epoch**.
* An option to **exclude flagged intervals** from the metrics without
  interpolating (what `specthr-bench`'s robustness protocol emulates).
* A per-epoch **data-quality column** (artefact %, count flagged / corrected, a
  usable flag) so researchers can screen or exclude epochs. Pairs with
  `stationarity_z`.
* Revisit the classifier's sensitivity to isolated ectopic and extra beats
  once the `specthr-bench` flagging results are in.

*Fit:* a step in `spectHR.dataset.preprocessing.PIPELINE` (a
`Session -> Session` transform), plus a declared quality `@epoch_metric`.
Correction must be a toggle with its level recorded in the export, since silent
beat-editing is a reproducibility hazard.
*Effort:* L. *Validate by:* recover known artefacts in a synthetic interval
series; reproduce Kubios's corrected RMSSD/SDNN within tolerance on a shared
recording. *Risk:* over-correction biases RMSSD downward, hence the toggle and
the reported correction fraction.

### 1.2 ICG hemodynamics beyond PEP and the Heather index

The ICG ensemble already scores Q, B and C. The rest of the standard impedance
panel (Sherwood et al. 1990), in increasing order of effort:

* **LVET** (left-ventricular ejection time, B to X). Needs **X-point** (aortic
  valve closure) detection. *Effort:* M.
* **Stroke volume** (Kubicek or Sramek-Bernstein), **cardiac output** (SV times
  HR), **total peripheral resistance** (needs MAP, which spectHR has from BP).
  SV needs LVET **and** thoracic constants (blood resistivity rho, electrode
  distance L, base impedance Z0); Z0 is not the same signal as dZ/dt, so the
  loader and config must surface it. *Effort:* L. *Risk:* SV/CO are only
  trustworthy with proper calibration inputs; blank them when Z0 / constants
  are unavailable (`requires=` on a new channel).

*Fit:* extend `spectHR/analysis/icg_metrics.py`. *Validate by:* landmark
timings against the VU-AMS reference on the example EDF.

### 1.3 Event-related (phasic) cardiac response

Stimulus-locked, second-by-second HR/IBI averaging around event markers (the
deceleration then acceleration curve), with pre-stimulus baseline correction
and condition contrasts; extendable to evoked PEP and evoked T-wave amplitude.
spectHR already parses EVT event codes for epochs.

*Fit:* a headless event-locked averaging module plus a new dock; output is a
time course per condition, not a scalar, so it sits beside the epoch table.
*Effort:* L. *Validate by:* the canonical evoked deceleration on a
stimulus-locked synthetic series.

---

## Tier 2: expected metrics, mostly small declared metrics

### 2.1 Entropy and fragmentation

* **Sample Entropy** and **Approximate Entropy** on the interval series
  (m = 2, r = 0.2·SDNN by default; expose m and r; require a minimum beat
  count and blank shorter epochs), self-contained in `ecg_metrics.py`;
  **Multiscale Entropy** later. *Effort:* M.
* **Heart-rate fragmentation** (PIP, IALS, PSS, PAS). *Effort:* S.

*Risk:* both are sensitive to artefacts and series length, so they benefit from
1.1 landing first.

### 2.2 Spontaneous baroreflex: sequence method

The time-domain complement to the spectral / transfer BRS: 3 or more beats of
concordant rising or falling SBP and IBI, slope in ms/mmHg, averaged over up-
and down-sequences. *Effort:* M. *Depends on:* a BP channel
(`requires=Channel.BLOOD_PRESSURE`). *Validate by:* agreement with the spectral
α index; EUROBAVAR.

### 2.3 Blood-pressure variability (BPV)

Spectral analysis of the beat-to-beat SBP/DBP series (especially **LF-SBP** as a
vascular-sympathetic index), reusing the PSD engine on the per-beat BP series.
*Effort:* M. *Validate by:* a known LF oscillation injected into a synthetic
SBP series.

---

## Tier 3: workflow and methodology (drives adoption)

### 3.1 Study statistics

The study export writes long-format tables ready for R / JASP and grand
averages; a next step is a report of the design with basic inferential
statistics per metric (repeated-measures and mixed designs), in the spirit of
Alakazam's study reports, while inference stays the researcher's call.
*Effort:* M–L.

### 3.2 PDF analysis report

A per-recording report (settings used, software version, artefact %, the metric
tables, key plots) for sharing and archiving. *Effort:* M. *Depends on:* 1.1
(the artefact figures).

### 3.3 ECG-derived respiration (EDR)

So RSA and `hf_resp_in_band` work on ECG-only recordings. *Effort:* M.
*Risk:* EDR is a surrogate; label it as such and prefer a real respiration
channel when present (spectHR already prefers native respiration over the
ICG / accelerometer).

### 3.4 Composite indices

Kubios's **PNS index** and **SNS index**, and **Baevsky's Stress Index (SI)**,
reported with the same descriptive caveats spectHR applies to LF/HF.
*Effort:* S.

---

## Cross-cutting: provenance

The HDF5 export records the spectHR version and every column's declaration.
Still missing: the **settings used** (PSD method, bands, detrending, any
correction level) and the per-epoch **artefact %**, so a result is
reproducible from the file alone, in the CSV as well as the HDF5.

## Non-goals (out of scope, to keep the tool focused)

* Other modalities: EDA / skin conductance, EEG, EMG, pupillometry.
* Clinical diagnosis or risk scoring; spectHR is a research analyser.
* Real-time / streaming analysis and wearable-PPG-specific pipelines.
* A statistics engine: group inference stays in R / JASP / Python, by design.

---

## Dependency-ordered plan

1. **Quick wins:** fragmentation (2.1), composite indices (3.4), settings in
   the export (provenance).
2. **Foundational:** automatic artefact correction, the exclude-flagged option
   and a per-epoch quality column (1.1). Rerun `specthr-bench` once it lands.
3. **ICG:** X-point and LVET (M), then SV/CO/TPR (L, needs Z0 and constants).
4. **Coupling and BP:** sequence-method BRS (2.2) and BP variability (2.3).
5. **Higher ceiling:** event-related phasic response (1.3); entropy (2.1).
6. **Adoption:** study statistics (3.1), PDF report (3.2), EDR (3.3).

---

## References

Tarvainen, M. P., et al. (2014). *Kubios HRV, heart rate variability analysis
software.* Computer Methods and Programs in Biomedicine, 113(1), 210-220.
Lipponen, J. A., and Tarvainen, M. P. (2019). *A robust algorithm for heart
rate variability time series artefact correction using novel beat
classification.* Journal of Medical Engineering and Technology, 43(3), 173-181.
Tarvainen, M. P., Ranta-aho, P. O., and Karjalainen, P. A. (2002). *An advanced
detrending method with application to HRV analysis.* IEEE TBME, 49(2), 172-175.
Makowski, D., et al. (2021). *NeuroKit2: A Python toolbox for neurophysiological
signal processing.* Behavior Research Methods, 53, 1689-1696.
Sherwood, A., et al. (1990). *Methodological guidelines for impedance
cardiography.* Psychophysiology, 27(1), 1-23.
Grossman, P., and Taylor, E. W. (2007). *Toward understanding respiratory sinus
arrhythmia.* Biological Psychology, 74(2), 263-285.
La Rovere, M. T., Pinna, G. D., and Raczak, G. (2008). *Baroreflex sensitivity:
measurement and clinical implications.* Annals of Noninvasive Electrocardiology,
13(2), 191-207.
Toichi, M., et al. (1997). *A new method of assessing cardiac autonomic
function.* Journal of the Autonomic Nervous System, 62(1-2), 79-84.
Billman, G. E. (2013). *The LF/HF ratio does not accurately measure cardiac
sympatho-vagal balance.* Frontiers in Physiology, 4, 26.

(See also the bibliography in [`readme.MD` References](readme.MD#references).)

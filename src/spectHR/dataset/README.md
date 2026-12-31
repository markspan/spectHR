# `spectHR/dataset/`: loaders and pre-processing

This package turns a file on disk into an analysis-ready
[`Session`](../session). It does **not** define the data model, those types
live in [`../session/`](../session) and are re-exported from here only as a
convenience.

Two stages: loaders *parse*, preprocessing *conditions*.

## Loaders ([`loaders/`](loaders))

One module per file format, each registering itself for one or more extensions
with `@register_loader(".ext", label="Format name")`
([`loaders/registry.py`](loaders/registry.py)); `companion_of=".evt"` marks a
file that normally accompanies another (the CARSPAN `.nff`).
`readable_files(folder)` lists what spectHR can open in a folder (the
workspace list and the study read it), `supported_extensions()` the formats,
and `cache_path(cache_dir, file)` (in `spectHR.dataset`) where the researcher's
edited session of a recording is kept.
`load(path)` dispatches on the suffix; [`loaders/__init__.py`](loaders/__init__.py)
force-imports every loader module so its decorator runs.

| Extension | Module | Source |
|---|---|---|
| `.xdf` | [`xdf_loader.py`](loaders/xdf_loader.py) | LSL XDF |
| `.edf` | [`edf_loader.py`](loaders/edf_loader.py) | VU-AMS EDF (ICG + accel) |
| `.evt` | [`evt_loader.py`](loaders/evt_loader.py) | CARSPAN events (+ companion `.nff` signals) |
| `.nff` | [`nff_loader.py`](loaders/nff_loader.py) | CARSPAN signal file |
| `.txt` | [`rr_text.py`](loaders/rr_text.py) | RR-interval list (Kubios-style), or Polar's raw ECG export ([`polar_csv.py`](loaders/polar_csv.py)), told apart by content |
| `.hea` | [`wfdb_loader.py`](loaders/wfdb_loader.py) | PhysioNet WFDB record (+ its signal file and beat annotations) |
| `.vhdr` | [`brainvision_loader.py`](loaders/brainvision_loader.py) | BrainVision (+ `.vmrk`, `.eeg`); ECG and respiration only, memory-mapped |
| `.acq` | [`acq_loader.py`](loaders/acq_loader.py) | BIOPAC AcqKnowledge, through `bioread` |
| `.pkl` | [`pkl_loader.py`](loaders/pkl_loader.py) | cached `Session` (already preprocessed) |

A loader's job is parsing only: produce a `Session` of raw channels. It does no
conditioning.

## Pre-processing ([`preprocessing.py`](preprocessing.py))

Loader-agnostic, headless `Session -> Session` transforms. `PIPELINE` is the
one definition of the chain and its order, `preprocess(session, params)` runs it,
and `spectHR.dataset.load_recording(path, params)` loads and conditions a file
exactly as the app does (for raw files):

```
apply_canonical_channels  # alias device-suffixed keys (ecg-[vuams], dzdt-[…]→icg, …)
apply_ecg_polarity        # flip inverted ECG before detection
apply_rsp_source          # native respiration wins; ICG/accel only as fallback
apply_bp_calibration
apply_beat_detection      # R-peaks (skipped if hrv already present, e.g. EVT)
apply_breath_phases       # INH/EXH from respiration
```

Each transform returns a **new** `Session` when it changes something and the
**same** object when it does not, so chaining is cheap. A cached `.pkl` is
trusted as already-conditioned and skips this pipeline.

**Channel resolution** also lives here (`resolve_ecg` / `resolve_resp` /
`resolve_bp` / `resolve_icg`): the single place that knows device-naming
conventions. It is used before/at canonicalisation; afterwards the canonical
`Session.*` getters suffice. See the note in
[`preprocessing.py`](preprocessing.py) and [`../session/README.md`](../session/README.md).

## Shared loader helpers ([`loaders/_shared.py`](loaders/_shared.py))

Every loader presents its recording from t = 0 (`rebased`, which keeps role
aliases shared), names channels the same way (`channel_key`: lower case,
words joined by `_`, made unique), builds epochs from start / stop markers
(`build_epochs`), and the CSV exports read their columns through
`read_csv_columns`.

## Signal roles ([`signals.py`](signals.py))

Which recorded channel serves as ECG, respiration, blood pressure and ICG,
and whether the beats come from the file or are detected. Role keys are
aliases of channels that keep their own names; `Session.signal_map` records
the choice and the source of the active beats, and beat series of other
sources are remembered (`events["hrv@<source>"]`), so switching back restores
corrections. `load_recording(path, params, cache_dir=…, signals=…)` applies a
recording's `SignalSelection`; `reselect_signals` changes it on an edited
session; `recording_choices(path)` lists what a recording offers.


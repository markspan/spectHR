# CLAUDE.md

Orientation for a Claude Code session working on **spectHR**. Read
[readme.MD](readme.MD) for what the project *is*, and [AGENTS.md](AGENTS.md)
for the writing/style conventions (British spelling throughout). This file is
the *how the codebase is shaped and how we work in it* brief.

---

## What it is

spectHR is a Python/PySide6 reimplementation of the CARSPAN HRV analyser
(originally Delphi/Pascal). It loads cardiac recordings (XDF, VU-AMS EDF,
CARSPAN EVT/NFF, RR text, Polar ECG, PhysioNet WFDB, BrainVision, BIOPAC AcqKnowledge),
detects R-peaks, lets the researcher edit them,
splits the recording into epochs, and computes time-domain, frequency-domain
(PSD), Poincaré, blood-pressure, respiration/RSA and ICG/PEP metrics, plus
spectrograms and respiration→HR transfer functions.

## Reference material

Ground-truth references for algorithm / feature parity, most authoritative first:

- **The `main` branch**, the repository's default branch and the working
  reference implementation (see the branch note under
  [the data model](#the-data-model-srcspecthrsession)); read it with
  `git show main:<path>`. The former `V2` branch has been retired and deleted
  from the remote, so do not reference it.
- **Original CARSPAN Delphi/Pascal sources**,
  `G:\My Drive\Source_23-01-2013work` (outside the repo): `Carspan.dpr` plus the
  `*.pas` / `*.dfm` units the Python port descends from. The authoritative
  record of *what the original algorithm actually did*.
- **Manuals in [`docs/`](docs/):**
  - [CARSPAN manual](docs/Carspan_Manual_VERSION_36.pdf), the HRV analyser this
    project reimplements (Mulder, Hofstetter & van Roon).
  - [CARCAL manual](docs/CARCAL%20manual%20v%201.doc), the companion
    blood-pressure calibration tool.
  - [VU-DAMS / VU-AMS manual](docs/VU-DAMS_manual_V2_DAMS5.0_10-01-2022.pdf),
    the VU Ambulatory Monitoring System (the ICG / accelerometer EDF source
    format and its reference metrics).
  - [`docs/ALGORITHM_AUDIT.md`](docs/ALGORITHM_AUDIT.md), a written audit of how
    the Python algorithms line up against the originals.
- **Scientific bibliography**, the full academic reference list (Mulder,
  Grossman, Billman, Robbe, Riese, Lozano, Peng, van Roon, Task Force 1996, …)
  lives in [readme.MD § References](readme.MD#references); the algorithm
  docstrings and readme sections cite into it by `#ref-…` anchors. Treat it as
  the canonical source list, extend *it*, not a second copy here.

> **At session start, request read access to `G:\My Drive\Source_23-01-2013work`.**
> Those original CARSPAN Delphi sources live outside the repo, so Claude Code
> will prompt the user for permission, ask for and obtain that approval before
> reading them when a task needs the original algorithm as the reference.

## Architecture: the one rule that matters

**Strict separation of algorithm from UI:**

| Package | Role | May import |
|---|---|---|
| `src/spectHR/` | headless analysis library | numpy, scipy, **never Qt or matplotlib** |
| `src/spectICL/` | PySide6 UI + matplotlib drawing | spectHR + Qt; **no analysis algorithms** |

This is enforced by `tests/test_headless_imports.py` (importing Qt into the
shared pytest process also segfaults, so keep it pure). When adding a feature:
the *calculation* goes in spectHR, the *drawing/interaction* goes in spectICL,
and the UI calls the library. spectICL may hold display-only maths (axis
normalisation, downsampling for rendering) but never signal processing.

### The data model (`src/spectHR/session/`)

`Session` is a mutable dataclass of **immutable** channel primitives:

- `Samples`, a regularly/irregularly sampled signal (frozen, read-only arrays).
- `Events`, a point process with per-point labels (R-peaks live here as
  `events["hrv"]`; R-peak *edits* are functional methods on `Events`, which
  also record them: `edits` marks each beat `"added"`/`"moved"`, `deleted`
  keeps the removed times, both `None` when unedited; the data-quality
  report counts them).
- `Intervals`, labelled spans (breath phases live here as `intervals["breath"]`
  with `"INH"`/`"EXH"` labels).
- `Epoch(label, start, end, active)`, analysis windows.

**Signal roles** (`spectHR/dataset/signals.py`): `ecg`, `resp`, `bp`, `icg` are
*aliases* of recorded channels, which keep their own names (a loader that
stores a channel under a role key gets it re-keyed `"<role> (recorded)"`).
`Session.signal_map` records the channel behind each role and the source of
the active beats (`"file"` or an ECG channel); `""` switches a role off (the
`resolve_*` helpers then return None). Inactive beat series are parked as
`events["hrv@<source>"]`, so reselecting an ECG restores its corrected beats
(`apply_signal_selection`, `reselect_signals`). The per-recording
`SignalSelection` lives in the study design and reaches `load_recording`.
**Derive sessions with `dataclasses.replace`**, never `Session(name=…, …)`
field by field, or `signal_map` (and any later field) is silently dropped.

`Session.epochs_table(config)` evaluates every registered `@epoch_metric`
(see `spectHR/analysis/registry.py`) per active epoch → a `MetricsTable`.
`AnalysisConfig`/`WorkspaceView` are the typed settings layer.

**A metric is declared once, in its decorator:**
`@epoch_metric(label=, unit=, family=Family.X, decimals=, requires=Channel.Y)`.
Label, unit, family and precision feed the Results table, tooltips, the HDF5
`_columns` group and the generated metric reference (`metric_info.py` only
flattens the declarations); `requires=` makes the table skip the metric (NaN)
when the epoch lacks that channel. Within a family, declaration order is display
order. Groups declare their columns: `@epoch_metric_group(columns=(ColumnPattern(...),))`.
`resolve_column()` answers "which declaration made this column" for everyone.
PSD estimators are registered the same way (`@psd_algorithm` on `PSDEngine`
methods, `spectHR/analysis/psd/_registry.py`): engine dispatch, the settings
dialog's method list and plot titles read it.

> **`main` is the default and reference branch.** Releases are cut from it,
> PRs target it, and in-app GitHub links (`spectICL/metric_links.py`) point at
> it. The old `V2` branch was retired and deleted from the remote; code comments
> that say "the V2 way" describe the legacy behaviour the port reproduces, not a
> branch you can read. Day-to-day work may land on `development` first.

## UI layout (`src/spectICL/`)

- `main_window.py`, wires every dock and holds the command slots;
  `session_loader.LoadWorker` runs `spectHR.dataset.load_recording` (load +
  preprocess) on a background thread; `DataCoordinator` (`coordinator.py`) does
  dependency-aware refresh across docks via a `DataChange` flag mask.
- Three dock families:
  - **Timeline** docks (`widgets/timeline/`, `widgets/prep/`, `widgets/hr.py`,
    `widgets/bp.py`), scrolling series with coupled x-axis.
  - **Grid** docks (`widgets/grid/`), one tile per epoch, computed
    off-thread via `DockScheduler`. Base class `EpochGridView` owns the
    scrollable viewport-aspect layout, the *Equal y-axis* + arrow-zoom
    toolbar, and `MAX_COLUMNS` / `TILE_HEIGHT_FACTOR`. PSD/profile/transfer/
    spectrogram(+3D) subclass it.
  - **Standalone** (`widgets/poincare/`, `widgets/epochs.py`,
    `widgets/results.py` + `widgets/results_model.py`). The Results table is a
    `QAbstractTableModel` in two layouts (metrics as rows, grouped by family,
    or epochs as rows); labels, units, families and precision come from
    the metric's own `@epoch_metric(...)` declaration (via
    `spectHR/analysis/metric_info.py`; `tests/test_registry.py` fails on an
    undeclared built-in). The Poincaré dock is split into `drawing.py`
    (pure matplotlib renderer) and `widget.py` (Qt shell); every Poincaré
    number (lagged cloud, SD1/SD2, heart-rate asymmetry, density contours)
    comes from `spectHR/analysis/poincare.py`, the same functions behind the
    table's `sd1`/`sd2`/`hra_*` columns.

### Look and commands: theme, icons, ribbon

The look follows the sister project [Alakazam](https://github.com/markspan/alakazam)
(`git clone` it read-only for reference: `src/Icons/`, `src/AlakazamRibbon.html`).

- **Plot layout.** Grid tiles use matplotlib's constrained layout engine
  (`EpochGridView.TILE_LAYOUT`): tiles are resized after rendering, so never
  call `tight_layout()` in a `_render_tile`. Timeline margins are fixed in
  points (`timeline/base.py`, `_apply_margins`); a dock with a value axis
  overrides `_shows_left_axis` / `_shows_right_axis`. In matplotlib 3.11
  `GridSpec.update` no longer moves existing axes, so set positions from the
  subplot spec. `tests/test_plot_quality_qt.py` pins the layout defects.
- **Colour: `spectICL/theme/` only.** `palette.py` holds every colour by *role*
  (`PALETTE.primary`, `SIGNALS.heart_rate`, `categorical(i)`); `qt_style.py`
  builds the Fusion `QPalette`, app stylesheet and QtAds dock stylesheet;
  `mpl_style.py` the matplotlib defaults and `style_title_chip`. Never write a
  colour literal elsewhere: `tests/test_theme_colours.py` fails on any hex,
  named or plot-format colour outside the theme package. Need a new colour?
  Add a role. (Exception: the default *band* colours in `parameters.py` are user
  settings, allow-listed in that test.)
- **Icons: `spectICL/icons.py`.** `load_icon(Icon.X)`; one `Icon` member per SVG
  in `resources/icons/` (24×24, stroke `#4a7fc9`, accent `#d0454a`, nothing
  else: the loader recolours those for the disabled state). Borrowed Alakazam
  icons are credited in `resources/icons/README.md`. No icon fonts.
- **Commands: `actions.py` → `commands.py` → `ribbon.py`.** A new command is an
  `ActionSpec` in `actions.py` (text, ribbon label, icon, shortcut, slot name,
  `needs_session`) plus a `MainWindow` method; place it by adding its key to
  `RIBBON` (and `MENUS`) in `commands.py`. One `QAction` backs the ribbon
  button, the shortcut and, on macOS only (`NATIVE_MENU_BAR`), the menu entry:
  Windows and Linux have no menu bar, so every command must be on the ribbon
  or reachable by its shortcut (`tests/test_ribbon_qt.py` checks). `ribbon.py` is generic (no spectHR
  knowledge). Dock icons / short ribbon labels: `DOCK_ICONS` /
  `DOCK_SHORT_LABELS` in `docks.py`.

## Preprocessing pipeline (`spectHR/dataset/preprocessing.py`)

Loader-agnostic `Session → Session` transforms. `PIPELINE` is the one
definition of the chain and its order, `preprocess(session, params)` runs it,
and `spectHR.dataset.load_recording(path, params)` loads and conditions a file
exactly as the app does (raw files only; a cached `.pkl` is trusted as
already-processed). Scripts and benchmarks should use it rather than re-typing
the steps:

```
apply_canonical_channels  # alias device-suffixed keys (ecg-[vuams], dzdt-[vuams]→icg, …)
apply_ecg_polarity        # flip inverted ECG before detection
apply_rsp_source          # native respiration wins; ICG/accel only as fallback
apply_bp_calibration
apply_beat_detection       # R-peaks (skipped if hrv already present, e.g. EVT)
apply_breath_phases        # INH/EXH from resp; per-epoch accel PCA when configured
```

`recompute_breath_phases` re-runs breath detection when the respiration
setting changes at runtime.

## Studies (`spectHR/study/`, `spectICL/study_controller.py`)

The data folder is the study: the workspace list shows every file with a
registered loader (`dataset.loaders.readable_files`; a `.nff` is hidden when
its `.evt` partner is present). `StudyDesign` keeps, in `spectHR-study.json`
next to the recordings, each recording's person (default: file stem),
session, group and `included` flag (Alakazam's subject-table semantics: a
blank group never excludes). The within-subjects factor is the epoch labels.
`run_study` loads each included recording with
`load_recording(..., cache_dir=...)`, so the researcher's edited session
(`dataset.cache_path`) wins over the raw file; `aggregate.py` averages a
person's recordings within a cell before averaging over persons;
`export_study` writes the CSVs and JSON. The interface draws the PDFs
(`spectICL/study_plots.py`, warm `GRAND_AVERAGE` theme colours) and runs the
export on a worker thread (`StudyController`).

## Reports (`spectHR/quality/`, `spectICL/reports/`)

Two report commands, ribbon group *Reports*. **Data quality** (per recording):
`spectHR.quality.quality_report(session, settings)` counts intervals per
classification label, flagged/excluded shares, the researcher's edits, gaps
and missing ECG per epoch, and gives a good/check/poor status with reasons
(thresholds are module constants). These counts are deliberately *not*
Results-table metrics. **Grand averages** (per study): `StudyController.report`
runs `run_study` off-thread without exporting; each `RecordingResult` carries
its `quality`. `spectICL/reports/` lays both out: builders return a
`ReportDocument` (themed HTML per `Layout`, the Results table's enum, + PNG
figures + CSV tables; epoch tables go through `document.epoch_table`, which
turns them), `ReportWindow` shows it non-modally with a *Layout* box and saves
HTML (figures embedded), PDF or CSV. Figures
come from `study_plots`' `*_figure(s)` builders, so the PDFs and the report
draw the same plots.

## Settings: one file, manual save

All settings (analysis parameters **and** working directories) live in one
`~/workspace.json`, loaded at startup (created from defaults on first run).
Changes are **not** auto-saved, the user persists with **Save settings
(Ctrl+S)**, which opens a Save-As dialog (defaults to `~/workspace.json`).
`Parameters` (extends `WorkspaceView`) carries the `Directories` section and
`data_dir`/`cache_dir`/`output_dir`/`export_dir()` accessors. `AppSettings`
(QSettings, forced to an **INI file** under the user's config dir, never the
Windows registry) holds only machine-local UI state: window geometry, dock
layout and the saved dock perspectives. It accepts an injected `QSettings` so
tests can isolate to a temp `.ini`.

## Working conventions

- **Run tests:** `.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`
  (Windows; the venv is `.venv`). Full suite is ~520 tests, runs in ~65 s.
  CI also runs `ruff check .`; keep it clean.
- **Qt tests MUST be subprocess-isolated**, importing spectICL/Qt into the
  shared pytest process segfaults. The `*_qt.py` tests build a session, render
  offscreen (`QT_QPA_PLATFORM=offscreen`) and assert inside a `subprocess`
  driver string. Follow that pattern for new UI tests; isolate `Path.home()`
  (set `USERPROFILE`/`HOME`) so they don't write a real `~/workspace.json`.
- **Commit messages:** write to a file and `git commit -F _commit_msg.txt`
  (here-strings/`-m` mangle multi-line/UTF-8 messages here). End with the
  `Co-Authored-By: Claude …` trailer. Work lands on `development` or a feature
  branch and is merged into `main`; commit incrementally, tests green first.
- **Releases:** push a `bump-X.Y.Z` tag (or reuse `bump` for an automatic patch
  bump) on a `main` commit, or start *Actions → Release → Run workflow* with
  the version (empty for a patch bump). `.github/workflows/release.yml` then
  rewrites `src/spectHR/_version.py`, commits that to `main`, tags `vX.Y.Z`,
  builds the Nuitka Windows/macOS/Linux bundles and publishes the GitHub
  Release. The release goes out with whichever platforms built; if one failed
  (GitHub sometimes finds no macOS runner), *Re-run failed jobs* adds its
  bundle to the same release. Do not edit `_version.py` by hand.
- **Example data:** `ExampleData/data/`, `EXAMP1.EVT`/`example1.nff` (ECG+BP+RESP, no
  ICG), `ExampleData/data/VU-AMS_5fs_example_data.edf` (has ICG=`dzdt-[vuams]`
  + raw accel `mxr/myr/mzr` → exercises PEP and per-epoch accel-PCA breathing).
- **Deliberate function-local imports.** Some imports sit inside functions on
  purpose, and should stay there: to keep the headless `spectHR` import light
  (heavy deps like `scipy.signal`, `h5py`, matplotlib) or to break a module
  cycle (`session` ↔ `config`, `session` ↔ `analysis`, `config` ↔ `session`).
  Don't hoist those to module top. A pure-stdlib function-local import with no
  such reason is just clutter and belongs at the top of the module.
- LF→CRLF git warnings and an offscreen exit-code-9 on Qt teardown are benign.

## Export

`spectHR/analysis/exporter.py` (`EpochExporter`) is ported to `Session` and
wired to the Results dock's **Export…** button and the ribbon's *Export
results* command (`MainWindow.export_results`): it writes `<name>.csv` (the
metrics table) + `<name>.h5` (all per-epoch arrays + summary scalars via the
recursive `_h5_write_node` walker), then optionally the open dock figures as
PDFs (`MainWindow._export_plots`, named `{datafile}_{dock}_{epoch}.pdf`). The
transfer input is resolved per epoch by `_transfer_input` (BP, falling back to
respiration when no BP channel is present).

## Gotchas learned the hard way

- A `.pkl` cache predating a pipeline step won't have that step's data
  (e.g. breath phases), recreate the cache, don't recompute on every load.
- `Path.home()` on Windows resolves via `USERPROFILE`, not `HOME`.
- PEP ensemble averaging uses integer indexing on the uniform ICG grid (don't
  reintroduce per-beat `np.interp`, it was 30× slower).
- The two-arg `QSettings(org, app)` ignores `setDefaultFormat`/`setPath` and
  uses the native backend (the **registry** on Windows). `AppSettings` therefore
  constructs `QSettings(IniFormat, UserScope, …)` explicitly, keep it that way,
  and inject a temp-`.ini` `QSettings` in tests rather than touching the real store.
- Retriggering / inverting R-tops (`MainWindow._reprocess`) re-detects beats over
  the whole recording, so it also re-runs `recompute_breath_phases`, otherwise
  the INH/EXH phases stay limited to an EVT file's originally annotated window.

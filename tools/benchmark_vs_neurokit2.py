# Benchmark skeleton: spectHR vs NeuroKit2 on a PhysioNet recording.
#
# Dev scratch script (tools/ is excluded from ruff and packaging).
# Run from the repo root with the dev environment active:
#
#   uv run python tools/benchmark_vs_neurokit2.py --db fantasia --record f1o01
#   uv run python tools/benchmark_vs_neurokit2.py --db mitdb --record 100 --mode endtoend
#
# Extra deps (not in pyproject; install in the dev env only):
#   pip install neurokit2 wfdb
#
# Two modes:
#   matched    - both tools get the SAME R-peak times (NeuroKit2-detected), so
#                the comparison isolates metric implementations, not detectors.
#   endtoend   - spectHR runs its own detection+classification on the raw ECG;
#                compares the full pipeline.

import argparse
import csv

import numpy as np

# ---------------------------------------------------------------------------
# PhysioNet download + ECG extraction
# ---------------------------------------------------------------------------

def fetch_ecg(db: str, record: str, duration_s: float | None, pn_dir: str = "physionet-data"):
    """Download a PhysioNet recording with wfdb and return (ecg, fs)."""
    import wfdb

    rec = wfdb.rdsamp(record, pn_dir=pn_dir, pn_sig=[0] if db != "mitdb" else None)
    # TODO: handle multi-channel records; take channel 0 (usually MLII).
    signal, fields = rec if isinstance(rec, tuple) else (rec, None)
    fs = fields["fs"] if fields else 250.0
    ecg = np.asarray(signal[:, 0] if signal.ndim > 1 else signal, dtype=np.float64)
    if duration_s is not None:
        ecg = ecg[: int(duration_s * fs)]
    return ecg, fs


# ---------------------------------------------------------------------------
# NeuroKit2 reference
# ---------------------------------------------------------------------------

def neurokit_reference(ecg: np.ndarray, fs: float):
    """Return (rpeaks_samples, neurokit hrv dict) for the recording."""
    import neurokit2 as nk

    signals, info = nk.ecg_process(ecg, sampling_rate=fs)
    rpeaks = info["ECG_R_Peaks"]
    hrv = nk.hrv(rpeaks, sampling_rate=fs, show=False)
    return rpeaks, hrv


# ---------------------------------------------------------------------------
# spectHR side
# ---------------------------------------------------------------------------

def specthr_session_from_rpeaks(rpeaks_s: np.ndarray, epoch_s: float = 300.0):
    """Build a spectHR Session from given R-peak times, with one epoch."""
    from spectHR import Epoch, Events, Session

    times = np.asarray(rpeaks_s, dtype=np.float64)
    labels = np.full(times.size, "N", dtype=object)
    hrv = Events(times=times, labels=labels)
    t_end = float(times[-1])
    return Session(
        name="physionet",
        events={"hrv": hrv},
        epochs={"rest": Epoch("rest", 0.0, min(epoch_s, t_end), active=True)},
    )


def specthr_session_endtoend(ecg: np.ndarray, fs: float, epoch_s: float = 300.0):
    """Build a spectHR Session from raw ECG and let spectHR detect the beats."""
    from spectHR import Epoch, Samples, Session

    times = np.arange(ecg.size, dtype=np.float64) / fs
    session = Session(
        name="physionet",
        samples={"ecg": Samples(times=times, values=ecg, name="ecg")},
        epochs={"rest": Epoch("rest", 0.0, min(epoch_s, times[-1]), active=True)},
    )
    return session.with_detected_beats("ecg")


def specthr_metrics(session, psd_method: str = "welch") -> dict[str, float]:
    """Run spectHR epoch metrics and return {metric_name: value} for epoch 0."""
    from spectHR.session._session import AnalysisConfig

    table = session.epochs_table(AnalysisConfig(psd_method=psd_method))
    return {col: float(table.values[0, i]) for i, col in enumerate(table.columns)}


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

# Map spectHR metric names -> NeuroKit2 hrv column names.
METRIC_MAP = {
    "rmssd":   "HRV_RMSSD",
    "sdnn":    "HRV_SDNN",
    "sd1":     "HRV_SD1",
    "sd2":     "HRV_SD2",
    "dfa_a1":  "HRV_DFA_alpha1",
    # frequency-domain: filled from nk.hrv_frequency when available
    "lf":      "HRV_LF",
    "hf":      "HRV_HF",
    "lf_hf":   "HRV_LFHF",
}


def compare(specthr: dict[str, float], nk_hrv) -> list[dict]:
    """Return per-metric {metric, specthr, neurokit, rel_err_pct, note}."""
    nk_flat = {k: float(v.iloc[0]) for k, v in nk_hrv.items()}
    rows = []
    for s_name, nk_name in METRIC_MAP.items():
        if s_name not in specthr or nk_name not in nk_flat:
            continue
        s_val, n_val = specthr[s_name], nk_flat[nk_name]
        rel = abs(s_val - n_val) / abs(n_val) * 100.0 if n_val else float("nan")
        rows.append({"metric": s_name, "specthr": s_val, "neurokit2": n_val,
                     "rel_err_pct": rel})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default="fantasia", help="PhysioNet database, e.g. fantasia, mitdb")
    ap.add_argument("--record", default="f1o01", help="PhysioNet record name")
    ap.add_argument("--duration", type=float, default=300.0, help="seconds of ECG to use")
    ap.add_argument("--epoch", type=float, default=300.0, help="epoch length in seconds")
    ap.add_argument("--mode", choices=["matched", "endtoend"], default="matched")
    ap.add_argument("--psd-method", default="welch",
                    choices=["welch", "lombscargle", "ar", "carspan"])
    ap.add_argument("--out", default="", help="optional CSV output path")
    args = ap.parse_args()

    ecg, fs = fetch_ecg(args.db, args.record, args.duration)
    print(f"[data] {args.db}/{args.record}: {ecg.size} samples @ {fs} Hz")

    rpeaks, nk_hrv = neurokit_reference(ecg, fs)
    print(f"[neurokit2] {rpeaks.size} R-peaks detected")

    if args.mode == "matched":
        session = specthr_session_from_rpeaks(rpeaks / fs, epoch_s=args.epoch)
    else:
        session = specthr_session_endtoend(ecg, fs, epoch_s=args.epoch)

    sh = specthr_metrics(session, psd_method=args.psd_method)
    rows = compare(sh, nk_hrv)

    print(f"\n{'metric':<10}{'spectHR':>14}{'NeuroKit2':>14}{'rel err %':>12}")
    for r in rows:
        print(f"{r['metric']:<10}{r['specthr']:>14.4f}{r['neurokit2']:>14.4f}"
              f"{r['rel_err_pct']:>12.2f}")

    if args.out:
        with open(args.out, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["metric", "specthr", "neurokit2", "rel_err_pct"])
            w.writeheader()
            w.writerows(rows)
        print(f"\n[wrote] {args.out}")

    # TODO: aggregate over multiple records; add Pearson r across epochs;
    # TODO: matched-preprocessing variants (detrend on/off, Kubios-style
    #       artifact correction on the shared RR series before both tools).


if __name__ == "__main__":
    main()

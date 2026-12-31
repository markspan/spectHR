# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""The standard-deviation divisor: N (CARSPAN) or N - 1 (Task Force), per preset."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from spectHR.analysis.poincare import poincare_geometry, sd1_ms, sd2_ms
from spectHR.config import WorkspaceView
from spectHR.session import AnalysisConfig, Epoch, Events, Session

PRESETS = Path(__file__).resolve().parents[1] / "presets"


def _session() -> Session:
    rng = np.random.default_rng(3)
    beats = np.cumsum(0.85 + 0.05 * rng.standard_normal(400))
    return Session(name="x",
                   events={"hrv": Events(beats, np.full(beats.size, "N", object))},
                   epochs={"a": Epoch("a", float(beats[0]), float(beats[-1]), True)})


def _table(sd_divisor: str | None) -> dict[str, float]:
    ws = {} if sd_divisor is None else {"Statistics": {"sd_divisor": sd_divisor}}
    t = _session().epochs_table(AnalysisConfig.from_workspace(ws))
    return {c: float(np.asarray(t.values)[0, t.columns.index(c)]) for c in t.columns}


@pytest.mark.parametrize("value, ddof", [(None, 0), ("N", 0), ("N-1", 1), ("n - 1", 1),
                                         ("N−1", 1), ("bogus", 0)])
def test_the_setting_maps_to_ddof(value, ddof):
    ws = {} if value is None else {"Statistics": {"sd_divisor": value}}
    assert WorkspaceView(ws).sd_ddof == ddof
    assert AnalysisConfig.from_workspace(ws).sd_ddof == ddof


def test_the_presets_choose_their_conventions():
    for name in ("taskforce.json", "vuams_welch.json"):
        assert WorkspaceView(json.loads((PRESETS / name).read_text("utf-8"))).sd_ddof == 1
    for name in ("carspan.json", "carspan_manual.json"):
        assert WorkspaceView(json.loads((PRESETS / name).read_text("utf-8"))).sd_ddof == 0


def test_every_beat_series_sd_follows_it_and_nothing_else_changes():
    n_div, n1_div = _table("N"), _table("N-1")
    default = _table(None)                                            # N is the default
    assert default.keys() == n_div.keys()
    assert np.array_equal([default[k] for k in n_div], list(n_div.values()), equal_nan=True)
    for metric in ("sdnn", "sdsd", "sd1", "sd2", "sd_hr", "cvnn", "cvsd"):
        assert n1_div[metric] > n_div[metric], metric
    n = n_div["count"]                                                # the intervals
    assert n1_div["sdnn"] / n_div["sdnn"] == pytest.approx(np.sqrt(n / (n - 1)), rel=1e-9)
    assert n1_div["cvnn"] == pytest.approx(100.0 * n1_div["sdnn"] / n1_div["mean"], rel=1e-9)
    for metric in ("rmssd", "mean", "pnn50", "dfa_a1"):
        assert n1_div[metric] == n_div[metric], metric


def test_poincare_functions_take_the_divisor_and_default_to_n():
    events = _session().events["hrv"]
    assert sd1_ms(events) == sd1_ms(events, 0) < sd1_ms(events, 1)
    assert sd2_ms(events) == sd2_ms(events, 0) < sd2_ms(events, 1)
    g0, g1 = poincare_geometry(events), poincare_geometry(events, ddof=1)
    assert g1.sd1 == pytest.approx(sd1_ms(events, 1)) and g0.sd1 < g1.sd1

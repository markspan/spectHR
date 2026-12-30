# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Tests for the PSD algorithm registry (:mod:`spectHR.analysis.psd._registry`)."""
from __future__ import annotations

import typing

import numpy as np
import pytest

from spectHR import Events
from spectHR.analysis.psd import PSDEngine, PsdMethod, psd_algorithms, psd_label
from spectHR.analysis.psd._config import Algorithm


def test_registry_matches_the_algorithm_type():
    """The typed ``Algorithm`` names and the registered estimators agree."""
    assert set(typing.get_args(Algorithm)) == set(psd_algorithms())


def test_presets_share_their_engine_options_section():
    algorithms = psd_algorithms()
    assert algorithms["carspan_strict"].options_section == "carspan"
    assert algorithms["welch"].options_section == "welch"


def test_labels_for_titles():
    assert psd_label("carspan") == "CARSPAN"
    assert psd_label("lombscargle") == "Lomb–Scargle"
    assert psd_label("some_new_method") == "Some new method"   # unregistered


@pytest.mark.parametrize("name", list(psd_algorithms()))
def test_engine_dispatches_every_registered_algorithm(name):
    rng = np.random.default_rng(0)
    ibi = 0.8 + 0.04 * np.sin(2 * np.pi * 0.1 * np.arange(400) * 0.8) + rng.normal(0, 0.01, 400)
    beats = np.cumsum(ibi)
    series = Events(times=beats, labels=np.full(beats.size, "N", dtype=object))
    result = PSDEngine(series).compute(PsdMethod(algorithm=name))
    assert result.freqs.size > 0 and np.isfinite(result.power).any()
    assert result.method == name


def test_unknown_algorithm_names_the_choices():
    series = Events(times=np.cumsum(np.full(50, 0.8)), labels=np.full(50, "N", dtype=object))
    with pytest.raises(ValueError, match="welch"):
        PSDEngine(series).compute(PsdMethod(algorithm="nope"))

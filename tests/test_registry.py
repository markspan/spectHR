# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Tests for :mod:`spectHR.analysis.registry`: declarations, channels, groups."""
from __future__ import annotations

import numpy as np
import pytest

import spectHR.analysis  # noqa: F401  (populates the registry)
from spectHR import Epoch, Events, Samples, Session
from spectHR.analysis import registry as R
from spectHR.analysis.metric_info import metric_info, presentation_key
from spectHR.analysis.registry import (
    Channel,
    ColumnPattern,
    Family,
    epoch_metric,
    epoch_metric_group,
    group_specs,
    metric_specs,
    resolve_column,
)


@pytest.fixture
def isolated_registry():
    """Let a test register metrics without leaking them into other tests."""
    singles, groups = dict(R._REGISTRY), dict(R._GROUP_REGISTRY)
    yield
    R._REGISTRY.clear()
    R._REGISTRY.update(singles)
    R._GROUP_REGISTRY.clear()
    R._GROUP_REGISTRY.update(groups)


def _session(*, with_icg: bool) -> Session:
    """One-epoch session of regular beats, optionally with an ICG channel."""
    beats = np.cumsum(np.full(80, 0.8))
    hrv = Events(times=beats, labels=np.full(beats.size, "N", dtype=object))
    samples = {}
    if with_icg:
        t = np.arange(0.0, beats[-1], 0.002)
        samples["icg"] = Samples(times=t, values=np.zeros_like(t), name="icg")
    return Session(
        name="registry-test",
        samples=samples,
        events={"hrv": hrv},
        epochs={"all": Epoch("all", 0.0, float(beats[-1]), active=True)},
    )


# --- declarations ------------------------------------------------------------

def test_every_builtin_metric_is_fully_declared():
    """Built-in metrics declare a label and a real family, never the defaults."""
    for name, spec in metric_specs().items():
        assert spec.family is not Family.OTHER, f"{name}: declare family= in @epoch_metric"
        assert spec.label != name or name.isupper(), f"{name}: declare label= in @epoch_metric"


def test_channel_requirements_are_declared_for_channel_metrics():
    specs = metric_specs()
    assert specs["pep"].requires == {Channel.ICG}
    assert specs["bp_sbp"].requires == {Channel.BLOOD_PRESSURE}
    assert specs["rsa"].requires == {Channel.BREATH_PHASES}
    assert specs["resp_mvo"].requires == {Channel.RESPIRATION}
    assert specs["twave_amplitude"].requires == {Channel.ECG}
    assert specs["rmssd"].requires == frozenset()   # the beats alone


def test_bare_decorator_still_registers_a_plugin(isolated_registry):
    @epoch_metric
    def plugin_mean(series) -> float:
        """A quick plug-in."""
        return float(np.mean(series.ibi))

    spec = metric_specs()["plugin_mean"]
    assert spec.label == "plugin_mean" and spec.family is Family.OTHER
    assert spec.description == "A quick plug-in."
    assert metric_info("plugin_mean").family == "Other"


def test_duplicate_names_are_refused(isolated_registry):
    with pytest.raises(ValueError, match="already registered"):
        @epoch_metric(label="Another RMSSD", family=Family.TIME_DOMAIN)
        def rmssd(series) -> float:   # noqa: ARG001
            return 0.0


def test_declaration_order_is_presentation_order(isolated_registry):
    @epoch_metric(label="Second", family=Family.ECG_WAVEFORM)
    def zz_second(series) -> float:   # noqa: ARG001
        return 0.0

    columns = ["zz_second", "twave_amplitude"]
    ordered = sorted(columns, key=lambda c: presentation_key(c, columns.index(c)))
    assert ordered == ["twave_amplitude", "zz_second"]   # declared earlier, shown first


# --- required channels on the table path --------------------------------------

def test_metric_lacking_its_channel_is_not_called(isolated_registry):
    calls: list[str] = []

    @epoch_metric(label="Probe", family=Family.ICG, requires=Channel.ICG)
    def icg_probe(ctx) -> float:   # noqa: ARG001
        calls.append("called")
        return 1.0

    without = _session(with_icg=False).epochs_table()
    assert calls == [] and np.isnan(without.values[0, without.columns.index("icg_probe")])
    assert not without.error_mask[0, without.columns.index("icg_probe")]

    with_icg = _session(with_icg=True).epochs_table()
    assert calls == ["called"]
    assert with_icg.values[0, with_icg.columns.index("icg_probe")] == 1.0


def test_group_lacking_its_channel_emits_nothing(isolated_registry):
    @epoch_metric_group(
        columns=(ColumnPattern("_probe", "{band} probe", family=Family.ICG),),
        requires=[Channel.ICG],
    )
    def probe_group(ctx) -> dict[str, float]:   # noqa: ARG001
        return {"x_probe": 2.0}

    assert "x_probe" not in _session(with_icg=False).epochs_table().columns
    assert "x_probe" in _session(with_icg=True).epochs_table().columns


# --- groups and column resolution ---------------------------------------------

def test_group_columns_resolve_to_their_pattern():
    hit = resolve_column("lf_tf_coherence")
    assert hit.group.name == "transfer_band_metrics" and hit.band == "lf"
    assert hit.pattern.description           # its own help text
    assert resolve_column("vlf_peak_hz").group.name == "band_peak"
    assert resolve_column("total_power").metric.name == "total_power"   # metric wins
    assert resolve_column("band_powers").group is group_specs()["band_powers"]
    assert resolve_column("no_such_column") is None


def test_longest_suffix_wins(isolated_registry):
    @epoch_metric_group(columns=(ColumnPattern("_hz", "{band} rate", "Hz"),))
    def short_suffix(ctx) -> dict[str, float]:   # noqa: ARG001
        return {}

    assert resolve_column("lf_peak_hz").pattern.suffix == "_peak_hz"
    assert resolve_column("lf_hz").pattern.suffix == "_hz"


def test_metric_info_carries_requirement_text():
    assert metric_info("pep").requirement_text == "Needs ICG (dZ/dt)."
    assert metric_info("rmssd").requirement_text == ""
    assert "coherence" in metric_info("hf_tf_coherence").description.lower()

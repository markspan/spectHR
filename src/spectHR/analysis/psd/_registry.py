# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Registry of PSD algorithms: one declaration per spectral estimator.

Each algorithm is a :class:`~spectHR.analysis.psd._engine.PSDEngine` method
decorated with :func:`psd_algorithm`, which records its name (the
``FrequencyAnalysis.method`` setting), a display label and the workspace
section its options live in.  The engine dispatches through this registry, and
every front end reads it: the settings dialog offers the registered names in
declaration order, and plot titles use the labels.  A new estimator is one
decorated method plus its options dataclass on
:class:`~spectHR.analysis.psd.PsdMethod`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

__all__ = ["PsdAlgorithm", "psd_algorithm", "psd_algorithms", "psd_label"]


@dataclass(frozen=True)
class PsdAlgorithm:
    """One registered spectral estimator.

    Attributes
    ----------
    name
        The ``FrequencyAnalysis.method`` value that selects it.
    label
        Human-readable name, for plot titles and documentation.
    options_section
        The ``FrequencyAnalysis`` sub-section (and ``PsdMethod`` field) whose
        options it reads; presets of one engine share a section.
    compute
        ``compute(engine, method, *, with_ci) -> PSDResult``.
    """

    name: str
    label: str
    options_section: str
    compute: Callable


_ALGORITHMS: dict[str, PsdAlgorithm] = {}


def psd_algorithm(name: str, *, label: str, options: str | None = None) -> Callable:
    """Register a ``PSDEngine`` method as the estimator called *name*.

    *options* names the workspace section holding its settings; it defaults to
    *name*.  Raises ``ValueError`` on a duplicate name.
    """
    def register(fn: Callable) -> Callable:
        if name in _ALGORITHMS:
            raise ValueError(f"PSD algorithm '{name}' is already registered.")
        _ALGORITHMS[name] = PsdAlgorithm(name, label, options or name, fn)
        return fn

    return register


def psd_algorithms() -> dict[str, PsdAlgorithm]:
    """Every registered estimator (``name → PsdAlgorithm``), in declaration order."""
    return dict(_ALGORITHMS)


def psd_label(name: str) -> str:
    """Display label for algorithm *name*; a tidied *name* when unregistered."""
    algorithm = _ALGORITHMS.get(name)
    if algorithm is not None:
        return algorithm.label
    return (name or "").replace("_", " ").strip().capitalize()

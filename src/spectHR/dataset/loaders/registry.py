# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""Registry of recording loaders, one declaration per file format.

A loader is a function ``loader(path: Path, **kwargs) -> Session`` decorated
with :func:`register_loader`, which records the extensions it reads, a
human-readable format name and, for a file that normally accompanies another
(a CARSPAN ``.nff`` signal file next to its ``.evt``), the extension it
accompanies.  :func:`load` dispatches on the suffix; :func:`readable_files`
lists what in a folder spectHR can open, which is what the workspace view and
a study show.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from spectHR.session import Session

__all__ = [
    "LoaderSpec",
    "load",
    "loader_for",
    "readable_files",
    "register_loader",
    "supported_extensions",
]

LoaderFunc = Callable[..., "Session"]


@dataclass(frozen=True)
class LoaderSpec:
    """One registered file format.

    Attributes
    ----------
    extension
        Lower-case suffix, with the dot (``".evt"``).
    func
        ``func(path, **kwargs) -> Session``.
    label
        Human-readable format name (``"CARSPAN events"``).
    companion_of
        Extension of the file this one normally accompanies (``".evt"`` for
        ``.nff``); such a file is not listed separately when its partner, with
        the same stem, is present, because loading the partner reads it too.
    """

    extension: str
    func: LoaderFunc
    label: str
    companion_of: str | None = None
    #: ``channels(path) -> [key, ...]``: every channel a recording holds, read
    #: cheaply (from its header), for a loader that loads only some of them.
    channels: Callable[[Path], list[str]] | None = None


_EXTENSION_LOADERS: dict[str, LoaderSpec] = {}


def register_loader(*exts: str, label: str = "", companion_of: str | None = None,
                    channels: Callable[[Path], list[str]] | None = None):
    """Decorator registering a loader for one or more file extensions.

    Loader signature: ``loader(path: Path, **kwargs) -> Session``.
    """
    def decorator(fn: LoaderFunc) -> LoaderFunc:
        for ext in exts:
            ext = ext.lower()
            _EXTENSION_LOADERS[ext] = LoaderSpec(
                extension=ext,
                func=fn,
                label=label or ext.lstrip(".").upper(),
                companion_of=companion_of.lower() if companion_of else None,
                channels=channels,
            )
        return fn
    return decorator


def supported_extensions() -> dict[str, LoaderSpec]:
    """Every registered format (``extension → LoaderSpec``)."""
    return dict(_EXTENSION_LOADERS)


def loader_for(path: str | Path) -> LoaderSpec | None:
    """The registered format of *path*, or ``None`` when spectHR cannot read it."""
    return _EXTENSION_LOADERS.get(Path(path).suffix.lower())


def readable_files(folder: str | Path) -> list[Path]:
    """The files directly in *folder* that spectHR can open, sorted by name.

    A companion file (``.nff``) is left out when the file it accompanies
    (``.evt`` with the same stem) is present.  Hidden files are skipped.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return []
    candidates = [p for p in folder.iterdir()
                  if p.is_file() and not p.name.startswith(".") and loader_for(p) is not None]
    stems_by_suffix: dict[str, set[str]] = {}
    for p in candidates:
        stems_by_suffix.setdefault(p.suffix.lower(), set()).add(p.stem.lower())
    out = []
    for p in candidates:
        partner = loader_for(p).companion_of
        if partner and p.stem.lower() in stems_by_suffix.get(partner, set()):
            continue
        out.append(p)
    return sorted(out, key=lambda p: p.name.lower())


def load(path: str | Path, **kwargs) -> "Session":
    """Load *path* using the registered loader for its extension."""
    path = Path(path)
    spec = loader_for(path)
    if spec is None:
        raise ValueError(f"No loader registered for '{path.suffix}'")
    return spec.func(path, **kwargs)

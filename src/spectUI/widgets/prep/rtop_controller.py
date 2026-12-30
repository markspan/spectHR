# Copyright (C) 2025 Mark Span <m.m.span@rug.nl>
# SPDX-License-Identifier: GPL-2.0-only
"""
A mutable editing facade over the immutable ``"hrv"`` :class:`Events` channel.

The R-peak *algorithms*, insert / move / delete / re-classify, and the
"jump to the next abnormal beat" queries, all live on
:class:`spectHR.session.Events` as functional methods that return a new
``Events``.  :class:`RTopController` adds the only thing the data model
should not own: the *editing-session* state.  It holds the current
``Events``, replaces it with the result of each edit, and commits that back
into ``session.events["hrv"]``.

Because :class:`~spectHR.session.Session` is a plain (non-frozen) dataclass,
that commit is seen immediately by every other holder of the same session,
the call-by-reference convenience V2 had from its mutable ``CardioSeries``,
without giving up array immutability in the analysis layer.

Edits (:meth:`~RTopController.add`, :meth:`~RTopController.move`,
:meth:`~RTopController.delete`) change the peaks and commit at once, leaving
the labels as they were: the prep widget gives instant feedback during a
drag and re-classifies on a background thread, publishing the new labels
through :attr:`~RTopController.labels`.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from spectHR.session import Events, Session


@dataclass(frozen=True)
class RTopView:
    """An immutable slice of R-peaks for one time window (for rendering).

    Attributes
    ----------
    times
        Peak times within the window, in seconds.
    labels
        Beat labels parallel to ``times``.
    ibi
        Inter-beat intervals parallel to ``times``; the entry for the last
        peak of the whole series is ``NaN``.
    """

    times: np.ndarray
    labels: np.ndarray
    ibi: np.ndarray


class RTopController:
    """Edit the ``"hrv"`` R-peaks of a live session, committing each change.

    Parameters
    ----------
    session
        The session to edit.  Must contain an ``events["hrv"]``
        :class:`Events`; a :class:`ValueError` is raised otherwise.
    """

    EVENTS_KEY = "hrv"

    def __init__(self, session: Session) -> None:
        hrv = session.events.get(self.EVENTS_KEY)
        if hrv is None:
            raise ValueError("Session has no 'hrv' Events channel to edit.")
        self._session = session
        self._events: Events = hrv

    # ------------------------------------------------------------------
    # Read access (delegated to the current Events)
    # ------------------------------------------------------------------

    @property
    def events(self) -> Events:
        """The current (uncommitted-edit-free) :class:`Events`."""
        return self._events

    @property
    def times(self) -> np.ndarray:
        """Peak times in seconds, ascending.  Read-only."""
        return self._events.times

    @property
    def labels(self) -> np.ndarray:
        """Beat labels parallel to :attr:`times`.

        Assigning a new array of the same length commits immediately, so the
        background classifier can publish its result with one assignment.
        """
        return self._events.labels

    @labels.setter
    def labels(self, value: np.ndarray) -> None:
        value = np.asarray(value, dtype=object)
        if value.shape[0] != self._events.times.shape[0]:
            raise ValueError(
                f"label array length {value.shape[0]} does not match "
                f"{self._events.times.shape[0]} peaks"
            )
        self._events = self._events.with_labels(value)
        self._commit()

    @property
    def ibi(self) -> np.ndarray:
        """Inter-beat intervals (last entry ``NaN``), from :attr:`Events.ibi`."""
        return self._events.ibi

    @property
    def count(self) -> int:
        """Number of R-peaks currently held."""
        return int(self._events.times.size)

    def window_view(self, x_min: float, x_max: float) -> RTopView:
        """Return an :class:`RTopView` of peaks within ``[x_min, x_max]``."""
        times = self._events.times
        mask = (times >= x_min) & (times <= x_max)
        return RTopView(
            times=times[mask],
            labels=self._events.labels[mask],
            ibi=self._events.ibi[mask],
        )

    # ------------------------------------------------------------------
    # Navigation queries (delegated)
    # ------------------------------------------------------------------

    def next_non_normal(self, after: float) -> float | None:
        """Time of the first abnormal beat strictly after *after*, or ``None``."""
        return self._events.next_abnormal(after)

    def prev_non_normal(self, before: float) -> float | None:
        """Time of the last abnormal beat strictly before *before*, or ``None``."""
        return self._events.prev_abnormal(before)

    # ------------------------------------------------------------------
    # Edits (labels unchanged; the caller re-classifies)
    # ------------------------------------------------------------------

    def move(self, old_t: float, new_t: float) -> None:
        """Move the peak nearest *old_t* to *new_t*, keeping its label."""
        self._events = self._events.moved(old_t, new_t)
        self._commit()

    def add(self, t: float, label: str = "N") -> None:
        """Insert a peak at time *t* with *label*."""
        self._events = self._events.added(t, label)
        self._commit()

    def delete(self, t: float) -> None:
        """Delete the peak nearest *t*."""
        self._events = self._events.removed(t)
        self._commit()

    # ------------------------------------------------------------------
    # Commit
    # ------------------------------------------------------------------

    def _commit(self) -> None:
        """Publish the current ``Events`` into ``session.events["hrv"]``."""
        self._session.events[self.EVENTS_KEY] = self._events

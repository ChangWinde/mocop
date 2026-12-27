"""Batch transactions, loss accounting, and commit-bound incident criteria."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

from .persistence_criteria import CriteriaCache, prepare_incident_write
from .persistence_gpu import filter_gpu_points
from .persistence_records import (
    _GpuTelemetryWrite,
    _IncidentStateWrite,
    _IncidentWrite,
    _Write,
)
from .persistence_space import is_size_error

if TYPE_CHECKING:
    from .persistence import SqliteTelemetryPersistence


def commit_batch(
    self: SqliteTelemetryPersistence,
    connection: sqlite3.Connection,
    writes: tuple[_Write, ...],
) -> bool:
    # Without companion metadata, incident and GPU writes cannot be stored, and
    # without rollups neither can GPU samples; reject only those writes so the
    # host history queued beside them in the same batch is still committed.
    pending = [item for item in writes if _writable(self, item)]
    pruned = False
    isolate_constraints = False
    error = None
    while True:
        writing: int | None = None
        try:
            criteria_cache = self._incident_criteria.copy()
            written_records = 0
            dropped_writes = 0
            with connection:
                if isolate_constraints:
                    # Releasing a savepoint must not commit a prefix of the batch.
                    connection.execute("BEGIN")
                cutoff = None
                if any(
                    isinstance(item, _GpuTelemetryWrite) and item.points
                    for item in pending
                ):
                    cutoff = self._gpu_boundary(connection, self._now())
                for index, item in enumerate(pending):
                    expired = False
                    if isinstance(item, _GpuTelemetryWrite) and cutoff is not None:
                        retained = filter_gpu_points(item.points, cutoff)
                        expired = retained != item.points
                        item = _GpuTelemetryWrite(
                            item.host, retained, item.process_events
                        )
                    writing = index
                    count, criteria_cache = _write_item(
                        self, connection, item, criteria_cache, isolate_constraints
                    )
                    writing = None  # A commit failure cannot identify a bad item.
                    written_records += count or 0
                    dropped_writes += expired or count is None
        except sqlite3.Error as exc:
            if writing is not None:
                constraint = isinstance(exc, sqlite3.IntegrityError)
                full = not constraint and is_size_error(exc)
                if full and not pruned:
                    pruned = True
                    if self._prune_batch(connection):
                        continue
                elif full or constraint:
                    # SQLite can roll back the entire transaction on SQLITE_FULL.
                    # Replay the remaining items in order from the committed cache.
                    del pending[writing]
                    isolate_constraints = isolate_constraints or constraint
                    error = "history database write failed"
                    continue
            with self._status_lock:
                self._dropped_writes += len(writes)
                self._last_error = "history database write failed"
            return False
        self._incident_criteria = criteria_cache
        rejected = len(writes) - len(pending)
        with self._status_lock:
            self._written_records += written_records
            self._dropped_writes += dropped_writes + rejected
            if dropped_writes and not error:
                error = "history write outside retention window"
            self._last_error = self._standing_error() or error
        return not rejected


def _write_item(
    self: SqliteTelemetryPersistence,
    connection: sqlite3.Connection,
    item: _Write,
    cache: CriteriaCache,
    isolate: bool,
) -> tuple[int | None, CriteriaCache]:
    """After the first violation, undo further bad items inside the replay."""
    staged = cache
    if isolate:
        connection.execute("SAVEPOINT history_item")
        if isinstance(item, _IncidentWrite | _IncidentStateWrite):
            staged = cache.copy()
    try:
        item = prepare_incident_write(connection, item, staged)
        count: int | None = self._write(connection, item, self._busy_pct)
    except sqlite3.IntegrityError:
        if not isolate or not connection.in_transaction:
            raise
        connection.execute("ROLLBACK TO history_item")
        staged = cache
        count = None
    if isolate:
        connection.execute("RELEASE history_item")
    return count, staged


def _writable(self: SqliteTelemetryPersistence, item: _Write) -> bool:
    companion = isinstance(
        item, _GpuTelemetryWrite | _IncidentWrite | _IncidentStateWrite
    )
    if companion and not self._companions_enabled:
        return False
    return not (
        isinstance(item, _GpuTelemetryWrite)
        and item.points
        and not self._rollups_enabled
    )

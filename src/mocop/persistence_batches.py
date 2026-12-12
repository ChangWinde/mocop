"""Batch transactions, loss accounting, and commit-bound incident criteria."""

from __future__ import annotations

import sqlite3
from datetime import timedelta, timezone
from typing import TYPE_CHECKING

from .models import utc_iso
from .persistence_criteria import prepare_incident_write
from .persistence_gpu import filter_gpu_points, gpu_cutoff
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
    from .persistence import datetime

    # Without companion metadata, incident and GPU writes cannot be stored, and
    # without rollups neither can GPU samples; reject only those writes so the
    # host history queued beside them in the same batch is still committed.
    rejected = sum(1 for item in writes if not _writable(self, item))
    writes = tuple(item for item in writes if _writable(self, item))
    pruned = False
    while True:
        try:
            criteria_cache = self._incident_criteria.copy()
            written_records = 0
            dropped_writes = 0
            with connection:
                cutoff = None
                if any(
                    isinstance(item, _GpuTelemetryWrite) and item.points
                    for item in writes
                ):
                    now = datetime.now(timezone.utc) - timedelta(
                        hours=self._config.retention_hours
                    )
                    cutoff = gpu_cutoff(
                        connection,
                        utc_iso(now),
                    )
                for item in writes:
                    if isinstance(item, _GpuTelemetryWrite) and cutoff is not None:
                        retained = filter_gpu_points(item.points, cutoff)
                        dropped_writes += retained != item.points
                        item = _GpuTelemetryWrite(
                            item.host, retained, item.process_events
                        )
                    item = prepare_incident_write(connection, item, criteria_cache)
                    written_records += self._write(
                        connection,
                        item,
                        self._busy_pct,
                    )
        except sqlite3.Error as exc:
            if not pruned and is_size_error(exc):
                # Expired records may free enough space; retry this batch
                # once after pruning instead of dropping it outright.
                pruned = True
                if self._prune_batch(connection):
                    continue
            with self._status_lock:
                self._dropped_writes += len(writes) + rejected
                self._last_error = "history database write failed"
            return False
        self._incident_criteria = criteria_cache
        with self._status_lock:
            self._written_records += written_records
            self._dropped_writes += dropped_writes + rejected
            # Writes are rejected only while degraded; that reason outlasts
            # any one batch, and a retention drop is this batch's own news.
            self._last_error = (
                "history write outside retention window"
                if dropped_writes and not rejected
                else self._degraded
            )
        return not rejected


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

"""Exceptional moves of the durable GPU cutoff: legacy bootstrap and clock jumps."""

from __future__ import annotations

import logging
import sqlite3

from .persistence_gpu import gpu_cutoff, prune_gpu
from .persistence_schema import GPU_RETENTION_STATEMENT


def companion_tables(connection: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
            "('incident_criteria', 'gpu_retention', 'gpu_rollup_busy', 'gpu_retired_memory')"
        )
    }


def bootstrap_gpu_retention(
    connection: sqlite3.Connection, cutoff: str, max_bytes: int
) -> None:
    """Keep the watermark and deletion atomic, including deferred metadata.

    Startup has not applied max_page_count yet: expiry can free pages needed by
    the one companion root. If the retained data plus that root does not fit,
    roll back this unit and retain the raw rows. The backend rejects GPU writes
    until all companions fit, so a deferred upgrade cannot admit a replay.
    """
    connection.execute("SAVEPOINT gpu_retention_bootstrap")
    try:
        connection.execute(GPU_RETENTION_STATEMENT)
        boundary = gpu_cutoff(connection, cutoff)
        tables = companion_tables(connection)
        if "gpu_retired_memory" in tables:
            prune_gpu(connection, boundary, busy_metadata="gpu_rollup_busy" in tables)
        else:
            connection.execute(
                "DELETE FROM gpu_history WHERE observed_at < ?", (boundary,)
            )
        pages = connection.execute("PRAGMA page_count").fetchone()[0]
        free = connection.execute("PRAGMA freelist_count").fetchone()[0]
        size = connection.execute("PRAGMA page_size").fetchone()[0]
        if pages - free > max(1, max_bytes // size):
            connection.execute("ROLLBACK TO gpu_retention_bootstrap")
    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK TO gpu_retention_bootstrap")
            connection.execute("RELEASE gpu_retention_bootstrap")
        raise
    else:
        connection.execute("RELEASE gpu_retention_bootstrap")


def advance_gpu_cutoff(connection: sqlite3.Connection, floor: str, now: str) -> str:
    """Advance the durable cutoff to ``floor``, or return one ahead of ``now``.

    A forward clock jump leaves the cutoff in the future once the clock is
    corrected. The archive names every hour a raw sample expired from, so the
    samples recorded after the last such hour still have their raw rows: one
    that repeats replaces its row instead of counting twice, and the cutoff can
    return there. After a clock that was set back, the expired hours reach the
    cutoff and it stays.
    """
    cutoff = gpu_cutoff(connection, floor)
    if cutoff <= now:
        return cutoff
    expired, expired_until = connection.execute(
        "SELECT max(hour), strftime('%Y-%m-%dT%H:00:00Z', max(hour), '+1 hour') "
        "FROM gpu_retired_memory WHERE hour < ?",
        (cutoff,),
    ).fetchone()
    # An hour that does not parse proves nothing: keep the cutoff.
    released = floor if expired is None else max(floor, expired_until or cutoff)
    if released >= cutoff:
        return cutoff
    connection.execute("UPDATE gpu_retention SET cutoff = ?", (released,))
    logging.getLogger(__name__).warning(
        "GPU retention cutoff was ahead of the clock; moved from %s to %s",
        cutoff,
        released,
    )
    return released

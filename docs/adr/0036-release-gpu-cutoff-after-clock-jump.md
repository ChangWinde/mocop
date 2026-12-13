# ADR-0036: Release a GPU cutoff that a clock jump left in the future

Status: Accepted

Date: 2026-12-13

## Context

[ADR-0031](0031-compatible-persistence-metadata.md) keeps the furthest
raw-retention cutoff so that a clock rollback cannot admit an expired sample into
a rollup again. The cutoff only moved forward. After the clock jumped forward by
more than `retention_hours` and was corrected, the cutoff lay in the future and
every GPU sample was refused until the clock reached it, also after a restart.
The status reported the pause, and an operator had to delete the cutoff.

## Decision

When the cutoff is ahead of the clock, move it back to the end of the last hour
in `gpu_retired_memory` before it, but never below `now - retention_hours`. That
archive receives a row for every hour whose raw samples expire, in the
transaction that deletes them, and keeps it as long as the hourly rollup. Samples
recorded after that hour therefore still have their raw rows, and a repeated
timestamp replaces its row and contribution. Apply the rule wherever the cutoff
is read for pruning or admission, in the same transaction, and log each move.

The same rule covers both directions without guessing which one happened. After a
corrected forward jump the last expired hour is the one in which the jump began.
After a clock that was set back, the expired hours reach the cutoff and it stays.

## Alternatives

- Clamping the cutoff to `now - retention_hours` at startup counts samples twice
  after a clock rollback, in 6,853 of 8,000 random clock sequences; the chosen
  rule did so in none.
- Resetting only when the cutoff is more than a fixed number of hours ahead has
  the same fault after a large rollback and needs a threshold to choose.
- Using `gpu_hourly` as the evidence misses legacy raw samples that expired
  before the rollups existed.
- Keeping the manual reset alone leaves GPU history paused until someone reads
  the status.

## Impact

No schema or configuration change. GPU history resumes at most one hour after the
corrected time. A clock that ran ahead for longer than `retention_hours` expired
samples between now and the cutoff, so the pause and the
[manual reset](../OPERATIONS.md#history-continuity-and-durability) remain for it.

# ADR-0038 Isolate rejected history writes

Status: Proposed

Date: 2026-12-27

## Decision

Keep one transaction for the history writes that SQLite can store. If a
statement violates a constraint, roll back the transaction and retry without
that queue item. During this retry, put each item inside a savepoint. A
further constraint violation can then undo that item alone while the
transaction remains open. Discard its tentative incident criteria as well.

On a full database, first prune expired rows and retry once. If a write
still hits the limit, SQLite can undo the entire transaction. Remove the
failing item and retry the survivors in queue order.

Only a failure during an individual write identifies an item to remove.
A failed commit, failed recovery prune or unrelated database error still
fails the batch. Count each lost queue item once. Rebuild the incident
criterion cache from committed state on every attempt, as required by
[ADR-0032](0032-incident-criteria-and-expiry-order.md).

## Context

The writer batches independent requests in queue order. A single oversized
process update can therefore roll back a host record and a graphics sample
that fit together. One request can itself span several tables. Its raw
samples and hourly contributions must commit together.

## Alternatives

- Ignoring a statement error can leave earlier rows of a failed item in the
  transaction. A full database can also roll back the entire transaction,
  including its savepoints.
- Committing items separately after an error makes a prefix durable even if
  a later database error should roll back the batch.
- Replaying the entire prefix for each constraint violation makes a batch
  with many malformed records expensive. Savepoints limit that cost to
  the recovery path.

## Impact

A healthy batch still takes one transaction with no savepoints. Each full
retry after the recovery prune removes one item from a batch of at most
128 entries. Repeated size failures can therefore repeat earlier writes.
Only a successful commit publishes their counts and cache changes.
The database schema and queue format stay the same.

# Performance source-transaction pipeline (Steps 4-5)

Status: implemented at the time of writing; see commit history for the exact SHA.

## Record responsibilities

| Record | Responsibility | Nature |
|--------|----------------|--------|
| `Performance Measurement Run` | One measurement request and its execution: source identity/revision, event type, trigger, status, lease, counters, target outcomes | Unified operational record (outbox + execution) |
| `Performance Target Progress Event` | Credit, Reversal or Incomplete evidence for one target/source row | Immutable measurement ledger |
| `Performance Achievement` | Target-level result, attainment, measurement status, coverage | Rebuildable projection |
| `Performance Achievement Snapshot` | Frozen reviewed/approved result | Historical governance (Milestone B) |

`Performance Source Event` is retired as a runtime record: its delivery state
was folded into the run, and the legacy DocType stays read-only for one release.
Never merge the ledger into the run or the projection into the ledger.

## Source transaction flow

1. The document hook (`sales_commission_management/sales_commission_management/hooks.py`)
   runs inside the source document transaction.
2. `performance_refresh._ensure_pending_measurement_run` inserts one
   `Performance Measurement Run` keyed by the canonical identity
   (source identity + event type + revision). The insert commits or rolls back
   with the source document.
3. After commit, `dispatch_measurement_run` pushes the run name to the long
   queue. The queue is a courier; losing it loses nothing.
4. `process_measurement_run` claims the run atomically (conditional lease),
   routes it to the source adapter, and records the outcome. One Delivery Note
   run is shared by every linked invoice it fans out to.
5. `recover_stalled_measurement_runs` (scheduler, every 4 minutes) re-dispatches
   Pending runs, releases expired Running leases, and fails runs whose source
   no longer exists or that exhausted their attempts.

## Ledger semantics

- A contribution is identified by `logical_key` (target, version, config hash,
  owner, source row, metric, basis) and revised by `event_key`.
- A Credit becomes inactive when a Reversal references it. Aggregation counts
  only active contributions; reversals are audit history and are never summed
  twice.
- Incomplete evidence is recorded per source row with no monetary amount. It is
  never converted to zero and never silently dropped.
- `effective_at` is business time; `recorded_at` is knowledge time. Aggregation
  can reconstruct the ledger as it was known at a cutoff.
- Out-of-order workers cannot overwrite newer source revisions, and duplicate
  inserts are treated as success only after identity verification.

## Scope modes

- `Incremental`: one changed source document. Requires `source_doctype` and
  `source_name`; validated by `MeasurementRequest`.
- `Full`: whole target period. Used for approval backfill, manual rebuild and
  scheduled reconciliation.

Incremental processing keeps an established result current. It cannot prove
whole-period coverage by itself, so an Achievement becomes `Complete` only
while a coverage proof from a full operation is established.

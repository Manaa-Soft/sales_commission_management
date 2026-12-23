# Performance source-transaction pipeline (Steps 4-5)

Status: implemented at the time of writing; see commit history for the exact SHA.

## Record responsibilities

| Record | Responsibility | Nature |
|--------|----------------|--------|
| `Performance Source Event` | A source transaction changed and needs processing | Integration outbox; operational delivery state |
| `Performance Measurement Run` | One processing attempt: trigger, scope, counters, lease, errors | Audit of an attempt |
| `Performance Target Progress Event` | Credit, Reversal or Incomplete evidence for one target/source row | Immutable measurement ledger |
| `Performance Achievement` | Target-level result, attainment, measurement status, coverage | Rebuildable projection |

Never merge these: the outbox is not the ledger, the ledger is not the projection,
and the run is not any of them.

## Source transaction flow

1. The document hook (`sales_commission_management/sales_commission_management/hooks.py`)
   runs inside the source document transaction.
2. `source_events.capture_source_event` inserts a `Performance Source Event`
   keyed by source identity + event type + source revision. The insert commits
   or rolls back with the source document.
3. After commit, `source_events.dispatch_source_event` pushes the event name to
   the long queue. The queue is a courier; losing it loses nothing.
4. `source_events.process_source_event` claims the event with a conditional
   update (only one worker wins), routes it to the source adapter, and records
   `Processed`, `Retry`, `Failed` or `Unsupported`.
5. `performance_refresh.refresh_for_invoice` claims exactly one measurement run
   per source event, measures only the changed invoice, and always finishes the
   run (`Completed`, `Partial` or `Failed`).
6. The scheduler (`recover_pending_source_events`,
   `recover_stalled_measurement_runs`) recovers lost dispatches, abandoned
   claims and expired worker leases.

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

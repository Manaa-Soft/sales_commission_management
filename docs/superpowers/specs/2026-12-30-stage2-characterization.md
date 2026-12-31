# Stage 2 Characterization — Commission Target Progress Ledger

**Date:** 2026-12-31
**Status:** Draft
**Source:** `docs/architecture.md` § "Target progress ledger (Stage 2)", `performance_target.py`, `target_progress.py`, `performance_ledger.py`

## Overview

Stage 2 introduces immutable, append-only progress ledgers for target KPI measurement:

- **Commission Target Progress Event** — KPI movements (invoice credit, collection allocation, reversals).
- **Commission Collection Allocation Event** — collection allocation evidence.

## Writers

| Writer | Location | Trigger |
|---|---|---|
| `create_invoice_target_progress_events` | `target_progress.py` | Sales Invoice / POS Invoice on_submit |
| `reverse_invoice_target_progress_events` | `target_progress.py` | Sales Invoice / POS Invoice on_cancel |
| `Performance Measurement Run` | `performance_refresh.py` | Background worker after commit |
| `record_target_measurement` | `performance_ledger.py` | Called by refresh service |

## Readers

- `target_performance` — aggregates progress events or Commission Entries based on cutover.
- `target_reconciliation` report — compares legacy vs Performance targets.
- `performance_achievement_service` — rebuilds Achievement from events.

## Idempotency keys

- `event_key` (SHA-256 of canonical JSON including logical_key, event_type, evidence_hash, reverses_event, etc.)
- `logical_key` — deterministic identity of the measurement contribution.
- `source_snapshot_hash` / `cost_evidence_hash` — evidence integrity.

## Aggregation modes

- `legacy` (default): Commission Entry aggregation.
- `event`: Performance Target Progress Event aggregation (diagnostics/controlled evaluation).
- `hybrid`: not implemented.

## Fail-closed paths

- Missing snapshot → no credit events generated.
- Unresolved cost → incomplete status, not counted as contribution.
- Currency mismatch → fail closed (no conversion).
- Missing posting date → `Unknown` coverage, not counted.
- Event-write failure → run marked incomplete (after P1 fix).

## Event types

- `Credit` — positive contribution.
- `Reversal` — linked reversal (references original via `reverses_event`).
- `Adjustment` — manual adjustment.

## Immutability

- Events are never modified or deleted.
- Reversals are append-only, referencing the original.
- Supersession creates a new revision; old remains immutable.

## Compatibility

- Legacy `Commission Target` reads the same ledger through an adapter.
- `target_progress_cutover_date` removed (ADR-0009); legacy aggregation is default.
- Performance Target uses separate `Performance Target Progress Event` ledger.
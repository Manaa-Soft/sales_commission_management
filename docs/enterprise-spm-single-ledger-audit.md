# Single-Ledger Compatibility Audit

Stage 5 to Stage 6 boundary. Read-only analysis at commit `55d86f1`. It decides whether the existing target progress ledger can represent the new Performance Target domain, or whether a second ledger would be needed (ADR-0002 and ADR-0003 prefer reuse, and forbid a second ledger without a documented reason).

## What exists

| Ledger | DocType | Role |
|---|---|---|
| Target progress | `Commission Target Progress Event` | Append-only per-target KPI movements (invoice credit, return and cancellation reversals, collection credit, corrections) |
| Collection allocation | `Commission Collection Allocation Event` | Append-only customer collection/allocation movements that drive Collected Net Sales progress |
| Achievement projection | `Commission Target Achievement` (+ Detail) | Aggregated result snapshot per beneficiary and period |

The new contract (ADR-0003, plan section 7.6) adds `Performance Achievement` as the new projection; the question here is only the **event ledger**.

## Contract checklist

The plan's Phase 6 Step 1 asks whether the existing ledger can represent each item. Status values: **Represented** (an existing field carries it), **Extend** (an additive field is needed), **N/A**.

| Contract requirement | Existing evidence | Status | Proposed field |
|---|---|---|---|
| Performance Target ID | `commission_target_row_id` points at the legacy child row | **Extend** | `performance_target` (Link Performance Target) |
| Performance Plan Version | `plan_version` (Link Commission Plan Version) | **Extend** | `performance_plan_version` (Link Performance Plan Version) |
| Owner type / owner | `beneficiary_type` (Sales Person/Sales Partner), `sales_person`, `sales_partner` | **Extend** | `owner_type` (Data), `owner` (Dynamic Link) - keep the legacy fields |
| Period | `target_period_type`, `target_fiscal_year`, `target_monthly_distribution`, `posting_date` | **Extend** | `period_from`, `period_to` (Date) |
| Measurement basis | none | **Extend** | `measurement_basis` (Select, the performance engine's seven bases) |
| Frozen transaction dimensions | `attribution_snapshot` (Code JSON), `target_scope_type`, `target_item_group`, `target_item_code` | **Extend** | `transaction_dimensions` (Code JSON) for the v8 dimension block (region, customer group, channel, seats) |
| Currency / UOM | `source_currency`, `company_currency`, `target_currency`, `source_uom`, `target_uom`, with amounts per currency | **Represented** | - |
| Source event identity | `event_key`, `source_event_key`, `source_doctype`, `source_document`, `source_row`, `source_payment_entry`, `source_payment_reference`, `source_collection_allocation_event` | **Represented** | - |
| Reversals and partial reversals | `is_reversal`, `reverses_event`, `event_type` (Return Reversal, Cancellation Reversal, Collection Reversal, Correction), correction chain | **Represented** | - |
| Collected-sales allocation deltas | `Commission Collection Allocation Event` (`allocation_delta`, `collection_ratio_delta`, currency fields) plus progress rows linking it | **Represented** | - |
| Migration / legacy target references | `commission_plan`, `commission_target_row_id` | **Represented** | - |
| Idempotent identity | `event_key` unique, immutable payload comparison, DB uniqueness | **Represented** | - |

## Decision

**Reuse the existing target progress ledger. Do not create a second one.**

It represents every identity, currency, reversal and allocation concern already, and it has the append-only, idempotent, database-unique contract the new domain needs. Six additive fields (plus two owner fields) extend it to the Performance Target domain:

1. `performance_target` (Link Performance Target)
2. `performance_plan_version` (Link Performance Plan Version)
3. `owner_type` (Data) and `owner` (Dynamic Link)
4. `measurement_basis` (Select)
5. `period_from`, `period_to` (Date)
6. `transaction_dimensions` (Code JSON)

The legacy fields stay. Legacy rows keep `performance_target` empty and continue to be interpreted exactly as before (the frozen plan version is the compatibility path).

## What must not change

- Existing `event_key` values and the identity inputs of legacy events.
- The single event writer: invoice, payment and repair paths call the same service. A new adapter must not write progress rows directly.
- Legacy and new measurement must never run for the same source target at the same time (one active path per target, recorded by a migration id).
- The target progress cutover behavior and the target progress event immutability.

## Risks

| Risk | Mitigation |
|---|---|
| A new field changes the immutable-payload comparison of old events | The comparison only inspects keys present in the payload; new fields are compared only for new events |
| Two writers after the adapter arrives | One service entry point, and a test that the adapter does not write |
| Backfilled legacy rows gain a fabricated plan version | Never backfill `performance_plan_version`; leave it empty and keep the frozen-path fallback |
| Performance Achievement and Commission Target Achievement disagree | The adapter phase defines which projection is authoritative per target; the audit recommends the new projection for new targets only |

## Tests required before the adapter

- A legacy event with the new columns empty still loads and aggregates identically.
- A new-style event written through the adapter carries the Performance Target, version, owner, basis, period and dimensions.
- The same source target cannot produce both a legacy and a new-style progress row.
- Replaying an invoice produces no duplicate rows (identity).
- The collection allocation path keeps its existing events.

## Open decisions

- Which projection is authoritative for a target while both exist (`Commission Target Achievement` or `Performance Achievement`). Recommended: new targets use the new projection, legacy targets keep the old one until migrated.
- Whether `owner_type`/`owner` replace the legacy beneficiary fields for new rows or are written alongside them. Recommended: alongside, for one release.

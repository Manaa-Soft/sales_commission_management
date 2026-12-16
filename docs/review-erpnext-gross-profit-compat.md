# Code Review: ERPNext-Compatible Gross Profit Cost Resolution

## Summary

The commission app resolves Gross Profit COGS with an ERPNext-compatible,
fail-closed chain. The resolver is row-specific and returns a structured
result (Resolved/Unresolved/Error, amount, source, reason, inputs). It never
invents cost: unresolved/ambiguous cases remain unresolved so commission is
blocked rather than overstated.

## Files

- `sales_commission_management/sales_commission_management/target_performance.py`
  - `resolve_posted_cost_result` / `_resolve_posted_cost` (numeric wrapper)
  - SLE parity: `_resolve_outgoing_sle_cost` (posting_datetime desc, creation desc, setdefault first match)
  - request-scoped SLE stream cache: `_get_sle_stream` (`frappe.local._scm_sle_stream_cache`)
  - helpers: `_posting_datetime_for_item`, `_stock_qty_for_item`, `_erpnext_incoming_rate` (adapter), `_historical_valuation_cost`, `_last_purchase_rate`, `_resolve_non_stock_cost`
- `sales_commission_management/sales_commission_management/doctype/commission_entry/commission_entry.py`
  - `_resolve_posted_cost` / `_resolve_posted_cost_result` wrappers
  - `_resolve_cost_for_item`, `_normalize_cost_snapshot`, frozen snapshot schema v5 handling
  - `_calculate_basis` uses structured cost result and frozen snapshot contract

## Product policy (explicit, fail-closed defaults)

- `DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED = True`: drop-ship cost unresolved/ambiguous => Unresolved (no ERPNext fallback guess). Rationale: commission must not guess COGS.
- `NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED = True`: explicit zero purchase rate found for non-stock item => Unresolved (not treated as free cost). Rationale: avoids overstating GP for commission.
- Non-stock missing purchase rate => Unresolved.
- Bundle component unresolved/missing identity/missing qty => Unresolved.

These are product-policy decisions, not ERPNext-parity bugs. Changing them requires finance/product approval and regression proof.

## Cost Resolution Priority

1. **Drop-ship** (`delivered_by_supplier`): PI buying rate via PO->PI link (ERPNext parity), then PO rate fallback when supplier not invoiced. **Unresolved => fail closed** (policy constant).
2. **Product bundle packed-item components**: resolve each packed component cost (SLE/valuation path) and sum.
   - Supports SI packed_items (update_stock bundle row).
   - Supports DN-delivered bundle packed items by `dn_detail` match.
   - Supports DN delivery discovery by `si_detail` (against_sales_invoice + SI row name) when direct dn_detail link is missing (ERPNext `load_bundle_deliveries` parity). SO-linked-only DN rows without `si_detail` are **not** component-expanded (ERPNext does not map them in bundle_deliveries); resolver fails closed when no supported mapping/SI packed items exist.
   - Uses delivered billed share per ERPNext path: direct dn_detail => `row stock_qty / delivered DN item stock_qty`; si_detail-linked deliveries => share 1 per matching delivery (summed).
   - Carries `serial_and_batch_bundle`, `serial_no`, `batch_no` into component resolution.
   - Any component ambiguity/missing => fail closed.
3. **Non-stock item** (ERPNext parity path): last purchase rate (`base_net_rate/conversion_factor`, stock-UOM qty) when Project or Cost Center is set and posting_date is known. Missing rate => unresolved. Explicit zero purchase rate => unresolved by policy.
4. **Sales Invoice with DN detail**: exact DN SLE row; if SLE not found (no row) try SI-linked DN aggregate (`si_detail`) using `incoming_rate*row_qty`; if SLE row exists but is unvalued/falsy-previous-value-without-valuation, do not guess via aggregate, continue to valuation fallback.
5. **Sales Invoice without DN link**: when `update_stock` is set try SI SLE; when not update_stock or SLE not found, try SI-linked DN aggregate (`si_detail`), then SO/DN aggregate (`sales_order+so_detail`), then historical valuation.
6. **POS Invoice**: exact POS SLE row, then historical valuation.
7. **Historical valuation fallback**: `erpnext.stock.utils._get_incoming_rate` adapter (v15/v16 signature-tolerant, `allow_zero_valuation=True`). Missing valuation => unresolved; adapter/runtime error => Error (fail closed).

## Returns / Credit Notes

- Signed row quantity is preserved (`row_qty` passed through; SLE previous-value delta multiplied by signed row qty). This keeps return/credit-note COGS sign-correct (negative COGS reduces/reverses gross profit).
- Requires real bench validation for SI return, POS return, and DN-linked return cases.

## Schema v5 Migration Note (read-compat)

- Commission attribution snapshot schema_version 5 is written for new frozen snapshots and includes `cost_snapshots`.
- Read compatibility: loader accepts schema versions 2-5. Missing/legacy `cost_snapshots` are normalized to `{}` (not faked as resolved). Malformed/invalid frozen cost snapshots fail closed when required.
- No DB migration is required for existing snapshot rows; old snapshots remain readable. New fields are only inside JSON snapshot payload.
- Operational note: rows frozen before v5 do not contain per-row `cost_snapshots`; On Payment / frozen-cost-required flows must treat missing frozen cost as unresolved/missing snapshot per existing fail-closed rules.
- Backfill runbook: `docs/runbook-legacy-frozen-snapshot-backfill.md` (manual/approval-gated, no fake backfill).

## Code-level fixes applied in this workspace

- Added request-scoped SLE stream cache (`_get_sle_stream`) keyed by company/item/warehouse to reduce repeated SLE reads.
- Added DN delivery discovery for bundle rows by SI row `si_detail` + `against_sales_invoice` (and direct `dn_detail`) with per-delivery billed-share support for multiple DN rows. SO-linked-only DN rows without `si_detail` are intentionally not component-expanded (ERPNext v15/v16 parity; fail-closed when no supported mapping exists).
- Bundle component resolution now carries `serial_no`/`batch_no` and records delivery context in unresolved inputs.
- Made product-policy fail-closed decisions explicit as constants.
- Made `_posting_datetime_for_item` accept posting_date without posting_time (date-only evidence) while preserving voucher fallback.
- Added local deterministic unit test: `sales_commission_management/tests/test_cost_resolver_unit.py` (mocked frappe, runnable without bench).

## Remaining Bench-Only Validation (required, blocked in this workspace)

These are not provable from static code in this workspace (no Frappe/ERPNext v15/v16 bench):
1. Differential parity vs `erpnext-develop` GrossProfitGenerator for SLE selection (multi-SLE same voucher detail, same datetime/different creation, multi-warehouse, split rows, falsy previous stock value/no previous SLE).
2. DN aggregate parity edge cases (partial DN, multiple DNs, si_detail mapping, update_stock SI, no-DN-link SI).
3. Drop-ship real cases (PI partial, PO-only not invoiced, missing so_detail, zero stock_qty). Policy remains fail-closed on unresolved.
4. Bundle packed-item parity (DN-delivered bundle billed share, component warehouse/serial-batch, return bundle, multiple DN deliveries). Also verify SO-linked-only bundle delivery behavior per target ERPNext version (v15/v16 do not map it; current develop does) and confirm fail-closed/result policy.
5. Non-stock stock-UOM/qty and zero-rate business confirmation against ERPNext bench behavior.
6. `_get_incoming_rate` v15/v16 signature/runtime probe on real bench.
7. Returns/credit-note-specific differential cases (SI return, POS return, DN-linked return).
8. On Payment frozen-cost-after-valuation-change/repost runtime proof (v15/v16).

## Ops/test gaps

- Legacy frozen-snapshot backfill/migration runbook: finalized at `docs/runbook-legacy-frozen-snapshot-backfill.md` (manual, approval-gated; no fake backfill).
- Full deterministic Frappe-bench regression suite: **not run** in this workspace (no bench). Local mocked unit tests were added and pass; bench execution is still required.

# Code Review: ERPNext-Compatible Gross Profit Cost Resolution

## Summary

The commission app resolves Gross Profit COGS with an ERPNext-compatible,
fail-closed chain. The resolver is row-specific and returns a structured
result (Resolved/Unresolved/Error, amount, source, reason, inputs). It never
invents cost: unresolved/ambiguous cases remain unresolved so commission is
blocked rather than overstated.

## Files

- sales_commission_management/sales_commission_management/target_performance.py
  - esolve_posted_cost_result / _resolve_posted_cost (numeric wrapper)
  - SLE parity: _resolve_outgoing_sle_cost (posting_datetime desc, creation desc, setdefault first match)
  - helpers: _posting_datetime_for_item, _stock_qty_for_item, _erpnext_incoming_rate (adapter), _historical_valuation_cost, _last_purchase_rate, _resolve_non_stock_cost
- sales_commission_management/sales_commission_management/doctype/commission_entry/commission_entry.py
  - _resolve_posted_cost / _resolve_posted_cost_result wrappers
  - _calculate_basis uses structured cost result and frozen snapshot contract

## Cost Resolution Priority

1. Drop-ship (delivered_by_supplier): PI buying rate via PO->PI link (ERPNext parity), then PO rate fallback when supplier not invoiced. **Unresolved => fail closed** (commission must not guess). Product policy: keep fail-closed for unresolved drop-ship.
2. Product bundle packed-item components: resolve each packed component cost (SLE/valuation path) and sum. Uses packed item 	otal_qty/qty and DN billed-share when DN detail exists. Any component ambiguity/missing => fail closed.
3. Non-stock item (ERPNext parity path): last purchase rate (base_net_rate/conversion_factor, stock-UOM qty) when Project or Cost Center is set and posting_date is known. Missing rate => unresolved. **Explicit zero purchase rate => unresolved** (safer than ERPNext's zero-cost = full GP).
4. Sales Invoice with DN detail: exact DN SLE row; if SLE not found (no row) try SI-linked DN aggregate (si_detail) using incoming_rate*row_qty; if SLE row exists but is unvalued/falsy-previous-value-without-valuation, do not guess via aggregate, continue to valuation fallback.
5. Sales Invoice without DN link: when update_stock is set try SI SLE; when not update_stock or SLE not found, try SI-linked DN aggregate (si_detail), then SO/DN aggregate (sales_order+so_detail), then historical valuation.
6. POS Invoice: exact POS SLE row, then historical valuation.
7. Historical valuation fallback: erpnext.stock.utils._get_incoming_rate adapter (v15/v16 signature-tolerant, allow_zero_valuation=True). Missing valuation => unresolved; adapter/runtime error => Error (fail closed).

## Returns / Credit Notes

- Signed row quantity is preserved (ow_qty passed through; SLE previous-value delta multiplied by signed row qty). This keeps return/credit-note COGS sign-correct (negative COGS reduces/reverses gross profit).
- Requires real bench validation for SI return, POS return, and DN-linked return cases.

## Schema v5 Migration Note (read-compat)

- Commission attribution snapshot schema_version 5 is written for new frozen snapshots and includes cost_snapshots.
- Read compatibility: loader accepts schema versions 2-5. Missing/legacy cost_snapshots are normalized to {} (not faked as resolved). Malformed/invalid frozen cost snapshots fail closed when required.
- No DB migration is required for existing snapshot rows; old snapshots remain readable. New fields are only inside JSON snapshot payload.
- Operational note: rows frozen before v5 do not contain per-row cost_snapshots; On Payment / frozen-cost-required flows must treat missing frozen cost as unresolved/missing snapshot per existing fail-closed rules.

## Security / Correctness Notes (frappe-code-review)

- No SQL string concatenation; uses rappe.qb / parameterized rappe.db.* APIs.
- No commits/rollbacks in resolver.
- External ERPNext private API (_get_incoming_rate) is wrapped and classified (import/signature/runtime/unavailable).
- Exceptions are logged with rappe.log_error; resolver returns Error/Unresolved (fail closed).
- Zero buying/valuation rates: legitimate zero valuation is accepted for valuation fallback (llow_zero_valuation=True) matching ERPNext; explicit zero non-stock purchase rate is treated as unresolved to avoid overstating GP for commission.

## Remaining Bench-Only Validation (required)

These are not provable from static code in this workspace:
1. Differential parity vs erpnext-develop GrossProfitGenerator for SLE selection (multi-SLE same voucher detail, same datetime/different creation, multi-warehouse, split rows, falsy previous stock value/no previous SLE).
2. DN aggregate parity edge cases (partial DN, multiple DNs, si_detail mapping, update_stock SI, no-DN-link SI).
3. Drop-ship real cases (PI partial, PO-only not invoiced, missing so_detail, zero stock_qty). Policy remains fail-closed on unresolved.
4. Bundle packed-item parity (DN-delivered bundle billed share, component warehouse/serial-batch, return bundle).
5. Non-stock stock-UOM/qty and zero-rate business confirmation against ERPNext bench behavior.
6. _get_incoming_rate v15/v16 signature/runtime probe on real bench.
7. Returns/credit-note-specific differential cases (SI return, POS return, DN-linked return).
8. On Payment frozen-cost-after-valuation-change runtime proof (v15/v16).

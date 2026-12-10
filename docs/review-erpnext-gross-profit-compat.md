# Code Review: ERPNext-Compatible Gross Profit Cost Resolution

## Summary

The commission app's Gross Profit basis previously required a directly
traceable outgoing Stock Ledger Entry (SLE) tied to the exact Sales/POS
Invoice item row (or its linked Delivery Note row). ERPNext's standard
Gross Profit report does **not** require that: it falls back to the
item's historical valuation rate at the invoice date (FIFO/Moving Average/
Standard Cost), and has special cases for drop-ship and non-stock items.

This review aligns the commission app's cost resolver with ERPNext's
Gross Profit report while preserving the fail-closed safeguard (no
invented costs) and the auditable snapshot behavior.

## Files Changed

- `sales_commission_management/sales_commission_management/target_performance.py`
  - `_resolve_posted_cost`: added ERPNext-compatible fallback chain.
  - New helpers: `_posting_datetime_for_item`, `_stock_qty_for_item`,
    `_historical_valuation_cost`, `_last_purchase_rate`,
    `_resolve_non_stock_cost`.
- `sales_commission_management/sales_commission_management/doctype/commission_entry/commission_entry.py`
  - `_resolve_posted_cost` (wrapper) docstring updated.
  - `_calculate_basis` Gross Profit error message clarified.

## Cost Resolution Priority (new)

1. Exact outgoing SLE (existing, row-specific).
2. Linked Delivery Note SLE (existing, row-specific).
3. Historical valuation rate via `erpnext.stock.utils._get_incoming_rate`
   at the original invoice posting date/time (NEW - ERPNext fallback).
4. Non-stock item last purchase rate when Project or Cost Center is set (NEW).
5. Drop-ship / packed-bundle: not yet implemented (see follow-ups).
6. Unresolvable: return `None` (fail closed).

## Security / Correctness Notes (per frappe-code-review)

- No partial commits introduced; resolver remains a pure read helper.
- No SQL string concatenation; uses `frappe.qb` query builder.
- Fail-closed preserved: every fallback returns `None` on missing data or
  exception, and exceptions are logged via `frappe.log_error`.
- Historical valuation uses ERPNext's own valuation logic, so FIFO/Moving
  Average/Standard Cost are honored rather than a hand-rolled average.
- Cost is resolved against the original invoice posting date/time, not the
  later Payment Entry date, satisfying the auditability requirement.

## Known Limitations / Follow-ups

- Drop-ship buying amount (supplier Purchase Invoice via Purchase Order)
  and packed/bundle item cost rollups are not yet implemented; these
  remain fail-closed (None) and should be added in a follow-up using
  ERPNext's `load_drop_ship_buying_rates` logic.
- On Payment plans still resolve COGS at Payment Entry submission time
  rather than freezing the cost at invoice submission. A snapshot field on
  the Commission Entry (or invoice) should be added so a later valuation
  repost cannot silently rewrite an accrued/paid commission.
- Net Profit basis is intentionally blocked for invoice-item commission
  rules. Net Profit is an accounting (P&L) measure calculated by ERPNext
  from the General Ledger over a period/segment, not a per-item value.
  Commission on Net Profit must be computed at the period (or Cost Center /
  Project) level by reusing ERPNext's Profit and Loss Statement engine
  (Total Income - Total Expenses), then allocated to beneficiaries per the
  approved distribution policy. It must not be derived by subtracting an
  arbitrary overhead share from a single invoice item.

## Compatibility fixes applied (ERPNext v16 Gross Profit alignment)

1. Delivery Note fallback now continues to ERPNext-compatible historical
   valuation when the DN SLE lookup returns no row, instead of returning
   immediately.
2. Historical valuation warehouse selection now prefers
   `delivered_warehouse` over `warehouse`, matching ERPNext v16.
3. Non-stock cost resolution now uses stock quantity (via
   `_stock_qty_for_item`) together with the purchase rate normalized by
   the conversion factor.
4. Historical valuation now accepts a resolved zero valuation rate (matching
   ERPNext's `allow_zero_valuation=True`) instead of rejecting rates <= 0;
   only an unresolvable valuation fails closed (None).

## Test Impact

Existing tests mock `frappe.get_cached_value`, `frappe.db.get_value`, and
`frappe.get_all`. The new fallbacks only trigger when the SLE path returns
`None` and require data (warehouse, posting date) that the mocked
`SimpleNamespace` items do not carry, so they return `None` and preserve
existing expectations. In a real bench, the fallbacks activate for stock
items lacking a direct SLE.
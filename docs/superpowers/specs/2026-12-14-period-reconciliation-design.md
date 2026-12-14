# Period Reconciliation Resolver Integration — Design (P0 Step 6)

**Short design (approved 2026-12-14 with two explicit choices).**

## Problem today

`CommissionPeriod._check_reconciliation` decides invoice eligibility from the
*live* plan in three of four sites (SI loop, POS loop, collection references),
so a plan edited after posting changes historical eligibility. The DN-in-period
section reads snapshot `earning_event` via `_load_invoice_attribution
(required=False)` — missing/corrupt snapshots silently fall back to live plans,
plan-version hash is never validated, and DNs whose items have no invoice link
are skipped silently.

## Design

- New `_resolve_period_earning_event(source_doctype, source_name, company,
  eligibility_doc)` in `commission_period.py` backed by the Step 4 resolver:
  - `VALID` → frozen snapshot `earning_event` + plan.
  - `LEGACY_NO_SNAPSHOT` → snapshot earning when a snapshot carries plan +
    earning_event (ambiguous contributor_source still throws, preserving
    prior behavior); otherwise live-plan eligibility (existing behavior).
  - Blocking statuses (MISSING_REQUIRED/CORRUPT/UNREADABLE/AMBIGUOUS) →
    throw immediately naming the document (user-approved).
  - Returns `(None, None)` only for LEGACY documents with no applicable plan.
- Wire into all four sites: SI loop, POS loop, DN-in-period originating SI,
  collection per-reference eligibility. All existing CE-presence,
  item-level DN CE, PE-reference, FX, GL, settlement/accrual and payout
  controls stay unchanged.
- `_ensure_dn_items_linked(dn_doc)` in the DN-in-period section: post-cutover
  DNs (cutover unset = fail closed) with unlinked items throw naming the DN
  (user-approved); pre-cutover and return DNs exempt.

## Non-goals

- Changing generation paths, CE shape, or period-close sections 3-7 controls.
- Backfilling snapshots/versions for historical documents (LEGACY policy).

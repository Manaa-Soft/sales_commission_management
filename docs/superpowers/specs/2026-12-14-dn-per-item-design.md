# Delivery Note Per-Item Generation — Design (P0 Step 5)

**Short design (approved 2026-12-14 with two explicit choices).**

## Problem today

`generate_commission_entries` handles a Delivery Note as one whole document:
one live-resolved plan for all items (mixed plans throw), one representative SI
snapshot applied to every item (contributors/partner/cost), DN items without
`against_sales_invoice` silently fall back to the DN customer's live plan,
Gross Profit cost is live-resolved per DN row (frozen SI cost keyed by SI row
name never matches DN row names), and Fixed-Per-Invoice pays again on every
partial DN (run-local guard only). DN returns misroute into the SI return
handler (loads a Sales Invoice by DN name).

## Design

- New DN branch at the top of `generate_commission_entries` →
  `process_delivery_note(doc)` → per item
  `process_delivery_note_item(dn, dn_item, si_name, frozen_attribution, frozen_plan)`.
- Per item: originating SI + `si_detail` via `against_sales_invoice`/`si_detail`;
  missing either fails closed (throw, user-approved). Frozen attribution loaded
  via Step 4 resolver (`resolve_frozen_attribution`): VALID uses frozen
  contributors/partner/version; LEGACY pre-cutover with snapshot uses snapshot
  attribution + live plan; LEGACY with no snapshot uses live SI sales team +
  live plan resolution (pre-existing legacy behavior, pre-cutover only).
- Frozen plan execution (user-approved): rules/slabs/beneficiary-type/target
  metric/currency policy come from the validated Plan Version `config_snapshot`
  as a namespace object; mixed plans across items are allowed (grouped per
  SI+version for slab/target accumulation). Items whose frozen earning_event
  is not On Delivery earn nothing on the DN.
- Cost: Gross Profit uses the originating SI row's frozen cost snapshot
  prorated by delivered/SI quantity, `require_frozen=True, allow_live=False`;
  missing/unresolved frozen cost fails closed. No live COGS in the DN path.
- Fixed-Per-Invoice: `_insert_entry` gains identity overrides; DN fixed-per-
  invoice entries key on (SI invoice + rule) so partial DNs cannot re-pay.
  CE traceability stays source=DN; `original_invoice` set to the SI.
- DN returns: dedicated `handle_delivery_note_return` — proportional clawback
  of DN-sourced entries by `dn_detail` row matching; Fixed-Per-Invoice reversed
  once when the original DN is fully returned. DN cancel keeps using
  `reverse_commission_entries` (source-based, unchanged).

## Non-goals

- SI/POS/payment generation paths unchanged.
- Period reconciliation wiring (Step 6); CE fields set here (`original_invoice`,
  source DN) are the inputs Step 6 will consume.

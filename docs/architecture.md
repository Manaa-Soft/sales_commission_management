# Architecture

## Overview

`sales_commission_management` is a Frappe app that plugs into ERPNext's Sales Invoice / POS Invoice / Payment Entry lifecycles via `doc_events` (hooks) without modifying core code. It calculates commissions per invoice line item and contributor, persists them as `Commission Entry` documents, and supports reversal (clawback) on cancellation, returns, and payment allocation. Settlement and accrual documents create HRMS/ERPNext accounting documents.

## Module layout

```
sales_commission_management/
├── sales_commission_management/
│   ├── hooks.py                      # app metadata + doc_events + scheduler
│   ├── modules.txt                   # "Sales Commission Management"
│   ├── __init__.py
│   └── sales_commission_management/   # inner package (import root for code)
│       ├── __init__.py
│       ├── api.py                    # whitelisted API endpoints
│       └── doctype/
│           ├── commission_settings/
│           ├── commission_account_mapping/
│           ├── commission_plan/
│           ├── commission_rule/
│           ├── commission_slab/
│           ├── commission_contributor/
│           ├── commission_target/
│           ├── commission_period/
│           ├── commission_entry/
│           ├── commission_settlement/
│           ├── commission_settlement_item/
│           ├── commission_accrual_batch/
│           ├── commission_accrual_batch_item/
          ├── commission_collection_allocation_event/
          ├── commission_gl_idempotency/
          ├── commission_payout_event/
          ├── commission_target_achievement/
          ├── commission_target_achievement_detail/
          ├── commission_target_progress_event/
│       ├── report/                     # 29 Script Reports (one folder per report)
│       │   ├── commission_register/
│       │   ├── sales_person_commission_statement/
│       │   ├── sales_partner_commission_statement/
│       │   ├── commission_payable_aging/
│       │   ├── commission_gl_reconciliation/
│       │   ├── collection_based_commission/
│       │   ├── payment_allocation_register/
│       │   ├── commission_by_item/
│       │   ├── commission_by_item_group/
│       │   ├── commission_by_plan/
│       │   ├── returns_and_clawbacks/
│       │   ├── sales_person_performance/
│       │   ├── commission_accrual_register/
│       │   ├── settlement_register/
│       │   ├── settlement_variance_report/
│       │   ├── commission_expense_analysis/
│       │   ├── target_achievement/
│       │   ├── slab_achievement/
│       │   ├── gross_profit_vs_commission/
│       │   └── commission_roi_by_item_group/
│       │       Each folder contains: <name>.py, <name>.json, <name>.js
│       └── workspace/
│           └── Sales Commission Management/
│               └── Sales Commission Management.json  # Workspace shortcuts & sidebar
└── docs/
```

## Data flow

1. User creates a **Commission Plan** with rules (+ optional slabs, contributors, targets).
2. Sales Invoice or POS Invoice is submitted.
3. `generate_commission_entries(doc, method)` runs:
   - Native-overlap guard checks for overlapping HRMS commission payouts.
   - **New documents (default, v7):** each invoice item is resolved independently by `item_attribution.resolve_item_components` against every applicable Commission Plan. Plans compete inside a stack group (`BASE` for No Stacking, explicit `stack_group` otherwise); different groups earn together. The winning components are frozen on the invoice with their Plan Version, rule, contributors and earning event, then executed per component (On Invoice Submit at submit, On Payment at Payment Entry, On Delivery at Delivery Note, POS at submit). External Sales Partner commission is an independent `EXTERNAL_PARTNER` component.
   - **Historical/pre-cutover documents:** the legacy single-plan resolver `_resolve_plan(customer, customer_group, territory, company, posting_date)` picks one plan, and `_match_rule(plan, item_code, item_group)` matches its rules. This path remains only to interpret old snapshots.
   - Basis (Net Total / Gross Profit / Fixed Amount), commission (percentage / fixed per unit/line/invoice / slabs), floor/cap and currency conversion are shared by all paths via `_compute_component_amounts`. Each contributor gets its own `Commission Entry` carrying plan, Plan Version, stack group and attribution id.
4. On cancellation, `reverse_commission_entries` creates negative (clawback) entries.
5. On return invoice, `handle_return_invoice` creates proportional adjustments referencing the original invoice/entry.
6. `Payment Entry` submit/cancel triggers `update_commission_payment_status`, which updates collection eligibility (`collection_eligible_amount`) — separate from actual payout (`settled_amount`).
7. **Commission Settlement** documents fetch eligible entries (via `get_eligible_commission_entries`), reserve balances, and create Additional Salary (internal) or Purchase Invoice (external) documents. Cancellation reverses reservations and the accrued-liability Journal Entry.
8. **Commission Accrual Batch** documents create a balanced Journal Entry (Dr Commission Expense / Cr Accrued Liability) for the selected entries.
9. **Commission Period** documents support open/close/reopen with audit fields and mandatory reopen reason.
10. **Commission Target Progress Event** (Stage 2) records append-only per-target KPI progress movements; **Commission Payout Event** tracks actual beneficiary payouts, reversals, recoveries, and recovery reversals; **Commission GL Idempotency** enforces DB-level uniqueness for recovery GL postings.

## Key design decisions

- **No core modification** — all integration via `doc_events` and scheduler hooks.
- **One entry per (invoice item × contributor)** — keeps attribution auditable.
- **Read-only generated fields** — `Commission Entry` fields are read-only; entries are immutable records.
- **Append-only reversal** — negative entries preserve the audit trail rather than deleting.
- **Multi-currency storage** — commission stored in company currency with transaction currency and exchange-rate snapshot preserved.
- **Native-overlap guard** — blocks overlapping native HRMS commission payouts when enabled.
- **Separated balance model** — earned, collection-eligible, reserved, settled, and available are tracked independently.
- **Collection event audit trail** — immutable `Commission Collection Event` records track each payment event with proportional eligibility deltas, currency conversion, and idempotency keys.

## Extension points

- `Commission Contributor` child table supports per-plan contributor configuration.
- `recompute_period_slabs()` is the daily slab-attainment recalculation hook.
- Add new commission bases by extending the matching logic in `commission_entry`.
- Add new settlement methods in `Commission Settlement`.


## Stage 2 Target Progress Ledger (WIP)

- New immutable ledgers: Commission Target Progress Event (KPI movements) and Commission Collection Allocation Event (collection allocation movements).
- Invoice/POS submit/cancel hooks create/reverse KPI progress events (append-only). Collected Net Sales is driven by allocation events only.
- 	arget_performance supports cutover partitioning via Commission Settings.target_progress_cutover_date (blank = legacy). Cutover read errors fail closed (missing schema field treated as pre-migration).
- Guards: target config-hash mismatch/incomplete evidence marks bucket incomplete; credit-affecting target changes and target/plan deletion are blocked when progress-event history exists.
- Stage 3 (slab/financial isolation/payout/accrual/settlement behavior) remains gated.

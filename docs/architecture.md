# Architecture

## Overview

`sales_commission_management` is a Frappe app for ERPNext. It plugs into the Sales Invoice, POS Invoice and Payment Entry lifecycles through `doc_events` hooks. It does not modify core code.

The app has two engines that share the invoice:

- The **commission engine** calculates commission per invoice item and contributor. It persists `Commission Entry` documents and it reverses them on cancellation, return and payment changes. Settlement and accrual documents create HRMS or ERPNext accounting documents.
- The **incentive engines** record what a sale belongs to (dimensions), who gets credit (sales credit), how targets are measured (performance) and what is paid for it (incentive). They implement `docs/plan-sales-performance-incentive.md` as separate service modules with their own contracts. The durable `Sales Credit Event` ledger connects them to real invoices.

## Module layout

```
sales_commission_management/                 # app root (hooks.py lives here)
├── hooks.py                                 # app metadata, doc_events, scheduler, patches
├── modules.txt
└── sales_commission_management/             # Python package (import root)
    ├── api.py                               # whitelisted API endpoints
    ├── utils.py                             # currency precision, privileged roles
    ├── attribution.py                       # historical attribution statuses
    ├── item_attribution.py                  # v7 item-level plan resolution + snapshot
    ├── plan_versioning.py                   # frozen Commission Plan Versions
    ├── target_resolution.py                 # Stage 1: independent target resolution
    ├── target_progress.py                   # target KPI progress events
    ├── target_performance.py                # target achievement aggregation
    ├── effective_dating.py                  # Stage 2: shared date windows
    ├── organization.py                      # Stage 2: organization resolution as of a date
    ├── transaction_dimensions.py            # Stage 3: frozen region/item/attribution
    ├── sales_credit.py                      # Stage 4: credit events, roll-up, reversals
    ├── performance_engine.py                # Stage 5: measurement, attainment, quota
    ├── incentive_engine.py                  # Stage 6: direct commission, override
    ├── incentive_governance.py              # Stage 7: reconcile, replay, period close
    ├── credit_ledger.py                     # durable Sales Credit Event persistence + hooks
    ├── report_utils.py
    ├── status.py
    ├── payout/                              # settlement, payout events, recovery, GL
    ├── doctype/                             # one folder per DocType (see docs/doctypes.md)
    ├── report/                              # 29 Script Reports
    ├── workspace/                           # desk workspace
    ├── print_format/, dashboard_chart/, number_card/, sidebar/
    └── tests/                               # cross-doctype test modules
```

## Data flow: commission

1. A user creates a **Commission Plan** with rules, and optionally slabs, contributors and targets.
2. A Sales Invoice or POS Invoice is submitted.
3. `generate_commission_entries(doc, method)` runs:
   - The native-overlap guard checks for overlapping HRMS commission payouts.
   - **New documents (v7)**: `item_attribution.resolve_item_components` resolves each invoice item against every applicable Commission Plan. Plans compete inside a stack group (`BASE` for No Stacking, or an explicit `stack_group`). Different groups earn together. The winning components are frozen on the invoice with their Plan Version, rule, contributors and earning event. They are then executed per component: On Invoice Submit at submit, On Payment at Payment Entry, On Delivery at Delivery Note, POS at submit. External Sales Partner commission is an independent `EXTERNAL_PARTNER` component.
   - **Historical or pre-cutover documents**: the legacy single-plan resolver `_resolve_plan(customer, customer_group, territory, company, posting_date)` picks one plan, and `_match_rule(plan, item_code, item_group)` matches its rules. This path only interprets old snapshots.
   - Basis (Net Total, Gross Profit, Fixed Amount), commission (percentage, fixed per unit, line or invoice, slabs), floor, cap and currency conversion are shared through `_compute_component_amounts`. Each contributor gets its own `Commission Entry` with plan, Plan Version, stack group and attribution id.
4. On cancellation, `reverse_commission_entries` creates negative clawback entries.
5. On a return invoice, `handle_return_invoice` creates proportional adjustments that reference the original invoice and entry.
6. Payment Entry submit and cancel trigger `update_commission_payment_status`. It updates collection eligibility (`collection_eligible_amount`), which is separate from actual payout (`settled_amount`).
7. **Commission Settlement** documents fetch eligible entries, reserve balances, and create Additional Salary (internal) or Purchase Invoice (external) documents. Cancellation reverses reservations and the accrued-liability Journal Entry.
8. **Commission Accrual Batch** documents create a balanced Journal Entry (debit Commission Expense, credit Accrued Liability) for the selected entries.
9. **Commission Period** documents support open, close and reopen, with audit fields and a mandatory reopen reason.
10. **Commission Target Progress Event** records append-only per-target KPI movements. **Commission Payout Event** tracks beneficiary payouts. **Commission GL Idempotency** enforces database-level uniqueness for recovery postings.

## Data flow: incentive architecture

The stages are independent. Each one consumes the frozen output of the stage before it and never re-resolves live configuration.

| Stage | Module | Contract |
|---|---|---|
| 1 | `target_resolution.py` | Resolve applicable frozen plan versions, targets and beneficiaries independently of commission components. |
| 2 | `effective_dating.py`, `organization.py` + organization DocTypes | Answer organizational questions as of a date: seat holder, unit members, roll-ups, alignment. |
| 3 | `transaction_dimensions.py` | Freeze region, item group, customer group, channel and seller seats of each item row into the v7 snapshot. Ambiguous alignment fails closed. |
| 4 | `sales_credit.py` | Immutable credit events with a deterministic identity. Direct and split credit, partner policy, controlled manager roll-up, reversals and ledger validation. |
| 5 | `performance_engine.py` | Measure each basis, evaluate attainment, validate and resolve quota distribution. |
| 6 | `incentive_engine.py` | Direct commission with accelerators, and the manager override. |
| 7 | `incentive_governance.py` | Reconcile, replay, period-close evidence and batching. |
| Ledger | `credit_ledger.py` + `Sales Credit Event` | Persist Stage 4 events from the frozen snapshot on invoice submit, and post linked reversals on cancel. |

Guiding rule from the plan: a sale is a fact, sales credit is an attribution, target achievement is a measurement, and commission is a financial obligation. They stay four different records.

## Key design decisions

- **No core modification**. All integration uses `doc_events` and scheduler hooks.
- **One entry per invoice item and contributor**, so attribution stays auditable.
- **Read-only generated fields**. `Commission Entry` fields are read-only, and entries are immutable records.
- **Append-only reversal**. Negative entries preserve the audit trail instead of deleting it. A `Sales Credit Event` is never cancelled. Cancellation of its source posts a linked reversal event.
- **Frozen configuration is mandatory**. Historical processing never reads live plan settings, today's organization alignment or a changed policy version.
- **Database-enforced identity**. Ledger rows are unique on their deterministic identity hash, and a retry resolves the existing row instead of inserting a second one.
- **Multi-currency storage**. Commission is stored in company currency, and the transaction currency and exchange rate snapshot are preserved.
- **Separated balance model**. Earned, collection-eligible, reserved, settled and available balances are tracked independently.
- **Collection event audit trail**. Immutable `Commission Collection Event` records track each payment event with proportional eligibility deltas and idempotency keys.

## Extension points

- The `Commission Contributor` child table supports per-plan contributor configuration.
- `recompute_period_slabs()` is the daily slab-attainment recalculation hook.
- Add commission bases by extending the matching logic in `commission_entry`.
- Add settlement methods in `Commission Settlement`.
- Feed the incentive engines from a new source by building the Stage 4 event contract. Do not read live configuration inside a frozen stage.

## Module boundaries (Phase 2)

Four Frappe Modules live in one app. A module is packaging and navigation, never a security boundary.

| Module | Package | Workspace | Scope |
|---|---|---|---|
| Sales Commission Management | `sales_commission_management` | Sales Commission Management | Existing commission, collection, accrual, settlement, payout and recovery DocTypes |
| Sales Performance | `sales_performance` | Sales Performance | Performance plans, targets, quota distribution, achievement and reviews |
| Sales Organization | `sales_organization` | Sales Organization | Positions, assignments, units, relationships and territory alignment |
| Sales Credit Governance | `sales_credit_governance` | Sales Credit Governance | Sales credit ledger, credit policy and governance |

Rules:

- Existing DocTypes keep their module until a dedicated, tested move phase. Phase 2 adds only the modules and their workspace shells.
- `module.txt` files are not used by Frappe v17, so none are created.
- The module is named "Sales Credit Governance" (not "Sales Credit & Governance") because a module name with `&` cannot become a Python package.
- Workspace visibility is public for now. Role-based visibility arrives with the Phase 3 role model, and permissions stay DocType- and record-level.
- `tests.test_module_scaffolding` proves that the modules are discoverable after migrate, that every workspace link resolves to an existing DocType or Report, and that no DocType has moved.

## Target progress ledger (Stage 2 of the commission-target work)

- Immutable ledgers: Commission Target Progress Event (KPI movements) and Commission Collection Allocation Event (collection allocation movements).
- Invoice and POS submit and cancel hooks create or reverse KPI progress events (append-only). Collected Net Sales is driven by allocation events only.
- `target_performance` supports cutover partitioning through `Commission Settings.target_progress_cutover_date`. A blank value keeps legacy behavior. Cutover read errors fail closed.
- Guards: a target config-hash mismatch or incomplete evidence marks the bucket incomplete. Credit-affecting target changes and target or plan deletion are blocked when progress-event history exists.
- Slab, financial isolation, payout, accrual and settlement behavior remain gated. See `docs/stage2-target-progress-ledger-status.md`.

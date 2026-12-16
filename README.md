# Sales Commission Management for ERPNext

Commission engine for ERPNext v15/v16. Calculates sales commission when a Sales Invoice or POS Invoice is submitted. Supports splits between multiple contributors, rules by item or item group, and three commission bases: Net Total, Gross Profit, and Fixed Amount. Handles clawback on cancellation and return, payment collection allocation, settlement runs, accrual batches, actual beneficiary payout tracking, and post-payment recovery.

## Features

- **Commission Plans** — enable/disable per customer, customer group, territory, or global default; contributor source (Sales Team / Plan Contributors / No Internal Contributors)
- **Commission Rules** — match by Item, Item Group, or All Items; choose basis (Net Total / Gross Profit / Fixed Amount) and rate
- **Commission Slabs** — tiered rate structures (from/to amounts), progressive or single
- **Multi-contributor splits** — Sales Person / Sales Partner with role types (Hunter, Account Manager, Team Lead) and split percentages
- **Automatic generation** — `on_submit` of a Sales Invoice or POS Invoice creates `Commission Entry` records (On Invoice Submit or On Payment earning events)
- **Clawback** — `on_cancel` reverses entries (negative commission); returns create proportional adjustments
- **Payment allocation** — `Payment Entry` submit/cancel updates collection eligibility on entries
- **Collection event audit trail** — immutable `Commission Collection Event` records track each payment event with proportional eligibility deltas, currency conversion, and idempotency keys
- **Settlement** — supports Additional Salary creation, supplier Purchase Invoice workflows, and manual approved payouts, with separate settlement currencies and FX snapshots
- **Actual payout tracking** — immutable `Commission Payout Event` ledger records real beneficiary payouts, reversals, recoveries, and recovery reversals with idempotency keys
- **GL idempotency** — `Commission GL Idempotency` DocType enforces DB-level uniqueness for recovery GL postings
- **Accrual batches** — periodic GL accrual batches with balanced Journal Entries, reclassification, and cancellation reversal
- **Periods** — open/close/reopen audit controls with mandatory reopen reason and reconciliation
- **Native-overlap guard** — blocks overlapping native HRMS commission payouts when enabled
- **Multi-currency** — company, transaction, commission, settlement, and payment currencies with explicit FX snapshots and conversion rates
- **Scheduled recalculation** — daily slab attainment recomputation hook
- **Whitelisted API** — `get_commission_summary`, `get_commission_totals`, `get_payout_status_for_settlement`, batch helpers
- **Script Reports** — 29 built-in reports (Commission Register, Commission by Item/Plan, Payable Aging, GL Reconciliation, Settlement Register, Target/Slab Achievement, Settlement vs Actual Payments, Recoverable Commission, Payout Event History, etc.)
- **Workspace** — "Sales Commission Management" desk workspace with sidebar navigation

## DocTypes

| DocType | Type | Purpose |
|---|---|---|
| Commission Plan | Document | Holds rules + slabs; applies to customer/group/territory/all |
| Commission Rule | Child Table | Per-item/group/all matching rule with basis & rate |
| Commission Slab | Child Table | Tiered rate slab (from/to amount) |
| Commission Contributor | Child Table | Multi-rep split (Sales Person/Partner + role + %) |
| Commission Entry | Submittable Document | Generated commission record per contributor per invoice |
| Commission Collection Event | Child Table | Immutable audit record of each payment event affecting collection eligibility |
| Commission Settings | Single | Engine ownership, accounting mode, native-overlap guard, account mappings |
| Commission Account Mapping | Child Table | Company-level GL account mapping for commission accruals |
| Commission Target | Document | Beneficiary target (net sales / gross profit / collected / quantity) |
| Commission Period | Document | Commission period with close/reopen audit controls |
| Commission Settlement | Submittable Document | Settlement run creating Additional Salary or Purchase Invoice |
| Commission Settlement Item | Child Table | Reserved/paid balances per ledger entry in a settlement |
| Commission Accrual Batch | Submittable Document | Periodic GL accrual batch with Journal Entry |
| Commission Accrual Batch Item | Child Table | Ledger entries included in an accrual batch |
| Commission Payout Event | Submittable Document | Immutable audit record of actual beneficiary payout, reversal, recovery, and recovery reversal |
| Commission GL Idempotency | Document | DB-level unique idempotency keys for recovery GL postings |
| Commission Collection Allocation Event | Child Table | Immutable audit record of each collection allocation event affecting target progress |
| Commission Target Achievement | Document | Aggregated target achievement snapshot per beneficiary/period |
| Commission Target Achievement Detail | Child Table | Per-target detail rows within a target achievement record |
| Commission Target Progress Event | Document | Append-only ledger of target progress events (invoice credit, collection allocation, reversals) |

## Installation

```bash
cd frappe-bench
bench get-app https://github.com/Manaa-Soft/sales_commission_management
bench --site <site> install-app sales_commission_management
bench --site <site> migrate
```

Or install from a local path:

```bash
bench get-app /path/to/sales_commission_management
bench --site <site> install-app sales_commission_management
bench --site <site> migrate
```

## Configuration

1. Open **Commission Settings** (single) and configure engine ownership, accounting mode, and account mappings per company.
2. Create a **Commission Plan** (Sales Commission Management module).
3. Set `Applies To` (All / Customer Group / Specific Customer / Territory).
4. Add **Commission Rules** (match type, basis, rate, slabs).
5. Optionally add **Commission Slabs** for tiered rates and **Commission Contributors** for multi-rep splits.
6. On a Sales Invoice, populate the **Sales Team** table (Sales Person + allocated %) and optionally set the Sales Partner — this drives contributor splits.
7. Submit the invoice — commission entries are generated automatically.
8. Create **Commission Periods** and close/reopen them with audit reasons as needed.
9. Run **Commission Settlement** and **Commission Accrual Batch** documents to settle and accrue commissions.
10. Use **Commission Payout Event** records to track actual beneficiary payouts.

## Hooks

Defined in `sales_commission_management/hooks.py`:

- `doc_events["Sales Invoice"]["before_submit"]` → `neutralize_native_commission`
- `doc_events["Sales Invoice"]["on_submit"]` → `generate_commission_entries`, `create_invoice_target_progress_events`
- `doc_events["Sales Invoice"]["on_cancel"]` → `reverse_commission_entries`, `reconcile_return_cancellation`, `reverse_invoice_target_progress_events`
- `doc_events["Sales Invoice"]["before_update_after_submit"]` → `neutralize_native_commission_on_update`
- `doc_events["POS Invoice"]["on_submit"]` → `generate_commission_entries`, `create_invoice_target_progress_events`
- `doc_events["POS Invoice"]["on_cancel"]` → `reverse_commission_entries`, `reverse_invoice_target_progress_events`
- `doc_events["Payment Entry"]["before_submit"]` → `lock_referenced_invoices`
- `doc_events["Payment Entry"]["on_submit"]` → `generate_commission_on_payment`, `update_commission_payment_status`, `process_payment_entry_for_commission`, `process_supplier_payment_entry`
- `doc_events["Payment Entry"]["on_cancel"]` → `update_commission_payment_status`
- `doc_events["Payment Entry"]["before_cancel"]` → `lock_referenced_invoices`, `reverse_payment_entry_payouts`
- `doc_events["Payment Entry"]["on_update_after_submit"]` → `handle_payment_entry_update_after_submit`
- `doc_events["Unreconcile Payment"]["before_submit"]` → `snapshot_unreconcile_allocations`
- `doc_events["Unreconcile Payment"]["on_submit"]` → `handle_unreconcile_payment`
- `doc_events["Journal Entry"]["on_submit"]` → `generate_commission_on_payment`, `update_commission_payment_status`
- `doc_events["Journal Entry"]["on_cancel"]` → `update_commission_payment_status`
- `doc_events["Journal Entry"]["before_cancel"]` → `reverse_journal_entry_payouts`
- `scheduler_events["daily"]` → `recompute_period_slabs`, `enqueue_scheduled_target_achievement_refresh`

## API

```javascript
frappe.call({
  method: "sales_commission_management.sales_commission_management.api.get_commission_summary",
  args: { sales_person: "SP-001", from_date: "2026-01-01", to_date: "2026-01-31" }
});

frappe.call({
  method: "sales_commission_management.sales_commission_management.api.get_commission_totals",
  args: { sales_person: "SP-001", from_date: "2026-01-01", to_date: "2026-01-31" }
});

frappe.call({
  method: "sales_commission_management.sales_commission_management.payout.status.get_payout_status_for_settlement",
  args: { settlement: "CS-2026-0001" }
});
```

## Development

See `docs/` for developer documentation:

- [Architecture](docs/architecture.md)
- [DocTypes](docs/doctypes.md)
- [Commission Calculation](docs/calculation.md)
- [API Reference](docs/api.md)
- [Hooks & Events](docs/hooks.md)
- [Installation & Setup](docs/installation.md)
- [Testing](docs/testing.md)
- [Contributing](docs/contributing.md)
- [Change Log](docs/change.md)
- [Phase 0 Baseline Audit](docs/phase0-baseline-audit.md)
- [Phase 3 Payout Lifecycle Design](docs/phase3-payout-lifecycle-design.md)

## License

GPL-3.0 — see `license.txt`.
# Sales Commission Management for ERPNext

Commission and sales-incentive engine for ERPNext v15/v16. It calculates commission when a Sales Invoice or POS Invoice is submitted, and it records the sales credit, target measurement and incentive behind it. It supports splits between several contributors, rules by item or item group, and three commission bases: Net Total, Gross Profit and Fixed Amount. It handles clawback on cancellation and return, payment collection, settlement runs, accrual batches, beneficiary payouts and post-payment recovery.

## Features

### Commission

- **Commission Plans** - enable or disable per customer, customer group, territory or global default. Contributor source: Sales Team, Plan Contributors or No Internal Contributors.
- **Commission Rules** - match by Item, Item Group or All Items. Choose the basis (Net Total, Gross Profit, Fixed Amount) and the rate.
- **Commission Slabs** - tiered rate structures (from and to amounts), progressive or single.
- **Multi-contributor splits** - Sales Person or Sales Partner, with role types (Hunter, Account Manager, Team Lead) and split percentages.
- **Automatic generation** - `on_submit` of a Sales Invoice or POS Invoice creates `Commission Entry` records (On Invoice Submit or On Payment earning events).
- **Clawback** - `on_cancel` reverses entries as negative commission. Returns create proportional adjustments.
- **Payment allocation** - the Payment Entry submit and cancel events update collection eligibility.
- **Collection event audit trail** - immutable `Commission Collection Event` records track each payment event, with proportional eligibility deltas, currency conversion and idempotency keys.
- **Settlement** - Additional Salary creation, supplier Purchase Invoice workflows and manual approved payouts, with separate settlement currencies and FX snapshots.
- **Actual payout tracking** - immutable `Commission Payout Event` ledger records real beneficiary payouts, reversals, recoveries and recovery reversals, with idempotency keys.
- **GL idempotency** - the `Commission GL Idempotency` DocType enforces database-level uniqueness for recovery GL postings.
- **Accrual batches** - periodic GL accrual batches with balanced Journal Entries, reclassification and cancellation reversal.
- **Periods** - open, close and reopen controls with a mandatory reopen reason and reconciliation.
- **Native-overlap guard** - blocks overlapping native HRMS commission payouts when enabled.
- **Multi-currency** - company, transaction, commission, settlement and payment currencies, with explicit FX snapshots and conversion rates.
- **Scheduled recalculation** - daily slab attainment recomputation hook.
- **Whitelisted API** - `get_commission_summary`, `get_commission_totals`, `get_payout_status_for_settlement`, batch helpers.
- **Script Reports** - 29 built-in reports (Commission Register, Commission by Item, Commission by Plan, Payable Aging, GL Reconciliation, Settlement Register, Target and Slab Achievement, Settlement vs Actual Payments, Recoverable Commission, Payout Event History, and others).
- **Workspace** - the "Sales Commission Management" desk workspace with sidebar navigation.

### Sales performance and incentive (architecture plan)

The engines below implement `docs/plan-sales-performance-incentive.md`. They are service modules with their own contracts and tests. They do not modify the commission engine.

- **Organization model** - effective-dated `Sales Position`, `Sales Position Assignment`, `Sales Organization Unit` (with membership), `Sales Position Relationship` (Reporting, Quota Roll-up, Commission Roll-up) and `Sales Territory Alignment`. A salesperson moving region in July never reassigns January sales.
- **Transaction dimensions** - each item row freezes its region, item group, customer group, channel and seller seats into the attribution snapshot as of the posting date. Ambiguous alignment fails closed.
- **Sales credit engine** - immutable credit events with deterministic identity. Direct and split credit in an exclusive primary pool, an explicit partner policy, a controlled manager roll-up over Commission Roll-up relationships only, a reversal lifecycle and a ledger validator.
- **Performance engine** - target measurement from credit events or raw facts, attainment evaluation, and quota distribution with largest-remainder allocation. Roll-up targets are never distributed.
- **Incentive engine** - direct commission with attainment accelerators, and the manager override (credited basis, own and partner inclusions, sales-side reductions, Additive or Share mode).
- **Governance** - reconciliation of a regenerated ledger against the persisted one, deterministic replay proof, auditable period-close evidence with a verifiable hash, and bounded batching.
- **Durable sales credit ledger** - a `Sales Credit Event` DocType with a database-unique identity. Sales Invoice submission saves events from the frozen snapshot in the same transaction. Cancellation posts linked reversals and never cancels an original. The path is behind a feature flag and a cutover date.

## DocTypes

| DocType | Type | Purpose |
|---|---|---|
| Commission Plan | Document | Holds rules and slabs. Applies to customer, group, territory or all. |
| Commission Rule | Child Table | Per-item, per-group or all-items matching rule with basis and rate. |
| Commission Slab | Child Table | Tiered rate slab (from and to amount). |
| Commission Contributor | Child Table | Multi-rep split (Sales Person or Partner, role, percentage). |
| Commission Entry | Submittable Document | Generated commission record per contributor per invoice. |
| Commission Collection Event | Child Table | Immutable audit record of each payment event affecting collection eligibility. |
| Commission Settings | Single | Engine ownership, accounting mode, native-overlap guard, account mappings, cutover dates. |
| Commission Account Mapping | Child Table | Company-level GL account mapping for commission accruals. |
| Commission Target | Document | Beneficiary target (net sales, gross profit, collected, quantity). |
| Commission Period | Document | Commission period with close and reopen audit controls. |
| Commission Settlement | Submittable Document | Settlement run creating Additional Salary or Purchase Invoice. |
| Commission Settlement Item | Child Table | Reserved and paid balances per ledger entry in a settlement. |
| Commission Accrual Batch | Submittable Document | Periodic GL accrual batch with Journal Entry. |
| Commission Accrual Batch Item | Child Table | Ledger entries included in an accrual batch. |
| Commission Payout Event | Submittable Document | Immutable audit record of a beneficiary payout, reversal, recovery or recovery reversal. |
| Commission GL Idempotency | Document | Database-unique idempotency keys for recovery GL postings. |
| Commission Collection Allocation Event | Child Table | Immutable audit record of a collection allocation event affecting target progress. |
| Commission Target Achievement | Document | Aggregated target achievement snapshot per beneficiary and period. |
| Commission Target Achievement Detail | Child Table | Per-target detail rows within a target achievement record. |
| Commission Target Progress Event | Document | Append-only ledger of target progress events (invoice credit, collection allocation, reversals). |
| Sales Position | Document | Effective-dated organizational seat. |
| Sales Position Assignment | Document | Participant assigned to a seat, effective-dated. |
| Sales Organization Unit | Document | Persistent organizational group, independent of invoice attribution. |
| Sales Organization Unit Membership | Document | Seat membership in an organization unit, effective-dated. |
| Sales Position Relationship | Document | Reporting, Quota Roll-up or Commission Roll-up relationship between seats. |
| Sales Territory Alignment | Document | Effective-dated scope of a seat or unit: region and optional item group, customer group or channel. |
| Sales Credit Event | Submittable Document | Immutable sales credit ledger row with a database-unique identity. |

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

1. Open **Commission Settings** (single). Configure engine ownership, accounting mode and account mappings per company.
2. Create a **Commission Plan** (Sales Commission Management module).
3. Set `Applies To` (All, Customer Group, Specific Customer or Territory).
4. Add **Commission Rules** (match type, basis, rate, slabs).
5. Optionally add **Commission Slabs** for tiered rates and **Commission Contributors** for multi-rep splits.
6. On a Sales Invoice, fill the **Sales Team** table (Sales Person and allocated percentage) and optionally set the Sales Partner. This drives contributor splits.
7. Submit the invoice. Commission entries are generated automatically.
8. Create **Commission Periods** and close or reopen them with audit reasons as needed.
9. Run **Commission Settlement** and **Commission Accrual Batch** documents to settle and accrue commissions.
10. Use **Commission Payout Event** records to track actual beneficiary payouts.
11. To enable the sales credit ledger, set **Enable Sales Credit Ledger** and **Sales Credit Cutover Date** in Commission Settings. Invoices before the cutover date never generate credit. The feature is off by default.

## Hooks

Defined in `sales_commission_management/hooks.py`:

- `doc_events["Sales Invoice"]["before_submit"]` -> `neutralize_native_commission`
- `doc_events["Sales Invoice"]["on_submit"]` -> `generate_commission_entries`, `create_invoice_target_progress_events`, `create_sales_credit_events`
- `doc_events["Sales Invoice"]["before_cancel"]` -> `reverse_commission_entries`
- `doc_events["Sales Invoice"]["on_cancel"]` -> `reconcile_return_cancellation`, `reverse_invoice_target_progress_events`, `reverse_sales_credit_events`
- `doc_events["Sales Invoice"]["before_update_after_submit"]` -> `neutralize_native_commission_on_update`
- `doc_events["POS Invoice"]["on_submit"]` -> `generate_commission_entries`, `create_invoice_target_progress_events`
- `doc_events["POS Invoice"]["on_cancel"]` -> `reverse_invoice_target_progress_events`
- `doc_events["Payment Entry"]["before_submit"]` -> `lock_referenced_invoices`
- `doc_events["Payment Entry"]["on_submit"]` -> `generate_commission_on_payment`, `update_commission_payment_status`, `process_payment_entry_for_commission`, `process_supplier_payment_entry`
- `doc_events["Payment Entry"]["on_cancel"]` -> `update_commission_payment_status`
- `doc_events["Payment Entry"]["before_cancel"]` -> `lock_referenced_invoices`, `reverse_payment_entry_payouts`
- `doc_events["Payment Entry"]["on_update_after_submit"]` -> `handle_payment_entry_update_after_submit`
- `doc_events["Unreconcile Payment"]["before_submit"]` -> `snapshot_unreconcile_allocations`
- `doc_events["Unreconcile Payment"]["on_submit"]` -> `handle_unreconcile_payment`
- `doc_events["Journal Entry"]["on_submit"]` -> `generate_commission_on_payment`, `update_commission_payment_status`
- `doc_events["Journal Entry"]["on_cancel"]` -> `update_commission_payment_status`
- `doc_events["Journal Entry"]["before_cancel"]` -> `reverse_journal_entry_payouts`
- `scheduler_events["daily"]` -> `recompute_period_slabs`, `enqueue_scheduled_target_achievement_refresh`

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

See `docs/` for developer documentation, starting with the [docs index](docs/README.md):

- [Architecture](docs/architecture.md)
- [DocTypes](docs/doctypes.md)
- [Commission Calculation](docs/calculation.md)
- [API Reference](docs/api.md)
- [Hooks and Events](docs/hooks.md)
- [Installation and Setup](docs/installation.md)
- [Testing](docs/testing.md)
- [Contributing](docs/contributing.md)
- [Change Log](docs/change.md)
- [Sales Performance and Incentive Architecture Plan](docs/plan-sales-performance-incentive.md)
- [Enterprise SPM Implementation Roadmap](docs/enterprise-spm-implementation-plan.md)
- [Monetary Precision Policy](docs/monetary-precision.md)

## License

GPL-3.0. See `license.txt`.

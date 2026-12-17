# Commission Calculation

## Trigger

`generate_commission_entries(doc, method)` is invoked on `Sales Invoice.on_submit` (and `POS Invoice.on_submit`). Credit notes (`doc.is_return`) route to `handle_return_invoice`.

## Steps

1. **Idempotency** — if `Commission Entry` records already exist for the invoice (not cancelled), skip.
2. **Returns** — if `doc.is_return` is set, route to `handle_return_invoice` (proportional clawback).
3. **Resolve plan**:
   - **New documents (default, item-level v7):** each item resolves independently against all applicable plans; one plan can win per stack group and different plans can serve different items. Frozen Plan Versions (schema 7) are the only source of rules, slabs, targets, currency and contributor source. See `docs/superpowers/specs/2026-12-14-item-attribution-design.md`.
   - **Historical/pre-cutover documents (legacy):** `_resolve_plan(customer, customer_group, territory, company, posting_date)`:
     - Enabled plans for the company whose `valid_from`/`valid_to` bracket the posting date.
     - Scope match: `Specific Customer` > `Customer Group` > `Territory` > `All`, then higher `priority`.
     - None → no commission.
4. **Contributors** — prefer the plan's `contributors` (split %, pool code, type); otherwise fall back to `doc.sales_team` (Sales Persons). An external `doc.sales_partner` with `commission_rate` creates an additional `EXTERNAL_PARTNER` entry.
5. **Per item**:
   - Skip if `item.grant_commission == 0` (when rule `exclude_if_grant_commission_zero` is set).
   - Skip free items (`rate == 0` and `net_amount == 0`) unless rule `include_free_items` is set.
   - `match_commission_rule(plan, item_code, item_group)` (priority-aware: Item → deepest Item Group → All Items; ambiguous equal-priority ties raise).
   - Skip if no rule.
   - **Basis amount** (company currency):
     - `Net Total` → `item.base_net_amount` (fallback `item.net_amount`)
     - `Gross Profit` → `base_net_amount - posted_cost`, where posted cost is resolved from the Stock Ledger Entry for the invoice/Delivery Note; on miss it falls through to ERPNext-compatible historical valuation (`_get_incoming_rate`, FIFO/Moving Average/Standard Cost at the original invoice date/time) and, for non-stock items, the last purchase rate by Project/Cost Center. Unresolvable cost fails closed (no commission accrued) rather than inventing a cost.
     - `Fixed Amount` → `item.qty * rule.fixed_amount`
   - Skip if `basis_amount <= 0` (unless `allow_negative_basis`).
   - **Commission amount** (company currency):
     - `Fixed Per Unit` → `fixed_amount * qty`
     - `Fixed Per Line` → `fixed_amount`
     - `Fixed Per Invoice` → `fixed_amount` on the first item only
     - Slabs (if `use_slabs`) → progressive or single slab per plan's `slab_calculation_method`
     - Otherwise → `basis * rate%` (+ optional `fixed_amount * qty`)
   - Apply `min_commission` / `max_commission` caps.
6. **Per contributor**:
   - Internal (Sales Person): `split_share = allocated_percentage / 100`; commission = `item_commission * split_share`. The plan rule rate is the single commission-rate source; the native Sales Person master rate is not substituted.
   - Sales Partner (plan contributor): `item_commission * split_share`.
   - External (invoice Sales Partner): `basis * commission_rate%`.
   - Insert + submit a `Commission Entry` (status `Accrued`) with multi-currency fields and an idempotency `event_key`.

## Reversal (clawback)

- `on_cancel`: `reverse_commission_entries` creates full negative entries (append-only).
- Credit note / return: `handle_return_invoice` creates proportional negative/adjusted entries referencing the original invoice and original entry.

## Payment allocation

`Payment Entry.on_submit`/`on_cancel` → `update_commission_payment_status` allocates paid amounts to commission entries proportionally and updates `paid_amount`, `outstanding_amount`, `status` (Payable / Partially Paid / Paid).

## Slabs

`Commission Slab` rows on the plan. Applied when a rule has `use_slabs` checked. Supports `Progressive` (per-band) and `Single` (whole amount at reached tier). Field names supported: `from_amount`/`to_amount` and `min_attainment`/`max_attainment`.

## Native-overlap guard

When `block_native_hrms_overlap` is enabled, native ERPNext commission fields on the invoice's Sales Team (`commission_rate`, `incentives`) and `total_commission` are neutralized (set to 0) to prevent double counting.

## Multi-currency

Commission is always stored in company currency (`commission_basis_amount`, `earned_commission`). Transaction currency, company currency and exchange rate are persisted for audit. Plan `commission_currency_policy` (Company / Transaction / Fixed) selects the entry's `commission_currency`.

## Net Profit commission basis (architectural status)

`Net Profit` is **not** an invoice-item basis. ERPNext calculates Net Profit
from the General Ledger over a period (or reporting segment such as a Cost
Center or Project) as `Total Income - Total Expenses`. It cannot be derived
per invoice item, because overhead (rent, salaries, administration, etc.)
is not attributable to a single item.

Consequently:

- Invoice-item commission rules using `Net Profit` basis are intentionally
  blocked (`_calculate_basis` throws). Use `Gross Profit` or `Net Total`
  for invoice-item commissions.
- Commission on Net Profit must be computed at the period (or segment)
  level by reusing ERPNext's Profit and Loss Statement engine with matching
  filters, then allocated to beneficiaries per the approved distribution
  policy. It must not be derived by subtracting an arbitrary overhead share
  from a single invoice item.
- `basis` and `calculation_basis` on `Commission Rule` are synchronised in
  `CommissionPlan.validate()` (the parent controller). `Net Profit` maps to
  `Net Profit` and is kept distinct from `Gross Profit` so historical
  aggregation cannot silently mix them.

Submitted `Commission Entry` records are immutable except for payment-tracking fields (`paid_amount`, `outstanding_amount`, `status`, `payable_amount`, `paid_delta`), which are written via `frappe.db.set_value`.


## Stage 2 Target Progress (WIP, separate from commission calculation)

Target KPI progress is being decoupled into immutable progress events (see docs/stage2-target-progress-ledger-status.md). This does **not** change commission calculation/accrual/settlement formulas. Collected Net Sales target progress is derived from collection allocation events (allocation delta / ratio delta), not from commission-entry amounts.

## Sales performance and incentive calculations

The incentive architecture engines (`docs/plan-sales-performance-incentive.md`) calculate separately from the commission entry formulas above. They never change a Commission Entry.

| Module | Calculation |
|---|---|
| `sales_credit` | Primary seller credit per stream totals 100%. Partner policy is `ADDITIVE_OVERLAY` (independent overlay credit) or `SHARED_PRIMARY` (inside the exclusive allocation). A manager roll-up is `source event x rollup_credit_factor_pct / 100`. A reversal is the signed inverse of one original. |
| `performance_engine` | A measurement sums the events of one basis (reversals net out). Attainment is `achieved / target x 100`. The status uses the unrounded ratio, so a miss that rounds up to 100% stays a miss. Quota distribution allocates by largest remainder. |
| `incentive_engine` | Direct commission is `credited amount x commission_rate_pct x accelerator factor / 100`. The manager override is `basis x management_override_pct / 100` in Additive mode. In Share mode it is capped at, and deducted from, the subordinate commission. |
| `incentive_governance` | Reconciles a regenerated ledger against the persisted one, proves replay determinism, and hashes period-close evidence. |

Seven percentages stay seven fields: `quota_distribution_pct`, `credit_split_pct`, `target_credit_factor_pct`, `commission_rate_pct`, `management_override_pct`, `rollup_credit_factor_pct` and `attainment_pct`. Never reuse one field for another.

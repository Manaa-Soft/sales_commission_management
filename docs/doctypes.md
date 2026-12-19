# DocTypes Reference

## Commission Settings (Single)

Global configuration DocType. Controls app-wide settings.

| Field | Type | Notes |
|---|---|---|
| enabled | Check | Global app switch |
| default_company | Link → Company | Default context |
| engine_ownership | Select | Native / Custom / Mixed with guard |
| accounting_mode | Select | Subledger Until Settlement / Periodic Accrual |
| default_commission_currency | Select | Company / Transaction / Plan Currency |
| enable_sales_invoice | Check | Enable invoice source adapter |
| enable_payment_entry | Check | Enable collection source adapter |
| enable_pos_invoice | Check | Enable only after branch-specific POS testing |
| enable_delivery_note | Check | Optional; off by default |
| block_native_hrms_overlap | Check | Enable guarded HRMS overlap validation |
| allow_manual_adjustments | Check | Enable adjustment workflow |
| rounding_policy | Select | Company precision / configured precision |
| default_cost_center | Link → Cost Center | Optional default |
| account_mappings | Table → Commission Account Mapping | Company-specific account mappings |

## Commission Account Mapping (child table)

| Field | Type | Notes |
|---|---|---|
| company | Link → Company | Company scope |
| commission_expense_account | Link → Account | Expense account |
| accrued_commission_payable_account | Link → Account | Liability for accrued commissions |
| payroll_commission_expense_account | Link → Account | Expense account used by payroll component |
| cost_center | Link → Cost Center | Optional dimension |
| default_supplier_payment_term | Link → Payment Terms Template | Optional external settlement default |
| enabled | Check | Active mapping |

## Commission Plan

Top-level document. Holds commission rules, slabs, contributors, and targets.

| Field | Type | Notes |
|---|---|---|
| plan_name | Data (reqd) | Title field |
| enabled | Check (default 1) | Active flag |
| company | Link → Company (reqd) | Company scope |
| valid_from / valid_to | Date | Effective period |
| priority | Int (default 10) | Deterministic plan priority |
| applies_to | Select (reqd) | All / Customer Group / Specific Customer / Territory |
| customer | Link → Customer | Shown when Specific Customer |
| customer_group | Link → Customer Group | Shown when Customer Group |
| territory | Link → Territory | Shown when Territory |
| beneficiary_type | Select | Sales Person / Sales Partner / Both |
| commission_period | Select | Per Invoice / Monthly / Quarterly / Yearly |
| slab_calculation_method | Select | Progressive / Single |
| earning_event | Select | On Invoice Submit / On Delivery / On Payment |
| payout_basis | Select | Accrued / On Collection |
| hold_days | Int | Used only for hold-days policy |
| target_metric | Select | Net Sales / Gross Profit / Net Profit / Quantity / Collected Net Sales (Net Profit is a COGS baseline until Phase B) |
| stacking_policy | Select | No Stacking / Explicit Stack Groups |
| commission_currency_policy | Select | Company / Transaction / Fixed Currency |
| rules | Table → Commission Rule | Matching rules |
| slabs | Table → Commission Slab | Tiered rates |
| contributors | Table → Commission Contributor | Multi-rep split |
| targets | Table → Commission Target | Target definitions |
| remarks | Small Text | Policy notes |

Permissions: System Manager (full).

## Commission Rule (child table)

| Field | Type | Notes |
|---|---|---|
| rule_code | Data | Stable rule identifier |
| match_type | Select (reqd) | Item / Item Group / All Items |
| item_code | Link → Item | Required when Item |
| item_group | Link → Item Group | Required when Item Group |
| priority | Int (default 10) | Tie-breaking priority |
| basis | Select (reqd) | Net Total / Gross Profit / Net Profit / Fixed Amount (Net Profit is a COGS baseline until Phase B) |
| calculation_method | Select | Percentage / Fixed Per Unit / Fixed Per Line / Fixed Per Invoice |
| calculation_basis | Select | Net Sales / Gross Profit / Net Profit / Quantity / Fixed (synchronised with basis in validate()) |
| rate_percentage | Percent | Applied to basis |
| fixed_amount | Currency | Used for fixed methods |
| fixed_currency | Link → Currency | Fixed commission currency |
| commission_uom | Link → UOM | Unit for fixed-per-unit method |
| use_slabs | Check | Use plan slabs |
| min_commission | Currency | Optional floor |
| max_commission | Currency | Optional cap |
| include_freight | Check | Include configured freight/charges |
| include_free_items | Check | Free/promotional item policy |
| exclude_if_grant_commission_zero | Check (default 1) | Defaults on |
| allow_negative_basis | Check | Defaults off |
| stack_group | Data | Explicitly allowed stacking group |
| enabled | Check (default 1) | Active rule |
| grant_commission | Check (default 1) | Toggle commission on the item |

## Commission Slab (child table)

| Field | Type | Notes |
|---|---|---|
| sequence | Int (default 0) | Sort order |
| slab_name | Data | Label |
| min_attainment | Float (reqd) | Lower threshold |
| max_attainment | Float | Upper threshold (blank = no upper limit) |
| rate_percentage | Percent | Slab rate |
| fixed_bonus | Currency | Optional fixed bonus for crossing threshold |
| enabled | Check (default 1) | Active tier |

## Commission Contributor (child table)

| Field | Type | Notes |
|---|---|---|
| pool_code | Data (default INTERNAL_SALES) | Beneficiary pool |
| contributor_type | Select (reqd) | Sales Person / Sales Partner |
| sales_person | Link → Sales Person | Internal beneficiary |
| sales_partner | Link → Sales Partner | External beneficiary |
| role_type | Select | Hunter / Account Manager / Team Lead / Other |
| split_percentage | Percent (reqd) | Split percentage |
| commission_rate | Percent | Commission rate |
| commission_multiplier | Float (default 1.0) | Optional role multiplier |
| require_employee | Check | Require Employee link before payroll settlement |
| require_supplier | Check | Require Supplier link before supplier settlement |

## Commission Target (child table)

| Field | Type | Notes |
|---|---|---|
| beneficiary_type | Select (reqd) | Sales Person / Sales Partner |
| sales_person | Link → Sales Person | Individual internal target |
| sales_partner | Link → Sales Partner | External partner target |
| item_group | Link → Item Group | Optional product-family target |
| target_metric | Select (reqd) | Net Sales / Gross Profit / Net Profit / Quantity / Collected Net Sales (Net Profit is a COGS baseline until Phase B) |
| target_value | Float (reqd) | Threshold |
| target_currency | Link → Currency | Required for monetary targets |
| target_uom | Link → UOM | Required for quantity targets |
| period_type | Select (reqd) | Monthly / Quarterly / Yearly |
| monthly_distribution | Link → Monthly Distribution | Optional seasonal distribution |

## Commission Period

| Field | Type | Notes |
|---|---|---|
| company | Link → Company (reqd) | Company scope |
| period_type | Select (reqd) | Monthly / Quarterly / Yearly / Per Invoice |
| period_from / period_to | Date (reqd) | Exact period boundaries |
| fiscal_year | Link → Fiscal Year | ERPNext fiscal-year reference |
| status | Select (read-only) | Open / Closing / Closed / Reopened |
| closed_by / closed_on | Read-only | Close audit |
| reopened_by / reopened_on | Read-only | Reopen audit |
| reopen_reason | Small Text | Mandatory reason for reopening |

## Commission Entry (submittable, immutable)

Generated commission record. All fields read-only. Submitted entries cannot be modified.

| Field | Type | Notes |
|---|---|---|
| event_key | Data (unique) | Idempotency key |
| event_type | Select (reqd) | Invoice Earned / Collection / Return Adjustment / Cancellation Reversal / Manual Adjustment / Settlement Reservation / Settlement Reversal |
| company | Link → Company (reqd) | Company |
| posting_date | Date | Source event date |
| commission_period | Link → Commission Period | Period identity |
| source_doctype | Link → DocType | Source document type |
| source_name | Dynamic Link | Source document |
| source_row | Data | Source child-row name |
| source_payment_entry | Link → Payment Entry | Payment source document |
| source_payment_reference | Data | Payment Entry reference child-row identity |
| original_invoice | Link → Sales Invoice | Original sale |
| return_invoice | Link → Sales Invoice | Return/credit note reference |
| plan | Link → Commission Plan | Plan snapshot reference |
| rule | Link → Commission Rule | Rule snapshot reference |
| pool_code | Data | Beneficiary pool |
| beneficiary_type | Select | Sales Person / Sales Partner |
| sales_person | Link → Sales Person | Internal beneficiary |
| sales_partner | Link → Sales Partner | External beneficiary |
| employee | Link → Employee | Payroll mapping snapshot |
| supplier | Link → Supplier | AP mapping snapshot |
| item_code | Link → Item | Source item |
| item_name | Data | Source item name |
| item_group | Link → Item Group | Source item group snapshot |
| source_qty | Float | Original quantity |
| source_uom | Link → UOM | Transaction UOM |
| commission_qty | Float | Normalized quantity |
| commission_uom | Link → UOM | Commission UOM |
| transaction_currency | Link → Currency | Invoice currency |
| transaction_basis_amount | Currency | Basis in transaction currency |
| company_currency | Link → Currency | Company currency |
| company_basis_amount | Currency | Basis in company currency |
| conversion_rate_snapshot | Float | Original conversion rate |
| commission_currency | Link → Currency | Commission currency |
| commission_rate | Percent | Applied percentage rate |
| fixed_amount_snapshot | Currency | Applied fixed amount |
| earned_delta | Currency | Signed change in earned commission |
| payable_eligible_delta | Currency | Signed change in payable-eligible commission |
| reserved_delta | Currency | Signed change in amount reserved by settlement |
| paid_delta | Currency | Signed change in paid balance |
| reverses_entry | Link → Commission Entry | Original entry being reversed |
| settlement | Link → Commission Settlement | Settlement reference |
| accrual_batch | Link → Commission Accrual Batch | Accrual reference |
| calculation_snapshot | Long Text | Read-only calculation explanation |
| sales_invoice | Link → Sales Invoice | Source invoice |
| commission_basis | Select | Net Total / Gross Profit / Net Profit / Fixed Amount (Net Profit is a COGS baseline until Phase B) |
| commission_basis_amount | Currency | Basis × split share |
| exchange_rate | Float | Exchange rate |
| earned_commission | Currency | Final commission |
| payable_amount | Currency | Payable amount |
| collection_eligible_amount | Currency | Collection-eligible amount (unlocked by customer payment) |
| settled_amount | Currency | Actually settled (paid to beneficiary) |
| paid_amount | Currency | Paid amount (legacy alias) |
| outstanding_amount | Currency | Outstanding amount |
| status | Select | Accrued / Payable / Partially Paid / Paid / Reversed / Adjusted |
| original_entry | Link → Commission Entry | Original entry (legacy) |
| remarks | Small Text | Explanation |

Permissions: System Manager (full).

## Commission Settlement (submittable)

| Field | Type | Notes |
|---|---|---|
| company | Link → Company (reqd) | Company |
| beneficiary_type | Select (reqd) | Sales Person / Sales Partner |
| sales_person | Link → Sales Person | Internal beneficiary |
| sales_partner | Link → Sales Partner | External beneficiary |
| beneficiary | Data (read-only) | Resolved beneficiary name |
| employee | Link → Employee | Employee settlement mapping |
| supplier | Link → Supplier | Supplier settlement mapping |
| period_from / period_to | Date | Settlement period |
| commission_currency | Link → Currency | Settlement currency |
| settlement_method | Select | Additional Salary / Supplier Purchase Invoice / Manual Approved Route |
| total_earned | Currency (read-only) | Derived amount |
| total_payable | Currency (read-only) | Derived eligible amount |
| total_reserved | Currency (read-only) | Amount reserved |
| total_paid | Currency (read-only) | Derived from linked payment/payroll references |
| outstanding | Currency (read-only) | Derived balance |
| status | Select (read-only) | Draft / Submitted / Approved / Partly Settled / Settled / Cancelled |
| settlement_document_type | Link → DocType | Linked output document type |
| settlement_document | Dynamic Link | Additional Salary, Purchase Invoice, or other approved document |
| settlement_journal_entry | Link → Journal Entry | Accrued-liability clearing Journal Entry |
| entries | Table → Commission Settlement Item | Selected ledger entries |
| approval_user / approval_date | Read-only | Approval audit |
| remarks | Small Text | Comments |

## Commission Settlement Item (child table)

| Field | Type | Notes |
|---|---|---|
| commission_ledger_entry | Link → Commission Entry (reqd) | Ledger entry |
| original_source_invoice | Link → Sales Invoice | Original source invoice |
| beneficiary | Data | Beneficiary |
| earned_balance | Currency (read-only) | Earned balance |
| eligible_balance | Currency (read-only) | Eligible balance |
| reserved_amount | Currency (read-only) | Reserved amount |
| already_settled_amount | Currency (read-only) | Already settled amount |
| amount_included | Currency (reqd) | Amount included in this settlement |
| source_currency_amount | Currency | Source currency amount |
| base_currency_amount | Currency | Base currency amount |

## Commission Accrual Batch (submittable)

| Field | Type | Notes |
|---|---|---|
| company | Link → Company (reqd) | Company |
| period_from / period_to | Date (reqd) | Period |
| accrual_date | Date (reqd) | Accrual date |
| expense_account | Link → Account | Expense account |
| accrued_liability_account | Link → Account | Accrued liability account |
| cost_center | Link → Cost Center | Cost center |
| total_amount | Currency (read-only) | Total amount |
| status | Select (read-only) | Draft / Submitted / Cancelled |
| journal_entry | Link → Journal Entry (read-only) | Journal Entry link |
| items | Table → Commission Accrual Batch Item | Items |

## Commission Accrual Batch Item (child table)

| Field | Type | Notes |
|---|---|---|
| commission_ledger_entry | Link → Commission Entry (reqd) | Ledger entry |
| accrual_amount | Currency (reqd) | Accrual amount |
| commission_expense_account | Link → Account | Expense account |
| accrued_liability_account | Link → Account | Accrued liability account |
| cost_center | Link → Cost Center | Cost center |
| project | Link → Project | Project |

## Script Reports

All reports are `Report` DocType entries of type `Script Report` (one folder under `report/<name>/` with `.py`/`.json`/`.js`). Run via the Frappe Report list or the Workspace shortcuts.

| Report | Purpose |
|---|---|
| Commission Register | Ledger entries with filters (company, period, beneficiary, item, plan, status) |
| Commission Accrual Register | Accrual batch items and posted Journal Entries |
| Commission by Item | Commission grouped by item |
| Commission by Item Group | Commission grouped by item group |
| Commission by Plan | Commission grouped by commission plan |
| Commission Expense Analysis | Expense account impact |
| Commission GL Reconciliation | GL vs commission ledger reconciliation |
| Commission Payable Aging | Payable aging by beneficiary |
| Commission ROI by Item Group | ROI analysis by item group |
| Collection-Based Commission | Commission earned on collections (payout_basis = On Collection) |
| Gross Profit vs Commission | Gross profit vs commission comparison |
| Payment Allocation Register | Payment Entry allocations to commission entries |
| Returns & Clawbacks | Return/credit-note adjustments and reversals |
| Sales Partner Commission Statement | External partner statement |
| Sales Person Commission Statement | Internal sales person statement |
| Sales Person Performance | Sales person performance vs targets |
| Settlement Register | Settlement documents and linked entries |
| Settlement Variance Report | Settlement variance analysis |
| Slab Achievement | Slab tier attainment |
| Target Achievement | Target attainment vs targets |

## Workspace

DocType: `Workspace` (name: "Sales Commission Management"). Standard workspace (`standard = 1`), icon `percent`, module `Sales Commission Management`. Provides sidebar navigation (Plans & Rules, Commission Ledger, Settlements, Periods & Targets, Settings) and shortcuts to 18 of the 20 Script Reports. Synced to the site by `bench migrate`.

## Commission Collection Event (child table)

Child table on `Commission Entry` (`collection_events` field). Immutable audit record of each payment event that affects collection eligibility.

| Field | Type | Purpose |
|-------|------|---------|
| `event_key` | Data (unique) | Idempotency key: `entry|payment_entry|payment_reference|Collection/Reversal` |
| `payment_entry` | Link (Payment Entry) | The triggering payment |
| `payment_reference` | Data | Payment Entry Reference row name |
| `posting_date` | Date | Payment posting date |
| `party_account_currency` | Link (Currency) | Currency of the original allocation |
| `invoice_currency` | Link (Currency) | Sales Invoice currency |
| `commission_currency` | Link (Currency) | Commission currency (from plan policy) |
| `company_currency` | Link (Currency) | Company currency |
| `allocated_amount` | Currency (party) | Allocated amount in party account currency |
| `invoice_currency_allocated` | Currency (invoice) | Allocated amount converted to invoice currency |
| `company_currency_allocated` | Currency (company) | Allocated amount converted to company currency |
| `collection_ratio` | Percent | Cumulative collection ratio at time of event |
| `eligibility_delta` | Currency (commission) | Change in collection eligibility from this event |
| `is_reversal` | Check | 1 if the payment was cancelled |

**Immutability**: Once inserted, no field may be modified or deleted (enforced by child controller `commission_collection_event.py` and parent `Commission Entry.validate`).

**Idempotency**: The unique `event_key` constraint prevents duplicate events. Repeated hook execution skips existing events.


## Commission Target Progress Event (Stage 2, WIP)

Standalone immutable DocType for per-target KPI progress movements (invoice credit, return/cancel reversals, collection credit/reversal). Not a commission/accrual/settlement record.

Key fields: `event_key` (unique idempotency key), `source_event_key`, `event_type`, `calculation_status`, `posting_date`, `company`, `commission_plan`, `commission_target_row_id`, beneficiary fields, source document/row/payment/allocation refs, metric/currency/qty/credited values, `target_config_hash`, `is_reversal`, `reverses_event`, `attribution_snapshot`, `calculation_snapshot`.
Rules:
- Immutable after insert (no updates/deletes except controlled admin cleanup where explicitly allowed by controller policy).
- Idempotent insert by event_key; conflicting payload => fail closed.
- Collected Net Sales progress is generated from standalone allocation events only (not invoice submit/return invoice events).

## Commission Collection Allocation Event (Stage 2, WIP)

Standalone immutable ledger for customer collection allocation movements used by Collected Net Sales target progress. Not a commission/accrual/settlement record.

Key fields: `event_key`, `allocation_operation_id`, `operation_type`, posting/reference/company fields, invoice/payment refs, previous/new allocation amounts, deltas, `collection_ratio_delta`, `new_collection_ratio`, `is_reversal`, `calculation_snapshot`.
Rules:
- Immutable/idempotent by event_key.
- Generated from shared allocation-operation logic (no separate FX/allocation math path).
- Standalone path supports invoices with zero Commission Entries.

## Commission Settings (Stage 2 field)

- `target_progress_cutover_date` (Date, optional): when set, target performance/achievement partitions buckets by this date (legacy before cutover, progress-event aggregation on/after cutover). Blank = legacy behavior. Read errors fail closed (missing schema field treated as pre-migration).

## Commission Target Achievement (Stage 2, WIP)

Aggregated target achievement snapshot per beneficiary/period. Child details link source documents.

Key fields: `commission_plan`, `commission_target`, `beneficiary_type`, `beneficiary`, `target_metric`, `period`, `period_from`, `period_to`, `fiscal_year`, `target_value`, `target_currency`, `target_uom`, `actual_value`, `variance`, `achievement_pct`, `remaining`, `status`, `credit_method`, `incomplete`, `calculated_on`, `company`, `expected_progress_pct`, `pacing_variance_pct`, `data_source`, `details` (child table → Commission Target Achievement Detail).

## Commission Target Achievement Detail (Stage 2, WIP)

Per-target source-line detail rows within a target achievement record.

Key fields: `commission_entry`, `source_doctype`, `source_document`, `source_row`, `posting_date`, `item_code`, `item_group`, `source_quantity`, `quantity_in_target_uom`, `net_sales`, `cogs`, `gross_profit`, `beneficiary_share`, `credited_achievement`, `adjustment_type`, `source_kind`, `progress_event`, `event_key`, `event_type`, `credited_amount`, `credited_quantity`, `target_currency`, `company_currency`, `target_uom`, `currency`, `is_excluded`, `exclusion_reason`.

## Native-overlap hook

`Commission Settings.block_native_hrms_overlap` gates the `before_submit` hook `neutralize_native_commission` on `Sales Invoice` (and `before_update_after_submit` -> `neutralize_native_commission_on_update`), which zeroes native ERPNext commission fields on the Sales Team to prevent double counting. See `docs/hooks.md`.\n
## Commission Payout Event (submittable, immutable)

Immutable payout event ledger. Records actual commission disbursements with full FX snapshots and evidence levels.

| Field | Type | Notes |
|---|---|---|
| event_key | Data | Deterministic idempotency key |
| event_type | Select | Payout / Payout Reversal / Recovery / Recovery Reversal / Manual Adjustment |
| posting_date | Date | Event posting date |
| evidence_level | Select | Payroll Accrued / Payroll Bank Entry / Bank Reconciled / Manual Evidence / ERP Payment Voucher |
| settlement | Link → Commission Settlement | Linked settlement |
| settlement_item | Data | Settlement item row name |
| commission_entry | Link → Commission Entry | Linked commission entry |
| company | Link → Company | Company scope |
| beneficiary_type | Data | Beneficiary type |
| beneficiary | Data | Beneficiary |
| source_doctype | Link | Source document type |
| source_name | Dynamic Link | Source document |
| source_row | Data | Source row identity |
| reversal_of | Link → Commission Payout Event | Original event for reversals |
| recovery_of | Link → Commission Payout Event | Original payout for recoveries |
| source_currency | Link → Currency | Source currency |
| source_amount | Currency | Source amount |
| settlement_currency | Link → Currency | Settlement currency |
| settlement_amount | Currency | Settlement amount |
| commission_currency | Link → Currency | Commission currency |
| commission_amount | Currency | Commission amount |
| company_currency | Link → Currency | Company currency |
| company_amount | Currency | Company amount |
| salary_slip | Link → Salary Slip | Payroll Salary Slip reference |
| payroll_entry | Link → Payroll Entry | Payroll Entry reference |
| disbursement_date | Date | Actual disbursement date |
| disbursement_amount | Currency | Actual disbursed amount |
| remarks | Small Text | Audit remarks |
| evidence_attachment | Attach | Supporting evidence file |

## Attribution (module)

Shared historical attribution resolver (`attribution.py`). Provides explicit statuses for frozen Commission Plan attribution snapshots:

| Status | Meaning |
|---|---|
| VALID | Frozen snapshot is valid and complete |
| LEGACY_NO_SNAPSHOT | Legacy document without attribution snapshot |
| MISSING_REQUIRED | Required attribution snapshot is missing |
| CORRUPT | Attribution snapshot is malformed |
| UNREADABLE | Could not read attribution snapshot |
| AMBIGUOUS | Attribution snapshot is ambiguous |

Used by both commission_entry and commission_period flows for historical eligibility resolution.

## Sales Credit Event (submittable, immutable)

Durable sales credit ledger row. It records one recipient's credit for one source row under one frozen policy. It is evidence, not a payable document. It is never cancelled, and it is never edited after submission. A source invoice cancellation posts a linked reversal event.

`autoname = field:event_key`, so the document name is the identity hash. The `event_key` field is also `unique`, so the database rejects a duplicate identity.

| Field | Type | Notes |
|---|---|---|
| source_doctype / source_document / source_row | Data | Source identity (Sales Invoice row) |
| credit_rule | Data | Frozen rule name |
| credit_rule_version | Data | Frozen Commission Plan Version |
| rollup_policy_version | Data | Frozen roll-up policy (roll-up events only) |
| credit_type | Select | Direct / Split / Team Roll-up / Management Roll-up / Partner Overlay |
| credit_pool | Select | PRIMARY_SELLER / TEAM_ROLLUP / PARTNER_OVERLAY |
| credit_stream_key | Data | Allocation stream (the frozen attribution id) |
| recipient_type | Select | Sales Person / Sales Partner / Position / Team |
| recipient_id | Data | Recipient name |
| position / position_assignment | Data | Frozen seat evidence, never resolved live |
| company / region / item_code / item_group / customer | Link or Data | Frozen transaction dimensions |
| metric | Data | Measurement metric (Net Sales) |
| credit_split_pct | Float | Allocation percentage |
| credited_quantity / credited_amount | Float / Currency | Measurement share, company currency |
| currency / uom | Link / Data | Measurement currency and unit |
| event_key | Data (unique) | Deterministic identity (SHA-256) |
| event_type | Select | Credit / Reversal |
| reverses_event | Data | Original event (reversal only) |
| derived_from_credit_event | Data | Source event for derived roll-up credit |
| cumulative_reversed_amount / cumulative_reversed_quantity | Float | Identity discriminator for successive partial reversals |
| calculation_snapshot | Code (JSON) | Immutable calculation evidence |

Rules:

- `validate` re-derives the identity and rejects a mismatched payload, an invalid event type, and a reversal without an original (or a credit that reverses).
- `on_cancel` and `on_update_after_submit` reject any change. Use a reversal event.
- Permissions are read-only for all roles. The engine inserts with `ignore_permissions` inside the source transaction.
- A source invoice cancellation posts reversals from the persisted originals regardless of the current feature flag or cutover date. Those settings govern new generation only.
- Recorded limitation: the attribution snapshot does not yet freeze the participant-to-position mapping, so events carry no position evidence and manager roll-ups cannot yet be derived from them.
- Retention and audit: submitted events are never deleted or cancelled (no role holds delete or cancel permission). Corrections are linked reversals, and the ledger is retained with its source documents. Authorized roles read and export it through the read-only Sales Credit Register report.
- Quantity fields are rounded and reconciled at UOM precision (6 decimals), not at the GL currency precision.

## Organization model (Stage 2 architecture plan)

Effective-dated organizational records. Every question is resolved as of a date by `organization.py`, never from today's rows. Windows are inclusive on both ends (`Valid From <= date <= Valid To`), an empty Valid To is open-ended, and dates are date-only, so no timezone conversion is involved.

| DocType | Key fields | Purpose |
|---|---|---|
| Sales Position | position_name (unique), company, enabled, description | Organizational seat |
| Sales Position Assignment | position, participant_type (Sales Person / Sales Partner), participant, valid_from, valid_to | Who holds a seat, when. Overlapping assignments fail closed |
| Sales Organization Unit | organization_unit_name, company, enabled | Persistent organizational group |
| Sales Organization Unit Membership | organization_unit, position, is_leader, valid_from, valid_to | Seats in a unit |
| Sales Position Relationship | parent_position, child_position, relationship_type (Reporting / Quota Roll-up / Commission Roll-up), valid_from, valid_to | Hierarchy. Reporting never grants commission credit |
| Sales Territory Alignment | position or organization_unit, territory, item_group, customer_group, channel, valid_from, valid_to | Effective scope of a seat or unit |

## Commission Settings - cutover fields

| Field | Type | Notes |
|---|---|---|
| snapshot_required_from | Date | v7 attribution snapshot cutover for invoices |
| target_progress_cutover_date | Date | Target progress event cutover |
| enable_sales_credit_ledger | Check | Enables durable Sales Credit Events (default off) |
| sales_credit_cutover_date | Date | First posting date that generates credit. Required when the ledger is enabled |

There is no automatic backfill for any cutover.
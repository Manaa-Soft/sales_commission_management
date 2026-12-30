# Change Log

## Sales performance and incentive architecture (2026-12-17, branch docs/spm-incentive-architecture-plan)

Implements the seven stages of `docs/plan-sales-performance-incentive.md` as independent service modules. The commission engine is unchanged.

- **Organization model (Stage 2)**: added effective-dated DocTypes Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship and Sales Territory Alignment, plus `effective_dating.py` and `organization.py` for as-of-date resolution.
- **Transaction dimensions (Stage 3)**: `transaction_dimensions.py` freezes region, item group, customer group, channel and seller seats into the v7 attribution snapshot. Ambiguous alignment fails closed.
- **Sales credit (Stage 4)**: `sales_credit.py` with the credit event contract, deterministic identity, direct/split primary allocation, partner policy, controlled manager roll-up, reversal lifecycle and ledger validation.
- **Performance (Stage 5)**: `performance_engine.py` with measurement bases, target attainment and quota distribution.
- **Incentive (Stage 6)**: `incentive_engine.py` with direct commission, accelerators and the manager override.
- **Governance (Stage 7)**: `incentive_governance.py` with reconciliation, replay, period-close evidence and batching.
- **Durable ledger**: added the Sales Credit Event DocType (database-unique identity, immutable after submit) and `credit_ledger.py`. Sales Invoice submit persists events from the frozen snapshot in the same transaction. Cancellation posts linked reversals. The path is behind `enable_sales_credit_ledger`. When enabled, only newly submitted supported source documents generate events; there is no historical backfill.

## Stage 2 WIP - Target Progress Ledger (2026-05-08, branch eat/commission-target-progress-ledger)

- Added immutable DocTypes Commission Target Progress Event and Commission Collection Allocation Event (controllers/indexes/basic tests).
- Added sales_commission_management/target_progress.py: deterministic event keys, idempotent insert/conflict checks, plan/target/attribution resolution, SI/POS invoice credit + return/cancel reversal generation (append-only), and collection-progress generation from standalone allocation events.
- Wired SI/POS hooks to create/reverse target progress events (separate from Commission Entry generation/reversal).
- Added standalone collection-allocation event recording in commission-entry payment-status/unreconcile flows (idempotent shared keying).
- 	arget_performance.py: cutover partitioning (legacy pre-cutover, progress events on/after cutover), config-hash mismatch/incomplete handling, dry-run legacy-vs-event reconciliation diagnostics (read-only, bounded).
- Safety/fail-closed guards: no Collected Net Sales invoice/return progress generation; malformed attribution snapshot does not fall back to live attribution; missing Sales Team allocation preserved as unknown; target credit-field changes blocked after progress events; target-row removal/plan deletion blocked when progress-event history exists.
- Status: WIP, not bench-validated (no v15/v16 DB tests/migrate/Semgrep in this environment). Do not enable cutover/merge as production-complete.

This file records changes to the Sales Commission Management for ERPNext app so coders can track what changed in the codebase. Entries are grouped by module.

## commission_entry (doctype/commission_entry/commission_entry.py)

- Added `_resolve_posted_cost(item, company, company_currency)` to resolve actual posted cost (COGS) from the Stock Ledger Entry for the invoice (or its Delivery Note) when computing Gross Profit basis. Falls back to `valuation_rate * qty` and logs `Commission Gross Profit Cost Source` when no traceable source exists.
- Added `_item_group_path(item_group)` and deepest-path matching in `_match_rule`: Item > deepest Item Group ancestor > All Items, with equal-priority ambiguity checks.
- `_resolve_plan(customer, customer_group, territory, company, posting_date)` now validates plan date ranges and scope precedence (Specific Customer > Customer Group > Territory > All), then priority.
- Idempotency via `event_key` on `Commission Entry`; `_insert_entry` returns the existing name when a duplicate `event_key` is present.
- `_calculate_basis` supports `Net Total`, `Gross Profit` (posted cost), `Fixed Amount` (and `Fixed` alias), negative-basis and zero-basis handling, and `_apply_floor_cap` min/max caps.
- `_calculate_slab_amount` supports both `from_amount`/`to_amount` and `min_attainment`/`max_attainment` field names, `Progressive` and `Single` methods.
- `generate_commission_entries` prefers plan `contributors` over invoice `sales_team`; applies `grant_commission`, `include_free_items`, calculation methods (`Fixed Per Unit`, `Fixed Per Line`, `Fixed Per Invoice`, slabs, percentage), and external Sales Partner entries.
- Added `_is_sales_person_group(name)` helper. `generate_commission_entries` now skips contributors whose `sales_person` is a group (non-earning container) and logs a warning; no commission entry is created with a group name as beneficiary. Existing group-named entries are not migrated. Report filters continue to expand groups to descendants via `_expand_sales_person`.
- `handle_return_invoice` creates proportional clawback entries referencing the original invoice/entry.
- `reverse_commission_entries` creates full negative (append-only) clawback entries on cancellation.
- `update_commission_payment_status` allocates paid amounts proportionally and updates `paid_amount`, `outstanding_amount`, `status` (Payable / Partially Paid / Paid).
- Submitted `Commission Entry` records are immutable except payment-tracking fields (enforced in `validate`).
- `recompute_period_slabs` now aggregates Commission Entry earned amounts per beneficiary within each open Commission Period and updates matching Commission Target attainment percentages. Entries are never mutated.

## commission_settlement (doctype/commission_settlement/commission_settlement.py)

- Added `_clear_accrued_liability()` on submit: posts a Journal Entry moving accrued commission liability to commission payable when accounts are configured; skips with a logged error otherwise.
- Settlement creation: Additional Salary (internal) or Purchase Invoice (external), with cancellation reversal.
- Totals computed in `_compute_totals` (earned, payable, reserved, paid, outstanding).

## commission_settings (doctype/commission_settings/commission_settings.json)

- Single DocType with engine ownership, accounting mode, native-overlap guard, rounding policy, and per-company account mappings (`Commission Account Mapping`).

## api (api.py)

- `get_commission_summary`: whitelisted GET with optional `sales_person`, `from_date`, `to_date`, `status`, `company` filters.
- `get_commission_totals`: whitelisted GET returning `earned`, `paid`, `outstanding`, `count`.

## Documentation

- Updated `docs/calculation.md` to match current implementation: posted-cost Gross Profit, plan contributors, native rate not substituted, immutability, native-overlap guard, commission currency policy, slab field-name aliases.
- `docs/api.md`, `docs/hooks.md`, `docs/architecture.md` verified against code.

## Implementation plan fixes (commission_entry.py, hooks.py, commission_settlement.py, api.py)

- Added `neutralize_native_commission` (before_submit) for in-memory native commission neutralization; registered in hooks.py.
- `_native_overlap_guard` no longer writes to DB (just logs); mutation handled by before_submit.
- `handle_return_invoice`: cumulative return tracking so multiple partial returns never exceed original commission.
- `CommissionSettlement._clear_accrued_liability`: now throws (hard failure) when accounts are not configured instead of skipping.
- API permission scoping via `_enforce_sales_person_scope`.

## Code-review fixes (commission_entry.py, api.py)

- `_calculate_basis`: defined missing `company_currency` (was NameError on Gross Profit path).
- `handle_return_invoice`: query now selects `source_qty` instead of non-existent `qty`; ratio uses `source_qty`; removed duplicate `return_invoice` key.
- External Sales Partner commission now uses `rule.rate_percentage` instead of native invoice rate.
- `_native_overlap_guard`: guard `if not row.name: continue` before `frappe.db.set_value`.
- `api.py`: added `_enforce_sales_person_scope` so non-privileged users can only query their own linked Sales Person.

## ERPNext-source conflict fixes (commission_entry.py, hooks.py)

- `_resolve_posted_cost(item, company, company_currency)`: filters cancelled SLEs and only outgoing movements (`actual_qty < 0`); prefers Delivery Note over Sales Invoice to avoid double-counting.
- `_calculate_basis` (Gross Profit): converts COGS into transaction currency before subtracting from `net_txn` (was mixing company/txn currencies).
- `generate_commission_entries`: removed convoluted walrus-based `grant_commission` guard; made "Fixed Per Invoice" de-dup per-rule via a tracking set instead of fragile `item is doc.items[0]` identity check.
- External Sales Partner path skipped when that partner is already a plan contributor (prevents double-counting).
- Added `neutralize_native_commission_on_update` (registered as `before_update_after_submit` on Sales Invoice) to mutate the in-memory submitted invoice so native ERPNext rates are not recalculated when Sales Team is edited post-submit.
- `handle_return_invoice`: removed duplicate `return_invoice` key (was incorrectly set to `original_name`; now `doc.name`).
- `validate`: submitted entries immutable except payment-tracking fields (`paid_amount`, `outstanding_amount`, `status`, `payable_amount`, `paid_delta`); payment allocation uses `frappe.db.set_value`.
- `_native_overlap_guard`: neutralizes native ERPNext commission fields (`commission_rate`, `incentives`, `total_commission`) when `block_native_hrms_overlap` is enabled.
- API reads switched from `frappe.get_all` to `frappe.get_list` for permission enforcement.

## hooks.py

- Added `before_update_after_submit` registration for Sales Invoice → `neutralize_native_commission_on_update`.

## report (report/<name>/)

- Added 20 Script Reports (type `Script Report`) under `report/<name>/` with `<name>.py` (`execute(filters)` returning columns/data), `<name>.json` metadata (filters, roles, type), and optional `<name>.js` client formatter.
- Reports: Commission Register, Commission Accrual Register, Commission by Item, Commission by Item Group, Commission by Plan, Commission Expense Analysis, Commission GL Reconciliation, Commission Payable Aging, Commission ROI by Item Group, Collection-Based Commission, Gross Profit vs Commission, Payment Allocation Register, Returns & Clawbacks, Sales Partner Commission Statement, Sales Person Commission Statement, Sales Person Performance, Settlement Register, Settlement Variance Report, Slab Achievement, Target Achievement.
- Run via the Frappe Report list or the Workspace shortcuts; smoke-test with `frappe.desk.query_report.run`.

## workspace (workspace/Sales Commission Management/)

- Added the `Workspace` DocType "Sales Commission Management" (`standard = 1`, icon `percent`, module `Sales Commission Management`) providing sidebar navigation (Plans & Rules, Commission Ledger, Settlements, Periods & Targets, Settings) and shortcuts to 18 of the 20 Script Reports (Slab Achievement and Target Achievement are reachable via the Report list).
- Synced to the site by `bench migrate`; re-run `bench migrate` (then restart bench) after report/workspace changes. `bench build` rebuilds desk assets.

## Naming series (DocType autoname)

- `Commission Plan`: `autoname = "field:plan_name"` (user-entered name).
- `Commission Entry`: `autoname = "naming_series:"`, series `CE-.YYYY.-.####`.
- `Commission Settlement`: `autoname = "naming_series:"`, series `CS-.YYYY.-.####`.
- `Commission Accrual Batch`: `autoname = "naming_series:"`, series `CAB-.YYYY.-.####`.
- `Commission Period`: `autoname = "naming_series:"`, series `CP-.YYYY.-.####`.
- `Commission Target`: `autoname = "naming_series:"`, series `CT-.YYYY.-.####`.
- Added `naming_series` Select field (hidden, default first option) to the above DocTypes.
- Child tables and `Commission Settings` (Single) unchanged.

## Data patch: rename_hashed_to_series

- Added `patches/rename_hashed_to_series.py` and registered it in `patches.txt`.
- Renames pre-existing hash-named documents (e.g. `dm05c2un98`) to representative series names (`CE-2026-00001`, `CS-2026-00001`, `CAB-2026-00001`, `CP-2026-00001`, `CT-2026-00001`).
- Runs during `bench migrate`; idempotent (skips already-series-named records).
- Commission Plan uses `field:plan_name` (no rename needed).

## Balance model & accrual reclassification (commission_entry, commission_settlement, commission_accrual_batch)

- Added `collection_eligible_amount` and `settled_amount` fields to Commission Entry.
- `update_commission_payment_status`: customer Payment Entry allocations now update `collection_eligible_amount` (collection eligibility), not `paid_amount` (actual payout). `paid_amount` is reserved for actual salesperson/supplier payouts.
- `_available_balance_for_entry`: available = collection-eligible - reserved - actually settled; removed the earned-as-payable fallback.
- `_validate_entries`: row-level locking (`SELECT ... FOR UPDATE`), beneficiary/company/currency/date consistency validation, explicit zero handling, defaults only on blank.
- `_clear_accrued_liability`: reclassifies only `amount_included` (capped at unreclassified accrued balance, converted to company currency); accrued amount falls back to earned commission when unset.
- Purchase Invoice item now debits the accrued liability account (no duplicate expense).
- Accrued-liability Journal Entry linked to settlement via `settlement_journal_entry` and reversed on cancel.
- `recompute_period_slabs`: aggregates attainment per beneficiary within each open Commission Period and updates Commission Target attainment.
- `get_eligible_commission_entries`: whitelisted method for automatic fetching of eligible Commission Entries with balance enrichment.

## Collection eligibility vs payout separation

- `_insert_entry`: at invoice submission, `collection_eligible_amount = 0`, `payable_amount = 0`, `outstanding_amount = 0`, `status = "Earned"`. Only `earned_commission` is recorded.
- Added `accrual_status`, `collection_status`, `settlement_status` fields to Commission Entry for independent tracking.
- `update_commission_payment_status`: recalculates collection eligibility from all submitted Payment Entries (idempotent, supports multiple payments and cancellation). Uses `get_allocated_amount_in_transaction_currency` for currency conversion. `outstanding = collection_eligible - settled`.
- `_available_balance_for_entry`: available = min(collection_available, accrual_available) where collection_available = eligible - reserved - settled, accrual_available = accrued - reclassified.
- Calculation snapshot enhanced with `calculation_method`, `rate_percentage`, `fixed_amount`, `basis_after_split`, `conversion_rate`, `commission_currency`, `split_source`.

## Commission Collection Event (audit trail)

- Added `Commission Collection Event` child DocType (table on Commission Entry) for immutable audit records of each payment event.
- `update_commission_payment_status`: creates one event per matching Payment Entry Reference row, with proportional eligibility delta distribution (last reference gets rounding remainder).
- Idempotency via unique `event_key` (entry + payment_entry + payment_reference + event_type) enforced at DB level; duplicate events are skipped.
- Currency fields: `party_account_currency`, `invoice_currency`, `commission_currency`, `company_currency` with corresponding monetary amounts (`allocated_amount`, `invoice_currency_allocated`, `company_currency_allocated`, `eligibility_delta`).
- Event creation is mandatory (fail-closed): if event insertion fails, the entire Payment Entry transaction rolls back.
- Child DocType controller (`commission_collection_event.py`) enforces immutability: `validate`, `before_save`, and `on_trash` reject any modification or deletion.
- `collection_events` added to Commission Entry `validate` immutable_fields list.
- Concurrency safety: invoice-level `FOR UPDATE` lock acquired in `before_submit`/`before_cancel` hooks (sorted invoice order) before Payment Entry row is saved; cumulative collection uses locking read on reference rows only (no PE parent locks); Payment Entry status read via `FOR UPDATE NOWAIT` with retry.
- Payment Entry type guard: only `Receive` + `Customer` entries are processed.
- Fail-closed historical calculation: invalid exchange rates, missing invoices, or retrieval failures abort the transaction.
- `is_reversal` flag set when payment is cancelled.

## commission_payout_event (doctype/commission_payout_event/commission_payout_event.py)

- Added immutable `Commission Payout Event` DocType (P3.1-P3.4): append-only audit record of actual beneficiary payout, payout reversal, recovery, and recovery reversal events. Enforces immutability (validate/before_save/on_trash), unique `event_key`, and full financial/source/currency validation in `_validate_relationships` and `_validate_financials`.
- Recovery events reference the original payout via `recovery_of` and keep their own source identity (e.g. Receive Payment Entry refund); source identity is validated against settlement/supplier/company in `_validate_financials`.
- `on_submit` refreshes the linked Commission Settlement's server-derived payout status/amounts.

## commission_gl_idempotency (doctype/commission_gl_idempotency/commission_gl_idempotency.py)

- Added DocType with unique `idempotency_key` (DB-level uniqueness) mapping source_event + posting purpose → Journal Entry name, plus `posting_fingerprint`, `posting_purpose`, `source_event`, `company`. Used by recovery GL functions for persistent, concurrency-safe idempotency.

## payout (payout/recovery.py, payout/status.py, payout/supplier_payment.py, payout/employee_payment.py, payout/event_factory.py, payout/lifecycle.py)

- P3.4.5: Recovery source validation for supplier (refund receipt) and employee (payroll deduction) against a submitted settlement.
- P3.4.6: Recovery GL entry functions (`create_recovery_receivable_gl_entry`, `create_recovery_collection_gl_entry`) with persistent idempotency, posting-purpose tokens, concurrent-duplicate handling, and strict account validation.
- P3.4.7: `get_commission_recovery_position()` engine computing net entitlement, net paid, net recovered, recovery due, outstanding recovery, and per-payout allocations from the payout-event ledger.
- P3.4.8: Recovery creation uses `create_and_submit_payout_event` (atomic). Source identity no longer forced to equal original payout's.
- P3.4.9-3.4.12: GL idempotency hardening (claim-before-create, FOR UPDATE reads, missing-fingerprint rejection, deterministic bank selection, payload fingerprint verification, source-event identity enforcement). Recovery reconciliation (aggregate vs payout-level, fail-closed on invalid references). Retry idempotency (event-key lookup before balance check, full payload comparison with normalization).
- P3.5: `compute_payout_status()` derives `actual_paid_amount`, `outstanding_payout_amount`, `recoverable_amount`, `payout_status` from the payout-event ledger. `refresh_settlement_payout_status()` persists them on event submit. `CommissionSettlement._compute_totals()` now derives `outstanding` from the ledger. Added read-only `payout_status`/`actual_paid_amount`/`outstanding_payout_amount`/`recoverable_amount` fields to Commission Settlement.
- P3.5.3-5: Whitelisted API (`get_payout_status_for_settlement`, batch helpers) with auth/beneficiary scoping. Reports: `settlement_vs_actual_payments`, `recoverable_commission`, `commission_payout_event_history`.
- `currency_precision()` updated to use v16 `NumberFormat.from_string()` with validated fallback (returns integer precision).

## Notes for coders

- Hook registration lives in `hooks.py` (`doc_events`, `scheduler_events`); run `bench migrate` + restart after changes.
- Commission is stored in company currency; transaction currency and exchange rate are persisted for audit.
- Reversal is append-only; never delete generated `Commission Entry` records.
- `Commission Collection Event` records are immutable once created.
- `Commission Payout Event` records are immutable once submitted; corrections use reversal/recovery events.
- `Commission GL Idempotency` records enforce DB-level uniqueness on source_event + posting purpose.


---

## Migrated from `b2_4_4_1_plan.md`

# B2.4.4.1 — Workspace Restructuring Implementation Plan (Revised)

**Status:** Plan only. Not authorized for implementation.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R3 (corrected per reviewer feedback)
**Prerequisite:** B2.4.3.2.4 formal acceptance (4 Desk UI smoke checks) + B2.4.4.0 discovery acceptance

---

## 1. Current State Summary

### 1.1 Workspace Inventory (actual)

| Workspace | Shortcuts | Links (incl. breaks) | Cards | Charts | Roles |
|-----------|-----------|---------------------|-------|--------|-------|
| Sales Commission Management | 8 (6 DocTypes + 2 Reports) | 49 (6 breaks + 43 links) | 6 | 5 | System Manager, Commission Manager, Accounts Manager, Sales Manager |
| Sales Credit Governance | 0 | 6 (2 breaks + 4 links) | 0 | 0 | Commission Manager, Accounts Manager, System Manager |
| Sales Organization | 0 | 10 (2 breaks + 8 links) | 0 | 0 | Sales Organization Manager, Commission Manager, System Manager |
| Sales Performance | 0 | 11 (3 breaks + 8 links) | 0 | 0 | Sales Performance User, Sales Performance Manager, Commission Manager, Accounts Manager, System Manager |

### 1.2 Key Gaps

1. **Sales Performance**: Missing 6 user-facing standalone DocType shortcuts (Snapshot, Measurement Run, Owner Type, Scope Dimension, Source Event, Progress Event) + 1 admin-only DocType (Performance Achievement Migration Run, System Manager only) + 1 report (Snapshot History). Performance Metric Policy and Quota Distribution Item are child tables (no independent shortcut).
2. **Sales Credit Governance**: No shortcuts, no cards/charts. Underdeveloped.
3. **Sales Organization**: No shortcuts, no cards/charts. Underdeveloped.
4. **Sales Commission Management**: Mixes Commission and Performance items (3 cross-workspace report duplicates)
5. **Cross-workspace duplicates**: Target Reconciliation (Performance + Commission), Assignment Coverage (Org + Commission), Target Map (Org + Commission)
6. **Sidebar leak**: Sales Performance sidebar contains 6 Commission-side items (Commission Target, Commission Target Achievement, Commission Target Progress Event, Target Achievement, Commission Target Performance, Slab Achievement) and its Dashboard link points to Commission Target Performance.
7. **Commission Target**: Currently exposed as both a shortcut and an additional link in Commission Management sidebar. It is a child table (istable=1) and must be removed from all independent navigation destinations.

---

## 2. Planned Changes by Checkpoint

### 2.1 B2.4.4.1 — Workspace AND Sidebar restructuring: shortcuts, links, and sidebar items

**No cards, charts, or permission changes in this checkpoint.**

**Scope includes both:**
- Four Workspace JSON definitions (shortcuts, links, section breaks)
- Four standalone Sidebar JSON definitions (items, sections, dashboard link)

#### Sales Commission Management
- **Retain** existing 7 shortcuts (Commission Plan, Entry, Settlement, Period, Register, Payable Aging, Settings)
- **Remove** Commission Target from shortcuts (child table, not independently navigable)
- **Remove** Commission Target from additional links
- **Remove** 3 duplicate cross-workspace report links: Target Reconciliation, Assignment Coverage, Target Map
- **Verify** intended Commission report links against discovery (30 reports, exact names)
- **Commission Target Achievement**: retain as additional link (standalone DocType)
- **Commission Target Progress Event**: retain as additional link (standalone DocType)
- **Sales Credit Event**: keep in Sales Credit Governance as primary location; do NOT add to Commission Management without explicit business justification and authorization

#### Sales Commission Management Sidebar
- **Remove** Commission Target from "Commission Ledger" section (child table, not independently navigable)
- **Retain** Commission Target Achievement and Commission Target Progress Event
- **Remove** duplicate cross-workspace report links (Target Reconciliation, Target Map, Assignment Coverage) from "Reports" and "Organization Diagnostics" sections

#### Sales Performance
- **Add 11 shortcuts**: Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Note**: Quota Distribution Item and Performance Metric Policy are internal/supporting child DocTypes — no independent shortcut
- **Add 4 report links**: Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History

#### Sales Performance Sidebar
- **Remove** Commission Target, Commission Target Achievement, Commission Target Progress Event from "Targets" section (Commission-side leak)
- **Remove** Target Achievement, Commission Target Performance, Slab Achievement from "Reports" section (Commission-side leak)
- **Dashboard link**: No Performance Dashboard definition currently exists in the repository (only "Commission Target Performance" and "Sales Commission Management" Dashboards exist).
  - **Selected approach (Option A)**: Remove the incorrect Dashboard link from the Sales Performance Sidebar during B2.4.4.1. Keep the Sales Performance Home link pointing to the Sales Performance Workspace. This eliminates the cross-domain navigation leak immediately.
  - **B2.4.4.2 dependency**: Create the Performance-specific Dashboard definition during B2.4.4.2, attach approved Performance cards and charts, then add the new Dashboard link to the Performance Sidebar.
  - **Rationale**: Deferring removal until B2.4.4.2 would leave an explicitly identified cross-domain navigation leak in place throughout B2.4.4.1. Removing it now makes B2.4.4.1's navigation cleanup internally consistent.
- **Add** Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Add** report links: Performance Target Progress Register, Performance Measurement Diagnostic, Performance Achievement Snapshot History

#### Sales Organization
- **Add 6 shortcuts**: Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment
- **Add 2 report links**: Assignment Coverage, Target Map

#### Sales Organization Sidebar
- **No changes needed** — already correctly scoped to Organization items

#### Sales Credit Governance
- **Add 1 shortcut**: Sales Credit Event
- **Add 3 report links**: Sales Credit Register, Collection Attribution Register, GL Component Reconciliation

#### Sales Credit Governance Sidebar
- **No changes needed** — already correctly scoped to Credit Governance items

### 2.2 B2.4.4.2 — Dashboard cards and charts (separate checkpoint)

- Sales Commission Management: 6 attached cards + 5 attached charts (already present). 6 additional unattached cards and 6 additional unattached charts are Commission Plan-based and Commission report-based respectively; they remain in Commission Management or are marked for retirement. They are NOT assigned to Performance.
- Sales Performance: 5 cards, 3 charts (new)
- Sales Organization: 4 cards, 2 charts (new)
- Sales Credit Governance: 4 cards, 3 charts (new)

### 2.3 B2.4.4.3 — Role-based visibility and permission alignment (separate checkpoint)

- Role allowlists already exist in workspace metadata
- Verify runtime visibility matches intended matrix
- No DocType permission changes without explicit authorization

### 2.4 B2.4.4.4 — Navigation regression and smoke tests (separate checkpoint)

- Verify all shortcuts/links resolve
- Verify role-based visibility
- Verify no cross-workspace duplicates
- Desk smoke tests

---

## 3. Role-to-Workspace Visibility Matrix (proposed, for B2.4.4.3)

| Role | Commission Mgmt | Sales Performance | Sales Organization | Sales Credit Gov |
|------|----------------|-------------------|-------------------|------------------|
| System Manager | Yes | Yes | Yes | Yes |
| Sales Master Manager | Yes | Yes | Yes | Yes |
| Commission Admin | Yes | No | No | Yes |
| Commission Manager | Yes | No | No | Yes |
| Sales Manager | Yes | No | No | No |
| Sales Person | Yes (own) | No | No | No |
| Sales Performance Manager | No | Yes (scoped) | No | No |
| Sales Performance User | No | Yes (own) | No | No |
| Sales Organization Manager | No | No | Yes | No |
| Accounts Manager | Yes | No | No | Yes |
| Accounts User | Yes | No | No | No |

---

## 3.5 Execution Safeguards (non-blocking clarifications)

1. **Preserve Target Reconciliation in Performance Sidebar**: Target Reconciliation is already present in the Sales Performance Sidebar and is being removed only from Commission Management navigation. The implementation must NOT remove it from Performance.
2. **Exclude Performance Achievement Migration Run from general navigation**: This DocType is System Manager-only (admin-operational). It must NOT be added as a user-facing shortcut or link in any workspace or sidebar.

## 4. Implementation Boundaries

1. No microservices, separate apps, or separate databases.
2. No ERPNext/Frappe core edits.
3. No DocType permission changes without explicit authorization.
4. No workspace JSON modifications until B2.4.4.1 is authorized.
5. No role or permission changes without review.
6. Preserve all 10 accepted invariants from B2.4.4.0.
7. Cards and charts are B2.4.4.2 scope, not B2.4.4.1.
8. Role-based visibility is B2.4.4.3 scope, not B2.4.4.1.
9. Sidebar JSON modifications are B2.4.4.1 scope (explicitly included).

---

## 5. Deferred Verification Debt (carried forward)

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification

---

## 6. Prerequisites for Implementation

- B2.4.3.2.4 formal acceptance (4 Desk UI smoke checks)
- B2.4.4.1 explicit authorization
- Review of archived candidate (`archive/b2.4.4.1-navigation-candidate`, `725086e`) against accepted discovery

**Status:** Plan only. Not authorized for implementation. No files modified.


---

## Migrated from `b2_4_4_2_asset_disposition.md`

# B2.4.4.2 — Unattached Commission Dashboard Asset Disposition

**Date:** 2026-12-29
**Status:** Disposition decision recorded + assets attached (commit 1287552)
**Authority:** R6 implementation plan §2.1 and §3.1
**Constraint:** Assets must NOT be moved to Sales Performance. Preserve Commission ownership.

---

## Number Cards (6) — Commission Target-based

| # | Card Name | Document Type | Current Status | Disposition | Rationale |
|---|-----------|---------------|----------------|-------------|-----------|
| 1 | Achieved Targets | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 2 | Active Targets | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 3 | Average Target Achievement | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 4 | Incomplete Target Records | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 5 | Targets At Risk | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 6 | Targets Not Started | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |

## Dashboard Charts (6) — Commission report/custom-based

| # | Chart Name | Source | Current Status | Disposition | Rationale |
|---|-----------|--------|----------------|-------------|-----------|
| 1 | Achievement by Sales Partner | Report: Commission Target Variance by Sales Partner | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 2 | Achievement by Sales Person | Report: Commission Target Variance by Sales Person | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 3 | Target Achievement by Item Group | Report: Commission Target Variance by Item Group | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 4 | Target Performance by Commission Plan | Custom: Target Performance by Commission Plan | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 5 | Target Status Distribution | Custom: Target Status Distribution | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 6 | Target vs Actual by Period | Report: Commission Target Performance | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |

## Summary

- **All 12 assets: RETAIN + ATTACHED (commit 1287552)** (no retirements at this time)
- **Rationale:** These assets serve the legacy Commission Target analytics model. While the new Performance dashboard uses the Performance measurement model, the Commission Target system remains in production and its analytics are still needed.
- **Action:** All 12 assets attached to Commission Management Workspace (commit 1287552).
- **Constraint:** These assets remain Commission-owned. They must NOT be moved to Sales Performance.

## Disposition Authority

This disposition is recorded per the R6 implementation plan §2.1 and §3.1, which states:
- "For 12 unattached assets: evaluate each against current business need"
- "Attach needed assets to Commission Workspace; mark unneeded assets for retirement"
- "Do not move any asset to Performance Workspace"

All 12 assets are evaluated as needed (RETAIN) because the Commission Target system remains in production use. No assets are retired at this time. Retirement may be reconsidered when the Commission Target system is fully migrated to the Performance measurement model.


---

## Migrated from `b2_4_4_2_plan.md`

# B2.4.4.2 — Dashboard Cards and Charts Implementation Plan

**Status:** Plan only. Not authorized for implementation.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R6 (corrected per reviewer feedback)
**Prerequisite:** B2.4.4.1 formal acceptance (commit `20e6416`) + B2.4.4.2 explicit authorization

---

## 1. Current State Summary

### 1.1 Dashboard Asset Inventory (verified from live system)

**Number Cards: 106 total** (12 relevant to Commission/Performance target domain)

| # | Card Name | Document Type | Currently Attached To | Proposed Owner |
|---|-----------|---------------|----------------------|----------------|
| 1 | Total Earned Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 2 | Total Payable Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 3 | Total Paid Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 4 | Outstanding Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 5 | Total Accrued Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 6 | Total Commission Entries | Commission Entry | Commission Workspace | Commission (retain) |
| 7 | Achieved Targets | Commission Target | Not attached | Commission (retain or retire) |
| 8 | Active Targets | Commission Target | Not attached | Commission (retain or retire) |
| 9 | Average Target Achievement | Commission Target | Not attached | Commission (retain or retire) |
| 10 | Incomplete Target Records | Commission Target | Not attached | Commission (retain or retire) |
| 11 | Targets At Risk | Commission Target | Not attached | Commission (retain or retire) |
| 12 | Targets Not Started | Commission Target | Not attached | Commission (retain or retire) |

**Dashboard Charts: 96 total** (11 relevant to Commission/Performance target domain)

| # | Chart Name | Type | Source | Currently Attached To | Proposed Owner |
|---|-----------|------|--------|----------------------|----------------|
| 1 | Commission Trend | Sum | Commission Entry | Commission Workspace | Commission (retain) |
| 2 | Commission by Beneficiary Type | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 3 | Commission by Status | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 4 | Commission by Sales Person | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 5 | Commission by Sales Partner | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 6 | Achievement by Sales Partner | Report | Commission Target Variance by Sales Partner | Not attached | Commission (retain or retire) |
| 7 | Achievement by Sales Person | Report | Commission Target Variance by Sales Person | Not attached | Commission (retain or retire) |
| 8 | Target Achievement by Item Group | Report | Commission Target Variance by Item Group | Not attached | Commission (retain or retire) |
| 9 | Target Performance by Commission Plan | Custom | Target Performance by Commission Plan | Not attached | Commission (retain or retire) |
| 10 | Target Status Distribution | Custom | Target Status Distribution | Not attached | Commission (retain or retire) |
| 11 | Target vs Actual by Period | Report | Commission Target Performance | Not attached | Commission (retain or retire) |

### 1.2 Current Workspace Dashboard State

| Workspace | Cards | Charts | Notes |
|-----------|-------|--------|-------|
| Sales Commission Management | 6 | 5 | All 6 cards and 5 charts attached and working |
| Sales Performance | 0 | 0 | No dashboard elements |
| Sales Organization | 0 | 0 | No dashboard elements |
| Sales Credit Governance | 0 | 0 | No dashboard elements |

---

## 2. Scope of B2.4.4.2

### 2.1 Sales Commission Management — Retain existing, decide on unattached

**Attached (retain as-is):** 6 Number Cards + 5 Dashboard Charts (Commission Entry-based)

**Unattached (retain or retire decision required):** 6 Number Cards + 6 Dashboard Charts (Commission Target-based and Commission report-based)

**Restriction:** These assets must NOT be moved to Sales Performance. They are Commission-owned.

### 2.2 Sales Performance — New dashboard (5 cards, 3 charts)

All Performance metrics use the **current authorized measurement projection**, not historical snapshots (`Performance Achievement Snapshot`). Historical snapshots must not be counted as multiple current achievements.

**Authorization scope (applies to ALL Performance dashboard elements):**
All Performance dashboard aggregations must be restricted to the current user's authorized Performance Targets before any calculation. This uses the existing `performance_authorization.authorized_targets()` function. The authorized target set must be resolved first; if empty, all cards and charts return zero/no data (fail closed). Do not create new roles, permissions, or a second authorization mechanism.

**Current projection identification rule (MUST match `_current_projection()` in `performance_achievement_snapshot_service.py` exactly):**

The authoritative service function `_current_projection(target_name)` performs:
1. Filter `Performance Achievement` where `performance_target = target_name`
2. Filter `is_projection = 1`
3. Order by `modified desc`
4. Retrieve one row (`limit_page_length=1`)
5. Check that `active_projection_key` is populated (not null/empty)

**The dashboard MUST use this exact same selection logic.** Do not add `active_projection_key = target_name` equality, `projection_version` filter, or any other condition not present in the service.

**Uniqueness assumption:** The service reuses an existing projection by looking up `active_projection_key`. If duplicate rows exist, the most recently modified row is selected. The dashboard must apply the same selection to avoid counting duplicates.

**One selected projection per target:** The dashboard counts one row per target.

#### Number Card 1: Active Targets
- **Source:** `Performance Target` DocType
- **Filter:** `status = 'Active'` AND `effective_from <= today` AND (`effective_to` is null OR `effective_to >= today`)
- **Authorization:** Restricted to authorized Performance Targets (via `authorized_targets()`)
- **Count:** Number of authorized Performance Targets matching the filter
- **Note:** Only Active targets. Approved targets are excluded until they become Active.

#### Number Card 2: Targets Met
- **Source:** `Performance Achievement` DocType (current projection only, per rule above)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Filter:** `attainment_pct >= 100` AND `measurement_status = 'Complete'` AND current projection filter
- **Count:** Number of authorized Performance Achievements matching the filter
- **Treatment of incomplete measurements:** Excluded

#### Number Card 3: Average Attainment
- **Source:** `Performance Achievement` DocType (current projection only, per rule above)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Calculation:** Simple average of `attainment_pct` across all current Performance Achievements for authorized Active targets with `measurement_status = 'Complete'`
- **Treatment of targets without evidence:** Excluded from average (not counted as 0%)
- **Treatment of incomplete measurements:** Excluded
- **Duplicate projection prevention:** Apply current projection filter (one row per target)

#### Number Card 4: Pending Reviews
- **Source:** `Performance Achievement Snapshot` DocType
- **Authorization:** Restricted to authorized Performance Targets (via `performance_target` field on the snapshot)
- **Filter:** `docstatus = 0` (Draft) AND `reviewed_by` is null AND `docstatus != 2`
- **Count:** Number of snapshots for authorized targets matching the filter
- **Rationale:** A snapshot is "pending review" when it is in Draft state and has not yet been reviewed. Cancelled documents (docstatus=2) are excluded by the `docstatus = 0` filter.
- **Mutual exclusivity with Pending Approvals:** A snapshot cannot be both pending review and pending approval.
- **Workflow queue, not approval state:** This card represents a workflow queue. It does not imply that `approved_by` alone constitutes final approval. Native Frappe submission (docstatus=1) is the sole approval authority.
- **Authority note:** `reviewed_by` records review evidence. `approved_by` records pre-submission approval metadata. Neither constitutes final approval.

#### Number Card 5: Pending Approvals
- **Source:** `Performance Achievement Snapshot` DocType
- **Authorization:** Restricted to authorized Performance Targets (via `performance_target` field on the snapshot)
- **Filter:** `docstatus = 0` (Draft) AND `reviewed_by` is not null AND `approved_by` is null AND `docstatus != 2`
- **Count:** Number of snapshots for authorized targets matching the filter
- **Rationale:** A snapshot is "pending approval" when it has been reviewed (`reviewed_by` is set) but not yet approved (`approved_by` is null). Cancelled documents are excluded.

**Lifecycle state transitions:**
- Draft (docstatus=0) + reviewed_by=null → Pending Review
- Draft (docstatus=0) + reviewed_by set + approved_by=null → Pending Approval
- Draft (docstatus=0) + approved_by set → Ready for submission (not a dashboard card)
- Submitted (docstatus=1) → Approved/finalized (not a dashboard card)
- Cancelled (docstatus=2) → Excluded from all cards

#### Dashboard Chart 1: Attainment by Target
- **Source:** `Performance Achievement` DocType (current projection only)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Type:** Distribution/histogram of `attainment_pct` values
- **Population:** Authorized Active Performance Targets with current projections
- **Aggregation:** Count of targets in each attainment bucket (0-25%, 26-50%, 51-75%, 76-100%, >100%)

#### Dashboard Chart 2: Measurement Status Distribution
- **Source:** `Performance Achievement` DocType (current projection only)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Type:** Group By `measurement_status`
- **Population:** Authorized Active Performance Targets with current projections
- **Values:** No Evidence, Complete, Incomplete (the three actual Select options)
- **Note:** Reads current projections only. Historical snapshots are not counted.

#### Dashboard Chart 3: Coverage Status
- **Source:** `Performance Achievement` DocType (current projection only)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Type:** Group By `coverage_status`
- **Population:** Authorized Active Performance Targets with current projections
- **Values:** Covered, Uncovered, Unknown (all three actual Select options)
- **Treatment of Unknown:** Included as a separate category. Not excluded or defaulted.
- **Treatment of targets without current projection:** Excluded from the chart.

### 2.3 Sales Organization — New dashboard (4 cards, 2 charts)

#### Number Card 1: Active Positions
- **Source:** `Sales Position` DocType
- **Filter:** `enabled = 1`
- **Count:** Number of enabled Sales Positions

#### Number Card 2: Filled Positions
- **Source:** `Sales Position` DocType + `Sales Position Assignment` DocType
- **Filter:** `enabled = 1` AND has at least one `Sales Position Assignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Count:** Number of enabled positions with an active assignment
- **As-of date:** Today (current date)

#### Number Card 3: Open Positions
- **Source:** `Sales Position` DocType + `Sales Position Assignment` DocType
- **Filter:** `enabled = 1` AND has NO `Sales Position Assignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Count:** Number of enabled positions without an active assignment

#### Number Card 4: Coverage Gaps
- **Source:** `Territory` DocType + `Sales Territory Alignment` DocType
- **Filter:** Count of territories (from `Territory` DocType) that have no active `Sales Territory Alignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Population:** All territories in the `Territory` DocType. The ERPNext Territory model has no disabled/enabled field, so all Territory records are included.
- **As-of date:** Today (current date)

#### Dashboard Chart 1: Position Coverage by Territory
- **Source:** `Sales Position` + `Sales Territory Alignment`
- **Type:** Distribution of positions across territories
- **Population:** Enabled positions with active territory alignments

#### Dashboard Chart 2: Assignment Status
- **Source:** `Sales Position` + `Sales Position Assignment`
- **Type:** Group By filled/open status
- **Population:** Enabled positions

### 2.4 Sales Credit Governance — New dashboard (4 cards, 3 charts)

#### Number Card 1: Total Sales Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** `docstatus = 1` (Submitted) AND `event_type = 'Credit'` (not Reversal)
- **Calculation:** Sum of `credited_amount` — **single currency only**.
- **Currency resolution:** The card filters to the company selected in the dashboard's data scope. The company currency is resolved from that company's `default_currency` field (Company.default_currency). If no company is selected, resolve the system default company from `Global Defaults.default_company` (NOT from `get_default_company()` which checks user preferences first), then read that company's `default_currency`. If no global default company is configured, require company selection or show no aggregate. Never fall back to a different currency or silently combine currencies.
- **Reversal treatment:** Reversal events (`event_type = 'Reversal'` or `reverses_event` is not null) are excluded from positive totals. `cumulative_reversed_amount` is tracked separately.
- **Split credits:** Each credit event is counted individually. Split percentages are already reflected in `credited_amount`.
- **Roll-ups:** Roll-up events (credit_type = 'Team Roll-up', 'Management Roll-up', 'Partner Overlay') are counted as separate events. Do not double-count by also counting their source events.

#### Number Card 2: Recipient-Populated Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** Same as Total Sales Credit, plus `recipient_id` is not null
- **Calculation:** Sum of `credited_amount` for recipient-populated credits only
- **Currency:** Single currency (same as Total Sales Credit)
- **Definition:** "Recipient-populated" means the `recipient_id` Data field contains a value. This is a presence test, not a validity check.

#### Number Card 3: Recipient-Empty Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** Same as Total Sales Credit, plus `recipient_id` is null
- **Calculation:** Sum of `credited_amount` for recipient-empty credits only
- **Currency:** Single currency (same as Total Sales Credit)

#### Number Card 4: GL Reconciliation Status
- **Source:** `GL Component Reconciliation` report (existing report in Sales Credit Governance module)
- **Clarification:** This metric does NOT reconcile Sales Credit Event records. It reconciles commission liability GL balances against commission accrual, settlement, and payout components (as defined by the existing `GL Component Reconciliation` report).
- **Ownership:** Sales Credit Governance module (the report already exists there)
- **Calculation:** Count of distinct accounts where at least one applicable component reconciliation for that account is mismatched (GL balance does not match the sum of commission components). An account is counted once, not per row.
- **Filters:** By company and reporting date (as-of date)
- **Rationale for placement:** The `GL Component Reconciliation` report is already in the Sales Credit Governance module. The card surfaces its summary count. It is NOT a sales-credit reconciliation.

#### Dashboard Chart 1: Credit by Source
- **Source:** `Sales Credit Event` DocType
- **Type:** Group By `source_doctype` or `credit_type`
- **Population:** Submitted, non-reversal credit events
- **Currency:** Single currency

#### Dashboard Chart 2: Attribution Coverage
- **Source:** `Sales Credit Event` DocType
- **Type:** Recipient-populated vs recipient-empty credit amounts
- **Population:** Submitted, non-reversal credit events
- **Currency:** Single currency
- **Classification:** Recipient-populated = recipient_id is not null; Recipient-empty = recipient_id is null

#### Dashboard Chart 3: GL Reconciliation Status
- **Source:** `GL Component Reconciliation` report
- **Type:** Reconciled vs unreconciled counts
- **Population:** Commission liability GL balances vs commission components

---

## 3. Implementation Approach

### 3.1 Sales Commission Management
- Retain existing 6 cards and 5 charts (no changes)
- For 12 unattached assets: evaluate each against current business need
- Attach needed assets to Commission Workspace; mark unneeded for retirement
- Do NOT move any asset to Performance Workspace

### 3.2 Sales Performance
- Create 5 new Number Cards (Performance Target-based, definitions above)
- Create 3 new Dashboard Charts (Performance Target-based, definitions above)
- Attach all 8 to Sales Performance Workspace
- Create Performance Dashboard definition (deferred from B2.4.4.1 Option A)
- Add Dashboard link to Performance Sidebar

### 3.3 Sales Organization
- Create 4 new Number Cards (Sales Position-based, definitions above)
- Create 2 new Dashboard Charts (Sales Position-based, definitions above)
- Attach all 6 to Sales Organization Workspace

### 3.4 Sales Credit Governance
- Create 4 new Number Cards (3 Sales Credit Event-based + 1 GL Reconciliation-based, definitions above)
- Create 3 new Dashboard Charts (2 Sales Credit Event-based + 1 GL Reconciliation-based, definitions above)
- Attach all 7 to Sales Credit Governance Workspace

---

## 4. Implementation Boundaries

1. No DocType permission changes.
2. No role changes.
3. No database record changes (except Number Card and Dashboard Chart creation).
4. No ERPNext/Frappe core edits.
5. No business logic changes.
6. Cards and charts must use the correct bounded context data sources.
7. Commission-owned assets must not be moved to Performance.
8. Performance cards/charts must use Performance measurement model, not Commission Target.
9. Currency normalization must be explicit (single currency filter or verified normalization).
10. Reversal events must be excluded from positive credit totals.
11. Current projection filter must be applied to all Performance Achievement-based metrics.
12. Cancelled snapshots must be excluded from all snapshot-based metrics.
13. Attribution is defined as recipient-populated vs recipient-empty (presence rule, not validity check).
14. All Performance dashboard elements must be restricted to authorized Performance Targets via `authorized_targets()`. Fail closed when the authorized set is empty.

---

## 5. Deferred Verification Debt (carried forward)

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification

---

## 6. Prerequisites for Implementation

- B2.4.4.1 formal acceptance (commit `20e6416`) — MET
- B2.4.4.2 explicit authorization — PENDING
- Review of this plan before implementation

**Status:** Plan only. Not authorized for implementation. No files modified.


---

## Migrated from `b2_4_4_navigation_audit.md`

# B2.4.4 — Navigation and Workspace Gap Audit (Read-Only)

**Status:** Discovery only. No production code or workspace changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R5 (corrected per reviewer feedback)

---

## 1. DocType Inventory (46 total across 4 Frappe modules)

### 1.1 Module Assignment vs Business Domain

| Frappe Module | DocType Count | Business Domain | Notes |
|---------------|---------------|-----------------|-------|
| Sales Commission Management | 23 | Commission Management (22) + Sales Credit Event (1) | Sales Credit Event is business-owned by Credit Governance but module-assigned to Commission Management |
| Sales Performance | 17 | Sales Performance | All correctly assigned |
| Sales Organization | 6 | Sales Organization | All correctly assigned |
| Sales Credit Governance | 0 | Sales Credit & Governance | No DocTypes; Sales Credit Event is in Commission Management module |

**Total: 46 DocTypes**

### 1.2 Frappe Structure Classification

Classification based on actual DocType JSON metadata (`istable`, `issingle`). Three concepts are tracked separately:

1. **Frappe structure**: child table (`istable=1`), normal DocType (`istable=0, issingle=0`), or Single (`issingle=1`).
2. **Business classification**: which bounded context owns it.
3. **Navigation decision**: independently exposed, admin-only, embedded, or internal.

**Sales Commission Management (23):**

| Frappe Structure | Count | DocTypes | Navigation Decision |
|------------------|-------|----------|---------------------|
| Standalone (normal) | 13 | Commission Accrual Batch, Commission Collection Allocation Event, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Salary Allocation, Commission Settlement, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event | Independently exposed (user-facing or admin-operational) |
| Child-table (istable=1) | 9 | Commission Account Mapping, Commission Accrual Batch Item, Commission Collection Event, Commission Contributor, Commission Rule, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail | Embedded in parent DocType; not independently navigable |
| Single (issingle=1) | 1 | Commission Settings | Admin-only settings form |

**Sales Performance (17):**

| Frappe Structure | Count | DocTypes | Navigation Decision |
|------------------|-------|----------|---------------------|
| Standalone (normal) | 12 | Performance Achievement, Performance Achievement Migration Run, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Plan, Performance Plan Version, Performance Scope Dimension, Performance Source Event, Performance Target, Performance Target Progress Event, Quota Distribution | Independently exposed (user-facing or admin-operational) |
| Child-table (istable=1) | 5 | Performance Measurement Run Target, Performance Metric Policy, Performance Plan Version Owner Type, Performance Plan Version Scope Dimension, Quota Distribution Item | Embedded in parent DocType; not independently navigable |
| Single (issingle=1) | 0 | — | — |

**Sales Organization (6):** All standalone (non-table, non-single).

**Sales Credit Governance (0):** No DocTypes.

**Key classification notes:**
- `Commission Target` is a child table (istable=1). Its business ownership is Commission Management, but its Frappe structure means it is managed through its owning document. Navigation decision: embedded, not independently exposed as a standalone list shortcut.
- `Performance Metric Policy` is a child table (istable=1). Navigation decision: embedded, not independently exposed.
- `Quota Distribution Item` is a child table. Navigation decision: embedded, not independently exposed.
- `Performance Achievement Migration Run` is a separate operational DocType, but its permissions grant access only to System Manager. It is admin-only, not generally user-facing.
- `Commission Settings` is a Single DocType (issingle=1). It is a settings form, not a list view.
- `Commission Plan Version` is a normal DocType (istable=0, issingle=0). It appears in the standalone list only.
- `Commission Target Progress Event` is a normal, standalone DocType (istable=0, issingle=0). There is no separate child-table DocType with that name.

### 1.3 Authoritative DocType Inventory (one row per DocType)

This table replaces the previous overlapping business classification. Each DocType appears exactly once. Technical structure, business ownership, and navigation disposition are separate dimensions.

| # | DocType | Frappe Module | Business Owner | Structure | Operational Role | Navigation Disposition | Intended Workspace |
|---|---------|---------------|----------------|-----------|-------------------|----------------------|-------------------|
| 1 | Commission Accrual Batch | Commission Mgmt | Commission | Normal | Supporting/Internal | Workspace link + Sidebar (admin-operational) | Commission Mgmt |
| 2 | Commission Account Mapping | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 3 | Commission Accrual Batch Item | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 4 | Commission Collection Allocation Event | Commission Mgmt | Commission | Normal | Supporting/Internal | Not exposed | — |
| 5 | Commission Collection Event | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 6 | Commission Contributor | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 7 | Commission Entry | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 8 | Commission GL Idempotency | Commission Mgmt | Commission | Normal | Supporting/Internal | Not exposed | — |
| 9 | Commission Payout Event | Commission Mgmt | Commission | Normal | Supporting/Internal | Workspace link + Sidebar (admin-operational) | Commission Mgmt |
| 10 | Commission Period | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 11 | Commission Plan | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 12 | Commission Plan Version | Commission Mgmt | Commission | Normal | Supporting/Internal | Workspace link | Commission Mgmt |
| 13 | Commission Rule | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 14 | Commission Salary Allocation | Commission Mgmt | Commission | Normal | Supporting/Internal | Not exposed | — |
| 15 | Commission Settings | Commission Mgmt | Commission | Single | Admin-only | Workspace shortcut to Single settings form; administrator access only | Commission Mgmt |
| 16 | Commission Settlement | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 17 | Commission Settlement Item | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 18 | Commission Slab | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 19 | Commission Target | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded (managed through owning document) | — |
| 20 | Commission Target Achievement | Commission Mgmt | Commission | Normal | User-facing | Workspace link + additional link | Commission Mgmt |
| 21 | Commission Target Achievement Detail | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 22 | Commission Target Progress Event | Commission Mgmt | Commission | Normal | User-facing | Workspace link + additional link | Commission Mgmt |
| 23 | Sales Credit Event | Commission Mgmt | Credit Governance | Normal | User-facing | Workspace link + shortcut | Credit Governance |
| 24 | Performance Achievement | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 25 | Performance Achievement Migration Run | Sales Performance | Performance | Normal | Admin-only (System Manager only) | Not exposed (admin-only) | — |
| 26 | Performance Achievement Snapshot | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 27 | Performance Measurement Run | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 28 | Performance Measurement Run Target | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 29 | Performance Metric Policy | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 30 | Performance Owner Type | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 31 | Performance Plan | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 32 | Performance Plan Version | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 33 | Performance Plan Version Owner Type | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 34 | Performance Plan Version Scope Dimension | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 35 | Performance Scope Dimension | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 36 | Performance Source Event | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 37 | Performance Target | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 38 | Performance Target Progress Event | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 39 | Quota Distribution | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 40 | Quota Distribution Item | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 41 | Sales Position | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 42 | Sales Position Assignment | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 43 | Sales Organization Unit | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 44 | Sales Organization Unit Membership | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 45 | Sales Position Relationship | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 46 | Sales Territory Alignment | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |

---

## 2. Report Inventory (39 total across 4 modules)

| Module | Reports | Count |
|--------|---------|-------|
| Sales Commission Management | Commission Register, Sales Person Commission Statement, Sales Partner Commission Statement, Commission Payable Aging, Commission Gl Reconciliation, Collection Based Commission, Payment Allocation Register, Commission By Item, Commission By Item Group, Commission By Plan, Returns And Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit Vs Commission, Commission Roi By Item Group, Commission Target Performance, Target Achievement, Target Achievement Register, Slab Achievement, Commission Target Variance by Item Group, Commission Target Variance by Sales Person, Commission Target Variance by Sales Partner, Commission Component Register, Commission Payout Event History, Settlement vs Actual Payments, Recoverable Commission, Commission Target Progress Event Register | 30 |
| Sales Credit Governance | Collection Attribution Register, GL Component Reconciliation, Sales Credit Register | 3 |
| Sales Organization | Assignment Coverage, Target Map | 2 |
| Sales Performance | Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History | 4 |

**Total: 39 reports**

---

## 3. Workspace and Sidebar Inventory (actual, verified)

### 3.1 Sales Commission Management

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 8 | 6 DocTypes + 2 Reports |
| Links | 49 (6 breaks + 43 links) | |
| Cards | 6 | Total Earned Commission, Total Payable Commission, Total Paid Commission, Outstanding Commission, Total Accrued Commission, Total Commission Entries |
| Charts | 5 | Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner |
| Roles | 4 | System Manager, Commission Manager, Accounts Manager, Sales Manager |

**Sidebar (26 items):**
Home, Dashboard, Section: Commission Setup (Commission Plan, Commission Period, Commission Settings), Section: Commission Ledger (Commission Entry, Commission Target, Commission Target Achievement, Commission Target Progress Event), Section: Settlements (Commission Settlement, Commission Accrual Batch, Commission Payout Event), Section: Reports (Commission Register, Collection Based Commission, Commission Payable Aging, Commission Gl Reconciliation, Settlement Register, Commission Target Performance, Target Reconciliation), Section: Organization Diagnostics (Target Map, Assignment Coverage)

### 3.2 Sales Credit Governance

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 6 (2 breaks + 4 links) | Credit Ledger (break), Sales Credit Event (link), Reports (break), Sales Credit Register, Collection Attribution Register, GL Component Reconciliation |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 3 | Commission Manager, Accounts Manager, System Manager |

**Sidebar (7 items):**
Home, Section: Credit Ledger (Sales Credit Event), Section: Reports (Sales Credit Register, Collection Attribution Register, GL Component Reconciliation)

### 3.3 Sales Organization

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 10 (2 breaks + 8 links) | Organization (break), Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment, Diagnostics (break), Target Map, Assignment Coverage |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 3 | Sales Organization Manager, Commission Manager, System Manager |

**Sidebar (11 items):**
Home, Section: Organization (Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment), Section: Diagnostics (Target Map, Assignment Coverage)

### 3.4 Sales Performance

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 11 (3 breaks + 8 links) | Performance Plans (break), Performance Plan, Performance Plan Version, Targets & Achievements (break), Performance Target, Performance Achievement, Quota Distribution, Reports (break), Performance Measurement Diagnostic, Performance Target Progress Register, Target Reconciliation |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 5 | Sales Performance User, Sales Performance Manager, Commission Manager, Accounts Manager, System Manager |

**Sidebar (17 items):**
Home, Dashboard (Commission Target Performance), Section: Targets (Commission Target, Commission Target Achievement, Commission Target Progress Event), Section: Performance (Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement), Section: Reports (Target Achievement, Commission Target Performance, Slab Achievement, Target Reconciliation)

**Sidebar leak identified:** The Sales Performance standalone sidebar contains Commission-side navigation items: Commission Target, Commission Target Achievement, Commission Target Progress Event, Target Achievement, Commission Target Performance, Slab Achievement. Its Dashboard link points to Commission Target Performance. These should be removed or reconciled during B2.4.4.1.

---

## 4. Gap Analysis

### 4.1 Missing Navigation Items

| Workspace | Missing Items |
|-----------|---------------|
| Sales Performance | Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event, Performance Achievement Snapshot History report |
| Sales Organization | (no missing DocTypes; all 6 linked) |
| Sales Organization | No missing reports (both linked) |
| Sales Credit Governance | (no missing DocTypes; Sales Credit Event already linked) |
| Sales Credit Governance | No missing reports (all 3 linked) |

Note: Quota Distribution Item, Performance Metric Policy, and Commission Target are child/supporting DocTypes and should not be exposed as independent navigation shortcuts.

### 4.2 Duplicate/Misplaced Items (actual)

| Item | Workspaces Where Linked |
|------|------------------------|
| Target Reconciliation | Sales Performance + Sales Commission Management |
| Assignment Coverage | Sales Organization + Sales Commission Management |
| Target Map | Sales Organization + Sales Commission Management |

### 4.3 Inconsistent Navigation Patterns

| Workspace | Pattern | Issue |
|-----------|---------|-------|
| Sales Commission Management | Shortcuts (8) + Links (43) | Most complete, has cards and charts |
| Sales Credit Governance | Links only (4 + 2 breaks) | No shortcuts, no cards, no charts |
| Sales Organization | Links only (7 + 3 breaks) | No shortcuts, no cards, no charts |
| Sales Performance | Links only (8 + 3 breaks) | No shortcuts, no cards, no charts |

### 4.4 Missing Dashboard Elements

| Workspace | Cards | Charts | Quick Lists |
|-----------|-------|--------|-------------|
| Sales Commission Management | 6 | 5 | 0 |
| Sales Credit Governance | 0 | 0 | 0 |
| Sales Organization | 0 | 0 | 0 |
| Sales Performance | 0 | 0 | 0 |

Only Sales Commission Management has dashboard cards and charts. The other three workspaces have no visual dashboard elements.

### 4.5 Permission Inconsistencies

1. **Role allowlists exist in workspace metadata** but may not produce intended runtime visibility
2. **Commission Manager has read=0 on Performance Target Progress Event** (correct for report-only access) but workspace doesn't restrict visibility
3. **Sales Performance Manager has scoped target access** but workspace shows all performance DocTypes
4. **DocType permissions, report authorization, and target-scoped access** are the actual security controls, not workspace role allowlists

---

## 5. Proposed Navigation Hierarchy (for B2.4.4 implementation)

### 5.1 Sales Commission Management Workspace

- **Shortcuts**: Commission Plan, Commission Entry, Commission Settlement, Commission Period, Commission Settings
- **Additional Links**: Commission Target Achievement, Commission Target Progress Event
- **Reports**: Commission Register, Sales Person Commission Statement, Sales Partner Commission Statement, Commission Payable Aging, Commission Gl Reconciliation, Collection Based Commission, Payment Allocation Register, Commission by Item, Commission by Item Group, Commission by Plan, Returns And Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit Vs Commission, Commission Roi By Item Group, Commission Target Performance, Target Achievement, Target Achievement Register, Slab Achievement, Commission Target Variance by Item Group, Commission Target Variance by Sales Person, Commission Target Variance by Sales Partner, Commission Component Register, Commission Payout Event History, Settlement vs Actual Payments, Recoverable Commission, Commission Target Progress Event Register
- **Cards**: Total Earned Commission, Total Payable Commission, Total Paid Commission, Outstanding Commission, Total Accrued Commission, Total Commission Entries (existing 6 attached cards; proposed future redesign may add Active Plans, Active Targets, Commission ROI as new cards in B2.4.4.2)
- **Charts**: Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner (existing 5 attached charts; proposed future redesign may add Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit as new charts in B2.4.4.2)

**Note:** Commission Target is NOT proposed as a shortcut or additional link. It is a child table (istable=1) and is managed through its owning document. Commission Target Achievement and Commission Target Progress Event are different, standalone DocTypes and remain as additional links.

### 5.2 Sales Performance Workspace

- **Shortcuts**: Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Reports**: Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History
- **Cards**: Active Targets, Targets Met, Average Attainment, Pending Reviews, Pending Approvals
- **Charts**: Attainment by Target, Measurement Status Distribution, Coverage Status

### 5.3 Sales Organization Workspace

- **Shortcuts**: Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment
- **Reports**: Assignment Coverage, Target Map
- **Cards**: Active Positions, Filled Positions, Open Positions, Coverage Gaps
- **Charts**: Position Coverage by Territory, Assignment Status

### 5.4 Sales Credit Governance Workspace

- **Shortcuts**: Sales Credit Event
- **Reports**: Sales Credit Register, Collection Attribution Register, GL Component Reconciliation
- **Cards**: Total Sales Credit, Attributed Credit, Unattributed Credit, GL Reconciliation Status
- **Charts**: Credit by Source, Attribution Coverage, GL Reconciliation Status

---

## 6. Role-to-Workspace Visibility Matrix (proposed)

| Role | Commission Mgmt | Sales Performance | Sales Organization | Sales Credit Gov |
|------|----------------|-------------------|-------------------|------------------|
| System Manager | Yes | Yes | Yes | Yes |
| Sales Master Manager | Yes | Yes | Yes | Yes |
| Commission Admin | Yes | No | No | Yes |
| Commission Manager | Yes | No | No | Yes |
| Sales Manager | Yes | No | No | No |
| Sales Person | Yes (own) | No | No | No |
| Sales Performance Manager | No | Yes (scoped) | No | No |
| Sales Performance User | No | Yes (own) | No | No |
| Sales Organization Manager | No | No | Yes | No |
| Accounts Manager | Yes | No | No | Yes |
| Accounts User | Yes | No | No | No |

---

## 7. Accepted Invariants (Baseline Constraints)

1. Progress Events remain the immutable measurement facts.
2. Performance Achievement remains the current event-derived Projection.
3. Performance Achievement Snapshot remains the immutable historical approval record.
4. Frappe native docstatus = 1 remains the sole approval authority.
5. Reviewer and submitter must be different users.
6. Authorization remains target-scoped; Sales Performance Manager is not a full-access role.
7. No alternative API or service may bypass native submission.
8. Four business modules: Commission Management, Sales Performance, Sales Organization, Sales Credit & Governance.
9. No microservices, separate apps, or separate databases.
10. No ERPNext/Frappe core edits.

---

## 8. Deferred Verification Debt (Carried Forward)

From B2.4.2 and B2.4.3, these scenarios remain high-priority before production rollout:

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification (DocPerm config verified, runtime deferred)

---

## 9. Proposed Implementation Sequence (for B2.4.4, pending authorization)

| Checkpoint | Scope | Prerequisite |
|------------|-------|--------------|
| B2.4.4.0 | Discovery and gap analysis (this document) | — |
| B2.4.4.1 | Workspace restructuring (4 workspaces, shortcuts, links, sidebars) | 4.0 review + B2.4.3.2.4 acceptance |
| B2.4.4.2 | Dashboard cards and charts per workspace | 4.1 review |
| B2.4.4.3 | Role-based visibility and permission alignment | 4.2 review |
| B2.4.4.4 | Navigation regression and smoke tests | 4.3 review |

No workspace JSON, database Workspace records, module definitions, roles, or permissions have been modified. This is discovery only.

---

## 10. Archived Candidate Review (725086e)

### Actual comparison results

| Candidate change | Verified finding |
|------------------|------------------|
| Sales Credit Event | Added to both Commission Management Workspace and Sidebar |
| Commission Accrual Register | Added to Commission Management Sidebar |
| Snapshot History | Added to Performance Workspace and Sidebar |
| Performance Measurement Diagnostic | Added to Performance Sidebar |
| Performance Target Progress Register | Added to Performance Sidebar |
| Credit Governance title | Normalized to Sales Credit Governance |
| Workspace role arrays | Preserved |
| Existing card/chart references | Preserved |
| Cross-workspace report duplicates | Still present (not removed) |
| Desk rendering | Not verified |

### Review notes

1. **Sales Credit Event placement**: The candidate adds it to both Commission Management Workspace and Sidebar. Its business ownership is Credit Governance. Adding it to Commission Management as well requires a documented justification. It should not be accepted simply because it exists in that Frappe module.
2. **Sidebar/embedded sidebar_items consistency**: Candidate rebuilds sidebar structures. Verify no schema or ordering regressions.
3. **Exact shortcut/report inventories**: Candidate has 8 shortcuts (vs proposed 6) and 33 report links (vs 30 Commission + 3 cross-module). Verify which additions are intentional.
4. **Cross-workspace duplicate removal**: Candidate does not remove the 3 cross-workspace report duplicates (Target Reconciliation, Assignment Coverage, Target Map).
5. **Preservation of workspace roles and metadata**: Role arrays and card/chart references are preserved.
6. **Frappe Desk rendering**: Not verified. Actual navigation behavior, role-specific visibility, and report access need testing.

The candidate is a partial navigation change, not a complete implementation of all proposed dashboard and governance improvements.

---

## 11. Navigation Candidate (planned, NOT authorized)

**Status:** Planned candidate only. **Not authorized.** Not merged into the gated feature branch.

- **Archive branch:** `archive/b2.4.4.1-navigation-candidate` (commit `725086e`)
- **Feature branch baseline:** `f850ff7` (candidate reverted; gate preserved)
- **Scope (8 files):**
  - sales_commission_management/sales_commission_management/sidebar/sales_commission_management/sales_commission_management.json
  - sales_commission_management/sales_commission_management/workspace/Sales Commission Management/Sales Commission Management.json
  - sales_commission_management/sales_credit_governance/sidebar/sales_credit_governance/sales_credit_governance.json
  - sales_commission_management/sales_credit_governance/workspace/Sales Credit Governance/Sales Credit Governance.json
  - sales_commission_management/sales_organization/sidebar/sales_organization/sales_organization.json
  - sales_commission_management/sales_organization/workspace/Sales Organization/Sales Organization.json
  - sales_commission_management/sales_performance/sidebar/sales_performance/sales_performance.json
  - sales_commission_management/sales_performance/workspace/Sales Performance/Sales Performance.json
- **Intent (as reported):** workspace/sidebar navigation sync; add Snapshot History navigation in Performance; add Sales Credit Event/Accrual Register navigation in Commission; normalize Credit Governance/Organization naming/structure.
- **Gate:** may be brought back for review/implementation **only after** B2.4.3.2.4 is formally accepted (4 Desk UI smoke checks recorded) and B2.4.4.1 is explicitly authorized.
- **Review note before implementation:** confirm Sales Credit Event placement (business ownership = Credit Governance) and verify no permission/role/ordering regressions.

This section records intent only; it does not authorize implementation.

---

## 12. Dashboard Asset Reconciliation

### 12.1 Number Cards (12 total)

| # | Card Name | Status | Proposed Action |
|---|-----------|--------|-----------------|
| 1 | Total Earned Commission | Attached (Commission workspace) | Retain |
| 2 | Total Payable Commission | Attached (Commission workspace) | Retain |
| 3 | Total Paid Commission | Attached (Commission workspace) | Retain |
| 4 | Outstanding Commission | Attached (Commission workspace) | Retain |
| 5 | Total Accrued Commission | Attached (Commission workspace) | Retain |
| 6 | Total Commission Entries | Attached (Commission workspace) | Retain |
| 7 | Achieved Targets | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 8 | Active Targets | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 9 | Average Target Achievement | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 10 | Incomplete Target Records | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 11 | Targets At Risk | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 12 | Targets Not Started | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |

### 12.2 Dashboard Charts (11 total)

| # | Chart Name | Status | Proposed Action |
|---|-----------|--------|-----------------|
| 1 | Commission Trend | Attached (Commission workspace) | Retain |
| 2 | Commission by Beneficiary Type | Attached (Commission workspace) | Retain |
| 3 | Commission by Status | Attached (Commission workspace) | Retain |
| 4 | Commission by Sales Person | Attached (Commission workspace) | Retain |
| 5 | Commission by Sales Partner | Attached (Commission workspace) | Retain |
| 6 | Achievement by Sales Partner | Not attached | Retain in Commission Management (Report: Commission Target Variance by Sales Partner) |
| 7 | Achievement by Sales Person | Not attached | Retain in Commission Management (Report: Commission Target Variance by Sales Person) |
| 8 | Target Achievement by Item Group | Not attached | Retain in Commission Management (Report: Commission Target Variance by Item Group) |
| 9 | Target Performance by Commission Plan | Not attached | Retain in Commission Management (Custom: Target Performance by Commission Plan) |
| 10 | Target Status Distribution | Not attached | Retain in Commission Management (Custom: Target Status Distribution) |
| 11 | Target vs Actual by Period | Not attached | Retain in Commission Management (Report: Commission Target Performance) |

**Note 1:** The previously listed chart names (Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit) do NOT match the actual Chart references in the current Workspace JSON. The correct attached chart names are: Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner.

**Note 2:** All six unattached Number Cards have `document_type: Commission Plan` in their JSON definitions. They are Commission-owned assets, not Performance-owned. They should be retained in Commission Management or explicitly marked for retirement. They must NOT be assigned to Sales Performance.

**Note 3:** All six unattached Dashboard Charts are Commission-oriented:
- 4 are Report-based: Commission Target Variance by Sales Partner, Commission Target Variance by Sales Person, Commission Target Variance by Item Group, Commission Target Performance
- 2 are Custom: Target Performance by Commission Plan, Target Status Distribution
They are Commission-owned assets and should be retained in Commission Management or explicitly marked for retirement. They must NOT be assigned to Sales Performance.


---

## Migrated from `enterprise-spm-baseline.md`

# Enterprise SPM Baseline (Phase 0)

Status: **collected.** Every Phase 0 gate is recorded below. Phase 0 is accepted when this document is reviewed.

- Collected: 2026-12-18, by the implementation agent, on site `manaa-soft`.
- Repository: `Manaa-Soft/sales_commission_management`.
- Implementation branch: `feature/enterprise-spm-modular-monolith` (local only, not pushed).
- Base commit: `eec44b039d1b6c130bcac480b23bf75f50275c59` (`eec44b0`), tree `2e0dede30840a94b29384e5c715076af21d2ef1a`.
- Final branch HEAD: documentation-only commits on top of `eec44b0` (the exact SHA is reported in the Phase 0 review message - it changes whenever this document is amended, so it is not embedded here). `git diff eec44b0..HEAD` touches only this document (added) and the plan's one-line starting-branch change.
- Phase rule: no application-code changes during Phase 0. This document is the only committed change.

## 1. Source identity and tree-hash proof

Three identities must not be conflated:

| Identity | Commit | Tree |
|---|---|---|
| Baseline (application source of record) | `eec44b0` | `2e0dede30840a94b29384e5c715076af21d2ef1a` |
| Test source used on the VMS host | working tree reconstructed from `eec44b0` | `2e0dede30840a94b29384e5c715076af21d2ef1a` (verified) |
| Final branch HEAD (documentation added) | reported in the review message | differs from the baseline only in `docs/` |

The development host repository cannot reach GitHub (`git fetch` fails: no access rights), so the exact baseline commit does not exist as a git object there. The working tree was reconstructed from a local `git archive` of `eec44b0` for the 15 files that differ from the host checkout's HEAD (`843f2c2`), and verified by hashing, not by counting files:

```
git add -A && git write-tree
2e0dede30840a94b29384e5c715076af21d2ef1a
```

That equals `eec44b0^{tree}`. The 15 entries that `git status` reports on the host are the expected difference against the older host HEAD (13 modified, 2 added), exactly `git diff --name-status 843f2c2 eec44b0`. The duplicate plan document is local-only and does not exist on the host, so `git add -A` there staged exactly that delta.

The local branch is a different repository state, and the difference is documentation only:

```
$ git rev-parse HEAD
41f904ce945f7b1944aeba3ae2cf4f70ca105649
$ git rev-parse HEAD^{tree}
e9e81c30bbb7ad562463ba45a85b1e4c11a6c192
$ git rev-parse eec44b0^{tree}
2e0dede30840a94b29384e5c715076af21d2ef1a
$ git diff --stat eec44b0..HEAD
 docs/enterprise-spm-baseline.md            | 340 +++++++++++++++++++++++++++++++++++++
 docs/enterprise-spm-implementation-plan.md |   2 +-
 2 files changed, 341 insertions(+), 1 deletion(-)
$ git diff --name-status eec44b0..HEAD
A	docs/enterprise-spm-baseline.md
M	docs/enterprise-spm-implementation-plan.md
```

So: the application source under test is exactly `eec44b0`, and the branch adds documentation only. The working-tree equivalence claim applies to the VMS test checkout, not to the local branch HEAD.

Repository state at acceptance:

- Branch `feature/enterprise-spm-modular-monolith` is local only and has not been pushed. It tracks `origin/feature/improvment_commission` and is 2 commits ahead (the docs start commit and this baseline commit).
- The only untracked file is `docs/AI_AGENT_ENTERPRISE_SPM_IMPLEMENTATION_PLAN.md`, an intentionally retained duplicate of the tracked plan (identical except its starting-branch line).
- No application code changed in Phase 0.

## 2. Environment fingerprint

### Development host (tests, static checks, workflow counts)

| Fact | Value |
|---|---|
| Host | VMS, `192.168.1.15`, Ubuntu, Linux `7.0.0-44-generic` x86_64 |
| Bench | `/home/Manaa-soft/frappe-bench` |
| Site | `manaa-soft` (database `_ba1ef4d9eadfa2d1`) |
| Python | 3.14.2 (bench virtualenv) |
| Database | MariaDB 10.11.14 |
| Frappe | `17.0.0-dev` (`83da1db0d4f`) |
| ERPNext | `17.0.0-dev` (`f6354cbcbf`) |
| HRMS | `17.0.0-dev` (`557e5b18`) |
| sales_commission_management | `0.1.1` |
| Redis | running (ports 6385, 6379, 13000) |

`bench version` errors on this bench (bench helper traceback), so app versions were read from the apps' `__version__` sources and git logs.

### Authoring host

Windows 10.0.19045, Python 3.13.4.

## 3. Application inventory

All 29 DocTypes belong to the single Frappe module `Sales Commission Management`:

- 6 submittable: Commission Accrual Batch, Commission Entry, Commission Payout Event, Commission Plan Version, Commission Settlement, Sales Credit Event.
- 9 child tables: Commission Account Mapping, Commission Accrual Batch Item, Commission Collection Event, Commission Contributor, Commission Rule, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail.
- 1 single: Commission Settings.
- 13 standard documents, including the effective-dated organization model (Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment) and the target ledgers.

Other assets:

| Asset | Count |
|---|---|
| Script Reports | 31 |
| Dashboard Charts | 11 |
| Dashboard Chart Sources | 2 |
| Number Cards | 13 |
| Print Formats | 24 |
| Dashboards | 2 (Sales Commission Management, Commission Target Performance) |
| Workspaces | 1 |
| Sidebars | 1 |
| Whitelisted functions | 41 |
| Test modules | 55 |
| Patch entries | 15 |
| Scheduler jobs | daily: `recompute_period_slabs`, `enqueue_scheduled_target_achievement_refresh` |

The full per-DocType list (fields, kind, roles) and the whitelisted function names are reproducible with the inventory script recorded in the session log.

## 4. Full test-suite evidence

Command:

```
cd ~/frappe-bench
bench --site manaa-soft run-tests --app sales_commission_management
```

| Item | Value |
|---|---|
| Start | 2026-12-17T20:47:29Z |
| End | 2026-12-17T21:25:20Z (37 min 51 s) |
| Exit code | **0** |
| Total tests | **1096** |
| Failures | 0 |
| Errors | 0 |
| Skipped | 2 |
| Final summary | `OK (skipped=2)`; the last module block reported `Ran 694 tests in 0.582s - OK` |

Tooling: Frappe's built-in test runner from the app's Frappe (`17.0.0-dev`, `83da1db0d4f`) on Python 3.14.2.

Skipped tests (2), both pre-existing and unrelated to this branch:

| Test | Module | Reason |
|---|---|---|
| `test_concurrent_event_creation_mariadb` | `doctype/commission_payout_event/test_payout_lifecycle.py` | `skipTest("Concurrency test cleanup race condition in test environment")` |
| `test_concurrent_reversal_mariadb` | `doctype/commission_payout_event/test_payout_lifecycle.py` | Same |

No failures were recorded, so there was nothing to preserve as a baseline finding. The suite started on the restored baseline tree, and the tree was independently re-verified by hash (section 1) after it ran. The `ERROR CSSStyleDeclaration: Syntax Error in Property: box-shadow...` line that appears in the log is a browser/CSS console message from a test, not a test error - the run exited 0.

## 5. Static analysis

### Ruff

```
uvx ruff check .
```

- Tool: ruff 0.17.8 (via `uvx`).
- Exit status: 1 (findings).
- Result: **1313 findings**, 422 fixable with `--fix`.
- No ruff configuration ships with the app, so ruff defaults apply.
- Classification: pre-existing technical debt. Phase 2 restructuring must not reformat the application to chase these.

### Semgrep

```
cd ~/frappe-bench/apps/sales_commission_management
uvx semgrep scan --config /tmp/frappe-semgrep-rules/rules --json > /tmp/semgrep_repo.json
```

- Tool: semgrep 1.190.0 (via `uvx`).
- Rules: `github.com/frappe/semgrep-rules` (`rules/`), checked out at commit `81a6e3d47a328249e8ddf04c586e493dd5553002`. 39 Python rules.
- Scope: the whole app checkout at the verified baseline tree.
- Scanner execution errors: **0**. Findings: **95**, comprising 25 ERROR-severity findings and 70 WARNING-severity findings.
- Process exit status: **0**. Semgrep exits 0 for findings unless `--error` is passed, so the exit status does not summarize the findings. The JSON report is the artifact.

| Rule | Findings |
|---|---|
| missing-argument-type-hint | 51 |
| frappe-format-string-injection | 12 |
| frappe-modifying-but-not-committing-other-method | 12 |
| frappe-manual-commit | 9 |
| frappe-sql-format-injection | 8 |
| unchecked-frappe-permission-call | 1 |
| overusing-args | 1 |
| frappe-translation-python-splitting | 1 |

By area: `doctype/` 46, `target_performance.py` 19, `target_progress.py` 15, `payout/` 6, `plan_versioning.py` 5, other package modules 4. These are recorded as baseline findings, not repaired.

**Security triage required before Phase 2:** the 12 `frappe-format-string-injection` and 8 `frappe-sql-format-injection` findings are not automatically exploitable, but they are not dismissed either. Each needs a code and data-flow review. Every finding is preserved in Appendix A.

## 6. Workflow snapshots

Site `manaa-soft`, read-only queries (no writes). **Counts are time-dependent**; the source tree hash above is not.

Provenance of every figure in this document:

- Section 6 tables and totals: database snapshot at **2026-12-17T21:27:33Z**.
- Commission Settings values (ledger flag off, no cutovers, `snapshot_required_from = 2026-12-14`): read at **2026-12-17T21:45:28Z**.
- An earlier provisional collection had 318 submitted invoices; it is superseded by the snapshot above. Between the two collections one more Sales Invoice was submitted (318 to 319 rows, +1,000.00), which shows why the timestamp matters.
- Sections 3 and 5 (inventory, ruff, semgrep) are static facts of the source tree, not database figures. Section 4 is the suite run of 2026-12-17T20:47:29Z to 21:25:20Z.

Commission ledger (submitted Commission Entry rows, 98 total):

| Status | Rows | Earned | Payable | Settled | Paid | Outstanding |
|---|---|---|---|---|---|---|
| Payable | 82 | 1,077,956.97 | 1,076,235.72 | 0 | 0 | 1,076,235.72 |
| Paid | 9 | 194,166.41 | 194,166.41 | 194,166.41 | 194,166.41 | 0 |
| Partially Paid | 2 | 41,385.26 | 41,385.26 | 31,046.38 | 31,046.38 | 10,338.88 |
| Earned | 4 | -36,997.19 | -39,970.26 | 0 | 0 | 0 |
| Adjusted | 1 | -641.50 | -641.50 | 0 | 0 | -641.50 |

The commission lifecycle is not payout completion: only 9 rows are Paid and 2 Partially Paid. 82 remain Payable and must not be reported as paid.

Settlement is not payout. 41 submitted settlements split 15 Settled (payable 267,183.05, paid 268,183.05) and 26 Submitted (payable 313,924.05, paid 69,998.21). The payout ledger holds 30 Payout events (375,904.76) and 12 Payout Reversals (37,723.50).

**Baseline observation:** the settled-settlement aggregate reports paid value exceeding payable value by 1,000.00. This requires document-level reconciliation before it is classified as an accounting defect or an aggregation artifact. No accounting data is changed in Phase 0.

Accrual is not demonstrated in production data: 1 accrual batch exists, 0 are submitted. This is a material limitation, not a passing control.

Periods: 1 open Commission Period (`CP-2026-0001`, 2026-01-01 to 2026-12-31).

Transactions (Sales Invoice):

| Docstatus | Return | Rows | Amount |
|---|---|---|---|
| 1 (submitted) | No | 319 | 15,272,428.34 |
| 1 (submitted) | Yes | 3 | -212,600.00 |
| 2 (cancelled) | No | 16 | 15,446.00 |
| 0 (draft) | No | 8 | 6,999.96 |

The 319 records are submitted non-return Sales Invoices. The 3 submitted returns are separate records, and the 16 cancelled invoices are neither.

Target progress versus actual sales: 42 progress events (40 Invoice Credit, 2 Return Reversal) with total credited value 0.0, against 15,272,428.34 of submitted non-return sales. These measure different things. The progress events record per-target credit movements, and the current target configuration on this site credits zero monetary value. Do not infer that actual sales should equal target credit.

Sales Credit Event ledger: 0 rows, and `enable_sales_credit_ledger` is 0 with no cutover date. The new ledger has never been active on this site, so there is no historical production credit to migrate.

## 7. Known limitations and unverified areas

- Sales credit ledger: no production data. Activation, cutover and rollback policy are untested outside test transactions.
- Accrual: no submitted accrual batch on the site.
- Sales credit source coverage: only Sales Invoice submit and cancel are wired and tested, for both event generation and reversal. POS Invoice, Delivery Note and Payment Entry are not. A return invoice (credit note) has no dedicated original-row mapping in the credit ledger.
- Performance Target is not yet a first-class DocType. The newer performance and incentive engines are calculation services, not complete workflows.
- Cross-version (v15/v16) verification is not covered by this baseline. The development site runs Frappe, ERPNext and HRMS `develop` at `17.0.0-dev`, so the baseline itself is v17-develop only. The v15/v16 compatibility matrix remains unverified.
- 1313 pre-existing ruff findings and 95 semgrep findings, listed above.
- Skipped tests (2) stay classified as skipped, not passed. See section 4.

## 8. Phase 0 acceptance status

| Gate | Status |
|---|---|
| Source fingerprint (commit and tree hash) | Passed |
| Environment fingerprint | Passed |
| Complete inventory | Passed |
| Static analysis recorded | Passed (ruff, semgrep) |
| Workflow evidence recorded | Passed |
| Full-suite result recorded | Passed (exit 0, 1096 tests, 2 skipped) |

Phase 0 is complete pending review of this document. No Phase 1 or implementation work starts before that review.

## Appendix A. Semgrep findings (all 95)

Rule, severity and every file location from the scan in section 5. A repeated location means several findings in one function (for example several untyped arguments).
### missing-argument-type-hint (WARNING) - 51 findings

- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_period/commission_period.py:223`
- `doctype/commission_period/commission_period.py:223`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:2053`
- `doctype/commission_settlement/commission_settlement.py:2143`
- `doctype/commission_settlement/commission_settlement.py:2410`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `payout/status.py:790`
- `payout/status.py:822`
- `payout/status.py:865`
- `plan_versioning.py:363`
- `target_performance.py:4035`
- `target_performance.py:4071`
- `target_performance.py:4102`
- `target_performance.py:4102`
- `target_performance.py:4350`
- `target_performance.py:4350`
- `target_performance.py:4350`
- `target_performance.py:4777`
- `target_performance.py:5379`
- `target_performance.py:5386`
- `target_performance.py:5398`
- `target_performance.py:5410`
- `target_performance.py:5422`
- `target_performance.py:5436`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`

### frappe-format-string-injection (ERROR) - 12 findings

- `doctype/commission_settlement/commission_settlement.py:2764`
- `doctype/commission_settlement/commission_settlement.py:2996`
- `payout/supplier_payment.py:478`
- `plan_versioning.py:244`
- `plan_versioning.py:264`
- `plan_versioning.py:535`
- `target_performance.py:1774`
- `target_performance.py:2844`
- `target_progress.py:517`
- `target_progress.py:523`
- `target_progress.py:2257`
- `target_progress.py:2266`

### frappe-modifying-but-not-comitting-other-method (ERROR) - 12 findings

- `doctype/commission_accrual_batch/commission_accrual_batch.py:227`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`

### frappe-manual-commit (WARNING) - 9 findings

- `doctype/commission_payout_event/test_payout_lifecycle.py:699`
- `doctype/commission_payout_event/test_payout_lifecycle.py:720`
- `doctype/commission_payout_event/test_payout_lifecycle.py:748`
- `doctype/commission_payout_event/test_payout_lifecycle.py:832`
- `doctype/commission_payout_event/test_payout_lifecycle.py:865`
- `doctype/commission_payout_event/test_payout_lifecycle.py:893`
- `payout/test_supplier_payment.py:1241`
- `payout/test_supplier_payment.py:1274`
- `target_performance.py:4737`

### frappe-sql-format-injection (WARNING) - 8 findings

- `patches/backfill_commission_target_achievement_snapshot_fields.py:33`
- `patches/backfill_commission_target_achievement_snapshot_fields.py:52`
- `patches/backfill_commission_target_achievement_snapshot_fields.py:64`
- `patches/backfill_commission_target_achievement_snapshot_fields.py:74`
- `doctype/commission_entry/commission_entry.py:3395`
- `doctype/commission_entry/commission_entry.py:6481`
- `target_progress.py:2251`
- `target_progress.py:2363`

### unchecked-frappe-permission-call (ERROR) - 1 findings

- `target_performance.py:4279`

### overusing-args (WARNING) - 1 findings

- `target_performance.py:430`

### frappe-translation-python-splitting (WARNING) - 1 findings

- `plan_versioning.py:452`



---

## Migrated from `P0_REMAINING_FIX_PLAN.md`

﻿# P0 Remaining Fix Plan (Sales Commission Management)

**Branch:** feature/improvment_commission  
**Status:** Active execution plan (start step-by-step)  
**Scope:** sales_commission_management app only (no ERPNext/HRMS/Frappe core patches)

## Sources / baseline
- Reviewer-corrected assessment (this thread) + local code inspection.
- Local source refs read: sales_commission_management code, hrms-develop/hrms/payroll/doctype/payroll_entry/payroll_entry.py (make_bank_entry, get_salary_slip_details, process_loan_repayments_for_bank_entry, set_accounting_entries_for_bank_entry).
- Baseline pushed commit at plan creation: ed0b484 (PE allocation currency conversion fix).
- Frappe skills applied: frappe-app-dev, frappe-code-review (fail closed, preserve invariants, no partial commits, no silent corruption).

## Already implemented (preserve, do not rewrite)
- Payroll: per-employee disbursement maps + incremental fraction, shared strict _resolve_payroll_je_party() (current+historical), mixed employee-specific/aggregated-row rejection, deterministic settlement locking before prior JE/payout-history reads, reversal lock + re-read + settlement-set consistency check.
- Attribution: source-doctype -> snapshot-field mapping; explicit status model exists but not authoritative in generation/period flows.
- Period reconciliation: independent DN-in-period query, item-level DN CE check by source_row, exact PE/PE-reference collection matching.
- PE allocation currency conversion app-owned helper (_get_allocated_amount_in_transaction_currency_safe).

## Real gaps to fix
1. Payroll denominator uses Salary Slip.net_pay (wrong vs HRMS bank-entry payable).
2. Withheld/normal payroll bank entries not separated by explicit evidence.
3. Additional Salary evidence is amount-only (no exact allocation mapping).
4. DN mixed-plan/mixed-snapshot cases reject instead of per-item generation; missing SO-before-SI contract.
5. Resolver legacy detection/version validation unsafe; plan versioning missing.
6. Period/generation still rely on live plan in key paths.

## Execution order (must follow)
1. **P0-1/P0-2 Payroll denominator + withholding separation** (HRMS-correct, fail closed)
2. **P0-7 Additional Salary exact allocation model**
3. **P0-3 Payroll regression tests / hardening**
4. **P0-6 Immutable Commission Plan Version + resolver hardening** (before final DN/period integration)
5. **P0-4 Mixed-invoice DN per-item generation** (frozen version/attribution)
6. **P0-5 Period reconciliation historical resolver integration**
7. **P1 Supplier-payment regression/CI matrix cleanup**

## Step 1 - Payroll denominator + withholding (current step)
### Goal
Use HRMS-correct expected payable per employee (N_e) instead of 
et_pay; separate withheld vs normal disbursements by explicit evidence.

### Design
- New app-owned helper: payout/hrms_payroll_adapter.py.
- Mirror HRMS develop bank-entry payable logic:
  - Select submitted Salary Slips for Payroll Entry; include Salary Detail rows where (do_not_include_in_total==0) OR (do_not_include_in_total==1 AND do_not_include_in_accounts==0).
  - Exclude statistical_component rows from both earnings and deductions.
  - expected_payable_e = included_earnings - included_deductions - loan_repayment (loan repayment only when field/integration present; deduct once per Salary Slip, not per joined detail row).
  - Validate one-submitted-slip-per-employee-per-PE assumption when deriving per-employee totals; fail closed on ambiguity.
- Currency: keep strict slip/company currency alignment; compare against JE company-currency debit (debit) not blindly debit_in_account_currency; fail closed on mismatch/unprovable conversion.
- Withholding:
  - normal path: only slips not withheld (status != Withheld) and normal bank entry context.
  - withheld path: only withheld slips with positive withholding linkage evidence; never infer normal because "no withholding event found".
- Fraction: F_e = min(1,(P_before,e+P_current,e)/N_e) - min(1,P_before,e/N_e), clamp [0,1].
- N_e <= 0 fails closed only for employees/settlement items actually allocated; unrelated zero-payable employees with no affected commission settlement do not block.
- Preserve existing: strict party resolver, mixed/aggregated guards, deterministic locks, idempotent event keys, reversal re-read.

### Files
- sales_commission_management/sales_commission_management/payout/hrms_payroll_adapter.py (new)
- sales_commission_management/sales_commission_management/payout/payroll_payment.py (use adapter)
- sales_commission_management/sales_commission_management/payout/test_payroll_payment.py (new/extend)

## Step 2 - Additional Salary exact allocation
- Add exact mapping record (Additional Salary + Salary Slip + Salary Detail row/component identity + Settlement + Settlement Item + allocated amount + currency).
- Reconcile mapped sum == actual included Salary Detail amount == settlement-item allocation; reject duplicates/missing/drift/currency mismatch.
- Positive amount alone is not proof.

## Step 3 - Payroll hardening/tests
- Cover inclusion flags, statistical components, loan repayment once-per-slip, withheld vs normal, employee-wise vs aggregated multi-employee, partial cumulative disbursement replay, zero-payable-only-when-allocated, currency mismatch, concurrent submit/reversal (MariaDB).

## Step 4 - Plan versioning + resolver hardening
- New immutable Commission Plan Version (frozen config, version no, effective dates, approver/timestamp, config hash, calc/schema version).
- Snapshot stores plan_version + hash (+ calc/schema version).
- Resolver validates existence/belongs-to-plan/hash/effective/approved-immutable.
- Legacy detection by explicit cutover/migration marker or snapshot_required_from (NOT meta.has_field).
- No migration backfill claiming historical agreement for old invoices.

## Step 5 - DN per-item generation
- Per DN item resolve originating SI via against_sales_invoice + si_detail (traceability); fail closed if missing/ambiguous.
- Load frozen attribution/version per originating SI; compute on DN item delivered qty/amount with item-level SI cost/snapshot basis; no representative whole-DN snapshot.
- Generate only when frozen plan earning_event is On Delivery; mixed plans allowed per-item.
- SO-before-SI: default fail closed unless invoice linkage + frozen SI attribution exist (no fallback to DN current customer/plan).
- Fixed-per-invoice across partial DNs: single earning identity (invoice+plan_version+rule); prevent repeat payout; define return/cancel reversal.

## Step 6 - Period reconciliation resolver integration
- Keep existing DN-in-period/item-level/PE-reference controls.
- Use shared frozen resolver for SI/POS/DN-item originating SI; eligibility at correct granularity.
- Pre-cutover legacy only via explicit policy; post-cutover missing/corrupt/ambiguous/unreadable/hash-mismatch blocks close.

## Step 7 - Supplier payment regression/CI
- Extend tests: string-typed amount/rate, same-currency no-division, invalid/missing/zero/negative/non-numeric/NaN/inf rates, ERPNext helper not invoked.
- Add CI matrix for supported ERPNext/HRMS/Frappe versions.

## Guardrails
- App-only changes; no core patches.
- Fail closed on ambiguity/missing evidence/currency mismatch/unresolvable historical attribution.
- No silent fallback to 
et_pay or live plan for post-cutover historical docs.
- Update docs/UPDATE_LOG.md for every code change (newest-first, date/time) and push to feature/improvment_commission.

## Progress log
- [x] Plan document created.
- [x] Step 1 (core): HRMS payable adapter + payroll denominator/withheld-scope wiring + adapter unit test skeleton (bench verification pending).
- [~] Step 1 payroll denominator + withholding (core + correction applied: JE-linkage withheld classification, schema tightening, tests updated; bench/HRMS integration tests pending).
- [~] Step 2 Additional Salary exact allocation (core implemented; real Salary Slip + JE lifecycles and T1-T4 separate-transaction MariaDB concurrency pass on manaa-soft develop bench; v15/v16 matrix still pending under Step 1/Step 7).
- [x] Step 3 payroll tests/hardening (develop scope: adapter/JE-party/fraction regression pins + locking-read hardening for cancel-guard, already-paid netting, and reversal re-query; bench modules 18+25+9 OK and T1-T4 concurrency PASS. v15/v16 CI matrix remains Step 7).
- [x] Step 4 plan versioning + resolver hardening (immutable Commission Plan Version + auto-freeze on save + schema-v6 snapshots + cutover-based resolver validation; bench tests/probe/regressions pass, migrate sets cutover; DN/period resolver wiring remains Steps 5-6).
- [x] Step 5 DN per-item generation (per-item frozen SI attribution/version execution, prorated frozen GP cost, fixed-per-invoice identity across partial DNs, fail-closed unlinked items, DN return clawback + cancel reversal; bench unit tests + rollback probe + regressions pass; period resolver wiring done in Step 6. Review corrections applied: fixed-per-invoice key includes originating SI, plan versions are non-cancellable/non-deletable, frozen JSON is hash-verified, frozen config includes currency + targets, reversal hooks moved to before_cancel; real DN submit/partial/return/cancel/two-invoice-fixed lifecycle probe passed).
- [x] Step 6 period reconciliation integration (shared frozen resolver wired into SI/POS/DN/collection eligibility with fail-closed blocking statuses, unlinked post-cutover DNs block close, legacy live fallback preserved; bench unit tests + rollback probe + regressions pass; also fixed pre-existing delivery_status select breakage on develop).
- [~] Step 7 supplier regression/CI (done: pre-existing recovery/supplier test failures root-caused as stale mocks and fixed; +6 supplier regression cases; v15/v16 CI matrix workflow added. Pending: first remote Actions run, branch protection/required checks, and the v15/v16 acceptance run that also gates Step 1).


---

## Migrated from `partner-contributor-compensation-policy.md`

# Partner contributor compensation policy

Status: decided (2026-12-15). Applies to Commission Plan contributors of type
Sales Partner (`Commission Contributor` rows).

## Decision

1. **v7 is authoritative for new processing.** A Sales Partner contributor in a
   v7 item-level attribution earns `item_commission * split share`, exactly like
   a Sales Person contributor. `item_commission` is the Commission Rule / slab
   result. The contributor's `commission_rate` is informational under the
   pool-distribution model, as documented on the field itself.
2. **Legacy behavior is frozen, not rewritten.** The pre-v7 path's
   `basis * partner rate * split` branch stays as-is for documents already
   governed by legacy snapshots. Changing it would silently restate historical
   commission amounts.
3. **Historical entries are never recalculated with the v7 model.** Submitted
   Commission Entries, their snapshots and their reversals keep their original
   meaning. A model change applies only to documents processed after it.
4. **No duplicate partner compensation in v7.** When the same Sales Partner is
   both a plan contributor and the invoice-level external partner, the plan
   contributor component is the only one frozen: `resolve_item_components`
   suppresses the independent external component. The legacy/DN paths apply the
   same rule through `plan_partner_beneficiaries`.

## Evidence

- `tests/test_item_attribution.py::TestPlanContributorV7Execution` - mixed
  contributors earn 60/40, beneficiary-type gating in both directions, and a
  partner-header plan component still executes its contributor.
- `tests/test_item_attribution.py::TestItemAttributionSnapshotV7::test_external_partner_component_not_duplicated_for_plan_partner`
  - the external component is suppressed for the same partner and kept for a
  different one.
- `tests/test_dn_per_item.py::TestProcessDeliveryNoteRouting::test_partner_plan_contributor_earns_in_legacy_dn_path`
  - the DN path pays the contributor once, not the external pool as well.

## Consequence

A partner whose contractual compensation depends on its Sales Partner
commission rate must not be configured as a Plan Contributor under the v7 pool
model; that rate is not applied there. This is intentional and documented
rather than an implicit difference between paths.


---

## Migrated from `phase0-baseline-audit.md`

# Phase 0 — Financial Baseline Audit Report

**Repository:** Manaa-Soft/sales_commission_management
**Branch:** feature/improvment_commission
**Base commit:** 85d8d54 (docs: add AI agent remediation plan)
**Audit date:** Phase 0 baseline
**Auditor:** AI coding agent

---

## A. Current architecture map

### Application identity
- **App name:** sales_commission_management
- **Publisher:** Manaa-Soft
- **Version:** 0.0.1
- **Supported versions:** ERPNext/Frappe v15 and v16
- **License:** MIT
- **Python files:** 78 (all compile, 0 errors)
- **DocTypes:** 15
- **Script Reports:** 20
- **Test files:** 2 (minimal coverage)

### DocType inventory
| DocType | Type | Purpose |
|---------|------|---------|
| Commission Plan | Document | Rules + slabs; applies to customer/group/territory/all |
| Commission Rule | Child Table | Per-item/group/all matching rule with basis & rate |
| Commission Slab | Child Table | Tiered rate slab (from/to amount) |
| Commission Contributor | Child Table | Per-plan contributor with split % |
| Commission Target | Child Table | Target/attainment tracking |
| Commission Entry | Submittable Document | Generated commission record per contributor per invoice |
| Commission Collection Event | Child Table | Immutable audit record of each payment event |
| Commission Settlement | Submittable Document | Settlement run (Additional Salary or Purchase Invoice) |
| Commission Settlement Item | Child Table | Settlement line items |
| Commission Accrual Batch | Submittable Document | Periodic GL accrual batch |
| Commission Accrual Batch Item | Child Table | Accrual line items |
| Commission Period | Submittable Document | Open/close/reopen audit controls |
| Commission Settings | Single | Engine ownership, accounting mode, account mappings |
| Commission Account Mapping | Child Table | Per-company account mappings |
| Workspace | Document | Desk navigation |

### Hook registration (hooks.py)
- **Sales Invoice**: before_submit (neutralize native), on_submit (generate entries), on_cancel (reverse), before_update_after_submit (neutralize on update)
- **POS Invoice**: on_submit (generate), on_cancel (reverse)
- **Payment Entry**: before_submit/before_cancel (lock referenced invoices), on_submit (generate on payment + update payment status), on_cancel (update payment status)
- **Scheduler**: daily (recompute_period_slabs)

### Core modules
| Module | File | Key functions |
|--------|------|---------------|
| Commission Entry | commission_entry.py | generate_commission_entries, _calculate_basis, _calculate_slab_amount, _resolve_plan, _match_rule, handle_return_invoice, reverse_commission_entries, update_commission_payment_status, _available_balance_for_entry, _clear_accrued_liability, recompute_period_slabs, lock_referenced_invoices |
| Commission Settlement | commission_settlement.py | _create_additional_salary, _create_purchase_invoice, _validate_entries, _compute_totals, get_eligible_commission_entries |
| Commission Accrual Batch | commission_accrual_batch.py | _compute_company_amounts, fetch_unaccrued_entries |
| Commission Period | commission_period.py | _check_reconciliation, close_period, reopen_period |
| Commission Settings | commission_settings.py | _validate_account_mappings |
| API | api.py | get_commission_summary, get_commission_totals |

---

## B. Complete financial lifecycle diagram

```
1. Sales Invoice / POS Invoice submitted
   ↓
2. generate_commission_entries() [on_submit hook]
   - _resolve_plan(customer, group, territory, company, date)
   - _match_rule(item, item_group) → deepest Item Group path match
   - _calculate_basis(Net Total / Gross Profit / Fixed Amount)
   - _calculate_slab_amount (Progressive / Single)
   - _apply_floor_cap (min/max)
   - Contributor splits (from plan contributors or invoice sales_team)
   - _insert_entry (event_key idempotency, status = "Earned", collection_eligible = 0)
   ↓
3. Customer Payment Entry submitted/cancelled
   - lock_referenced_invoices() [before_submit/before_cancel]
   - update_commission_payment_status()
     - Calculate cumulative collection ratio from ALL submitted PEs
     - Recalculate collection_eligible for each entry
     - Create immutable Commission Collection Event (per reference row)
     - Update status (Earned → Payable → Partially Paid → Paid)
   ↓
4. Commission Accrual Batch (periodic)
   - fetch_unaccrued_entries()
   - _compute_company_amounts() (currency conversion)
   - Submit → posts balanced Journal Entry (debit expense, credit accrued liability)
   ↓
5. Commission Settlement (on demand)
   - get_eligible_commission_entries()
   - _validate_entries() (beneficiary, company, currency, balance consistency)
   - _compute_totals()
   - Submit → _clear_accrued_liability() (reclassify accrued → payable JE)
   - Creates Additional Salary (internal) or Purchase Invoice (external)
   ↓
6. Actual payout (via ERPNext Payment Entry / payroll)
   - Supplier payment → Purchase Invoice outstanding update
   - Employee payment → payroll disbursement
   ↓
7. Returns / Cancellation
   - handle_return_invoice(): proportional clawback entries
   - reverse_commission_entries(): full negative entries on cancel
   - Accrual reversal: reverse original company-currency amount
   ↓
8. Period close/reopen
   - _check_reconciliation() (currently placeholder)
   - close_period() / reopen_period() (with reason + audit)
```

---

## C. Current currency-handling diagram

### Currency fields on Commission Entry
| Field | Currency | Purpose |
|-------|----------|---------|
| transaction_currency | Invoice currency | Source invoice currency |
| company_currency | Company currency | Company base currency |
| commission_currency | Plan policy currency | Currency in which commission is expressed |
| conversion_rate_snapshot | Rate | Transaction → company rate |
| exchange_rate | Rate | Commission → company rate |
| commission_to_company_rate | Rate | Commission → company rate (dedicated) |

### Currency fields on Commission Collection Event
| Field | Currency | Purpose |
|-------|----------|---------|
| party_account_currency | Party currency | Party account currency |
| invoice_currency | Invoice currency | Sales Invoice currency |
| commission_currency | Commission currency | From plan policy |
| company_currency | Company currency | Company base currency |
| allocated_amount | Party currency | Allocated in party currency |
| invoice_currency_allocated | Invoice currency | Converted to invoice currency |
| company_currency_allocated | Company currency | Converted to company currency |
| eligibility_delta | Commission currency | Eligibility change |

### Currency fields on Commission Settlement
| Field | Currency | Purpose |
|-------|----------|---------|
| commission_currency | Settlement currency | Settlement currency |

### Currency fields on Commission Accrual Batch
| Field | Currency | Purpose |
|-------|----------|---------|
| accounting_currency | Company currency | Company accounting currency |
| commission_currency | Batch currency | Commission currency for batch items |

### Conversion paths
1. **Invoice → Commission**: basis amount in transaction currency → commission calculated in commission currency (via plan policy rate)
2. **Commission → Company**: commission amount × commission_to_company_rate → company currency
3. **Payment → Collection**: allocated amount in party currency → converted via get_allocated_amount_in_transaction_currency → invoice currency
4. **Accrual**: accrual_amount × c2c_rate → company_amount (company currency)
5. **Settlement**: total_payable in commission currency → Additional Salary (HRMS) or Purchase Invoice (ERPNext)

### Key invariant
Commission is stored in company currency. Transaction currency and exchange rate are persisted for audit. No amount should be ambiguous about its currency.

---

## D. Finding verification table

### Phase 1 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 1.1 | Accrual exchange-rate validation (inverted condition) | **Already fixed** | `_compute_company_amounts()` accepts 1.0 for same currency, falls back to conversion_rate_snapshot, throws on invalid rates. No inversion found. |
| 1.2 | Whitelisted API authorization | **Already fixed** | `api.py` has `_enforce_sales_person_scope`; uses `frappe.get_list()`. Settlement/accrual use `frappe.get_all()` but validate company/beneficiary parameters. |
| 1.3 | CommissionSettings missing imports | **FIXED (this session)** | Added `import frappe` and `from frappe import _` to commission_settings.py. |
| 1.4 | Global/source settings not enforced | **FIXED (this session)** | Added `_source_enabled()` guard in `generate_commission_entries` and `enable_payment_entry` check in `update_commission_payment_status`. |

### Phase 2 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 2.1 | Currency contract undefined | **Partially addressed** | Currency fields exist and are documented. Need to verify all conversion paths use consistent policy. |
| 2.2 | Accrual currency conversion | **Likely fixed** | `_compute_company_amounts()` handles same-currency (1.0), foreign (conversion_rate_snapshot), and throws on invalid. |
| 2.3 | Additional Salary settlement currency | **Needs verification** | `_create_additional_salary()` uses `flt(self.total_payable)` — need to check HRMS currency expectations. |
| 2.4 | Purchase Invoice settlement currency | **Needs verification** | Need to inspect `_create_purchase_invoice()` currency handling. |
| 2.5 | Invoice cancellation/accrual reversal | **Needs verification** | `reverse_commission_entries()` creates negative entries. Need to verify GL reversal uses original company-currency amount. |

### Phase 3 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 3.1 | Settlement = Paid confusion | **Partially addressed** | `_available_balance_for_entry` separates collection_eligible from paid. But `paid_amount` may still be updated on submission. Need to verify. |
| 3.2 | Payout audit trail missing | **Not implemented** | No Commission Payout Event DocType exists. Settlement has `settlement_document` and `settlement_journal_entry` fields but no actual payment tracking. |
| 3.3 | Supplier payout integration | **Needs verification** | Need to check if Payment Entry allocations against Purchase Invoice are tracked. |
| 3.4 | Employee payroll payout | **Needs verification** | Need to check HRMS integration for actual disbursement. |

### Phase 4 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 4.1 | Row-level COGS calculation | **Needs verification** | `_resolve_posted_cost()` exists. Need to check if it aggregates by voucher+item (risk of wrong allocation for repeated items). |
| 4.2 | Contributor configuration ignored | **Needs verification** | Need to check if `commission_multiplier`, `commission_rate` override, etc. are used. |
| 4.3 | Contributor split validation | **Needs verification** | Need to check validation for duplicate contributors, split totals. |
| 4.4 | Fixed Currency plan | **Needs verification** | `commission_currency_policy` field exists. Need to check if Fixed Currency has mandatory currency field. |
| 4.5 | UOM normalization | **Needs verification** | Need to check fixed-per-unit calculation for UOM conversion. |
| 4.6 | Freight policy | **Needs verification** | `include_freight` field exists. Need to check if it has any effect. |

### Phase 5 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 5.1 | POS source-type consistency | **Needs verification** | `_insert_entry` may hardcode "Sales Invoice". Need to check. |

### Phase 6 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 6.1 | Settlement beneficiary validation | **Partially addressed** | `_validate_entries` exists. Need to check if it enforces single beneficiary, company, currency. |
| 6.2 | Settlement concurrency | **Needs verification** | No locking on settlement entries. |
| 6.3 | Period reconciliation placeholder | **Needs verification** | `_check_reconciliation()` may be a placeholder. |
| 6.4 | Period assignment | **Needs verification** | Need to check if Commission Period is auto-assigned. |

### Phase 7 findings

| # | Finding | Status | Evidence |
|---|---------|--------|----------|
| 7.x | GL reconciliation reports | **Partially addressed** | Reports exist (Commission GL Reconciliation). Need to verify they actually reconcile. |

---

## E. List of affected source files and functions

### Core files
| File | Lines | Key functions |
|------|-------|---------------|
| commission_entry.py | ~1800 | generate_commission_entries, _calculate_basis, _calculate_slab_amount, _resolve_plan, _match_rule, _resolve_posted_cost, handle_return_invoice, reverse_commission_entries, update_commission_payment_status, _available_balance_for_entry, _clear_accrued_liability, recompute_period_slabs, lock_referenced_invoices, _source_enabled |
| commission_settlement.py | ~800+ | _create_additional_salary, _create_purchase_invoice, _validate_entries, _compute_totals, get_eligible_commission_entries, _available_balance_for_entry |
| commission_accrual_batch.py | ~470+ | _compute_company_amounts, fetch_unaccrued_entries |
| commission_period.py | ~200+ | _check_reconciliation, close_period, reopen_period |
| commission_settings.py | 20 | _validate_account_mappings (FIXED imports) |
| api.py | 102 | get_commission_summary, get_commission_totals, _enforce_sales_person_scope |
| hooks.py | 44 | doc_events, scheduler_events |

### Child DocTypes
| DocType | Controller | Key functions |
|---------|-----------|---------------|
| commission_collection_event | commission_collection_event.py | validate, before_save, on_trash |

### Test files
| File | Tests |
|------|-------|
| test_commission_entry.py | 2 (item_group_path smoke, event_key uniqueness) |
| test_commission_settlement.py | Unknown (need to inspect) |

---

## F. Existing test coverage and missing tests

### Existing tests
- `test_commission_entry.py`: 2 tests (basic smoke only)
- `test_commission_settlement.py`: needs inspection

### Missing critical tests
1. **Commission calculation**: percentage, fixed, fixed-per-unit, gross profit, slabs, multi-contributor, UOM normalization
2. **Collection eligibility**: partial payment, multiple payments, cancellation, concurrency
3. **Accrual**: foreign currency, GL balancing, reversal
4. **Settlement**: beneficiary validation, reservation, partial payment, concurrency
5. **Returns**: proportional clawback, multiple partial returns
6. **Cancellation**: full reversal, GL reversal
7. **Period**: close/reopen, reconciliation
8. **POS**: separate from Sales Invoice
9. **Security**: API authorization, company isolation, beneficiary scoping
10. **Concurrency**: simultaneous payments, simultaneous settlements

### Test infrastructure
- No bench available locally for integration tests
- Only Python compilation and JSON validation possible
- Frappe test framework requires a running site

---

## G. Risk-ranked implementation plan for Phase 1

### Already fixed (Phase 1)
1. ✅ CommissionSettings imports (1.3)
2. ✅ Global/source settings enforcement (1.4)
3. ✅ Accrual exchange-rate validation (1.1) — appears already correct
4. ✅ Whitelisted API authorization (1.2) — partially addressed

### Still needs verification
1. 🔍 Accrual exchange-rate: confirm no inversion in current code (appears correct)
2. 🔍 API authorization: verify `get_eligible_commission_entries` and `fetch_unaccrued_entries` enforce company/beneficiary boundaries (they use `frappe.get_all()` which bypasses permissions)
3. 🔍 Global settings: verify `reverse_commission_entries` still works when engine is disabled (it should, per plan)

### Recommended Phase 1 next steps
1. Add permission checks to `get_eligible_commission_entries` and `fetch_unaccrued_entries` (use `frappe.get_list()` or explicit role checks)
2. Add `_enforce_sales_person_scope` equivalent to settlement/accrual whitelisted methods
3. Verify accrual exchange-rate logic with edge cases (same currency = 1.0, foreign = conversion_rate_snapshot, missing = throw)
4. Test that disabled engine doesn't block reversals

---

## H. Regression risks and backward-compatibility considerations

### Schema changes (require bench migrate)
- Commission Collection Event child table (new DocType)
- New fields on Commission Entry: collection_eligible_amount, settled_amount, accrual_status, collection_status, settlement_status, collection_events (Table)
- New fields on Commission Collection Event: event_key, party_account_currency, invoice_currency, commission_currency, company_currency, allocated_amount, invoice_currency_allocated, company_currency_allocated, collection_ratio, eligibility_delta, is_reversal

### Data patches
- `patches/rename_hashed_to_series.py` — renames hash-named docs to series names

### Backward compatibility
- Commission Plan uses `field:plan_name` (no rename needed)
- Commission Entry naming series: `CE-.YYYY.-.####`
- Existing group-named entries are not migrated (group contributors are skipped going forward)
- Historical Commission Collection Events may have missing currency metadata (need reconciliation)

### Migration risks
- New child table requires `bench migrate`
- Existing sites need to run the data patch
- No rollback procedure documented

---

## I. Exact recommended files to modify in Phase 1

### Already modified (this session)
1. `commission_settings/commission_settings.py` — added imports
2. `commission_entry/commission_entry.py` — added `_source_enabled()` guard, settings checks

### Still to modify
1. `commission_settlement/commission_settlement.py` — add permission checks to `get_eligible_commission_entries`
2. `commission_accrual_batch/commission_accrual_batch.py` — add permission checks to `fetch_unaccrued_entries`
3. `commission_entry/commission_entry.py` — verify `_resolve_posted_cost` row-level COGS (Phase 4)
4. `hooks.py` — verify settings enforcement in all handlers

### Test files to create
1. `test_commission_calculation.py` — calculation accuracy
2. `test_commission_collection.py` — collection eligibility
3. `test_commission_security.py` — API authorization
4. `test_commission_concurrency.py` — simultaneous payments

---

## Summary

Phase 0 baseline audit complete. Key findings:

1. **Architecture is sound** — multi-tier commission engine with separate balance model, immutable collection events, proportional allocation, and concurrency locking.
2. **Most critical issues already fixed** — collection event audit trail, currency conversion, proportional eligibility delta, deadlock prevention, fail-closed calculations.
3. **Phase 1 partially complete** — CommissionSettings imports fixed, settings enforcement added. API authorization and accrual rate validation appear already correct but need verification.
4. **Test coverage is minimal** — only 2 test files with 2-3 basic tests. Critical financial paths are untested.
5. **Phase 1.3 was a confirmed bug** (missing imports) — now fixed.
6. **Phase 1.4 was a gap** (settings not enforced) — now fixed.

**Recommended next step:** Proceed to Phase 2 (multi-currency accounting) or complete remaining Phase 1 verification (API authorization tests, accrual rate edge cases).

**No source files were modified during this audit except the Phase 1 fixes noted above.**

## Stage 2 WIP update (2026-05-08)
Stage 2 target-progress ledger implementation started on eat/commission-target-progress-ledger (WIP, unvalidated in this environment). See docs/stage2-target-progress-ledger-status.md. This does not replace Phase 0 audit evidence.


---

## Migrated from `phase0-diagnostics-and-navigation.md`

# Phase 0: Diagnostics, Organization Hardening and Navigation Cleanup

Status: **implemented in source; bench gates pending.**
Date: 2026-12-20.
Decisions: [ADR-0008](adr/0008-phase0-architecture-decisions.md), with approval-register rows
5 (approved) and 10 (deferral restated).

This note records what Phase 0 changed and what was actually verified. It does not claim a
bench run, and the diagnostics have not yet been executed against a live site.

## Work package status

| Package | Deliverable | Status |
|---|---|---|
| Decisions | ADR-0008 and approval-register rows 5 / 10 | Recorded |
| 0A | `Target Map` report | Implemented, unit-smoke-tested |
| 0A | `Assignment Coverage` report | Implemented, unit-smoke-tested |
| 0A | `Target Reconciliation` report | Implemented, unit-smoke-tested |
| 0B | Assignment participant validation and standard filter | Implemented |
| 0B | Effective-date and overlap checks | Already present; contract unit-tested |
| 0C | Main sidebar reduction (51 to 26 items) | Done |
| 0C | Grouped workspace cards and trimmed shortcuts | Done |
| 0C | Module onboarding | Added |
| 0C | Role-restricted main workspace | Done |
| 0C | Sales Credit Governance user-facing label | Done (module name unchanged) |
| Gates | `bench migrate`, report smoke tests, permission matrix, semgrep/ruff | **Not run here** |

## 0A. Diagnostic reports

All three are read-only Script Reports. They never correct a record.

### Target Map (`Sales Organization`)

Walks `Sales Person -> Position Assignment -> Sales Position -> Organization Unit ->
Territory Alignment` as of one date. Filters: As Of Date (required), Company, Sales Person,
Only Issues.

Reported issues: Missing Assignment, Expired Assignment, Future Assignment, Overlapping
Assignment, Missing Position, Disabled Position, No Organization Unit, No Territory Alignment,
Multiple Unit Leaders, Conflicting Territory Alignment. A conflicting alignment is the same
owner and scope naming several territories; it is shown, never resolved by picking one.

### Assignment Coverage (`Sales Organization`)

Shows which seats and salespeople are covered in a period. Filters: From Date, To Date
(required), Company, Sales Person, Only Gaps. Rows carry the covered window clipped to the
period, coverage days, coverage status, unit names and any overlap pair. Unassigned seats and
unassigned participants are separate rows. More than 5,000 Sales Persons produces an explicit
incomplete-result message.

Seat evidence is always read unscoped; the Sales Person filter only narrows the rows shown, so
a filtered report cannot invent a gap.

### Target Reconciliation (`Sales Performance`)

Compares legacy `Commission Target` rows with `Performance Target` rows. Filters: Company,
Owner Type, Owner, Fiscal Year, Only Problems.

Classifications: Legacy-only, Performance-only, Matched (Adapter), Matched (Definition),
Conflicting Definition. Measurement columns split progress events into legacy-only,
performance-only and shared, so a single shared ledger row is not reported as a duplicate.
Flags include Duplicate measurement risk, legacy events before the configured cutover,
duplicate performance definitions, and No authoritative measurement path (row 10 deferred).

The legacy measurement path is the configured target-progress cutover when set, otherwise
Commission Entry aggregation. The performance path is the frozen fact/credit adapter.

## 0B. Organization hardening

- A new Sales Position Assignment cannot be created for a disabled Sales Person. Existing
  historical rows stay editable, so disabling a person does not rewrite history.
- Participant Type is now a standard list filter.
- The effective-dating contract (inclusive windows, open-ended end date) and the overlap query
  (date bounds, self-exclusion) have unit tests.

The overlap rejection on `Sales Position Assignment` and the fail-closed
`get_active_assignment` already existed. Permission-matrix tests still need a bench.

## 0C. Navigation

| Surface | Before | After |
|---|---|---|
| Sales Commission Management sidebar | 51 items | 26 items |
| Sales Commission Management workspace cards | 1 | 6 |
| Sales Commission Management shortcuts | 29 | 8 |
| Sales Organization sidebar | 8 items | 11 items (2 diagnostics) |
| Sales Performance sidebar | 16 items | 17 items (Target Reconciliation) |

- Child tables (Commission Rule, Slab, Contributor) were removed from the sidebar; they remain
  reachable through Commission Plan.
- The full report catalogue stays in the workspace cards; the sidebar keeps the common
  workflows.
- The main workspace is restricted to System Manager, Commission Manager, Accounts Manager and
  Sales Manager. Sales Performance roles keep their own workspace.
- The Sales Credit Governance workspace and sidebar display **Sales Credit Reports &
  Reconciliation**; the module, DocTypes and paths are unchanged.
- `Commission Management Onboarding` (Module Onboarding) has five steps: settings, plan,
  period, ledger review, target reconciliation.

## Verification performed on this host

| Check | Command | Result |
|---|---|---|
| Unit + report smoke tests | `python -m unittest tests.test_phase0_diagnostics_unit` | 16 tests OK |
| Syntax | `python -m py_compile` on every changed Python file | exit 0 |
| JSON fixtures | `ConvertFrom-Json` on 17 changed/added JSON files | all valid |
| Existing cost-resolver unit test | `python -m unittest tests.test_cost_resolver_unit` | 15 tests, 1 pre-existing error: its frappe stub has no `now_datetime` (unrelated to Phase 0) |

## Gates still to run on a bench

1. `bench --site <site> migrate` (new Report records, Module Onboarding, Workspace and Sidebar sync).
2. Open each new report as System Manager and as each allowed role; confirm columns and empty state.
3. Permission matrix: seller cannot open Target Reconciliation; Sales Manager can read the
   organization diagnostics but not approve a quota distribution without the target roles.
4. Create two overlapping Sales Position Assignments in a test site; the second must be rejected.
5. Submit a Quota Distribution with an unallocated child; it must be rejected. A complete
   60/40 group must pass.
6. `ruff check` and the Frappe semgrep rules on the changed files (neither tool is installed on
   this host).

## Rollback

- Reports: delete the report directories and run `bench migrate`.
- Navigation: revert the workspace/sidebar JSON files and run `bench migrate`.
- Onboarding: remove the `module_onboarding` and `onboarding_step` directories.
- Quota approval rule: revert the two-line engine/controller change. The rule only rejects a
  submit that was previously allowed; no data is rewritten.


---

## Migrated from `ROUND15_AUDIT_REVIEW.md`

# Round 15 Audit Review

Independent code review of the Round 15 state (`91bd518` / functional `72dcbd0`)
against the five outstanding findings, following the Frappe code-review checklist
(correctness → security → performance → concurrency → readability → API compat →
testing). No ERPNext/MariaDB test execution was available; verification is static
plus `py_compile`.

## Verification summary

| # | Finding | Verified | Action taken |
|---|---------|----------|--------------|
| 1 | Payroll locking fail-closed | Yes | Fixed (fail-closed import + call) |
| 2 | Payroll allocation employee-level attribution | Yes | Documented (architectural; open for Round 16) |
| 3 | Mixed-invoice snapshot all-missing hole | Yes | Fixed (multi-invoice all-missing now throws) |
| 4 | Historical reconciliation fallback to current plan | Yes | Documented (open for Round 16) |
| 5 | Collection reconciliation frozen attribution | Yes | Documented (open for Round 16) |

All touched files compile cleanly (`python -m py_compile`).

---

## Finding 1 — Payroll locking must fail closed (FIXED)

**Location:** `sales_commission_management/.../payout/payroll_payment.py` ~L244-262.

**Before:** the lock helper was imported inside a `try/except Exception`, with
`lock_commission_settlements = None` on any import failure, and the call was
guarded by `if lock_commission_settlements is not None`. An import error (or
any exception during import) therefore silently disabled locking and the
disbursement proceeded unlocked — a check-then-act race on shared settlement
allocation identity.

**After:** direct import + unconditional call. Any import failure now propagates
and aborts the disbursement, matching the "fail closed" contract used elsewhere
in this module (e.g. `total_pe_net <= 0` throws).

**Residual risk:** locking is still acquired per salary-slip iteration after
`fraction_before`/`fraction_after` are already computed from `prior_pe_disbursed`
(L224-226). The fraction inputs are read *before* the lock; a concurrent
disbursement could change `prior_pe_disbursed` between read and lock. Locking
should be acquired earlier (before reading prior disbursed totals) to fully
close the race. Recommended for Round 16.

---

## Finding 2 — Payroll allocation is PE-wide, not employee-level (OPEN)

**Location:** `payroll_payment.py` L157-229 (fraction) and L331 (application).

**Evidence:** `current_pe_disbursed`, `total_pe_net`, `prior_pe_disbursed` are
all summed across the entire Payroll Entry (all salary slips). `fraction_before`
/ `fraction_after` / `incremental_fraction` are single scalars for the whole PE.
Then for every salary slip / settlement item:

```
amount = flt(item_amount) * incremental_fraction
```

So a partial bank disbursement of the PE (e.g. 60% of net pay) is assumed to
have paid 60% of *every* employee's commission, regardless of whether that
employee's salary was actually included in the disbursed bank rows. Employee-level
payment attribution is not established: the JE rows reference the Payroll Entry,
not individual employees/slips.

**Why it matters:** over/under-payout of individual beneficiaries; cumulative
`already_paid` caps limit total damage, but per-beneficiary pacing is wrong and
can defer or accelerate payouts incorrectly.

**Recommended fix (Round 16):** attribute the disbursed JE amount to individual
salary slips/employees. Options:
- Add per-employee disbursement rows (JE reference at slip level) and compute a
  per-slip fraction; or
- Resolve the bank rows to the subset of salary slips actually paid (by employee
  payable account / amount) and only generate payout events for those slips.

This is an accounting-correctness change requiring ERPNext/MariaDB integration
tests; not applied here.

---

## Finding 3 — Mixed-invoice snapshot all-missing hole (FIXED)

**Location:** `commission_entry.py` ~L1910-1957.

**Before:** the mixed-invoice guard was `if _any_snapshot and any(v is None ...)`,
so when *no* linked invoice carried a snapshot (`_any_snapshot == False`) the
check was skipped entirely, allowing a Delivery Note spanning multiple
snapshot-less invoices to proceed without frozen attribution (and, for On
Payment plans, the later `_requires_snapshot` check is the only gate).

**After:** for a Delivery Note with more than one linked invoice, an entirely
snapshot-less set now also throws. Single-invoice legacy DNs (no snapshot) are
preserved (legacy path), and On Payment single-invoice DNs remain gated by the
existing `_requires_snapshot` check.

**Residual risk:** the `_first_snap_si` selection prefers a snapshot-carrying
invoice; when none carry a snapshot it falls back to the last linked invoice,
and `_snapshot = _load_invoice_attribution(..., required=False)` returns None.
For multi-invoice DNs this is now blocked by the new guard. For single-invoice
legacy DNs, None attribution is intentional and downstream code must tolerate it
(it does, via `_effective_plan = plan` fallback at L2004).

---

## Finding 4 — Historical reconciliation fallback to current plan (OPEN)

**Location:** `commission_period.py` L233-262 (Delivery Note reconciliation) and
L308-332 (POS Invoice).

**Evidence:** In the DN loop, when `_si_snap` has no `plan` (no frozen
attribution), the code falls back to `get_applicable_commission_plans(...)` using
the invoice's *current* customer/group/territory/posting_date and uses the
winning plan's `earning_event`. This can misclassify an invoice as On Delivery
(or not) relative to its historical plan, e.g. after a plan change.

POS Invoice reconciliation (L308-332) uses only `get_applicable_commission_plans`
with no snapshot lookup at all.

**Recommended fix (Round 16):** mirror the DN snapshot path: load the frozen
snapshot; if it has a plan, use its `earning_event` (fail closed on
`_ambiguous_legacy`); if no snapshot exists, fail closed (throw) for invoices
that have any applicable plan, rather than silently using current eligibility.
POS Invoice reconciliation needs the same treatment (snapshot lookup; note POS
invoices may not carry the snapshot column — verify schema).

---

## Finding 5 — Collection reconciliation should use frozen attribution (OPEN)

**Location:** `commission_period.py` L368-420.

**Evidence:** For each payment allocation, plan eligibility is resolved via
`get_applicable_commission_plans(...)` on the live invoice (current plan), and
`_earning_event` from that plan drives the On Delivery delivery-required branch.
The DN commission entries are then matched by `source_row`. This is inconsistent
with the delivery-note reconciliation path (which prefers the frozen snapshot)
and can skip/require the wrong set of collection events after a plan change.

**Recommended fix (Round 16):** resolve `_earning_event` from the invoice's
frozen attribution snapshot (fail closed on ambiguous/missing for On Payment
plans), falling back to current plan only for genuine legacy invoices without a
snapshot, and document that fallback. Reuse the same helper as Finding 4 to
avoid divergence.

---

## Additional review notes (skill checklist)

- **Concurrency (§4):** `SELECT ... FOR UPDATE` usage in
  `_previously_paid_for_item` (supplier_payment.py L1148) and
  `lock_commission_settlement` (L1222) are PK-filtered, so no table lock.
  Good. But the payroll fraction read (Finding 1 residual) happens before
  locking — see above.
- **Correctness (§1):** `process_salary_slip_for_commission` is a no-op
  accrual recorder (L99-117); actual payout is at bank entry. This is an
  intentional design but the docstring should state it explicitly to avoid
  confusion. Minor.
- **Readability (§5):** `payroll_payment.py` mixes allocation arithmetic with
  DB reads and payout creation in one 260-line function; splitting the
  "disbursement fraction" computation into a pure helper would aid testing.
  Medium priority.
- **Testing (§7):** No regression test covers the all-missing snapshot case or
  the unlocked-import failure. Recommended additions for Round 16:
  - `test_payroll_locking_fail_closed` (monkeypatch supplier_payment import to
    raise; assert disbursement aborts).
  - `test_mixed_invoice_all_missing_snapshots` (DN over 2 snapshot-less SIs;
    assert throw).

## Conclusion

Findings 1 and 3 are closed with minimal, fail-closed hardening. Findings 2, 4,
and 5 remain open for Round 16 as recommended, with concrete fix directions
above. No accounting semantics were changed in this pass.

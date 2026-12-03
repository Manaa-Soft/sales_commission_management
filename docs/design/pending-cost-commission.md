# Pending Cost Commission — Finance/Product Sign-Off & Implementation Contract

**Status:** Draft — Pending Finance/Product approval (documentation only; no implementation authorized)
**App:** `sales_commission_management`
**Document type:** Finance/Product sign-off and implementation-contract template
**Original committed design:** `b943f1f` (`docs: document pending cost commission design`, 2026-05-13)
**Current revision:** Refined from the committed design into a sign-off/contract template; accounting and operational decisions remain unresolved.

## 1. Document Control

| Item | Value |
|---|---|
| Git repository root | `C:/Users/lenovo/Downloads/Sales Commission Management for ERPNext/sales_commission_management` |
| Current branch | `feature/improvment_commission` |
| HEAD at last verification | `b943f1f` (`docs: document pending cost commission design`) |
| Design document path | `sales_commission_management/docs/design/pending-cost-commission.md` |
| Original committed design | Commit `b943f1f` — initial Pending Cost technical review committed to the repository. |
| This revision | Documentation refinement only. Converts open decisions into a Finance/Product decision register, adds an authorization sign-off area, and establishes implementation-contract rules. |
| Implementation status | **Not authorized.** No application code, schema, migration, or production behavior change may proceed from this document until required approvals are recorded. |

**Verification note:** Git metadata is repository-local to `sales_commission_management`. The parent workspace folder is not itself a git repository. This revision records the original committed design; it does not claim tests, migrations, scans, or implementation commits were executed.

## 2. Review Conclusion

The hybrid direction (Commission Entry remains the authoritative ledger; Pending Cost is a pre-eligibility lifecycle/state with evidence) is sensible, but the draft is **not yet an implementation contract** until Finance/Product decisions and authorization sign-off are recorded. The main technical blockers identified in the original review remain:

1. **Commission Entry immutability vs lifecycle transitions.** Submitted CEs are immutable for a broad financial field set in `CommissionEntry.validate`, and payment updates bypass normal save via `frappe.db.set_value`. Pending Cost transitions need an explicit controlled write path and field allowlist.
2. **Creation point is before current GP throw.** `_calculate_basis()` currently throws when GP COGS is missing, before `_insert_entry()` creates a CE. Pending Cost creation cannot be “after normal CE generation”; it must replace that throw path.
3. **On Payment + missing COGS is undefined.** `generate_commission_on_payment()` forces generation on PE submit; with current behavior this would block or fail when GP COGS is missing.
4. **Target progress is partially decoupled.** GP target performance already marks missing COGS incomplete; Net Sales can progress. Pending Cost evidence alone does not persist target credit; the CE snapshot/target fields and target-performance rules must be explicit.
5. **No COGS-change hooks exist.** The app has no LCV/SLE/repost hooks. Resolution cannot assume unsupported hooks.
6. **Valuation drift after accrual/payment is not a simple recalculation.** Accrual, settlement, and payout have immutable ledgers and guards; post-payment changes require Finance/Product recovery policy.
7. **Cancellation/return paths assume normal earned entries.** Pending Cost rows must be excluded from payable/accrual/payout effects and have explicit reversal/close behavior.
8. **Concurrency/idempotency keys must cover Pending Cost state versions.** Existing event keys dedupe CEs, but Pending Cost detection/resolution/reopen/adjustment need deterministic operation keys and row locks.

## 3. Current Source-Grounded Behavior

### 3.1 Hooks and scheduling

Source: `sales_commission_management/hooks.py` lines 20-71.

| DocType | Event | Handler |
|---|---|---|
| Sales Invoice | `before_submit` | `commission_entry.neutralize_native_commission` (L22) |
| Sales Invoice | `on_submit` | `commission_entry.generate_commission_entries` (L23) |
| Sales Invoice | `on_cancel` | `reverse_commission_entries`, `reconcile_return_cancellation` (L24-L27) |
| Sales Invoice | `before_update_after_submit` | `neutralize_native_commission_on_update` (L28) |
| POS Invoice | `on_submit` | `generate_commission_entries` (L31) |
| POS Invoice | `on_cancel` | `reverse_commission_entries` (L32) |
| Payment Entry | `before_submit`/`before_cancel` | `lock_referenced_invoices` (L35,L46) |
| Payment Entry | `on_submit` | `generate_commission_on_payment`, `update_commission_payment_status`, payout handlers (L36-L41) |
| Payment Entry | `on_cancel` | `update_commission_payment_status` (L42-L44) |
| Payment Entry | `on_update_after_submit` | `payout.unreconciliation.handle_payment_entry_update_after_submit` (L49) |
| Unreconcile Payment | `before_submit`/`on_submit` | `snapshot_unreconcile_allocations`, `handle_unreconcile_payment` (L51-L54) |
| Journal Entry | `on_submit`/`on_cancel`/`before_cancel` | commission payment/payout handlers (L55-L64) |
| Scheduler | `daily` | `commission_entry.recompute_period_slabs` (L67-L71) |

**Observed gap:** no hooks for `Landed Cost Voucher`, `Stock Ledger Entry`, `Repost Item Valuation`, `Stock Reposting Settings`, or repost completion. A repo grep for `Landed Cost Voucher|stock valuation repost|Repost Item Valuation` under `sales_commission_management` returned no matches.

### 3.2 Commission Entry immutability and controlled writes

Source: `commission_entry.py` `class CommissionEntry` (L8-L72), `_insert_entry` (L612-L878), `update_commission_payment_status` (L3926+).

- `CommissionEntry.validate()` (L9-L66) allows submitted entries to be created, but once submitted blocks changes to an explicit `immutable_fields` set including earned/basis/rate/currency/snapshot/identity/target snapshot fields.
- The comment at L10-L12 states payment-allocation fields are written via `frappe.db.set_value` in `update_commission_payment_status`. `db.set_value` bypasses document `validate()`; therefore current mutability is controlled by convention and by which callers use `db.set_value`.
- `_insert_entry()` builds and submits a CE as `Earned`, `accrual_status=Not Accrued`, `collection_status=Not Eligible`, `settlement_status=Not Reserved`, with financial amounts zeroed for payable/collection/settled/paid/outstanding (L765-L878). It computes `target_net_sales_company_amount`, `target_cogs_company_amount`, `target_gross_profit_company_amount`, and `beneficiary_allocation_pct` (L751-L764, L809-L812).
- `update_commission_payment_status()` recalculates collection eligibility from submitted Payment Entry references, locks invoice/PE refs/CE rows, and writes `collection_eligible_amount`, `payable_amount`, `payable_eligible_delta`, `outstanding_amount`, `status`, `collection_status` via `db.set_value` (L3926-L4183 observed; additional writes found by grep at L4426+).

**Implication for DR-01/DR-07:** Pending Cost lifecycle cannot be implemented by ordinary `doc.save()` on submitted CEs for immutable fields. It needs a dedicated controlled transition service that uses explicit allowlisted `db.set_value` updates or immutable superseding/adjustment rows. Any field added for Pending Cost must be classified as immutable snapshot, controlled-mutable status, or evidence-only.

### 3.3 COGS resolution and GP missing-cost hard failure

Source: `target_performance.py` `_resolve_posted_cost` (L142-L259), `_sum_outgoing_sle_cost` (L119-L139); `commission_entry.py` `_resolve_posted_cost` (L171-L182), `_calculate_basis` (L494-L579), `generate_commission_entries` (L1352-L1709+).

- Canonical resolver is row-specific and posted-SLE based. It returns positive outgoing cost in company currency, or `None` when no traceable row-specific posted source exists. It does not use valuation-rate fallback (L142-L148 comment, L259 returns `None`).
- Sales Invoice: resolves DN detail/DN mapping where applicable; otherwise sums outgoing SLE for `voucher_type='Sales Invoice'`, exact `voucher_detail_no`, `item_code`, `is_cancelled=0` (L180-L244). DN detail/name ambiguity returns `None` (L218-L225).
- POS Invoice: sums outgoing SLE for `voucher_type='POS Invoice'`, exact `voucher_detail_no` (L246-L256).
- Non-stock items return `None` because resolver requires `is_stock_item` (L153-L158).
- `commission_entry._calculate_basis()` for Gross Profit calls `_resolve_posted_cost`; when `cogs_company is None`, it throws "Cannot calculate Gross Profit commission..." and blocks accrual/generation (L523-L535).
- `generate_commission_entries()` computes rule/basis inside item loop and calls `_calculate_basis()` at L1697-L1701; missing GP COGS therefore fails before `_insert_entry()`.

**Implication for DR-02/DR-03:** Pending Cost cannot be created after normal CE insertion. The GP-missing branch must be intercepted before the throw, create a Pending Cost ledger/evidence record with deterministic identity, and continue processing other eligible items/rules as defined by policy.

### 3.4 Payment Entry / On Payment generation

Source: `commission_entry.py` `generate_commission_on_payment` (L2194-L2277), `generate_commission_entries` (L1352+, On Payment behavior at L1408-L1416, snapshot loading at L1422-L1431), `update_commission_payment_status` (L3926+).

- `generate_commission_on_payment` processes submitted Receive/Customer PEs with allocated Sales/POS Invoice references > 0; loads frozen snapshot plan where present; resolves current plan only when no frozen plan reference exists; for earning event `On Payment` calls `generate_commission_entries(..., force=True, payment_entry=pe)` (L2194-L2277).
- `generate_commission_entries` freezes attribution snapshot for non-forced On Payment invoices and returns for non-POS; POS can be forced because payment settles at submission (L1408-L1416). For forced On Payment, snapshot is mandatory (L1422-L1431).
- `update_commission_payment_status` recalculates cumulative collection ratio from submitted PEs and updates CE eligibility. It does not create missing commission entries; it only updates existing CEs for the invoice (L3926-L4100+).

**Implication for DR-04:** If GP COGS is missing at payment time, forcing generation currently hits the GP throw. Design must define whether payment-triggered On Payment generation creates a Pending Cost CE, defers generation, or records a blocked payment-generation event. Partial payments and multiple PEs require idempotent Pending Cost identity per source row/beneficiary/event, not per PE.

### 3.5 Accrual, settlement, payout, and guards

Source: `commission_accrual_batch.py` (`_accrued_for_entry` L15-L95, `_validate_items` L470-L589, `fetch_unaccrued_entries` L680-L751); `commission_settlement.py` (`_validate_entries` L191-L260+, settlement guards/locks); `payout/status.py` (`compute_payout_status` L143-L260+); `payout/lifecycle.py` (L1-L98).

- Accrual batch uses submitted batch items as allocation ledger; valid posted accrual requires submitted batch and submitted JE in same company (L15-L95). `_validate_items` locks CE rows, requires submitted CE, same company, period, sign consistency, and unaccrued balance (L470-L565).
- `fetch_unaccrued_entries` selects submitted CEs in period with `event_type in ["Invoice Earned", "Return Adjustment"]` (L701-L724). It does **not** currently filter by cost status because cost status does not exist. Pending Cost must be excluded by new explicit criteria.
- Settlement validates/locks CE rows, prevents duplicate inclusion, checks available balance, and computes totals (L191-L260 observed). Settlements rely on CE payable/collection/settlement fields and accounting mode behavior.
- Payout status is server-derived from submitted `Commission Payout Event` rows; actual paid amount is net payout minus reversal (L143-L176). Payout lifecycle submits trusted Draft events; Draft events are not counted (L6-L98).
- `reverse_commission_entries` blocks invoice cancellation when CE has reclassified or paid/recovered amounts (L3327-L3429 observed), using accrual/settlement/payout ledgers.

**Implication for DR-01/DR-05/DR-06:** Pending Cost CEs must never be selectable for accrual, settlement reservation, payout event creation, or payable recognition. Post-accrual/payment COGS change cannot mutate historical ledgers; it requires adjustment/reversal/recovery documents.

### 3.6 Target performance and missing COGS

Source: `target_performance.py` `compute_rows` (grep L648; missing COGS behavior observed around L983-L1113), `test_target_recompute_parity.py` referenced by existing tests.

- For reversal events, target performance uses stored signed snapshots and marks Gross Profit incomplete when GP snapshot is missing (L983-L1023, L1097-L1099).
- For current events, if target metric is Gross Profit and row item exists, it resolves posted cost via `_resolve_posted_cost`; `cogs_company is None` marks `incomplete=True` and continues (L1064-L1071). If item cannot be loaded and no GP snapshot exists, it also marks incomplete (L1082-L1099).
- Net Sales can be computed from net amounts/snapshots without GP COGS. This confirms Net Sales progress and GP incompleteness can diverge.

**Implication for DR-08:** Pending Cost evidence does not by itself create target progress. The design must define that Net Sales target credit may be recorded only through a valid resolved/non-GP target snapshot path or a separate explicit Pending Cost target-credit rule. For GP targets, missing COGS remains incomplete until resolved.

### 3.7 Returns and cancellations

Source: `commission_entry.py` `handle_return_invoice` (L2841-L3060+), `reverse_commission_entries` (L3327-L3506+), `reconcile_return_cancellation` (L3647-L3806+).

- `handle_return_invoice` builds exact original-row allocations, locks original invoice, fails closed on missing references, uses submitted return quantities, and creates Return Adjustment CEs with negative target snapshots/amounts (L2841-L3060 observed). It has special handling for Fixed Per Invoice and uses posted COGS snapshots/fallbacks for GP/target data where available.
- `reverse_commission_entries` creates Cancellation Reversal CEs for submitted entries on invoice cancel; it blocks when reclassified/paid/recovered, locks CE rows, and negates financial and target snapshot fields (L3327-L3506 observed).
- `reconcile_return_cancellation` recomputes required cumulative clawback after return cancellation and creates compensating entries for excess (L3647-L3806 observed).

**Implication for DR-05/DR-06:** Pending Cost entries have no payable/accrual/payout amounts and should not generate financial clawback. They do need deterministic close/reversal/cancel status and audit evidence. If a Pending Cost entry later becomes resolved and financially recognized, normal return/cancel paths apply from that point.

## 4. Critical Architectural Questions — Technical Resolutions (Pending Approval)

The resolutions below are technical design recommendations. They inform the decision register but are **not approved Finance/Product policy**.

### Q1. Commission Entry immutability

- **Do not** modify immutable earned/basis/rate/currency/snapshot identity fields on submitted CEs for Pending Cost resolution. Treat these as immutable after submit: `earned_commission`, `commission_basis_amount`, `company_basis_amount`, `transaction_basis_amount`, `commission_rate`, `commission_to_company_rate`, `fixed_amount_snapshot`, `commission_currency`, `transaction_currency`, `company_currency`, `conversion_rate_snapshot`, `exchange_rate`, `earned_delta`, `basis_name`, `item_code`, `item_group`, `source_qty`, source/plan/rule/beneficiary identity, `event_key`, `original_entry`, `return_invoice`, `reverses_entry`, `source_row`, `original_invoice`, `source_name`, `source_doctype`, `calculation_snapshot`, `commission_basis`, target snapshot fields, `beneficiary_allocation_pct`.
- **Controlled-mutable fields (engine-only, `db.set_value`/dedicated service, audited):** `status`, `accrual_status`, `collection_status`, `settlement_status`, `collection_eligible_amount`, `payable_amount`, `payable_eligible_delta`, `paid_amount`, `settled_amount`, `outstanding_amount`, `remarks` only for non-financial audit note if policy allows; plus new Pending Cost fields below.
- **New Pending Cost fields (proposed):** controlled-mutable `cost_status`, `cost_reason_code`, `cost_last_checked_at`, `cost_resolved_at`, `cost_resolution_version`, `cost_evidence_hash`, blocker flag; immutable snapshot `pending_cost_snapshot_json`, `resolved_cost_snapshot_json`, `cost_source_row_identity_json` (or equivalent normalized fields).
- **Transitions requiring immutable adjustment events:** any change to earned amount, basis, GP/COGS snapshot, target GP snapshot, commission rate, or beneficiary/plan/rule identity after the CE has been submitted as financially resolved; any post-accrual, post-settlement, or post-payout financial correction; any COGS change that alters previously recognized commission.

### Q2. Creation before commission calculation

- Introduce a pre-insert GP cost-resolution branch in `generate_commission_entries()` (or in a wrapper around `_calculate_basis()` used only by generation) for `basis == "Gross Profit"`.
- When resolver returns `None`: do **not** call `frappe.throw`; build deterministic Pending Cost identity; create a Pending Cost CE with zero financial eligibility; store original calculation inputs and missing-cost evidence; continue to next item/rule/beneficiary; do not abort invoice submission.
- **Linkage:** keep existing source identity fields and `event_key`. Add `cost_identity_key` if needed for resolution/reopen operations.
- **Duplicate protection:** reuse CE uniqueness on `event_key` and insert DuplicateEntryError handling. Recommended: one CE per identity with controlled state transitions, not separate duplicate CEs for pending/resolved.

### Q3. On Payment plans

- **Missing COGS at payment-triggered generation:** create/maintain Pending Cost CE for the affected source row/beneficiary identity; do not throw. Record trigger source as `Payment Entry:{name}` in evidence.
- **No payable/collection eligibility from Pending Cost:** `update_commission_payment_status` must ignore or explicitly zero-block Pending Cost CEs.
- **Partial payments:** Pending Cost remains blocked regardless of cumulative collection ratio. Store collection ratio/PE references only as informational evidence if needed; do not convert into `collection_eligible_amount` until resolved.
- **Multiple Payment Entries:** generation path is idempotent by CE event key; repeated PE submits or additional partial payments must no-op for existing Pending Cost identity. When COGS resolves later, recalculate once per resolved version and then apply cumulative collection ratio as of resolution time through normal eligibility logic.
- **POS:** if POS submit forces generation before COGS exists, create Pending Cost, allow POS submission, and clearly report blocked commission in UI/logs. Finance/Product must confirm this is acceptable for POS immediate-payment UX.

### Q4. Independent target progress

- **Net Sales targets:** may progress independently when Net Sales amount is deterministically known from the invoice row/snapshot, even if GP COGS is missing.
- **GP/Gross Profit targets:** remain incomplete/pending until row-specific posted COGS is resolved. No valuation-rate fallback.
- **Mechanism:** Pending Cost CE should still carry correct `target_net_sales_company_amount` and `beneficiary_allocation_pct` if those can be computed without COGS; `target_cogs_company_amount` and `target_gross_profit_company_amount` should be `None`/null until resolved. Target performance should continue to treat missing GP snapshot/cost as incomplete only for GP metric.
- **Do not rely on evidence log alone.** Target performance reads CE fields/snapshots, not Pending Cost evidence records.

### Q5. COGS resolution triggers

- **Primary detection:** on-demand resolver check during a dedicated Pending Cost recheck job. The resolver is authoritative because it reads posted SLE state.
- **Reliable trigger set (proposed):** manual/controlled recheck action; scheduled fallback scan; optional version-gated hook adapters only when verified; opportunistic invoice-lifecycle rechecks on PE submit/cancel/unreconcile and relevant commission flows.
- **Non-invented rule:** The design must not claim LCV/SLE/repost hooks exist until verified in the target ERPNext/Frappe version. Implementation should ship with manual + scheduled recheck first.

### Q6. Valuation drift

| Timing | Detection | Allowed action | Accounting treatment |
|---|---|---|---|
| Before accrual, before settlement/payment | Resolved cost changes or repost/LCV changes COGS | Create immutable adjustment event; supersede/recalculate Pending Cost or resolved-unaccrued CE by controlled versioned adjustment entry. No payout/accrual JE exists yet. | No posted accrual/payout reversal needed; Finance/Product approval not required unless policy requires audit approval for manual override. |
| After accrual, before settlement/payment | COGS change affects accrued commission | Do not mutate CE/accrual batch. Create adjustment CE/event and post reversing/reaccrual batch or adjustment batch per accounting mode. Block further settlement until adjustment resolved. | **Finance/Product approval required** for accrual reversal timing, period handling, and whether to reverse/reaccrue automatically. |
| After settlement/payment (fully or partially paid) | COGS change reduces eligible/earned commission | Do not mutate paid/payout ledgers. Create immutable adjustment/recovery case, mark affected entries `Adjustment Required`, block new payout. Use recovery/deduction/manual JE process. | **Finance/Product approval required** for recovery mechanism, legal/HR handling, write-off threshold, and GL treatment. |
| After settlement, unpaid | COGS change affects settled but unpaid amount | Freeze payout, reverse/restate settlement as policy allows, or create compensating settlement adjustment; no silent edit. | **Finance/Product approval required** for settlement reversal/reissue workflow. |

**Guardrail:** any COGS delta touching submitted accrual JE, submitted settlement, or submitted payout event must be represented as a new immutable document/event; never as in-place rewrite.

### Q7. Returns and cancellations

- **Pending Cost, before resolution (no financial recognition):** on invoice cancel, close Pending Cost CE as `Cancelled/Reversed-Pending` with zero financial deltas; on return, reduce/cancel Pending Cost proportionally by returned quantity/row allocation; on return cancellation, recompute Pending Cost required state from remaining submitted returns; restore/reopen only through controlled idempotent transition.
- **Pending Cost after resolution (financially recognized):** treat as normal CE; existing `handle_return_invoice`, `reverse_commission_entries`, `reconcile_return_cancellation`, accrual/settlement/payout guards apply.
- **Pending Cost resolved but blocked by adjustment:** block settlement/payout until adjustment processed; return/cancel paths must create adjustment-aware reversal entries.
- **Settlement reclassification:** Pending Cost CEs must be excluded from settlement selection and validation. If somehow included, validation must throw with reason `Pending Cost not eligible`.

### Q8. Concurrency and idempotency

| Operation | Deterministic identity | Locking | Retry behavior |
|---|---|---|---|
| Initial Pending Cost detection/creation | CE `event_key` as today; plus `cost_state=Pending Cost` evidence key `PendingCostDetected|event_key|reason_code` | Lock source invoice row/document as needed during generation; DB unique on CE event_key; insert DuplicateEntryError => fetch existing. | Safe retry: existing CE/evidence means no-op. |
| Cost recheck (still missing) | `PendingCostRecheck|event_key|resolver_evidence_hash|checked_at_bucket` or append-only event with unique hash window | `SELECT ... FOR UPDATE` on CE row; per-row advisory lock `commission_pending_cost:{source_doctype}:{source_name}:{source_row}`. | Retry creates at most one recheck event per evidence hash/window; no financial mutation. |
| Cost resolution | `PendingCostResolved|event_key|cost_resolution_version+1|resolved_evidence_hash` | Lock CE row and any related target/adjustment rows in deterministic name order; verify current `cost_resolution_version`. | If version changed, re-read and no-op if already resolved with same evidence; otherwise create next adjustment. |
| Repeated valuation changes / reopen | `PendingCostReopened|event_key|new_evidence_hash|observed_source` and adjustment event key `CostAdjustment|event_key|from_version|to_version` | Same CE row lock; block when settlement/payout/accrual adjustment in progress; serialize by source row lock. | Idempotent by evidence hash/version transition; duplicate trigger => no-op. |
| Retry after partial failure | Operation log row with status `Started/Completed/Failed`, idempotency key, payload hash | Transaction boundary per operation; never hold external repost transaction open while writing CE adjustments. | Worker retries read operation log; Completed => no-op, Failed/Started stale => re-evaluate from current DB state. |

## 5. Proposed State Machine

### 5.1 State-transition table

| Current state | Trigger | Preconditions / guard | Action | Next state | Financial effect |
|---|---|---|---|---|---|
| None | GP rule applies on SI/POS submit or On Payment generation; posted COGS missing | Source enabled, plan/rule resolved, GP basis selected, resolver returns `None` | Create Pending Cost CE/evidence; store original inputs and missing-cost evidence; do not throw | `Pending Cost` | No earned payable/eligible/accrued/settled/paid |
| Pending Cost | Recheck (manual/scheduled/hook adapter) finds COGS still missing | CE locked; evidence hash compared | Append `Rechecked` evidence; update `cost_last_checked_at` | `Pending Cost` | None |
| Pending Cost | Recheck finds posted COGS | Resolver returns row-specific posted cost; identity/version guard passes | Recalculate GP commission; transition CE to resolved financial state through controlled versioned path; append evidence | `Resolved` | Becomes eligible for normal flow only after resolution |
| Pending Cost | Invoice cancelled / fully returned before resolution | Source cancellation/return validated | Close Pending Cost; append evidence; no financial clawback | `Cancelled` or `Reversed-Pending` | None |
| Pending Cost | Partial return before resolution | Return allocation computed | Reduce/adjust Pending Cost scope; append evidence | `Pending Cost` or `Cancelled` | None |
| Resolved | Payment/accrual/settlement/payout events | Normal existing guards pass | Existing flows apply | Existing financial states | Normal |
| Resolved/Accrued/Settled/Paid | COGS changes by LCV/repost/correction | New resolver evidence differs from resolved snapshot | Mark `Adjustment Required`; create immutable adjustment case; block new payout/settlement | `Adjustment Required` | No in-place rewrite; adjustment docs/events required |
| Adjustment Required | Adjustment processed per policy | Finance/Product-approved workflow completed | Post adjustment/reversal/reaccrual/recovery as applicable | `Resolved` or `Closed-Adjusted` | Per approved accounting treatment |
| Any | Duplicate trigger/retry | Same idempotency key/version/evidence hash | No-op | Same | None |

### 5.2 Lifecycle invariants

- Pending Cost never creates `collection_eligible_amount`, `payable_amount`, `settled_amount`, `paid_amount`, or accrual JE impact.
- Pending Cost never selected by accrual fetch/validation, settlement validation, payout creation, or payout projection as payable.
- Resolved COGS must come from row-specific posted SLE evidence; no valuation-rate fallback.
- Post-accrual/post-payment corrections are immutable adjustment events, never silent mutation.

## 6. Transaction Boundaries and Retry Behavior

| Flow | Transaction boundary (proposed) | Commit point | Retry behavior |
|---|---|---|---|
| Invoice submit detection | Within invoice submit/generation path: detect missing GP COGS, create Pending Cost CE + evidence | Same DB transaction as generation for that identity; must not throw for missing COGS | Retry invoice submit/generation uses event key dedupe; DuplicateEntryError => existing CE |
| Manual/scheduled recheck | Read CE + resolve posted cost + append recheck evidence in short transaction; no external long-running hold | After recheck evidence/status update | Idempotent by evidence hash/version; repeated recheck no-op |
| Resolution recalculation | Lock CE; compute resolved commission; write controlled transition or create adjustment doc; append evidence | Single transaction per CE identity/version | If version moved, re-read and no-op/adjust; never duplicate financial recognition |
| PE-triggered On Payment generation | PE submit hook may create Pending Cost or resolved CE; collection eligibility update runs separately as today | Per hook; CE creation idempotent | Duplicate PE processing no-op by event key and collection diagnostics |
| Accrual/settlement/payout | Existing document submit transactions remain authoritative | Existing submit boundaries | Pending Cost excluded before selection; retries follow existing doc idempotency/guards |
| Return/cancel | Existing invoice cancel/return transaction creates reversal/close records | Existing submit/cancel boundaries | Event keys/deterministic adjustment keys prevent duplicates |

**Failure rule:** if evidence write succeeds but transition write fails, retry must reconcile by reading current CE state and evidence hash before reapplying. Partial failure must not create duplicate payable entries.

## 7. Evidence and Source References

### 7.1 Exact source files and functions inspected

| Area | File | Key symbols / lines (verified) |
|---|---|---|
| Hooks | `sales_commission_management/hooks.py` | `doc_events`, `scheduler_events` L20-L71 |
| CE controller | `doctype/commission_entry/commission_entry.py` | `CommissionEntry.validate` L8-L72; `_resolve_posted_cost` L171-L182; `_event_key` L198-L219; `_calculate_basis` L494-L579; `_insert_entry` L612-L878; `generate_commission_entries` L1352-L1709+; `generate_commission_on_payment` L2194-L2277; `handle_return_invoice` L2841-L3060+; `reverse_commission_entries` L3327-L3506+; `reconcile_return_cancellation` L3647-L3806+; `update_commission_payment_status` L3926-L4145+ |
| CE schema | `doctype/commission_entry/commission_entry.json` | `event_type` options include Invoice Earned/Collection/Return Adjustment/Cancellation Reversal/Manual Adjustment/Settlement Reservation/Settlement Reversal; `status` Earned/Accrued/Payable/Partially Paid/Paid/Reserved/Reversed/Adjusted; accrual/collection/settlement status fields; read-only financial fields |
| Collection Event schema | `doctype/commission_collection_event/commission_collection_event.json` | Child table used by CE; event key/operation id fields present in code paths |
| Target performance | `target_performance.py` | `_sum_outgoing_sle_cost` L119-L139; `_resolve_posted_cost` L142-L259; `compute_rows` L648 (grep), missing COGS incomplete behavior L983-L1013, L1064-L1071, L1097-L1099 |
| Accrual batch | `doctype/commission_accrual_batch/commission_accrual_batch.py` | `_accrued_for_entry` L15-L95; `_validate_items` L470-L589; `fetch_unaccrued_entries` L680-L751 |
| Settlement | `doctype/commission_settlement/commission_settlement.py` | `_validate_entries` L191-L260+; account resolution/guards L1-L154 |
| Payout status/lifecycle | `payout/status.py`, `payout/lifecycle.py` | `compute_payout_status` L143-L260+; `submit_payout_event` L6-L86; `create_and_submit_payout_event` L88-L98 |
| Unreconciliation | `payout/unreconciliation.py` | `snapshot_unreconcile_allocations` L31-L64; `_handle_customer_unreconciliation` L90-L220+ |
| Plan/Settings schema | `doctype/commission_plan/commission_plan.json`, `doctype/commission_settings/commission_settings.json` | Plan `earning_event` On Invoice Submit/On Delivery/On Payment; `payout_basis` Accrued/On Collection; `target_metric` includes Gross Profit/Net Profit/Collected Net Sales. Settings `accounting_mode` Subledger Until Settlement/Periodic Accrual |

### 7.2 Existing behavior vs proposed behavior vs decision needed

| Topic | Existing behavior (verified) | Proposed behavior | Finance/Product decision |
|---|---|---|---|
| GP missing COGS on submit | `_calculate_basis` throws; generation blocks (L523-L535, L1697) | Create Pending Cost CE/evidence, no throw, no financial eligibility | DR-01, DR-02, DR-03 |
| On Payment + missing COGS | Payment-triggered forced generation would hit GP throw path | Create blocked Pending Cost; do not accrue/pay | DR-04 |
| Net Sales vs GP target | GP missing COGS marks target incomplete; Net Sales can compute (target_performance L1064-L1071, L1097-L1099) | Keep GP incomplete; allow Net Sales credit only with deterministic snapshot | DR-08 |
| COGS change after payment | No explicit Pending Cost flow; reversal/adjustment guards exist for cancellation/paid cases | Immutable adjustment + recovery workflow | DR-05, DR-06 |
| Non-stock GP items | Resolver returns `None` for non-stock (target_performance L153-L158) | Block as Pending Cost or treat as config/policy exception | DR-02 |
| Bundle/packed items | No explicit bundle cost composition in resolver | Deterministic bundle identity; block unresolved bundles | DR-03 |
| Manual cost override | No manual override path; resolver is SLE-based | Posted SLE evidence only initially; manual override requires separate approved controls | DR-07 |

## 8. Test Matrix (Required for Implementation; Not Executed)

The following matrix covers the eight critical decision areas. It is a **required regression/implementation test plan**, not evidence of executed tests.

| # | Decision area | Scenario | Expected result | Evidence/assertions |
|---|---|---|---|---|
| 1 | DR-01 visibility/immutability | Attempt to resolve Pending Cost by normal `doc.save()` changing earned/basis/snapshot | Blocked by `CommissionEntry.validate` | Validation error for immutable field; only controlled service may transition allowed fields |
| 1 | DR-01 | Controlled Pending Cost transition service updates allowed status fields | Succeeds with audit log/evidence | `db.set_value`/allowlisted fields only; immutable snapshots unchanged |
| 2 | DR-02 creation/non-stock | SI submit with GP rule and missing SLE for stock row | Invoice submits; Pending Cost CE created; no throw | CE has deterministic `event_key`, zero financial eligibility, missing-cost evidence |
| 2 | DR-02 | Duplicate submit/retry after partial failure | No duplicate CE | Same `event_key`, DuplicateEntryError/no-op |
| 3 | DR-03 bundles | Bundle/packed item with incomplete row-level cost attribution | Pending Cost/blocked per approved policy | No GP payable/eligible amount; evidence identifies unresolved bundle rows |
| 3 | DR-03 | Bundle with complete posted row-level attribution | Resolves only through approved deterministic path | Cost evidence traceable to row-level posted SLEs; no valuation fallback |
| 4 | DR-04 On Payment | Payment Entry submit triggers On Payment GP plan, COGS missing | Pending Cost CE created/maintained; no payable amount | `generate_commission_on_payment` path does not throw; CE not Payable |
| 4 | DR-04 | Partial payments before resolution, then another PE | Cumulative ratio recalculated but Pending Cost remains blocked | `collection_eligible_amount`/`payable_amount` stay 0 or blocked until resolved |
| 4 | DR-04 | Multiple PEs after resolution | Eligibility follows cumulative ratio once | `update_commission_payment_status` applies normal rules after resolution |
| 5 | DR-05 post-accrual | COGS changes after accrual, before payment | Adjustment/reversal-reaccrual workflow created; no in-place mutation | Accrual batch/JE immutable; CE marked adjustment-required until processed |
| 5 | DR-05 | Cost resolved before accrual | Normal resolved CE enters accrual eligibility | No adjustment JE needed |
| 6 | DR-06 post-payment | COGS changes after payment | Recovery case created; payout blocked/frozen as policy | No paid ledger rewrite; Finance/Product-approved recovery path required |
| 6 | DR-06 | Post-settlement unpaid cost change | Settlement frozen/reversed/reissued per approved policy | No silent settlement mutation |
| 7 | DR-07 manual override | Unauthorized/manual COGS override attempt | Rejected | No mutation of resolved cost/commission without approved control path |
| 7 | DR-07 | Approved manual override control (only if separately approved) | Immutable audit trail and approval evidence required | Override cannot bypass audit/approval records |
| 8 | DR-08 target/reporting | Net Sales target + GP commission Pending Cost same invoice row | Net Sales target credit recorded if snapshot valid; GP target incomplete | `target_net_sales_company_amount` present; GP target incomplete/no GP credit |
| 8 | DR-08 | GP target only, missing COGS | Incomplete/blocked, no actual GP credit | `target_performance` incomplete flag; no payable GP commission |
| All | Concurrency/idempotency | Concurrent PE submit + recheck + scheduler scan | Single consistent state transition | Row locks, version checks, no duplicate payable/resolved CE |
| All | Returns/cancellations | SI cancel/return before Pending Cost resolution | Pending Cost closed/cancelled, zero financial impact | No payable/accrual/payout deltas |
| All | Returns/cancellations | Cancel/return after resolution and settlement/payment | Existing reversal guards apply; adjustment-aware audit | `reverse_commission_entries` guard behavior preserved |

## 9. Decision Register (Finance/Product Sign-Off Required)

**Status rule:** All decisions below are **Pending Approval**. The recommended defaults are architectural recommendations only. They are **not approved** and **must not be treated as authorization to implement**.

| Decision ID | Exact decision question | Recommended default (proposed, not approved) | Financial and operational rationale | Trade-offs and risks | Impacted application files/functions | Required regression tests | Approver | Approval date | Decision status |
|---|---|---|---|---|---|---|---|---|---|
| DR-01 | When GP COGS is missing, what provisional commission visibility should users see? | Show pending status and calculation context, but no eligible commission amount. | Prevents premature payable/accrual signals while preserving operational visibility into why commission is blocked. | Users may want a provisional number; showing it risks being mistaken for payable/earned eligibility. Hiding it requires clear UX and reporting. | `doctype/commission_entry/commission_entry.py` (`_calculate_basis`, `generate_commission_entries`, `_insert_entry`, `update_commission_payment_status`); `doctype/commission_entry/commission_entry.json`; `target_performance.py`; report/UI surfaces for Commission Entry and target dashboards. | Pending Cost visibility tests; no-payable/no-accrual/no-settlement assertions; status/report rendering tests; immutability/controlled transition tests. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-02 | How should non-stock/service items be handled when a GP commission basis applies? | Explicitly configure as Not Applicable or reject unsupported GP configuration. | Current resolver returns `None` for non-stock items; silently treating them as Pending Cost can create permanent blockage, while silent fallback would be financially unsafe. | Strict rejection may require plan/data cleanup; Not Applicable requires explicit configuration semantics and reporting. | `target_performance.py` (`_resolve_posted_cost`); `doctype/commission_entry/commission_entry.py` (`_resolve_posted_cost`, `_calculate_basis`, generation path); `doctype/commission_plan/commission_plan.json` or rule/config schema if new configuration is approved. | Non-stock GP rule tests; configuration validation tests; no silent payable creation; Pending Cost/not-applicable behavior per approved option. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-03 | How should bundle/packed-item costing be handled for GP commission? | Require reliable row-level cost attribution; otherwise remain Pending. | Bundle cost rollups can misstate GP if component costs, returns, or reposts are not traceably attributed to the sold row. | May delay commission recognition for bundles; requires clear evidence and operational recheck path. | `target_performance.py` (`_resolve_posted_cost`, `_sum_outgoing_sle_cost`); `doctype/commission_entry/commission_entry.py` generation/resolution paths; potential bundle identity/evidence fields in `commission_entry.json`. | Bundle/packed-item missing-cost tests; resolved bundle attribution tests; no valuation fallback; duplicate/recheck idempotency tests. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-04 | For On Payment plans with missing COGS, what happens at payment time? | Record collection independently; commission remains blocked until cost resolution. | Preserves cash/collection facts without recognizing GP commission before cost is known. Avoids overstating payable commission. | Sales/ops may expect On Payment commission visibility at payment; requires clear blocked-state communication. | `doctype/commission_entry/commission_entry.py` (`generate_commission_on_payment`, `generate_commission_entries`, `update_commission_payment_status`); `hooks.py` Payment Entry handlers; `payout/unreconciliation.py` where collection/allocation behavior intersects. | Partial payment tests; multiple PE tests; POS submit tests; blocked Pending Cost with collection evidence; post-resolution cumulative eligibility tests. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-05 | How should post-accrual cost changes be handled? | Controlled reversal/adjustment with Finance approval. | Accrual batches/JEs are accounting events; in-place mutation creates audit and GL integrity risk. | Slower operational correction; requires adjustment workflow, permissions, and period-close policy. | `doctype/commission_accrual_batch/commission_accrual_batch.py`; `doctype/commission_entry/commission_entry.py` (controlled transition/adjustment services); settlement/payout guards in `commission_settlement.py`, `payout/status.py`, `payout/lifecycle.py`. | Pre-accrual resolution tests; post-accrual COGS delta tests; no in-place CE/accrual mutation; adjustment/reversal batch tests; period handling tests. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-06 | How should post-payment cost changes be handled? | Separate recovery/offset workflow; no automatic deduction. | Paid commissions may involve legal/HR/payroll constraints; automatic deduction can be unauthorized or operationally unsafe. | Recovery may be slower and may require manual Finance action; potential unrecoverable amounts need write-off policy. | `doctype/commission_entry/commission_entry.py`; `payout/status.py`; `payout/lifecycle.py`; `doctype/commission_settlement/commission_settlement.py`; potential recovery/adjustment DocType or workflow if approved. | Post-payment COGS delta tests; no paid ledger rewrite; payout freeze/block tests; recovery case/audit trail tests; write-off/approval path tests if approved. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-07 | May COGS be manually overridden to resolve Pending Cost? | Posted SLE evidence only initially; manual override requires separately approved controls. | The current resolver is designed around traceable posted SLE evidence. Manual overrides without strict controls create audit and fraud risk. | Some legitimate edge cases may remain blocked until inventory/posting is corrected; separate control design is needed for overrides. | `target_performance.py` (`_resolve_posted_cost`); `doctype/commission_entry/commission_entry.py` resolution/recheck services; permission/audit controls; any future override DocType/workflow only if separately approved. | Unauthorized override rejection tests; resolver uses posted SLE evidence only; audit-log tests; if override approved later, immutable approval/evidence tests. | TBD (Finance/Product) | TBD | Pending Approval |
| DR-08 | How should target/reporting behave when Net Sales is known but GP is unresolved? | Net Sales confirmed independently; GP visibly incomplete until resolution. | Aligns with current target behavior where Net Sales can be computed without COGS but GP cannot be safely computed. | Requires careful dashboard/report wording to avoid confusion between credited Net Sales and blocked GP commission. | `target_performance.py` (`compute_rows`); `doctype/commission_entry/commission_entry.py` target snapshot population; reporting/dashboard surfaces consuming target and Pending Cost states. | Net Sales credited with missing GP tests; GP target incomplete tests; reporting state tests; no GP payable/eligible amount while Pending Cost. | TBD (Finance/Product) | TBD | Pending Approval |

## 10. Authorization Policy Sign-Off (Separate from Commission Accounting Decisions)

This section is a **separate sign-off area**. It must be approved independently of DR-01 through DR-08. No implementation may use authorization behavior outside this approved policy.

| Authorization control | Proposed policy (pending sign-off) | Rationale | Risks if ignored | Impacted files/functions (expected) | Required tests | Approver | Approval date | Status |
|---|---|---|---|---|---|---|---|---|
| Company isolation | Commission data access must be scoped to the user's authorized Company context. A user must not receive Commission Entry, Pending Cost, target, settlement, payout, or evidence data for companies they are not authorized to access. | Prevents cross-company data leakage in multi-company deployments. | Confidential financial leakage; incorrect operational decisions; audit/compliance exposure. | `doctype/commission_entry/commission_entry.py` query/report helpers; report modules under `report/`; dashboard/target performance access paths; any whitelisted APIs added for Pending Cost/recheck. | Permission tests for unauthorized company access; report/query filtering tests; multi-company regression tests. | TBD (Security/Product/Finance) | TBD | Pending Approval |
| Beneficiary access | Beneficiaries may access only records where they are the authorized beneficiary (or where an explicitly approved role grants broader access). Beneficiary self-service views must not expose other beneficiaries' amounts, evidence, or adjustment details. | Limits sensitive compensation data to least privilege. | Compensation data leakage; internal trust/compliance issues. | Commission Entry list/report filters; target performance and dashboard APIs; any Pending Cost evidence UI/API. | Beneficiary-only access tests; manager/admin role tests; no cross-beneficiary data leak tests. | TBD (Security/Product/Finance) | TBD | Pending Approval |
| Unsafe Company read-permission fallback | **Explicitly prohibited.** The implementation must not fall back to broad Company read permission as a substitute for Commission Entry/beneficiary/company-scope authorization. | Company read access is not equivalent to commission-data entitlement. A fallback can silently grant excessive access. | Privilege escalation/data exposure through permissive fallback behavior. | Any permission guard in `commission_entry.py`, report query builders, whitelisted methods, and target/report endpoints. | Negative tests proving Company read permission alone does not grant unauthorized commission data access; regression tests for explicit role/company/beneficiary checks. | TBD (Security/Product/Finance) | TBD | Pending Approval |

## 11. Implementation Contract

### 11.1 Contract rules

1. **No implementation before approval.** Implementation may proceed only when all relevant decisions are approved and recorded in this document (or an explicitly linked signed addendum). "Relevant decisions" includes DR-01 through DR-08 for Pending Cost behavior and the Authorization Policy Sign-Off for any exposed data/access path.
2. **No default-as-approval.** Unapproved defaults must never be treated as authorization to code, configure, migrate, or release behavior.
3. **Documentation-only until sign-off.** This document is a design/sign-off artifact. It does not authorize schema changes, hooks, migrations, background jobs, UI changes, or production logic changes.
4. **Evidence before claims.** Any future implementation must provide test evidence, migration/scans as applicable, and explicit mapping from approved decisions to code changes.
5. **Immutable accounting safety.** No implementation may silently mutate submitted accrual, settlement, payout, or paid ledgers. Post-accrual/payment changes require immutable adjustment/recovery workflows approved by Finance/Product.
6. **No unsupported hook assumptions.** COGS recheck implementation must not claim LCV/SLE/repost hook coverage unless verified against the target ERPNext/Frappe version and documented.
7. **Authorization is mandatory.** Any data surface introduced or modified by Pending Cost must enforce company isolation, beneficiary access rules, and must not include the prohibited Company read-permission fallback.

### 11.2 Required sign-off package before implementation planning

- [ ] DR-01 approved and recorded.
- [ ] DR-02 approved and recorded.
- [ ] DR-03 approved and recorded.
- [ ] DR-04 approved and recorded.
- [ ] DR-05 approved and recorded.
- [ ] DR-06 approved and recorded.
- [ ] DR-07 approved and recorded.
- [ ] DR-08 approved and recorded.
- [ ] Authorization Policy Sign-Off approved and recorded.
- [ ] Implementation scope mapped to approved decisions.
- [ ] Regression test plan approved for impacted flows.

### 11.3 Readiness statement

**Not ready for implementation commit or implementation planning.** This document is refined for Finance/Product sign-off. All eight decision-register items and the separate authorization policy sign-off remain Pending Approval. No Python changes, schema changes, migrations, tests claimed as passed, or implementation commits are authorized by this revision.

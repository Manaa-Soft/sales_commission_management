# Pending Cost Commission — Final Technical Review (Option 2)

**Status:** Draft for Finance/Product approval — **documentation only, no implementation**
**App:** `sales_commission_management`
**Review scope:** Final technical review of the Pending Cost draft against current source on the inspected checkout.

## 1. Verified Checkout

| Item | Verified value |
|---|---|
| Git repository root | `C:/Users/lenovo/Downloads/Sales Commission Management for ERPNext/sales_commission_management` |
| Current branch | `feature/improvment_commission` |
| HEAD commit | `c9e32951d01772f13d7fc49e56a5a1a0cabd67b6` |
| Working tree status | `## feature/improvment_commission...origin/feature/improvment_commission`<br>`?? docs/design/` |
| Design document | Untracked: `docs/design/pending-cost-commission.md` (this file) |
| Other existing changes | None observed in `git status --short --branch`; only the untracked `docs/design/` path is present. |

**Verification note:** Git metadata was verified in the repository above. The parent workspace folder `C:\Users\lenovo\Downloads\Sales Commission Management for ERPNext` is not itself a git repository.

## 2. Review Conclusion

The hybrid direction (Commission Entry remains the authoritative ledger; Pending Cost is a pre-eligibility lifecycle/state with evidence) is sensible, but the draft is **not yet an implementation contract**. The main blockers are:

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

**Implication for Q1:** Pending Cost lifecycle cannot be implemented by ordinary `doc.save()` on submitted CEs for immutable fields. It needs a dedicated controlled transition service that uses explicit allowlisted `db.set_value` updates or immutable superseding/adjustment rows. Any field added for Pending Cost must be classified as immutable snapshot, controlled-mutable status, or evidence-only.

### 3.3 COGS resolution and GP missing-cost hard failure

Source: `target_performance.py` `_resolve_posted_cost` (L142-L259), `_sum_outgoing_sle_cost` (L119-L139); `commission_entry.py` `_resolve_posted_cost` (L171-L182), `_calculate_basis` (L494-L579), `generate_commission_entries` (L1352-L1709+).

- Canonical resolver is row-specific and posted-SLE based. It returns positive outgoing cost in company currency, or `None` when no traceable row-specific posted source exists. It does not use valuation-rate fallback (L142-L148 comment, L259 returns `None`).
- Sales Invoice: resolves DN detail/DN mapping where applicable; otherwise sums outgoing SLE for `voucher_type='Sales Invoice'`, exact `voucher_detail_no`, `item_code`, `is_cancelled=0` (L180-L244). DN detail/name ambiguity returns `None` (L218-L225).
- POS Invoice: sums outgoing SLE for `voucher_type='POS Invoice'`, exact `voucher_detail_no` (L246-L256).
- Non-stock items return `None` because resolver requires `is_stock_item` (L153-L158).
- `commission_entry._calculate_basis()` for Gross Profit calls `_resolve_posted_cost`; when `cogs_company is None`, it throws "Cannot calculate Gross Profit commission..." and blocks accrual/generation (L523-L535).
- `generate_commission_entries()` computes rule/basis inside item loop and calls `_calculate_basis()` at L1697-L1701; missing GP COGS therefore fails before `_insert_entry()`.

**Implication for Q2:** Pending Cost cannot be created after normal CE insertion. The GP-missing branch must be intercepted before the throw, create a Pending Cost ledger/evidence record with deterministic identity, and continue processing other eligible items/rules as defined by policy.

### 3.4 Payment Entry / On Payment generation

Source: `commission_entry.py` `generate_commission_on_payment` (L2194-L2277), `generate_commission_entries` (L1352+, On Payment behavior at L1408-L1416, snapshot loading at L1422-L1431), `update_commission_payment_status` (L3926+).

- `generate_commission_on_payment` processes submitted Receive/Customer PEs with allocated Sales/POS Invoice references > 0; loads frozen snapshot plan where present; resolves current plan only when no frozen plan reference exists; for earning event `On Payment` calls `generate_commission_entries(..., force=True, payment_entry=pe)` (L2194-L2277).
- `generate_commission_entries` freezes attribution snapshot for non-forced On Payment invoices and returns for non-POS; POS can be forced because payment settles at submission (L1408-L1416). For forced On Payment, snapshot is mandatory (L1422-L1431).
- `update_commission_payment_status` recalculates cumulative collection ratio from submitted PEs and updates CE eligibility. It does not create missing commission entries; it only updates existing CEs for the invoice (L3926-L4100+).

**Implication for Q3:** If GP COGS is missing at payment time, forcing generation currently hits the GP throw. Design must define whether payment-triggered On Payment generation creates a Pending Cost CE, defers generation, or records a blocked payment-generation event. Partial payments and multiple PEs require idempotent Pending Cost identity per source row/beneficiary/event, not per PE.

### 3.5 Accrual, settlement, payout, and guards

Source: `commission_accrual_batch.py` (`_accrued_for_entry` L15-L95, `_validate_items` L470-L589, `fetch_unaccrued_entries` L680-L751); `commission_settlement.py` (`_validate_entries` L191-L260+, settlement guards/locks); `payout/status.py` (`compute_payout_status` L143-L260+); `payout/lifecycle.py` (L1-L98).

- Accrual batch uses submitted batch items as allocation ledger; valid posted accrual requires submitted batch and submitted JE in same company (L15-L95). `_validate_items` locks CE rows, requires submitted CE, same company, period, sign consistency, and unaccrued balance (L470-L565).
- `fetch_unaccrued_entries` selects submitted CEs in period with `event_type in ["Invoice Earned", "Return Adjustment"]` (L701-L724). It does **not** currently filter by cost status because cost status does not exist. Pending Cost must be excluded by new explicit criteria.
- Settlement validates/locks CE rows, prevents duplicate inclusion, checks available balance, and computes totals (L191-L260 observed). Settlements rely on CE payable/collection/settlement fields and accounting mode behavior.
- Payout status is server-derived from submitted `Commission Payout Event` rows; actual paid amount is net payout minus reversal (L143-L176). Payout lifecycle submits trusted Draft events; Draft events are not counted (L6-L98).
- `reverse_commission_entries` blocks invoice cancellation when CE has reclassified or paid/recovered amounts (L3327-L3429 observed), using accrual/settlement/payout ledgers.

**Implication for Q1/Q6/Q7:** Pending Cost CEs must never be selectable for accrual, settlement reservation, payout event creation, or payable recognition. Post-accrual/payment COGS change cannot mutate historical ledgers; it requires adjustment/reversal/recovery documents.

### 3.6 Target performance and missing COGS

Source: `target_performance.py` `compute_rows` (grep L648; missing COGS behavior observed around L983-L1113), `test_target_recompute_parity.py` referenced by existing tests.

- For reversal events, target performance uses stored signed snapshots and marks Gross Profit incomplete when GP snapshot is missing (L983-L1023, L1097-L1099).
- For current events, if target metric is Gross Profit and row item exists, it resolves posted cost via `_resolve_posted_cost`; `cogs_company is None` marks `incomplete=True` and continues (L1064-L1071). If item cannot be loaded and no GP snapshot exists, it also marks incomplete (L1082-L1099).
- Net Sales can be computed from net amounts/snapshots without GP COGS. This confirms Net Sales progress and GP incompleteness can diverge.

**Implication for Q4:** Pending Cost evidence does not by itself create target progress. The design must define that Net Sales target credit may be recorded only through a valid resolved/non-GP target snapshot path or a separate explicit Pending Cost target-credit rule. For GP targets, missing COGS remains incomplete until resolved.

### 3.7 Returns and cancellations

Source: `commission_entry.py` `handle_return_invoice` (L2841-L3060+), `reverse_commission_entries` (L3327-L3506+), `reconcile_return_cancellation` (L3647-L3806+).

- `handle_return_invoice` builds exact original-row allocations, locks original invoice, fails closed on missing references, uses submitted return quantities, and creates Return Adjustment CEs with negative target snapshots/amounts (L2841-L3060 observed). It has special handling for Fixed Per Invoice and uses posted COGS snapshots/fallbacks for GP/target data where available.
- `reverse_commission_entries` creates Cancellation Reversal CEs for submitted entries on invoice cancel; it blocks when reclassified/paid/recovered, locks CE rows, and negates financial and target snapshot fields (L3327-L3506 observed).
- `reconcile_return_cancellation` recomputes required cumulative clawback after return cancellation and creates compensating entries for excess (L3647-L3806 observed).

**Implication for Q7:** Pending Cost entries have no payable/accrual/payout amounts and should not generate financial clawback. They do need deterministic close/reversal/cancel status and audit evidence. If a Pending Cost entry later becomes resolved and financially recognized, normal return/cancel paths apply from that point.

## 4. Critical Architectural Questions — Resolutions

### Q1. Commission Entry immutability

**Question:** How can Pending Cost lifecycle transitions occur without violating existing immutability rules? Which fields may change and which require immutable adjustment events?

**Current behavior (verified):**
- `CommissionEntry.validate()` blocks changes to immutable financial/identity/snapshot fields on submitted docs (L16-L66).
- Payment/collection updates are applied through `frappe.db.set_value` in `update_commission_payment_status` (L3926+; grep shows many `db.set_value` writes). This bypasses `validate()`.
- `status`, `collection_status`, `settlement_status`, accrual/payment amounts are not in the immutable field set, so controlled engine writes are currently possible.

**Design resolution:**
- **Do not** modify immutable earned/basis/rate/currency/snapshot identity fields on submitted CEs for Pending Cost resolution. Treat these as immutable after submit: `earned_commission`, `commission_basis_amount`, `company_basis_amount`, `transaction_basis_amount`, `commission_rate`, `commission_to_company_rate`, `fixed_amount_snapshot`, `commission_currency`, `transaction_currency`, `company_currency`, `conversion_rate_snapshot`, `exchange_rate`, `earned_delta`, `basis_name`, `item_code`, `item_group`, `source_qty`, source/plan/rule/beneficiary identity, `event_key`, `original_entry`, `return_invoice`, `reverses_entry`, `source_row`, `original_invoice`, `source_name`, `source_doctype`, `calculation_snapshot`, `commission_basis`, target snapshot fields, `beneficiary_allocation_pct`.
- **Controlled-mutable fields (engine-only, `db.set_value`/dedicated service, audited):** `status`, `accrual_status`, `collection_status`, `settlement_status`, `collection_eligible_amount`, `payable_amount`, `payable_eligible_delta`, `paid_amount`, `settled_amount`, `outstanding_amount`, `remarks` only for non-financial audit note if policy allows; plus new Pending Cost fields below.
- **New Pending Cost fields (proposed):**
  - Controlled-mutable: `cost_status` (`Not Applicable|Pending Cost|Resolved|Reopened|Adjustment Required|Cancelled`), `cost_reason_code`, `cost_last_checked_at`, `cost_resolved_at`, `cost_resolution_version`, `cost_evidence_hash`, `is_pending_cost`/blocker flag.
  - Immutable snapshot: `pending_cost_snapshot_json`, `resolved_cost_snapshot_json`, `cost_source_row_identity_json` (or equivalent normalized fields), original missing-cost evidence captured at detection.
- **Transitions requiring immutable adjustment events (not in-place mutation):** any change to earned amount, basis, GP/COGS snapshot, target GP snapshot, commission rate, or beneficiary/plan/rule identity after the CE has been submitted as financially resolved; any post-accrual, post-settlement, or post-payout financial correction; any COGS change that alters previously recognized commission.

**Required implementation guard:** add an explicit allowlist service for Pending Cost transitions, similar in discipline to `update_commission_payment_status`, and extend tests to ensure direct writes cannot move a CE from Pending Cost to Payable without passing all eligibility checks.

### Q2. Creation before commission calculation

**Question:** How is a Pending Cost record created, linked to source invoice row, and protected against duplicate generation when `_calculate_basis()` currently throws before normal commission amount can be calculated?

**Current behavior (verified):**
- `generate_commission_entries()` calls `_calculate_basis()` at L1697-L1699. `_calculate_basis()` throws on GP missing COGS at L523-L535. `_insert_entry()` is only reached after basis and commission are computed (L612+).

**Design resolution:**
- Introduce a pre-insert GP cost-resolution branch in `generate_commission_entries()` (or in a wrapper around `_calculate_basis()` used only by generation) for `basis == "Gross Profit"`.
- When resolver returns `None`:
  - Do **not** call `frappe.throw`.
  - Build a deterministic Pending Cost identity from source row + plan + rule/pool + beneficiary + event type + cost-state version.
  - Create a Pending Cost CE with `earned_commission=0`, `commission_basis_amount=0` or null/provisional snapshot-only value (Finance/Product decision), zero payable/collection/settled/paid/outstanding, `status` = proposed `Earned`-blocked state or dedicated `Pending Cost` status (**schema decision required**), `accrual_status=Not Accrued`, `collection_status=Not Eligible`, `settlement_status=Not Reserved`.
  - Store original calculation inputs and missing-cost evidence in immutable snapshot fields / evidence log.
  - Continue to next item/rule/beneficiary; do not abort invoice submission.
- **Linkage:** keep existing source identity fields (`company`, `source_doctype`, `source_name`, `source_row`, `item_code`, `item_group`, `plan`, `rule`, `pool_code`, `beneficiary_type`, sales_person/sales_partner, `event_type`) and `event_key`. Add `cost_identity_key` if needed for resolution/reopen operations.
- **Duplicate protection:** reuse CE uniqueness on `event_key` and insert DuplicateEntryError handling (`_insert_entry` L732-L749, L868-L877). Pending Cost detection must use the same event key namespace as eventual resolved earning entry **or** a clearly separated namespace with a one-active-record invariant. Recommended: one CE per identity with controlled state transitions, not separate duplicate CEs for pending/resolved.
- **Non-stock/service GP:** resolver currently returns `None` for non-stock items (L153-L158). Before implementation, Finance/Product must decide whether this is Pending Cost, not applicable, or configuration error.

### Q3. On Payment plans

**Question:** What happens when a Payment Entry triggers commission generation while the invoice row still lacks posted COGS? Cover partial payments and multiple Payment Entries.

**Current behavior (verified):**
- `generate_commission_on_payment` calls `generate_commission_entries(..., force=True, payment_entry=pe)` for On Payment plans (L2194-L2277).
- `update_commission_payment_status` recalculates cumulative eligibility for existing invoice CEs; it does not generate missing CEs (L3926+).
- POS on-submit can force generation because payment settles at submission (L1414-L1416).

**Design resolution:**
- **Missing COGS at payment-triggered generation:** create/maintain Pending Cost CE for the affected source row/beneficiary identity; do not throw. Record trigger source as `Payment Entry:{name}` in evidence.
- **No payable/collection eligibility from Pending Cost:** `update_commission_payment_status` must ignore or explicitly zero-block Pending Cost CEs. A PE should not make a Pending Cost GP commission Payable/Partially Paid.
- **Partial payments:** Pending Cost remains blocked regardless of cumulative collection ratio. Store collection ratio/PE references only as informational evidence if needed; do not convert into `collection_eligible_amount` until resolved.
- **Multiple Payment Entries:** generation path is idempotent by CE event key; repeated PE submits or additional partial payments must no-op for existing Pending Cost identity. When COGS resolves later, recalculate once per resolved version and then apply cumulative collection ratio as of resolution time through normal eligibility logic.
- **POS:** if POS submit forces generation before COGS exists, create Pending Cost, allow POS submission, and clearly report blocked commission in UI/logs. Finance/Product must confirm this is acceptable for POS immediate-payment UX.

**Blocking decision:** Finance/Product must decide whether On Payment GP commission is “earned but blocked pending cost” or “not earned until cost resolved.” This affects revenue/accrual timing and reports.

### Q4. Independent target progress

**Question:** How is a valid Net Sales target credit recorded when the GP-based commission remains Pending Cost?

**Current behavior (verified):**
- `target_performance.compute_rows()` computes actuals from submitted Commission Entry ledger. GP missing COGS marks incomplete for GP metric (L1064-L1071, L1097-L1099). Reversal events use stored snapshots; missing GP snapshot marks incomplete (L1009-L1013).
- CE stores target snapshots: `target_net_sales_company_amount`, `target_cogs_company_amount`, `target_gross_profit_company_amount`, `beneficiary_allocation_pct` (`commission_entry.json`, L809-L812 assignment).

**Design resolution:**
- **Net Sales targets:** may progress independently when Net Sales amount is deterministically known from the invoice row/snapshot, even if GP COGS is missing. This is consistent with current target logic where Net Sales does not require COGS.
- **GP/Gross Profit targets:** remain incomplete/pending until row-specific posted COGS is resolved. No valuation-rate fallback.
- **Mechanism:** Pending Cost CE should still carry correct `target_net_sales_company_amount` and `beneficiary_allocation_pct` if those can be computed without COGS; `target_cogs_company_amount` and `target_gross_profit_company_amount` should be `None`/null until resolved. Target performance should continue to treat missing GP snapshot/cost as incomplete only for GP metric.
- **Do not rely on evidence log alone.** Target performance reads CE fields/snapshots, not Pending Cost evidence records. Any Pending Cost model must preserve or populate CE target snapshot fields needed by `compute_rows`.
- **Reporting:** Pending Cost dashboard/report must separately show Net Sales credited vs GP blocked to avoid misleading attainment.

### Q5. COGS resolution triggers

**Question:** What is the reliable combination of triggers/rechecks for LCV submission, cancellation, reposting, and SLE changes, without assuming unsupported hooks?

**Current behavior (verified):**
- No LCV/SLE/repost hooks in `sales_commission_management/hooks.py` (L20-L71). No app code references LCV/repost/SLE hooks by grep.
- Daily scheduler only runs `recompute_period_slabs` (L67-L71).
- Cost resolver reads posted SLEs on demand (`target_performance._sum_outgoing_sle_cost`, L119-L139).

**Design resolution:**
- **Primary detection:** on-demand resolver check during a dedicated Pending Cost recheck job. The resolver is authoritative because it reads posted SLE state.
- **Reliable trigger set (proposed):**
  1. **Manual/controlled recheck action:** Commission Manager/Accounts Manager/System Manager button or whitelisted method with audit log; safe immediate workaround regardless of hooks.
  2. **Scheduled fallback scan:** add a bounded scheduler job (hourly/daily configurable) that scans unresolved Pending Cost CEs/events in batches, ordered by oldest `cost_last_checked_at`, with lock/idempotency. This is required because hook support varies.
  3. **Optional hook adapters (version-gated, verified at install/runtime):** if site has supported doc events/method hooks for `Landed Cost Voucher` submit/cancel, `Repost Item Valuation` completion/repost, or `Stock Ledger Entry` changes, enqueue recheck by affected voucher/item/warehouse. These must be feature-detected and documented per ERPNext/Frappe version; do not assume availability.
  4. **Invoice lifecycle rechecks:** on Payment Entry submit/cancel/unreconcile and on relevant commission flows, opportunistically recheck Pending Cost rows for referenced invoices.
- **LCV/repost/SLE change detection:** do not attempt to infer all affected sales rows from stock transactions inside the hook transaction. Instead enqueue a targeted recheck by source invoice row candidates or by item/warehouse/time window, then confirm by re-running `_resolve_posted_cost` for specific Pending Cost identities.
- **Idempotency:** recheck jobs must record `cost_last_checked_at`, evidence hash, and no-op when unresolved state unchanged.

**Non-invented rule:** The design must not claim LCV/SLE/repost hooks exist until verified in the target ERPNext/Frappe version. Implementation should ship with manual + scheduled recheck first.

### Q6. Valuation drift

**Question:** How to distinguish changes before accrual, after accrual but before payment, and after payment? Specify immutable adjustment/recovery workflow, marking accounting treatment requiring approval.

**Current behavior (verified):**
- Accrual is posted through `Commission Accrual Batch` with JE; valid posted accrual requires submitted batch and submitted JE (L15-L95, L257-L260+ accrual batch). Batch cancellation/reversal guards exist; accrual ledger is immutable by batch items.
- Settlement creates reclassification/clearing/settlement effects; `reverse_commission_entries` blocks cancellation when reclassified/paid/recovered (L3394-L3429).
- Payout status is derived from submitted `Commission Payout Event` ledger (payout/status.py L143-L176+); lifecycle submits Draft->Submitted trusted events (payout/lifecycle.py L6-L98).
- CE target and earned financial snapshots are immutable by `CommissionEntry.validate` (L16-L59).

**Design resolution:**

| Timing | Detection | Allowed action | Accounting treatment |
|---|---|---|---|
| Before accrual, before settlement/payment | Resolved cost changes or repost/LCV changes COGS | Create immutable adjustment event; supersede/recalculate Pending Cost or resolved-unaccrued CE by controlled versioned adjustment entry. No payout/accrual JE exists yet. | No posted accrual/payout reversal needed; Finance/Product approval not required unless policy requires audit approval for manual override. |
| After accrual, before settlement/payment | COGS change affects accrued commission | Do not mutate CE/accrual batch. Create adjustment CE/event and post reversing/reaccrual batch or adjustment batch per accounting mode. Block further settlement until adjustment resolved. | **Finance/Product approval required** for accrual reversal timing, period handling, and whether to reverse/reaccrue automatically. |
| After settlement/payment (fully or partially paid) | COGS change reduces eligible/earned commission | Do not mutate paid/payout ledgers. Create immutable adjustment/recovery case, mark affected entries `Adjustment Required`, block new payout. Use recovery/deduction/manual JE process. | **Finance/Product approval required** for recovery mechanism, legal/HR handling, write-off threshold, and GL treatment. |
| After settlement, unpaid | COGS change affects settled but unpaid amount | Freeze payout, reverse/restate settlement as policy allows, or create compensating settlement adjustment; no silent edit. | **Finance/Product approval required** for settlement reversal/reissue workflow. |

**Guardrail:** any COGS delta touching submitted accrual JE, submitted settlement, or submitted payout event must be represented as a new immutable document/event; never as in-place rewrite.

### Q7. Returns and cancellations

**Question:** How are Pending Cost records reversed or closed in `handle_return_invoice`, `reverse_commission_entries`, and settlement reclassification paths?

**Current behavior (verified):**
- `handle_return_invoice` (L2841+) creates Return Adjustment CEs proportional to returned quantities/amounts; uses original CE snapshots and may resolve posted COGS fallback for target snapshots (L2994-L3029). It assumes original earned entries and creates financial clawback amounts.
- `reverse_commission_entries` (L3327+) creates full Cancellation Reversal for submitted CEs, negating amounts and target snapshots; blocks when reclassified/paid/recovered (L3394-L3429).
- `reconcile_return_cancellation` (L3647+) recomputes required cumulative clawback after return cancellation and creates compensating entries.
- Settlement validation/submit in `commission_settlement.py` locks entries and computes/creates settlement effects (L191+ observed). Payout/accrual guards depend on CE financial state.

**Design resolution:**
- **Pending Cost, before resolution (no financial recognition):**
  - On invoice cancel: close Pending Cost CE as `Cancelled/Reversed-Pending` with zero financial deltas; create immutable evidence event. Do not create payable/accrual/payout-impacting clawback.
  - On return: reduce/cancel Pending Cost proportionally by returned quantity/row allocation. If fully returned, close Pending Cost. No collection/payable/settlement amounts.
  - On return cancellation: recompute Pending Cost required state from remaining submitted returns; restore/reopen only through controlled idempotent transition.
- **Pending Cost after resolution (financially recognized):** treat as normal CE; existing `handle_return_invoice`, `reverse_commission_entries`, `reconcile_return_cancellation`, accrual/settlement/payout guards apply.
- **Pending Cost resolved but blocked by adjustment:** block settlement/payout until adjustment processed; return/cancel paths must create adjustment-aware reversal entries.
- **Settlement reclassification:** Pending Cost CEs must be excluded from settlement selection and validation. If somehow included, validation must throw with reason `Pending Cost not eligible`.
- **Trace requirement before implementation:** inspect `handle_return_invoice` end-to-end (beyond L3060) and settlement submit/reclassification functions to confirm every financial field written for Return Adjustment/Cancellation Reversal has a Pending Cost-safe branch.

### Q8. Concurrency and idempotency

**Question:** Define deterministic identities and locking for initial Pending Cost creation, cost resolution, repeated valuation changes, and retry after partial failure.

**Current behavior (verified):**
- CE idempotency key: `_event_key(source_doctype, source_name, source_row, plan, pool_code, beneficiary_type, beneficiary, event_type)` (L198-L219). `_insert_entry` checks existing by `event_key` and handles `DuplicateEntryError` (L732-L749, L868-L877).
- `update_commission_payment_status` locks invoice, PE reference rows, PE rows as needed, and CE rows `FOR UPDATE` (L3984-L4124).
- `reverse_commission_entries` locks CE rows in deterministic order and re-reads (L3358-L3390).
- Settlement/accrual validation lock CE rows with `FOR UPDATE` (accrual L477-L481, settlement L201-L211).

**Design resolution:**

| Operation | Deterministic identity | Locking | Retry behavior |
|---|---|---|---|
| Initial Pending Cost detection/creation | CE `event_key` as today; plus `cost_state=Pending Cost` evidence key `PendingCostDetected|event_key|reason_code` | Lock source invoice row/document as needed during generation; DB unique on CE event_key; insert DuplicateEntryError => fetch existing. | Safe retry: existing CE/evidence means no-op. |
| Cost recheck (still missing) | `PendingCostRecheck|event_key|resolver_evidence_hash|checked_at_bucket` or append-only event with unique hash window | `SELECT ... FOR UPDATE` on CE row; per-row advisory lock `commission_pending_cost:{source_doctype}:{source_name}:{source_row}`. | Retry creates at most one recheck event per evidence hash/window; no financial mutation. |
| Cost resolution | `PendingCostResolved|event_key|cost_resolution_version+1|resolved_evidence_hash` | Lock CE row and any related target/adjustment rows in deterministic name order; verify current `cost_resolution_version`. | If version changed, re-read and no-op if already resolved with same evidence; otherwise create next adjustment. |
| Repeated valuation changes / reopen | `PendingCostReopened|event_key|new_evidence_hash|observed_source` and adjustment event key `CostAdjustment|event_key|from_version|to_version` | Same CE row lock; block when settlement/payout/accrual adjustment in progress; serialize by source row lock. | Idempotent by evidence hash/version transition; duplicate trigger => no-op. |
| Retry after partial failure | Operation log row with status `Started/Completed/Failed`, idempotency key, payload hash | Transaction boundary per operation; never hold external repost transaction open while writing CE adjustments. | Worker retries read operation log; Completed => no-op, Failed/Started stale => re-evaluate from current DB state. |

**Additional rule:** all Pending Cost transitions must be safe under duplicate scheduler runs, duplicate hook delivery, and concurrent PE submit/cancel/unreconcile.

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
| Collection Event schema | `doctype/commission_collection_event/commission_collection_event.json` | Child table used by CE; event key/operation id fields present in code paths (not fully re-read here) |
| Target performance | `target_performance.py` | `_sum_outgoing_sle_cost` L119-L139; `_resolve_posted_cost` L142-L259; `compute_rows` L648 (grep), missing COGS incomplete behavior L983-L1013, L1064-L1071, L1097-L1099 |
| Accrual batch | `doctype/commission_accrual_batch/commission_accrual_batch.py` | `_accrued_for_entry` L15-L95; `_validate_items` L470-L589; `fetch_unaccrued_entries` L680-L751 |
| Settlement | `doctype/commission_settlement/commission_settlement.py` | `_validate_entries` L191-L260+; account resolution/guards L1-L154 |
| Payout status/lifecycle | `payout/status.py`, `payout/lifecycle.py` | `compute_payout_status` L143-L260+; `submit_payout_event` L6-L86; `create_and_submit_payout_event` L88-L98 |
| Unreconciliation | `payout/unreconciliation.py` | `snapshot_unreconcile_allocations` L31-L64; `_handle_customer_unreconciliation` L90-L220+ |
| Plan/Settings schema | `doctype/commission_plan/commission_plan.json`, `doctype/commission_settings/commission_settings.json` | Plan `earning_event` On Invoice Submit/On Delivery/On Payment; `payout_basis` Accrued/On Collection; `target_metric` includes Gross Profit/Net Profit/Collected Net Sales. Settings `accounting_mode` Subledger Until Settlement/Periodic Accrual |

### 7.2 Existing behavior vs proposed behavior vs decision needed

| Topic | Existing behavior (verified) | Proposed behavior | Finance/Product decision |
|---|---|---|---|
| GP missing COGS on submit | `_calculate_basis` throws; generation blocks (L523-L535, L1697) | Create Pending Cost CE/evidence, no throw, no financial eligibility | Accept Pending Cost visibility and operational workflow |
| On Payment + missing COGS | Payment-triggered forced generation would hit GP throw path | Create blocked Pending Cost; do not accrue/pay | Is commission “earned pending cost” or “not earned until resolved”? |
| Net Sales vs GP target | GP missing COGS marks target incomplete; Net Sales can compute (target_performance L1064-L1071, L1097-L1099) | Keep GP incomplete; allow Net Sales credit only with deterministic snapshot | Confirm target policy and dashboard wording |
| COGS change after payment | No explicit Pending Cost flow; reversal/adjustment guards exist for cancellation/paid cases | Immutable adjustment + recovery workflow | Recovery mechanism, approvals, GL period treatment |
| Non-stock GP items | Resolver returns `None` for non-stock (target_performance L153-L158) | Block as Pending Cost or treat as config/policy exception | Define non-stock GP policy |
| Bundle/packed items | No explicit bundle cost composition in resolver | Deterministic bundle identity; block unresolved bundles | Define bundle costing policy |

## 8. Test Matrix (covers the 8 critical questions)

| # | Question | Scenario | Expected result | Evidence/assertions |
|---|---|---|---|---|
| 1 | Immutability | Attempt to resolve Pending Cost by normal `doc.save()` changing earned/basis/snapshot | Blocked by `CommissionEntry.validate` | Validation error for immutable field; only controlled service may transition allowed fields |
| 1 | Immutability | Controlled Pending Cost transition service updates allowed status fields | Succeeds with audit log/evidence | `db.set_value`/allowlisted fields only; immutable snapshots unchanged |
| 2 | Creation before calculation | SI submit with GP rule and missing SLE for stock row | Invoice submits; Pending Cost CE created; no throw | CE has deterministic `event_key`, zero financial eligibility, missing-cost evidence |
| 2 | Creation before calculation | Duplicate submit/retry after partial failure | No duplicate CE | Same `event_key`, DuplicateEntryError/no-op |
| 3 | On Payment | Payment Entry submit triggers On Payment GP plan, COGS missing | Pending Cost CE created/maintained; no payable amount | `generate_commission_on_payment` path does not throw; CE not Payable |
| 3 | On Payment | Partial payments before resolution, then another PE | Cumulative ratio recalculated but Pending Cost remains blocked | `collection_eligible_amount`/`payable_amount` stay 0 or blocked until resolved |
| 3 | On Payment | Multiple PEs after resolution | Eligibility follows cumulative ratio once | `update_commission_payment_status` applies normal rules after resolution |
| 4 | Target progress | Net Sales target + GP commission Pending Cost same invoice row | Net Sales target credit recorded if snapshot valid; GP target incomplete | `target_net_sales_company_amount` present; GP target incomplete/no GP credit |
| 4 | Target progress | GP target only, missing COGS | Incomplete/blocked, no actual GP credit | `target_performance` incomplete flag; no payable GP commission |
| 5 | COGS triggers | Manual recheck after SLE appears | Resolves Pending Cost once | evidence `Resolved`, version increment, idempotent second run |
| 5 | COGS triggers | Scheduled scan with duplicate triggers/repost storms | One effective resolution/transition | lock + evidence hash/version dedupe |
| 5 | COGS triggers | LCV submit/cancel/repost changes cost (when adapter enabled) | Affected Pending Cost rows enqueued and rechecked | no assumption of hook availability; fallback scan covers missed events |
| 6 | Valuation drift | Cost resolved before accrual | Normal resolved CE enters accrual eligibility | no adjustment JE needed |
| 6 | Valuation drift | COGS changes after accrual, before payment | Adjustment/reversal-reaccrual workflow created; no in-place mutation | accrual batch/JE immutable; CE marked adjustment-required until processed |
| 6 | Valuation drift | COGS changes after payment | Recovery case created; payout blocked/frozen as policy | no paid ledger rewrite; Finance/Product-approved recovery path required |
| 7 | Returns/cancellations | SI cancel before Pending Cost resolution | Pending Cost closed/cancelled, zero financial impact | no payable/accrual/payout deltas |
| 7 | Returns/cancellations | Return before resolution (partial/full) | Pending Cost reduced/closed proportionally | no financial clawback amount created |
| 7 | Returns/cancellations | Cancel/return after resolution and settlement/payment | Existing reversal guards apply; adjustment-aware audit | `reverse_commission_entries` guard behavior preserved |
| 8 | Concurrency/idempotency | Concurrent PE submit + recheck + scheduler scan | Single consistent state transition | row locks, version checks, no duplicate payable/resolved CE |
| 8 | Concurrency/idempotency | Retry after partial failure during resolution | Operation resumes or no-ops safely | operation log/evidence hash prevents duplicate financial recognition |

## 9. Blocking Finance/Product Decisions

1. **Provisional amount visibility:** show zero eligible with provisional audit snapshot, or show provisional amount in UI/reporting with clear “not payable” label?
2. **Non-stock/service GP items:** are they Pending Cost, not applicable, or configuration errors when GP basis applies?
3. **Bundle/packed-item costing:** rollup packed-item posted SLE cost, parent-only, or block unresolved bundles?
4. **On Payment + missing COGS:** treat as earned-but-blocked or not-earned-until-resolved?
5. **Post-accrual COGS change:** automatic reversal/reaccrual vs manual adjustment batch; period-close handling.
6. **Post-payment COGS change:** recovery mechanism (future deduction, recovery document, manual JE, write-off) and approval authority.
7. **Manual override:** can authorized users override COGS, or must resolution come only from posted SLE evidence?
8. **Target/reporting policy:** how dashboards communicate Net Sales credited vs GP Pending Cost/incomplete.

## 10. Implementation Contract Readiness

**Not ready for implementation commit.** The design is directionally sound but requires explicit decisions on immutability transition mechanism, Pending Cost status/schema, On Payment semantics, and post-payment recovery policy. Option 1 and Option 3 remain blocked until Finance/Product sign-off.

## 11. Review Completion Checklist

- [x] Reviewed current source files and key functions listed above.
- [x] Updated design document with exact references and observed line numbers.
- [x] Added explicit existing/proposed/decision-needed distinctions.
- [x] Added state-transition table, transaction boundaries, and retry behavior.
- [x] Added test matrix covering the eight critical questions.
- [x] Listed blocking Finance/Product decisions.
- [x] No application code changed.
- [x] No tests, migrations, scans, or commits executed as part of this review.

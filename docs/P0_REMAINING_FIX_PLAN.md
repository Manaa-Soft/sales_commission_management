# P0 Remaining Fix Plan (Sales Commission Management)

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

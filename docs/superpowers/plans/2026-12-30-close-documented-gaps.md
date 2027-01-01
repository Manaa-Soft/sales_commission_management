## Status (updated 2027-01-01)

### Engineering baseline
Stable; CI run #195 passed on Frappe 15 (Python 3.11) and Frappe 16 (Python 3.14) on commit `e4a8d36`. Evidence-only commits followed (`8075504`, `e692588`).

### Workstream status (12 workstreams, WP-A through WP-L)

**Complete (10):** WP-A, WP-B, WP-C, WP-D, WP-F, WP-G, WP-H, WP-I, WP-J, WP-K.

**Partial / policy-gated (2):** WP-E, WP-L (formal approval pending).

| Workstream | Status |
|---|---|
| WP-A (Target Reconciliation permissions) | Complete |
| WP-B (Supplier-payment regression matrix) | Documented exception (`docs/compatibility/frappe-v16-customer-group-fixture.md`); not reproduced in CI |
| WP-C (Stage 2 characterization) | Complete — `docs/superpowers/evidence/2027-01-01-v15-v16-schema-diff.md` (46 DocTypes, 0 column/index differences) |
| WP-D (Per-source-item diagnostics) | Complete |
| WP-E (Collected-return/refund policy) | ADR-0011 proposed; technical direction selected 2027-01-01; formal approval pending |
| WP-F (Per-company cutover) | Resolved as superseded by ADR-0009 |
| WP-G (Controlled historical backfill) | Complete — 10 behavioral tests (savepoint isolation, retry, approver scope, audit persistence) |
| WP-H (Semgrep scan & CI gate) | Complete |
| WP-I (Final acceptance) | Complete — fresh-install CI run #195 + local v15/v16 `bench migrate` logs recorded in schema-diff evidence |
| WP-J (Performance DocType RLS) | Complete |
| WP-K (Quota Distribution) | Complete |
| WP-L (P1 credit-to-achievement) | Engineering complete; ADR-0010 proposed (technical direction selected 2027-01-01) |

### Task-level completions (not counted as separate workstreams)
- Task 0 (Baseline audit): Complete
- P1-CI-A (Shared snapshot lifecycle): Complete
- P1-CI-B (Customer Group bootstrap): Complete
- P1-CI-C (CI stabilization): Complete

### Governance status (2027-01-01)

All three ADRs remain **proposed** pending formal approval by named authorized Product and Finance approvers. Conservative-package options were selected on 2027-01-01 as **technical input only**, not formal business approval; ChatGPT recommendations must not be recorded as approval.

- **ADR-0010 (proposed):** new Performance Progress Event ledger only; independent credit source policy (technical direction).
- **ADR-0011 (proposed):** 8 collected-return reversal rules as drafted; collection reversals do NOT update Commission Entry (technical direction).
- **ADR-0012 (proposed):** #1B BASE primary only, #2D BASE 100% + specialist overlay, #3A largest remainder, #4C partner separate stream, #5C follow original allocation, #6 store allocation % + method, #7 enable after implementation + CI; forward-only (technical direction).
- Approval register rows 11–13 are **Open** and name the required approver roles; named approvers TBD.
- GPL-3.0-only license confirmed and aligned; branch protection enabled.

### Implementation work packages (stacked-credit first; WP-E next; production activation disabled)

1. **Stacked-credit allocation implementation (in progress):** `credit_ledger.build_credit_events_for_invoice`, `performance_engine.measure_credit_basis`, allocation audit fields, regression tests (per ADR-0012 technical direction). Production activation disabled until CI and acceptance gate pass.
2. **WP-E implementation (next, separate):** collection-event reversal service + cross-version tests (per ADR-0011 technical direction), without changing Commission Entry.

Green CI establishes a stable automated engineering baseline and cross-version schema compatibility; production activation of newly approved policies still requires their separate implementation work packages and acceptance gates.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close every item currently listed under “Known gaps / pending” in `docs/architecture.md`, complete the P0 Step 7 supplier-payment/CI acceptance gate, and produce the v15/v16 migration and runtime acceptance evidence required before merge/cutover.

**Architecture:** Umbrella closure plan with separately committed work packages. Commission Entry remains the commission financial engine; Commission Target Progress Events remain immutable facts; Performance Achievement remains a rebuildable projection; submitted Performance Achievement Snapshots remain historical approvals; Performance Target and Commission Target remain separate models with explicit mapping. No duplicate progress writers, no implicit measurement-path switching, no automatic historical backfill, no Stage 3 payout/accrual/settlement/slab behavior changes, and no ERPNext/Frappe core modifications. ADR-0009 (legacy aggregation default, explicit event aggregation, enable-flag-sufficient Sales Credit Ledger, no automatic backfill) stays in force unless a new ADR supersedes it.

**Tech Stack:** Frappe/ERPNext v15 and v16, Python 3.11 / 3.14, MariaDB 10.6, Redis 7, GitHub Actions, ruff, Frappe semgrep rules.

**Spec:** `docs/architecture.md` § “Known gaps / pending” and § “Required before merge/cutover”; `docs/change.md` P0 Remaining Fix Plan (Step 7); `docs/adr/0009-remove-cutover-date-settings.md`.

## Global Constraints

- App-only changes; no ERPNext/Frappe core patches.
- Fail closed on ambiguity, missing evidence, currency mismatch, or unresolvable historical attribution.
- No silent fallback to live plan or `net_pay` for post-cutover historical documents.
- No automatic historical backfill; backfill only via explicitly authorized, dry-run-first, append-only path.
- Update `docs/UPDATE_LOG.md` (newest-first, date/time) for every code change.
- Push to `feature/enterprise-spm-modular-monolith`.
- All new/changed tests must pass on both supported Frappe versions before a work package is accepted.

## Review Focus

1. **Permission scope on aggregate reports** — a user restricted to one Commission Plan must not see another plan’s child targets, including with no Company filter selected.
2. **Dry-run diagnostic must be truly read-only** — no writes, no cache side effects, no partial state.
3. **Collected-return reversal identity** — must not create duplicate or excessive reversals across partial returns/refunds.
4. **Per-company cutover vs ADR-0009** — must not silently reintroduce date-based behavior.
5. **Historical backfill idempotency** — retries and partial failures must not duplicate events.

---

### Task 0: Plan correction and baseline audit (no production code changes)

**Files:**
- Modify: `docs/superpowers/plans/2026-12-30-close-documented-gaps.md`
- Create: `docs/superpowers/evidence/2026-12-30-baseline-audit.md`

**Interfaces:**
- Produces: corrected plan with P1 as first engineering gate, corrected repository paths, and explicit owners for all missing workstreams; baseline audit recording current HEAD, CI state, and known failing tests.

- [ ] **Step 1: Correct repository paths** — remove duplicated package-directory segments (e.g. `sales_commission_management/sales_commission_management/...` → `sales_commission_management/...` where the app root is already implied; keep the full path only where required by Frappe imports).
- [ ] **Step 2: Add missing workstreams** as explicit tasks (credit-basis eventization, event-persistence failure handling, supported-measurement registry, stacked-credit correction, Performance DocType row-level security, Quota Distribution closure) with owners, acceptance tests, and deliverables.
- [ ] **Step 3: Add P1 end-to-end test pack as Task 1** (first engineering gate) with architecture approval gate for ADR-0008 Progress Event model.
- [ ] **Step 4: Baseline audit** — record current HEAD SHA, CI run status, and the pre-existing v16 `TestCommissionPlan` failure.
- [ ] **Step 5: Commit** — `git commit -m "docs: amend umbrella plan - P1 first gate, corrected paths, missing workstreams"`.

### WP-L: P1 — End-to-end credit-to-achievement lifecycle (ENGINEERING COMPLETE, POLICY-GATED):

**Files:**
- Create: `sales_commission_management/sales_commission_management/tests/test_credit_to_achievement_e2e.py`
- Modify: `sales_commission_management/sales_commission_management/performance_measurement.py` (credit-basis eventization)
- Modify: `sales_commission_management/sales_commission_management/performance_refresh.py` (event persistence + failure propagation)
- Modify: `sales_commission_management/sales_commission_management/performance_contract.py` (supported measurement registry)
- Modify: `sales_commission_management/sales_commission_management/credit_ledger.py` (stacked-credit allocation policy)
- Create: `docs/adr/0010-credit-basis-eventization.md` (architecture approval for Progress Event model)

**Interfaces:**
- Produces: a single end-to-end test pack proving: stacked invoice attribution → Sales Credit Event → credit-basis Performance measurement → Progress Event creation → return reversal → Achievement rebuild, with correct item-level/beneficiary attribution, no duplicate credit across stack groups, deterministic Progress Event identity, idempotent retries, and no Commission Entry dependency.

- [ ] **Step 1: Architecture approval gate** — resolve ADR-0008 deferral: confirm which Progress Event model the credit lifecycle uses (legacy Commission Target Progress Event vs new Performance Target Progress Event) and whether integration with the legacy writer is approved. Record in ADR-0010. **No code until approved.**
- [ ] **Step 2: Write failing end-to-end test** — stacked attribution with two real v7 components on one invoice row; assert Direct Sales Credit cannot exceed the intended source-row allocation; assert credit-basis measurement produces progress events; assert Achievement rebuild agrees with immutable event evidence.
- [ ] **Step 3: Run test to verify it fails** — expect FAIL (credit path does not populate `measurement_rows`).
- [ ] **Step 4: Implement credit-basis eventization** — populate `measurement_rows` from the credit measurement so `record_target_measurement()` creates Progress Events preserving Sales Credit Event identity and evidence.
- [ ] **Step 5: Implement event-persistence failure propagation** — event-write failure makes the run fail or explicitly incomplete; no successful Achievement from stale evidence.
- [ ] **Step 6: Implement supported-measurement registry** — approved target contract enforces actually implemented source/basis combinations.
- [ ] **Step 7: Implement stacked-credit allocation policy** — explicit credit allocation independent of commission stack; company sales counted once.
- [ ] **Step 8: Run end-to-end test to verify it passes** — expect PASS.
- [ ] **Step 9: Commit** — `git commit -m "feat: credit-to-achievement lifecycle end-to-end with eventization"`.

### WP-A: Target Reconciliation permission scope (COMPLETE)

**Files:**
- Modify: `sales_commission_management/sales_commission_management/sales_performance/report/target_reconciliation/target_reconciliation.py`
- Test: `sales_commission_management/sales_commission_management/tests/test_target_reconciliation_report.py`
- Modify: `.github/workflows/ci.yml` (add test module to the module list)

**Interfaces:**
- Consumes: `frappe.get_list` with User Permission filtering; existing report execute entry point.
- Produces: permission-aware Commission Plan list feeding the `get_all` child-target query.

- [ ] **Step 1: Write failing test** — in `test_target_reconciliation_report.py`, add `test_restricted_user_sees_only_own_plan_targets`: create two Commission Plans, restrict a test user to Plan A via User Permission, run the report with no Company filter, assert zero rows for Plan B’s targets and that `frappe.get_all` is never called with an unfiltered parent list.
- [ ] **Step 2: Run test to verify it fails** — `bench --site test.localhost run-tests --module sales_commission_management.sales_commission_management.tests.test_target_reconciliation_report` → expect FAIL (unfiltered read).
- [ ] **Step 3: Implement** — replace the unfiltered `frappe.get_all` parent read with a permission-aware `frappe.get_list("Commission Plan", ...)` result set; pass only those plan names as the parent filter to the child-target query. Keep the existing column set and ordering.
- [ ] **Step 4: Run test to verify it passes** — same command → expect PASS.
- [ ] **Step 5: Add module to CI** — append `sales_commission_management.sales_commission_management.tests.test_target_reconciliation_report` to the `modules` array in `.github/workflows/ci.yml`.
- [ ] **Step 6: Commit** — `git commit -m "fix: restrict Target Reconciliation child targets to permission-aware plan list"`.

### WP-B: Supplier-payment regression matrix and CI acceptance (PARTIAL)

**Files:**
- Create: `docs/superpowers/plans/2026-12-30-supplier-payment-regression-matrix.md` (matrix document)
- Modify: `sales_commission_management/sales_commission_management/payout/test_supplier_payment.py` (only if gaps found)
- Modify: `sales_commission_management/sales_commission_management/doctype/commission_plan/test_commission_plan.py` (leaf Customer Group fixture if the v16 CI failure reproduces)
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- Consumes: existing supplier-payment test module and CI module list.
- Produces: documented matrix mapping each coverage area to test names; green v15 and v16 CI.

- [ ] **Step 1: Document the matrix** — create the matrix file mapping the eight coverage areas (allocation, payment lifecycle, reference integrity, currency/FX, rounding/excess, concurrency, historical payout state) to existing test method names in `test_supplier_payment.py`; mark any uncovered case as a new test.
- [ ] **Step 2: Add missing tests** — for each uncovered case identified in Step 1, add a test method following the existing fixture patterns (leaf Customer Group, fiscal-year pruning). Run the module locally: `bench --site test.localhost run-tests --module ...payout.test_supplier_payment` → expect PASS.
- [ ] **Step 3: Reproduce the v16 CI failure** — run `test_commission_plan` on a v16 bench; if `Customer Group` group-node failure reproduces, fix the fixture to select/create a leaf group (pattern from `test_supplier_payment.py:717-722` and `test_target_progress_hook.py:109-114`); otherwise document the exclusion with justification.
- [ ] **Step 4: Add Target Reconciliation module to CI** — already done in Task 1; verify the full module list runs green on both versions.
- [ ] **Step 5: Commit** — `git commit -m "test: complete supplier-payment regression matrix and v16 fixture fix"`.

### WP-C: Stage 2 characterization and v15/v16 field-diff evidence (OUTSTANDING):

**Files:**
- Create: `docs/superpowers/specs/2026-12-30-stage2-characterization.md`
- Create: `docs/superpowers/specs/2026-12-30-v15-v16-field-diff.md`

**Interfaces:**
- Produces: characterization document and field-diff document consumed by WP8 acceptance.

- [ ] **Step 1: Characterize** — document Commission Target Progress and Collection Allocation Event behavior: writers, readers, idempotency keys, aggregation modes, and the fail-closed paths. Reference exact function names from `performance_target.py`, `performance_achievement.py`, and `target_progress.py`.
- [ ] **Step 2: Field-diff** — on v15 and v16 benches, run `bench --site ... migrate` and capture `DESCRIBE`/`SHOW INDEX` for every app DocType table; diff the two outputs into the field-diff document. Record any version-specific metadata or framework behavior difference.
- [ ] **Step 3: Migration evidence** — record fresh-install and upgrade (from prior release state) migration logs for both versions, including any patch execution output.
- [ ] **Step 4: Commit** — `git commit -m "docs: add Stage 2 characterization and v15/v16 field-diff evidence"`.

### WP-D: Per-source-item-row target-progress diagnostics (OUTSTANDING):

**Files:**
- Modify: `sales_commission_management/sales_commission_management/sales_performance/performance_dashboard.py` (or the diagnostic module identified during characterization) — add per-source-item-row diagnostic function
- Test: add `test_target_progress_source_item_diagnostic.py` in `sales_commission_management/sales_commission_management/tests/`
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- Produces: `diagnose_target_progress_source_items(filters) -> list[dict]` returning one row per source item with fields: source_doctype, source_name, source_row, applicable_plans, target_rows, attribution_status (missing_event / incomplete_source / invalid_mapping / valid_zero / valid), and a human-readable reason.

- [ ] **Step 1: Write failing tests** — test that a missing event for one source item is reported even when sibling items under the same target are valid; test that the function performs no writes (assert row counts unchanged before/after and no `frappe.db.set_value`/`insert` calls via monkeypatch).
- [ ] **Step 2: Run tests to verify they fail** — expect FAIL / function missing.
- [ ] **Step 3: Implement** — iterate source documents and their item rows; resolve applicable plans and target rows via the existing resolver; classify each row; return bounded, deterministic output (sorted by source_name, source_row).
- [ ] **Step 4: Run tests to verify they pass** — expect PASS.
- [ ] **Step 5: Add module to CI** and commit — `git commit -m "feat: per-source-item-row target-progress diagnostic (read-only)"`.

### WP-E: Collected-return and refund policy (PARTIALLY IMPLEMENTED):

**Files:**
- Create: `docs/adr/0011-collected-return-refund-policy.md` (policy decision record)
- Modify (after approval): collection-event reversal code in `sales_commission_management/sales_commission_management/sales_commission_management/credit_ledger.py` and `target_progress.py`
- Test: extend `test_return_race.py` and add `test_collected_return_reversal.py`

**Interfaces:**
- Produces: signed ADR defining trigger (return vs refund), partial handling, cumulative caps, cancellation behavior, currency/rounding rules.

- [ ] **Step 1: Draft policy decision** — write ADR-0011 proposing the trigger and handling rules; mark status “proposed” pending Finance/Product sign-off. Do not change code.
- [ ] **Step 2: Obtain sign-off** — record approver and date in the ADR; change status to “accepted”. (Human gate; no code until accepted.)
- [ ] **Step 3: Write failing tests** — partial return, partial refund, multiple payments, cumulative reversal cap, cancellation of return/refund, currency mismatch fail-closed.
- [ ] **Step 4: Run tests to verify they fail** — expect FAIL.
- [ ] **Step 5: Implement** — add reversal events using the existing immutable, linked, idempotent event machinery; no duplicate reversals; fail closed on ambiguity.
- [ ] **Step 6: Run tests to verify they pass** and commit — `git commit -m "feat: implement approved collected-return/refund reversal policy"`.

### WP-F: Reconcile per-company cutover with ADR-0009 (RESOLVED AS SUPERSEDED):

**Files:**
- Modify: `docs/architecture.md` (Known gaps / pending: mark item resolved or superseded)
- Create or modify: `docs/adr/0012-per-company-transition-control.md` (only if a new control is approved)

**Interfaces:**
- Produces: either an ADR superseding the relevant part of ADR-0009, or a documentation note resolving the gap as “superseded by ADR-0009”.

- [ ] **Step 1: Decide** — determine whether a per-company transition control is still a business requirement given ADR-0009’s legacy-default design. Record the decision in `docs/architecture.md`.
- [ ] **Step 2: If approved, draft ADR-0012** — define Company-level behavior, authorization, and the explicit removal of any date-based fields. Do not reintroduce `target_progress_cutover_date` or `sales_credit_cutover_date`.
- [ ] **Step 3: If approved, implement** behind the approved control with tests; otherwise mark the gap “resolved as superseded by ADR-0009” and close.
- [ ] **Step 4: Commit** — `git commit -m "docs/feat: resolve per-company cutover gap per ADR-0009/0011"`.

### WP-G: Controlled historical backfill and reconciliation write path (OUTSTANDING):

**Files:**
- Create: `sales_commission_management/sales_commission_management/sales_performance/backfill_service.py`
- Test: `sales_commission_management/sales_commission_management/tests/test_backfill_service.py`
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- `backfill_preview(filters) -> dict` — dry-run: returns `{to_create, to_skip, to_reject, to_fail}` lists with deterministic identity keys; performs no writes.
- `backfill_execute(filters, approved_by) -> dict` — authorized execution; append-only; idempotent retries; returns audit record.

- [ ] **Step 1: Write failing tests** — dry-run produces a preview and changes no rows; execute with no approval raises; duplicate run does not duplicate events; partial failure leaves a consistent state and an audit record.
- [ ] **Step 2: Run tests to verify they fail** — expect FAIL.
- [ ] **Step 3: Implement preview** — iterate scoped source documents; validate attribution; classify; return bounded output; no writes.
- [ ] **Step 4: Implement execute** — require `approved_by`; use deterministic identity keys; append-only inserts; record audit; fail closed on ambiguity; never modify original events.
- [ ] **Step 5: Run tests to verify they pass** and commit — `git commit -m "feat: controlled historical backfill with dry-run-first and append-only events"`.

### WP-H: Semgrep rules-loaded security scan (OUTSTANDING):

**Files:**
- Create: `docs/semgrep-scan-report.md`
- Modify: `.github/workflows/ci.yml` (add semgrep step with pinned rules revision and failure threshold)
- Modify: `docs/contributing.md` (record the pinned revision and scan command)

**Interfaces:**
- Produces: reproducible scan command, pinned rules commit, findings disposition, CI gate.

- [ ] **Step 1: Pin the rules revision** — record the Frappe semgrep rules commit hash in `docs/contributing.md` (current known: `81a6e3d47a328249e8ddf04c586e493dd5553002`, 39 Python rules).
- [ ] **Step 2: Run the scan** — `uvx semgrep scan --config /path/to/frappe-semgrep-rules/rules sales_commission_management/` and capture JSON output.
- [ ] **Step 3: Classify findings** — write `docs/semgrep-scan-report.md` with rule count, findings by severity, disposition (fixed / accepted with justification / false positive), and any suppressions.
- [ ] **Step 4: Add CI gate** — add a semgrep step to `.github/workflows/ci.yml` with the pinned revision and a defined failure threshold (block on ERROR, warn on WARNING).
- [ ] **Step 5: Commit** — `git commit -m "docs/ci: add reproducible semgrep scan report and gate"`.

### WP-J: Performance DocType row-level security (COMPLETE):

**Files:**
- Modify: `sales_commission_management/sales_commission_management/hooks.py` (add `permission_query_conditions` and `has_permission` for Performance Target, Performance Achievement, Performance Achievement Snapshot, Performance Target Progress Event)
- Test: `sales_commission_management/sales_commission_management/tests/test_performance_row_security.py`
- Modify: `.github/workflows/ci.yml`

**Interfaces:**
- Produces: standard Desk/API reads respect target and owner scope for Sales Performance User; tests prove a user cannot read another salesperson's targets, achievements, snapshots or progress events.

- [ ] **Step 1: Write failing tests** — as a Sales Performance User, attempt to read another user's Performance Target/Achievement/Snapshot/Progress Event via `frappe.get_doc`/`get_list`; assert PermissionError.
- [ ] **Step 2: Run tests to verify they fail** — expect FAIL.
- [ ] **Step 3: Implement** — register `has_permission` and `permission_query_conditions` hooks for the four DocTypes, reusing `performance_authorization` helpers.
- [ ] **Step 4: Run tests to verify they pass** — expect PASS.
- [ ] **Step 5: Add module to CI** and commit — `git commit -m "feat: row-level security for Performance DocTypes"`.

### WP-K: Quota Distribution closure (COMPLETE):

**Files:**
- Modify: `sales_commission_management/sales_commission_management/doctype/quota_distribution/quota_distribution.py`
- Test: extend `sales_commission_management/sales_commission_management/tests/test_quota_distribution.py`
- Modify: `docs/adr/` (update approved policy version if needed)

**Interfaces:**
- Produces: four defects fixed — partial allocation cannot exceed 100%; version numbering serialized; supersession respects effective windows; approved distributions use frozen target definitions; approval separation enforced; manual-only policy enforced.

- [ ] **Step 1: Write failing tests** for each of the four defects + approval separation.
- [ ] **Step 2: Run tests to verify they fail** — expect FAIL.
- [ ] **Step 3: Implement** fixes one at a time, preserving existing behavior.
- [ ] **Step 4: Run tests to verify they pass** — expect PASS.
- [ ] **Step 5: Add module to CI** and commit — `git commit -m "feat: close Quota Distribution acceptance defects"`.

### WP-I: Final v15/v16 migration and runtime acceptance (PARTIAL):

**Files:**
- Create: `docs/superpowers/evidence/2026-12-30-final-acceptance.md`

**Interfaces:**
- Produces: acceptance report citing exact SHA, environment, framework versions, commands, result counts, failures, and preserved evidence.

- [ ] **Step 1: Fresh install** — on v15 (py3.11) and v16 (py3.14) benches, install the app from the final SHA; record migration logs.
- [ ] **Step 2: Upgrade** — upgrade an existing site from the prior release state on both versions; record migration logs and any patch output.
- [ ] **Step 3: Run the full module suite** — all modules in `.github/workflows/ci.yml` plus the new modules; record pass/fail counts.
- [ ] **Step 4: Run targeted lifecycle tests** — submit/cancel/retry/multi-ref/zero-CE/unreconcile, return mapping, cutover boundaries, hash mismatch, target/plan deletion guards, dry-run no writes, supplier-payment matrix.
- [ ] **Step 5: Record security evidence** — role/record-level permission tests and the semgrep report reference.
- [ ] **Step 6: Verify ADR/doc consistency** — confirm ADRs and `docs/architecture.md` agree with implemented behavior.
- [ ] **Step 7: Write acceptance report** and commit — `git commit -m "docs: record final v15/v16 acceptance evidence"`.

---

## Self-Review Checklist

1. **Spec coverage:** WP0 (permission scope, CI module) → Task 1; WP1 (supplier matrix, v16 fixture, CI) → Task 2; WP2 (characterization, field-diff, migration evidence) → Task 3; WP3 (per-source-item diagnostic, read-only) → Task 4; WP4 (collected-return policy + implementation) → Task 5; WP5 (per-company cutover reconciliation) → Task 6; WP6 (controlled backfill) → Task 7; WP7 (semgrep scan + gate) → Task 8; WP8 (final acceptance) → Task 9. No documented gap left without an owning task.
2. **Step scan:** each step is one action with a checkable result; no “handle edge cases” placeholders.
3. **Type consistency:** `diagnose_target_progress_source_items`, `backfill_preview`, `backfill_execute` signatures are defined once in their task Interfaces blocks and referenced by name elsewhere.
4. **Review Focus:** each of the five failure modes has an owning task (permission scope → Task 1; read-only diagnostic → Task 4; collected-return identity → Task 5; per-company cutover → Task 6; backfill idempotency → Task 7).
5. **Proportion:** plan length is proportional to the nine work packages; code bodies are omitted in favor of signatures and test assertions.

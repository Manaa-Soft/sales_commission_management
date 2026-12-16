# Commission Plan Versioning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Freeze an immutable, hashed Commission Plan Version perplan config change, stamp it into invoice attribution snapshots (schema v6), and harden the shared resolver to fail closed post-cutover.

**Architecture:** New submittable `Commission Plan Version` DocType holds canonical config JSON + SHA-256 hash. `plan_versioning.py` builds/hashes config, auto-freezes idempotently on Commission Plan save, resolves the version effective at a date, and validates snapshot references. `attribution.py` classifies legacy solely by `Commission Settings.snapshot_required_from` vs doc posting date and delegates version checks to `plan_versioning`. Snapshot writer + `_load_invoice_attribution` consume the same helpers.

**Tech Stack:** Frappe/ERPNext/HRMS develop bench (MariaDB), Python, unittest-style unit tests run via `bench --site manaa-soft run-tests`.

**Spec:** docs/superpowers/specs/2026-12-14-plan-versioning-design.md

## Global Constraints

- App-only changes; no ERPNext/HRMS/Frappe core patches.
- Fail closed on ambiguity; never fall back to live plan for post-cutover docs.
- No migration backfill of plan versions or snapshots claiming historical agreement.
- Update docs/UPDATE_LOG.md and push to feature/improvment_commission.

## Review Focus

- Tampered snapshot `plan_version_hash` → CORRUPT/throw, never live-plan fallback.
- Invoice dated before cutover but submitted after migrate → LEGACY, no version needed.
- Cutover unset (patch not run) → missing snapshot is MISSING_REQUIRED, legacy disabled.
- Two plan saves same day → later version (higher version_no) wins for that date.
- Concurrent plan saves → plan-row lock serializes freeze; version numbers unique.

---

### Task 1: DocType, settings cutover field, migration patch

**Files:**
- Create: `sales_commission_management/sales_commission_management/doctype/commission_plan_version/{__init__.py,commission_plan_version.py,commission_plan_version.json,test_commission_plan_version.py}`
- Modify: `sales_commission_management/sales_commission_management/doctype/commission_settings/commission_settings.json` (add `snapshot_required_from` Date in policy section)
- Create: `sales_commission_management/patches/set_commission_snapshot_required_from.py`; register per existing patches.txt/hooks mechanism (match neighboring attribution patches)

**Interfaces:**
- Produces DocType `Commission Plan Version` (submittable): fields `commission_plan` (Link), `version_no` (Int), `effective_from` (Date, reqd), `effective_to` (Date), `config_hash` (Data, reqd), `config_snapshot` (Long Text, reqd), `calc_version` (Data, reqd), `schema_version` (Int, reqd), `approved_by` (Link User), `approved_on` (Datetime). Python controller blocks edits/deletion of submitted docs.

- [ ] **Step 1: Write failing test** — doctype exists, is submittable, submitted doc rejects save edits (unit test with mocks like existing payout tests; DB-backed assertions deferred to bench migrate smoke in Task 6).
- [ ] **Step 2: Run on bench, expect FAIL** (DocType missing).
- [ ] **Step 3: Implement** JSON + controller + settings field + patch (patch: set settings.snapshot_required_from = nowdate() only when empty; print-style logging matching neighboring patches; create no versions).
- [ ] **Step 4: bench migrate** (sync files first), expect success; settings cutover == migrate date.
- [ ] **Step 5: Commit** after Task 6 verification (single Step-4 commit preferred by repo history).

### Task 2: plan_versioning module (config, hash, freeze, resolve, validate)

**Files:**
- Create: `sales_commission_management/sales_commission_management/plan_versioning.py`
- Test: `sales_commission_management/sales_commission_management/tests/test_plan_versioning.py`

**Interfaces:**
- `build_plan_config_snapshot(plan) -> dict` — canonical dict: header fields [company, valid_from, valid_to, applies_to, customer, customer_group, territory, beneficiary_type, commission_period, slab_calculation_method, earning_event, payout_basis, hold_days, target_metric, stacking_policy, commission_currency_policy] + `rules`/`slabs`/`contributors` rows (`as_dict()` minus parent/parenttype/parentfield, sorted by (idx, name)).
- `compute_plan_config_hash(config) -> str` — SHA-256 of canonical JSON (sort_keys, compact separators, default=str).
- `freeze_commission_plan_version(plan) -> str` — locks plan row FOR UPDATE; returns existing latest submitted version name if hash unchanged; else creates+submits version_no=max+1, effective_from=nowdate(), effective_to=plan.valid_to, approved_by=session user, approved_on=now, calc_version="1", schema_version=6. Constants: `PLAN_CALC_VERSION="1"`, `SNAPSHOT_SCHEMA_VERSION=6`.
- `resolve_effective_plan_version(plan_name, on_date) -> dict | None` — latest submitted with effective_from<=on_date (order effective_from desc, version_no desc); returns {name, version_no, config_hash, effective_from, effective_to}.
- `validate_plan_version_reference(plan_name, plan_version, plan_version_hash, on_date) -> dict` — throws frappe.ValidationError on: not found, not submitted, belongs to other plan, hash mismatch, not effective at on_date; returns version dict on success. DB read errors propagate as ValidationError("unreadable") via frappe.throw wrapping.
- `get_snapshot_required_from() -> date | None` — Commission Settings value; None when unset; unreadable → None (fail-closed downstream).

- [ ] **Step 1: Write failing tests** — hash stable across rule row order; hash changes when a rule rate changes; freeze idempotent when hash unchanged (mock get_all/db.sql/get_doc/submit capture); validate reference rejects wrong plan/hash/draft/not-effective (mock frappe.db.get_value sequence).
- [ ] **Step 2: Run on bench, expect FAIL** (module missing).
- [ ] **Step 3: Implement** module per signatures above.
- [ ] **Step 4: Run tests, expect PASS.**
- [ ] **Step 5:** included in final Step-4 commit.

### Task 3: Auto-freeze on Commission Plan save

**Files:**
- Modify: `sales_commission_management/sales_commission_management/doctype/commission_plan/commission_plan.py` (add `on_update` calling `freeze_commission_plan_version(self)`; import at module top from plan_versioning — no cycle: plan_versioning imports frappe only)

**Interfaces:**
- Consumes: `freeze_commission_plan_version(plan_doc) -> str` (Task 2).

- [ ] **Step 1: Write failing test** — CommissionPlan.on_update delegates to freeze (patch plan_versioning function, call on_update with bare instance).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** on_update.
- [ ] **Step 4: Run, expect PASS.** (Real auto-freeze proven in Task 6 bench probe.)

### Task 4: Snapshot writer schema v6 + mandatory-load validation

**Files:**
- Modify: `sales_commission_management/sales_commission_management/doctype/commission_entry/commission_entry.py` (`_freeze_invoice_attribution` ~line 1474 snapshot dict; `_load_invoice_attribution` allowed schema versions + mandatory plan_version validation after existing checks)

**Interfaces:**
- Consumes: `resolve_effective_plan_version`, `get_snapshot_required_from`, `validate_plan_version_reference` (Task 2).
- Writer: resolve version at doc.posting_date; if doc_date >= cutover (cutover set) and none → frappe.throw. Snapshot adds `"plan_version"`, `"plan_version_hash"`, schema_version 5→6.
- Loader: allowed schema versions (2,3,4,5,6); when `_run_mandatory`: if plan_version present → validate reference (throw propagates); elif doc_date >= cutover or cutover unset with schema>=6 → throw missing plan_version. (Pre-cutover legacy snapshots unchanged.)

- [ ] **Step 1: Write failing tests** — loader mandatory rejects hash-mismatched version (mock db has_column/get_value + plan_versioning validate raises); loader accepts schema 6 with valid version (validate mocked OK); writer dict contains plan_version keys (assert via resolve mock + captured set_value in _freeze... if too heavy, pin via loader/resolver integration in Task 6 probe and unit-test the writer's version-resolution decision through a small extracted helper `resolve_snapshot_plan_version(plan_name, doc_date)` in plan_versioning used by the writer).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** writer + loader changes; add `resolve_snapshot_plan_version` helper in Task 2 module if not yet present.
- [ ] **Step 4: Run, expect PASS.**

### Task 5: Resolver hardening (attribution.py)

**Files:**
- Modify: `sales_commission_management/sales_commission_management/attribution.py`
- Test: `tests/test_plan_versioning.py` (resolver matrix class)

**Interfaces:**
- `resolve_frozen_attribution(...)` keeps signature; result dict adds `plan_version_hash`.
- Empty snapshot: doc_date via get_value(posting_date); LEGACY_NO_SNAPSHOT iff cutover set and doc_date < cutover; else MISSING_REQUIRED. Meta `has_field` branch removed.
- plan+plan_version: `validate_plan_version_reference` → success VALID; ValidationError → CORRUPT (message preserved); unreadable marker → UNREADABLE.
- plan without version: doc_date < cutover → LEGACY_NO_SNAPSHOT; else CORRUPT.
- No plan → AMBIGUOUS (unchanged).

- [ ] **Step 1: Write failing tests** — matrix: pre-cutover missing→LEGACY; post-cutover missing→MISSING_REQUIRED; cutover unset→MISSING_REQUIRED; post-cutover no-version→CORRUPT; hash mismatch→CORRUPT; draft version→CORRUPT; valid→VALID (mock get_snapshot_required_from + db.get_value).
- [ ] **Step 2: Run, expect FAIL** (has_field legacy + no validation today).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS.**

### Task 6: Bench integration + regression + docs

**Files:**
- Modify: `docs/UPDATE_LOG.md`, `docs/P0_REMAINING_FIX_PLAN.md` (Step 4 progress)

- [ ] **Step 1:** Sync files to bench, `bench migrate`; verify cutover set, DocType tables created.
- [ ] **Step 2:** Rollback probe on manaa-soft: save plan → v1 auto-frozen; qualifying SI submit → snapshot schema 6 with plan_version+hash; tamper hash → `_load_invoice_attribution(required=True)` throws; edit rule rate + save plan → v2; invoice at/after v2 date uses v2; post-cutover invoice dated before any version → snapshot write fails closed. Cleanup verified.
- [ ] **Step 3:** Run test modules: test_plan_versioning, commission_entry attribution/phase0 tests, test_commission_plan, payroll modules (regression).
- [ ] **Step 4:** Update docs; commit all; push feature/improvment_commission; bench reset to pushed HEAD; remove temp probe files.

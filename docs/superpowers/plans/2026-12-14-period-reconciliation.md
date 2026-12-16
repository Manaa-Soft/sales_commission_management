# Period Reconciliation Integration Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Wire the Step 4 frozen-attribution resolver into every period-close eligibility decision, failing closed post-cutover.

**Architecture:** Single helper `_resolve_period_earning_event` in `commission_period.py` (resolver-backed, LEGACY live fallback) replaces live-plan eligibility in the SI, POS, DN-in-period, and collection sections; `_ensure_dn_items_linked` blocks unlinked post-cutover DNs. All other close controls unchanged.

**Tech Stack:** Frappe develop bench (MariaDB), unittest mocks + rollback probe.

**Spec:** docs/superpowers/specs/2026-12-14-period-reconciliation-design.md

## Global Constraints

- App-only; fail closed post-cutover; LEGACY (pre-cutover) behavior preserved.
- Update docs/UPDATE_LOG.md + P0 plan; push feature/improvment_commission with bench evidence noted.

---

### Task 1: Resolver helper + eligibility wiring

**Files:**
- Modify: `.../doctype/commission_period/commission_period.py`
- Test: `.../tests/test_period_reconciliation.py`

**Interfaces:**
- `_resolve_period_earning_event(source_doctype, source_name, company, eligibility_doc=None) -> (earning_event|None, plan_name|None)` — throws ValidationError on blocking resolver status or ambiguous legacy contributor_source.
- `_ensure_dn_items_linked(dn_doc) -> None` — throws ValidationError for post-cutover DNs (non-return) with unlinked items.

- [ ] RED tests: VALID uses frozen earning without live lookup; LEGACY snapshot earning preferred; LEGACY no-snapshot live fallback; LEGACY no-plan → (None,None); CORRUPT throws; ambiguous legacy throws; unlinked DN post-cutover throws / pre-cutover passes / return passes.
- [ ] Implement helper + wire SI loop, POS loop, DN-in-period (replace `_load_invoice_attribution` block), collection eligibility.
- [ ] GREEN unit tests.

### Task 2: Bench probe + regressions + docs

- [ ] Rollback probe (future window 2027-01 + empty past month): tampered-hash SI blocks close naming SI; unlinked post-cutover DN blocks close; legacy SI in empty past month without CE blocks via existing unprocessed path. Cleanup verified.
- [ ] Regressions: test_dn_per_item, test_plan_versioning, test_attribution_consistency, test_commission_entry, test_commission_plan.
- [ ] UPDATE_LOG + P0 Step 6; commit; push; bench reset to pushed HEAD; remove temp files.

# DN Per-Item Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate On-Delivery commission per Delivery Note item from its originating invoice's frozen attribution/version, failing closed on unlinked items.

**Architecture:** `generate_commission_entries` early-branches Delivery Notes to `process_delivery_note`, which resolves a frozen context per originating SI (Step 4 resolver + Plan Version config namespace), then processes each item with per-SI contributors/partner/prorated frozen cost. `_insert_entry` gains optional event-identity/original-invoice overrides for Fixed-Per-Invoice. DN returns get a dedicated proportional clawback.

**Tech Stack:** Frappe/ERPNext develop bench (MariaDB), Python, unittest mocks + rollback bench probe.

**Spec:** docs/superpowers/specs/2026-12-14-dn-per-item-design.md

## Global Constraints

- App-only; fail closed on ambiguity; no live COGS in the DN path; no fallback to DN customer/plan for unlinked items.
- SI/POS/payment generation behavior unchanged (DN branch only).
- Update docs/UPDATE_LOG.md + P0 plan; push feature/improvment_commission.

---

### Task 1: Frozen plan namespace helpers (plan_versioning.py)

**Interfaces:**
- `get_plan_version_config(plan_version_name) -> dict | None` — parsed config_snapshot or None; unreadable → raise PlanVersionValidationError(UNREADABLE)... (return None only when not found; caller decides).
- `plan_namespace_from_config(config) -> SimpleNamespace` — attrs: name=config["plan"], header fields flattened, rules/slabs/contributors as SimpleNamespace rows.

- [ ] RED tests: namespace carries earning_event/rules attrs; missing version → None.
- [ ] Implement; GREEN on bench.

### Task 2: DN origin + prorated cost helpers (commission_entry.py)

**Interfaces:**
- `_resolve_dn_item_origin(dn_item) -> (si_name, si_detail)` — throws ValidationError when either link missing.
- `_prorate_frozen_cost(cost_snapshot, dn_item, si_detail) -> dict` — normalized copy with amount_company prorated by (dn stock qty / SI row stock qty); throws when SI row/qty unresolvable; unresolved snapshot status preserved (caller fails closed via require_frozen).

- [ ] RED tests: missing links throw; proration 4/10 × 1000 = 400; stock_qty preferred.
- [ ] Implement; GREEN.

### Task 3: _insert_entry identity overrides

**Interfaces:**
- `_insert_entry(..., event_identity=None, original_invoice_override=None)` — event_identity dict {doctype,name,row} replaces ev_key source triple only; CE source fields unchanged; original_invoice field = override when given.

- [ ] RED test: fixed-per-invoice override key shape via captured existing-check get_value (mock db) — assert ev_key uses SI identity.
- [ ] Implement; GREEN + existing modules regression.

### Task 4: process_delivery_note_item + process_delivery_note + generate branch

**Interfaces:**
- `process_delivery_note_item(delivery_note, dn_item, originating_sales_invoice, frozen_attribution, frozen_plan, _state=None)` — frozen_attribution is resolver result dict; frozen_plan is namespace or live plan doc. Computes basis (with prorated frozen cost, require_frozen when GP needed), slabs per plan-group state, fixed methods, contributors (snapshot-attribution rules incl. ambiguous-legacy throw), external partner pass per item.
- `process_delivery_note(doc)` — builds per-SI contexts (resolver VALID/LEGACY handling, frozen namespace or live plan, earning_event gate), groups target/slab state per (plan_name, plan_version), iterates items in DN order.
- `generate_commission_entries`: DN return → Task 5; DN non-return → process_delivery_note then return (before whole-doc plan resolution).

- [ ] RED unit tests (mocked internals): unlinked item throws; mixed two-SI DN produces entries for both plans (capture _insert_entry calls); On-Payment SI item skipped; GP item with missing frozen cost throws.
- [ ] Implement; GREEN.

### Task 5: DN return clawback

**Interfaces:**
- `handle_delivery_note_return(doc)` — mirrors SI clawback shape: lock original DN, validate submitted/same company+customer, allocations by dn_detail→source_row, entries source_doctype=Delivery Note/source_name=original DN; proportional ratios with cumulative prior-return caps via existing clawback history helpers where applicable; Fixed-Per-Invoice reversed once on full DN return. Event type "Return Adjustment", source_doctype Delivery Note.
- Routing: `_is_return` + doctype Delivery Note → this handler (before SI handler).

- [ ] RED unit test: DN return routes away from SI handler (patch both, assert DN handler called).
- [ ] Implement; bench probe covers amounts.

### Task 6: Bench probe + regressions + docs

- [ ] Rollback probe on manaa-soft: two SIs (different plans/versions, snapshot v6 via _freeze), one DN with items from both (against_sales_invoice+si_detail set) → entries for both plans with hand-checked amounts; partial second DN (percentage earns again on delivered qty; fixed-per-invoice earns 0); unlinked DN item throws; GP item prorated cost basis checked; DN cancel reverses; DN return claws back proportionally. Cleanup verified 0 leftovers.
- [ ] Regressions: test_plan_versioning, test_commission_plan, test_phase0_cost_snapshot_hardening, test_attribution_consistency, test_commission_entry, payroll modules.
- [ ] UPDATE_LOG + P0 plan Step 5; commit; push; bench reset to pushed HEAD; remove temp files.

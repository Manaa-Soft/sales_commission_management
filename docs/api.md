# API Reference

## `get_commission_summary`

Whitelisted GET endpoint returning Commission Entry rows.

**Path:** `sales_commission_management.sales_commission_management.api.get_commission_summary`

**Parameters (all optional):**

| Param | Type | Description |
|---|---|---|
| sales_person | string | Filter by Sales Person name |
| from_date | date | Posting date lower bound |
| to_date | date | Posting date upper bound |
| status | string | Filter by entry status |
| company | string | Filter by company |

**Returns:** list of `Commission Entry` rows with fields:
`name`, `sales_invoice`, `posting_date`, `company`, `beneficiary_type`, `sales_person`, `sales_partner`, `item_code`, `commission_basis`, `commission_basis_amount`, `earned_commission`, `payable_amount`, `paid_amount`, `outstanding_amount`, `status`, `transaction_currency`, `company_currency`, `exchange_rate`.

**Example (client):**

```js
frappe.call({
  method: "sales_commission_management.sales_commission_management.api.get_commission_summary",
  args: { sales_person: "SP-001", from_date: "2026-01-01", to_date: "2026-01-31" },
  callback: (r) => console.log(r.message),
});
```

**Example (server):**

```python
from sales_commission_management.sales_commission_management.api import get_commission_summary
rows = get_commission_summary(sales_person="SP-001", from_date="2026-01-01")
```

## `get_commission_totals`

Whitelisted GET endpoint returning aggregated totals across matching entries.

**Path:** `sales_commission_management.sales_commission_management.api.get_commission_totals`

**Parameters (all optional):**

| Param | Type | Description |
|---|---|---|
| sales_person | string | Filter by Sales Person name |
| from_date | date | Posting date lower bound |
| to_date | date | Posting date upper bound |
| company | string | Filter by company |

**Returns:** object with `earned`, `paid`, `outstanding`, `count`.

**Example (client):**

```js
frappe.call({
  method: "sales_commission_management.sales_commission_management.api.get_commission_totals",
  args: { sales_person: "SP-001", from_date: "2026-01-01", to_date: "2026-01-31" },
  callback: (r) => console.log(r.message),
});
```

## `get_payout_status_for_settlement`

Whitelisted GET endpoint returning payout status for a Commission Settlement.

**Path:** `sales_commission_management.sales_commission_management.payout.status.get_payout_status_for_settlement`

**Parameters:**

| Param | Type | Description |
|---|---|---|
| settlement | string | Commission Settlement name |

**Returns:** payout status details for the settlement.

**Example (client):**

```js
frappe.call({
  method: "sales_commission_management.sales_commission_management.payout.status.get_payout_status_for_settlement",
  args: { settlement: "CS-2026-0001" },
  callback: (r) => console.log(r.message),
});
```

## Extending the API

Add new whitelisted functions in `api.py` with `@frappe.whitelist()`. Use `frappe.get_all` / `frappe.db` for reads; wrap writes in permission checks.

## Incentive engine modules (server-side API)

The performance and incentive engines are Python service modules, not whitelisted endpoints. Call them from server code or a bench console:

```python
from sales_commission_management.sales_commission_management import (
    credit_ledger,
    incentive_engine,
    incentive_governance,
    performance_engine,
    sales_credit,
)

events = sales_credit.build_primary_credit_events(
    source, measurement, contributors,
    credit_rule="R-1", credit_rule_version="CPV-1", credit_stream_key="STREAM-1",
)
sales_credit.validate_credit_ledger(events)

measured = performance_engine.measure_credit_basis(events, "Direct Sales Credit")
result = performance_engine.evaluate_target(target, measured)

pay = incentive_engine.compute_direct_commission(
    measured["amount"], 5.0, attainment_pct=result["attainment_pct"],
)
override = incentive_engine.compute_manager_override(rule, context)

evidence = incentive_governance.build_period_evidence(
    events, period, date_resolver=lambda event: "2026-03-15",
)
incentive_governance.verify_evidence_hash(evidence)

credit_ledger.persist_credit_event(events[0])
```

Key contracts:

- `sales_credit.EVENT_FIELDS` and `sales_credit.build_credit_event_key(event)` define the credit event identity.
- `performance_engine.MEASUREMENT_BASES` lists the supported measurement bases.
- `incentive_engine.compute_manager_override` returns the override amount and, in Share mode, the remaining subordinate commission.
- `incentive_governance.build_period_evidence` returns `ready_to_close` and an `evidence_hash` that binds every event fact.
- `credit_ledger.persist_credit_event` is idempotent by event identity and never commits by itself.


## Stage 2 (WIP)

Target progress ledger (Stage 2) exposes additional whitelisted functions for target performance reporting, achievement rebuild, and repair under `target_performance` and `target_progress` modules (e.g. `get_target_performance_details`, `rebuild_target_achievements`, `repair_invoice_target_progress_events`). These are intended for the desk reports/dashboard and should be invoked with appropriate role permissions. Dry-run reconciliation is available internally as `target_performance.dry_run_target_progress_reconciliation`.


---

## Migrated from `b2_4_2_0_api_lifecycle_contract.md`

# B2.4.2.0 — API and Lifecycle Contract

**Status:** Implementation complete (B2.4.2.1.1–1.12). See b2_4_2_1_permission_enforcement.md for authorization details.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)

## 1. Whitelisted methods

### Performance Achievement (performance_achievement.py)
| Method | HTTP | Purpose | Roles |
|---|---|---|---|
| `review_achievement(name, approval_status, notes)` | POST | Legacy approval (DEPRECATED) | System Manager, Sales Performance Manager |

### Performance Measurement (performance_measurement.py)
| Method | HTTP | Purpose | Roles |
|---|---|---|---|
| `measure_performance_target(target_name, as_of_cutoff)` | GET | Read-only diagnostic measurement | System Manager, Sales Performance Manager, Sales Performance User, Commission Manager, Accounts Manager |
| `rebuild_performance_achievement(target_name, as_of_cutoff)` | POST | Rebuild projection (delegates to service) | System Manager, Sales Performance Manager |

### Performance Refresh (performance_refresh.py)
| Method | HTTP | Purpose | Roles |
|---|---|---|---|
| `refresh_open_gross_profit_targets(company)` | POST | Reconcile Gross Profit targets | System Manager, Sales Performance Manager (authorized targets only) |
| `backfill_performance_progress_events(company)` | POST | Backfill progress events + achievements | System Manager (all), Sales Performance Manager (authorized targets only) |

### Performance Achievement Service (performance_achievement_service.py)
| Function | Purpose | Authorization |
|---|---|---|
| `rebuild_current_achievement(target_name, ...)` | Event-only projection rebuild | System-generated (from_measurement_rebuild flag) |

### Performance Achievement Snapshot Service (performance_achievement_snapshot_service.py)
| Function | Purpose | Authorization |
|---|---|---|
| `make_measurement_evidence_hash(snapshot)` | Canonical evidence hash | Pure function |
| `create_achievement_snapshot(target_name)` | Capture current projection | System Manager, Sales Performance Manager |
| `review_snapshot(snapshot_name, review_notes)` | Record authorized review | System Manager, Sales Performance Manager |
| `validate_snapshot_for_submission(snapshot_name)` | Verify evidence + freshness | Called by controller before_submit |
| `create_successor_snapshot(previous_snapshot)` | Create revision | System Manager, Sales Performance Manager |
| `revoke_snapshot(snapshot_name, reason)` | Authorized cancellation | System Manager, Sales Performance Manager |

### Performance Achievement Migration Service (performance_achievement_migration_service.py)
| Function | Purpose | Authorization |
|---|---|---|
| `discover_legacy_achievements()` | Inventory legacy records | Admin only |
| `migrate_legacy_achievements(dry_run)` | Migration (dry-run/execute) | Admin only |
| `rollback_migration(run_id)` | Reversal | Admin only |

## 2. Controller lifecycle hooks

### PerformanceAchievement (performance_achievement.py)
| Hook | Behavior |
|---|---|
| `validate` | validate_engine_write_access, validate_target_version, compute_attainment, normalize_measurement_status, compute_evidence, validate_one_projection_per_target, validate_approval_change, validate_approved_immutability |
| (no submit/cancel — non-submittable) | |

### PerformanceAchievementSnapshot (performance_achievement_snapshot.py)
| Hook | Behavior |
|---|---|
| `validate` | Target scope (read + persisted write), creation auth, review metadata guard (symmetric), submission auth (role + SoD), projection link, immutable evidence, lineage |
| `before_submit` | Projection link, validate_snapshot_for_submission (reviewed evidence hash + incoming fingerprint + stale checks), populate approval fields |
| `on_submit` | Populate approved_by, approved_on, approved_evidence_hash (via db_set, no redundant save) |
| `before_cancel` | Centralized assert_cancel_snapshot + assert_target_access (write) + mandatory cancellation reason |
| `on_cancel` | Record cancelled_by, cancelled_on (via db_set) |

## 3. Lifecycle authorization matrix

| Operation | System Manager | Sales Performance Manager | Sales Performance User | Commission / Accounts Manager |
|---|---|---|---|---|
| Read authorized Performance data | Yes | Yes | Yes | Scoped |
| Create Snapshot draft | Yes | Yes | No | No |
| Review Snapshot | Yes | Yes | No | No |
| Submit Snapshot | Yes (segregation) | Yes (segregation) | No | No |
| Cancel / revoke | Yes | Yes (policy) | No | No |
| Migration / rollback | Admin only | No (default) | No | No |
| Projection rebuild | Yes | Yes | No | No |
| Measurement diagnostic | Yes | Yes | Yes | Yes (scoped) |

Segregation of duties: reviewer ≠ submitter (enforced in controller/service).

## 4. Segregation of duties

Lifecycle:
1. **Draft creation**: Capture current projection as immutable Snapshot evidence (create_achievement_snapshot).
2. **Review**: Permitted reviewer evaluates evidence, records review (review_snapshot). Reviewer identity ≠ submitter identity.
3. **Native submission**: Different authorized approver submits via Frappe's native lifecycle (docstatus=1). Controller's before_submit validates and populates approval fields.
4. **Historical evidence**: docstatus=1 is the authoritative native approval state.

Stale-evidence validation, target locking, revision lineage, and immutable submitted evidence preserved throughout.

## 5. Legacy API compatibility

`review_achievement(name, approval_status, notes)`:
- **Status**: DEPRECATED. Legacy approval under the old lifecycle.
- **Current behavior**: Still functional (sets approval_status, approved_by, approved_on, approved_evidence_hash on Achievement).
- **Compatibility policy**: Must not silently redirect to Snapshot approval (different approval meaning). Legacy approval_status remains deprecated, not an alternative native approval authority.
- **Deprecation**: Documented; eventual removal after migration (B2.5). No breaking change without documented migration behavior.
- **Historical provenance**: Preserved in legacy_* fields when migrated.

## 6. Migration API restrictions

- `discover_legacy_achievements()`: Admin only.
- `migrate_legacy_achievements(dry_run)`: Admin only. Dry-run mode available.
- `rollback_migration(run_id)`: Admin only. Auditable reversal (Reversed state, no deletion).
- Permissions validated at both whitelisted method and service layer.
- Preserve dry-run, audit runs, idempotency, non-destructive reversal.

## 7. Permission enforcement

- Server-side: `frappe.has_permission`, role checks in services, portfolio scoping via `_performance_targets()` (permission-aware `get_list`).
- Commission/Accounts Managers: scoped portfolio read only, not unrestricted DB access.
- Sales Performance User: read-only, performance-only view (no Commission Plan access).
- No UI-only restrictions.

## 8. Report/read APIs exposing Snapshot-derived info

- `target_reconciliation` report: current projection + native submitted + legacy provenance + migration counts (separate measures).
- `performance_measurement_diagnostic`: prospective, labeled as diagnostic.
- All report queries scoped to authorized targets.

## 9. Implementation sequence (B2.4)

| Stage | Scope | Status |
|---|---|---|
| B2.4.1 | Target Reconciliation report | Closed |
| B2.4.2 | API contracts, deprecation, lifecycle permissions | Implementation complete (B2.4.2.1.1–1.12) |
| B2.4.3 | Progress Register event lineage + Snapshot history | Pending |
| B2.4.4 | Workspace + navigation | Pending |
| B2.4.5 | Permission + full consumer regression | Pending |

**B2.4.2.1 implementation complete. See b2_4_2_1_permission_enforcement.md for authorization details.**
PYEOF


---

## Migrated from `b2_4_2_1_permission_enforcement.md`

# B2.4.2.1 — Permission Enforcement

**Status:** Implementation complete. B2.4.2.1.1–1.12 delivered.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)

## 1. Centralized authorization policy

Module: `sales_performance/performance_authorization.py`

### Role sets
- FULL_ROLES: System Manager only
- Sales Performance Manager: scoped to own/team targets (company + Sales Person pairs)
- READ_ROLES: FULL_ROLES + Sales Performance User, Commission Manager, Accounts Manager
- PORTFOLIO_ROLES: Commission Manager, Accounts Manager
- MIGRATION_ROLES: System Manager

### Helpers
| Function | Purpose |
|---|---|
| `user_roles(user)` | Return set of roles for user |
| `is_full(user)` | Full role check |
| `is_portfolio(user)` | Portfolio role check |
| `can_read(user)` | Read eligibility |
| `can_create_snapshot(user)` | Snapshot creation eligibility |
| `can_review_snapshot(user)` | Review eligibility |
| `can_submit_snapshot(user, doc)` | Submission eligibility (incl. segregation of duties) |
| `can_cancel_snapshot(user)` | Cancel eligibility |
| `can_revoke_snapshot(user)` | Revoke eligibility |
| `can_migrate(user)` | Migration eligibility |
| `can_rebuild_projection(user)` | Rebuild eligibility |
| `can_measure(user)` | Measurement eligibility |
| `assert_*` | Raise PermissionError if not eligible |
| `authorized_targets(user, company)` | Return accessible Performance Target names |
| `assert_target_access(user, target, ptype)` | Enforce document-level access |

Deny by default. All helpers raise PermissionError on denial.

## 2. Enforcement at entry points

### Whitelisted methods
| Method | File | Enforcement |
|---|---|---|
| `measure_performance_target` | performance_measurement.py | assert_measure + assert_target_access |
| `rebuild_performance_achievement` | performance_measurement.py | assert_rebuild + assert_target_access |
| `review_achievement` (deprecated) | performance_achievement.py | Legacy APPROVAL_ROLES check + target scope check + deprecation log |
| `refresh_open_gross_profit_targets` | performance_refresh.py | assert_rebuild + authorized_targets + per-target write check |
| `backfill_performance_progress_events` | performance_refresh.py | assert_rebuild + authorized_targets + per-target write check |

### Services
| Service | Function | Enforcement |
|---|---|---|
| performance_achievement_service | rebuild_current_achievement | Trusted system operation (internal callers) |
| performance_achievement_snapshot_service | create_achievement_snapshot | assert_create_snapshot + assert_target_access |
| performance_achievement_snapshot_service | review_snapshot | assert_review_snapshot + assert_target_access + projection validation |
| performance_achievement_snapshot_service | validate_snapshot_for_submission | assert_submit_snapshot + assert_target_access + reviewed evidence hash |
| performance_achievement_snapshot_service | revoke_snapshot | assert_revoke_snapshot + assert_target_access |
| performance_achievement_snapshot_service | create_successor_snapshot | assert_create_snapshot + assert_target_access |
| performance_achievement_migration_service | discover/migrate/rollback | assert_migrate |

## 3. Portfolio scoping

- System Manager: all targets (optionally by company).
- Sales Performance Manager: scoped to (company, Sales Person) pairs from get_visible_scope(). Own Sales Person access across companies; team access is company-specific.
- Sales Performance User: only targets where owner_type="Sales Person" and target_owner = user's sales person.
- Portfolio roles (Commission/Accounts Manager): targets scoped by company User Permission records (respecting apply_to_all_doctypes and applicable_for).
- Unauthorized users: empty list.

### Company User Permission applicability
- Include permissions with apply_to_all_doctypes=True.
- Include permissions where applicable_for is "Performance Target" or empty.
- Exclude permissions applicable only to unrelated DocTypes.
- Deny when no applicable company permission exists.

All report/API queries use `_performance_targets()` (permission-aware `get_list`) and scope aggregations to authorized target IDs.

## 4. Segregation of duties

- `can_submit_snapshot(user, doc)` returns False if `doc.reviewed_by == user`.
- Controller's `before_submit` calls `assert_submit_snapshot` which checks this.
- Enforced server-side, not just UI.

## 5. Legacy compatibility

- `review_achievement()` is deprecated (logged). No silent redirection to Snapshot approval.
- Legacy `approval_status` remains deprecated, not an alternative native approval authority.
- Historical provenance preserved in `legacy_*` fields.

## 6. Migration API restrictions

- `discover_legacy_achievements`, `migrate_legacy_achievements`, `rollback_migration` all call `assert_migrate()` (System Manager only).
- Dry-run, audit runs, idempotency, non-destructive reversal preserved.

## 7. Changed files

- `sales_performance/performance_authorization.py` (new)
- `sales_performance/performance_measurement.py` (auth enforcement)
- `sales_performance/doctype/performance_achievement/performance_achievement.py` (deprecation)
- `sales_performance/performance_achievement_snapshot_service.py` (auth enforcement)
- `sales_performance/performance_achievement_migration_service.py` (auth enforcement)

## 8. Negative authorization tests

Implemented across B2.4.2.1.1–1.12. Covers:
- Role eligibility and segregation of duties (7 tests)
- Portfolio target boundaries (company/Sales Person scoping)
- Company User Permission applicability (apply_to_all_doctypes, applicable_for)
- Snapshot lifecycle scope enforcement (review, submit, successor, revoke, cancel)
- Native cancellation scope enforcement
- Reviewed evidence integrity (hash protection, tampering detection)
- Event-count semantics validation

## 9. Known limitations

- Sales Performance User target access relies on `get_user_sales_person` mapping.
- Portfolio scoping for Commission/Accounts Managers relies on User Permission records.

**B2.4.2.1 implementation complete (B2.4.2.1.1–1.12).**
PYEOF

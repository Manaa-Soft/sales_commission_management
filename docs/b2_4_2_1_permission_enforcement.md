# B2.4.2.1 — Permission Enforcement

**Status:** Implementation complete. Tests pending.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)

## 1. Centralized authorization policy

Module: `sales_performance/performance_authorization.py`

### Role sets
- FULL_ROLES: System Manager, Sales Performance Manager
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
| `review_achievement` (deprecated) | performance_achievement.py | Legacy APPROVAL_ROLES check + deprecation log |
| `refresh_open_gross_profit_targets` | performance_refresh.py | has_permission check (existing) |
| `backfill_performance_progress_events` | performance_refresh.py | has_permission check (existing) |

### Services
| Service | Function | Enforcement |
|---|---|---|
| performance_achievement_service | rebuild_current_achievement | Trusted system operation (internal callers) |
| performance_achievement_snapshot_service | create_achievement_snapshot | assert_create_snapshot + assert_target_access |
| performance_achievement_snapshot_service | review_snapshot | assert_review_snapshot |
| performance_achievement_snapshot_service | validate_snapshot_for_submission | assert_submit_snapshot |
| performance_achievement_snapshot_service | revoke_snapshot | assert_revoke_snapshot |
| performance_achievement_snapshot_service | create_successor_snapshot | assert_create_snapshot |
| performance_achievement_migration_service | discover/migrate/rollback | assert_migrate |

## 3. Portfolio scoping

- Full roles (System Manager, Sales Performance Manager): all targets (optionally by company).
- Sales Performance User: only targets where owner_type="Sales Person" and target_owner = user's sales person.
- Portfolio roles (Commission/Accounts Manager): targets scoped by company.
- Unauthorized users: empty list.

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

To be added in B2.4.2.1 test pass.

## 9. Known limitations

- Portfolio scoping for Commission/Accounts Managers is company-level (not yet refined to individual target portfolios).
- Sales Performance User target access relies on `get_user_sales_person` mapping.
- No role-based integration tests yet (environment constraint for user creation).

**B2.4.2.1 implementation complete. Awaiting review.**
PYEOF
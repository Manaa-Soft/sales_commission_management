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
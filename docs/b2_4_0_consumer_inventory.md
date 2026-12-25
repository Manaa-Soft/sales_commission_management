# B2.4.0 — Consumer Inventory & Integration Contract

**Status:** Discovery only. No consumer implementation changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith, tip 5087ff0)

## 1. Authoritative source separation (mandatory)

| Consumer purpose | Authoritative source |
|---|---|
| Current achievement and attainment | `Performance Achievement` projection (`is_projection=1`, `active_projection_key` set) |
| Approved historical result | Submitted `Performance Achievement Snapshot` (`docstatus=1`) |
| Historical approval provenance | Snapshot `legacy_*` fields (legacy_approval_status, legacy_approved_by, legacy_approved_on, legacy_approved_evidence_hash) |
| Measurement history / lineage | Performance Progress Event ledger (`tabPerformance Target Progress Event`) |
| Migration audit | Performance Achievement Migration Run |
| Current projection identity | `active_projection_key`, `event_set_hash`, `projection_version` on Achievement |

**Rule:** A Draft projection must never be treated as an approved historical result. Legacy `approval_status` on Achievement is deprecated and must not be used as the new Snapshot approval authority.

## 1.1 Three result categories (mandatory distinction)

| Result category | Source | Meaning |
|---|---|---|
| Current measured position | `Performance Achievement` projection | Latest current measurement |
| Native approved historical result | Submitted `Performance Achievement Snapshot` | Approved through the new lifecycle |
| Legacy-approved historical provenance | Snapshot `legacy_*` fields | Previously approved under the legacy lifecycle, **not** newly submitted |

A legacy record that was previously approved must **not** appear as natively approved under the new lifecycle. Reports and APIs must label the third category explicitly, not combine it with submitted Snapshots.

## 2. Consumer inventory

### 2.1 Reports

| Report | Location | Current Achievement/Snapshot usage | Required change (B2.4) |
|---|---|---|---|
| `target_reconciliation` | `sales_performance/report/target_reconciliation/` | Queries Achievement counts by performance_target | Query both Achievement (current) and Snapshot (approved) counts; label which is which |
| `performance_measurement_diagnostic` | `sales_performance/report/performance_measurement_diagnostic/` | Uses `_measure_performance_target` (prospective) | Label as prospective measurement; do not persist |
| Progress Register (if exists) | — | Not yet wired | Add event lineage columns (event_key, calculation_status, reverses_event) |

### 2.2 APIs / whitelisted functions

| Function | Location | Purpose | Required change |
|---|---|---|---|
| `measure_performance_target()` | performance_measurement.py | Read-only diagnostic measurement | Clarify as diagnostic (prospective, not persisted); unchanged |
| `rebuild_performance_achievement()` | performance_measurement.py | Rebuild projection (delegates to service) | Keep; unchanged |
| `review_achievement()` | performance_achievement.py | Legacy approval (deprecated) | Replace with `review_snapshot()` + native submit on Snapshot (B2.4) |
| `rebuild_current_achievement()` | performance_achievement_service.py | New projection entry point | New; used by refresh |
| `create_achievement_snapshot()` | performance_achievement_snapshot_service.py | Capture projection | New; expose via API if needed |
| `review_snapshot()` | performance_achievement_snapshot_service.py | Record review | New |
| `validate_snapshot_for_submission()` | performance_achievement_snapshot_service.py | Submission validation | New |
| `revoke_snapshot()` | performance_achievement_snapshot_service.py | Authorized cancellation | New |
| `create_successor_snapshot()` | performance_achievement_snapshot_service.py | Successor revision | New |
| `migrate_legacy_achievements()` | performance_achievement_migration_service.py | Migration (dry-run/execute) | Keep admin-only |
| `rollback_migration()` | performance_achievement_migration_service.py | Reversal | Keep admin-only |

### 2.3 DocType links / workspace / navigation

| Consumer | Location | Current state | Required change (B2.4) |
|---|---|---|---|
| Performance Achievement sidebar | workspace | Linked from Performance Target | Add Snapshot shortcut |
| Performance Target links | Performance Target form | Achievement link group | Add Snapshot link group |
| Workspace sidebar | sidebar config | Achievement navigation | Add Snapshot navigation |
| Achievement `legacy_achievement` link | (none on Achievement) | N/A | Not added (Snapshot has legacy_achievement) |

### 2.4 Permissions

| Role | Current Achievement access | Required Snapshot access |
|---|---|---|
| System Manager | Full (CRUD, submit, cancel) | Full (CRUD, submit, cancel, revoke, migrate) |
| Sales Performance Manager | Full (CRUD, submit, cancel) | Full (CRUD, submit, cancel, revoke) |
| Sales Performance User | Read only | Read only (no review/submit/cancel) |
| Commission Manager | Read (portfolio) | Read (portfolio) |
| Accounts Manager | Read (portfolio) | Read (portfolio) |

Segregation of duties: reviewer ≠ submitter (enforced in controller).

### 2.5 List views / filters

| DocType | Filter needed |
|---|---|
| Performance Achievement Snapshot | Filter by docstatus (Draft/Submitted/Cancelled), performance_target, migration_status |
| Performance Achievement | Filter by is_projection, active_projection_key (current vs archived) |

## 2.5 Measurement lineage vs. Snapshot lineage

- **Progress Event ledger** establishes measurement evidence: source, reversal, supersession, calculation status. Exposed via Progress Register event-lineage columns.
- **Snapshot** `supersedes_snapshot` and `revision_no` establish approval-record revision lineage. Exposed via Snapshot history.
- Neither is a substitute for the other. Reports must not conflate measurement lineage with approval lineage.

## 3. Consumer separation rules

1. **Reports must query Achievement for current position and Snapshot for approved history.** Never use Achievement.approval_status (deprecated) as the approval authority.
2. **APIs exposing approved results** must read from submitted Snapshots, not Draft projections.
3. **List views** must distinguish current projections (Achievement, is_projection=1) from archived ones (active_projection_key null).
4. **Workspace/navigation** must link to both Achievement (current) and Snapshot (approved history).
5. **Permissions** must preserve read-only Performance Users vs authorized Managers for review/submit/cancel/revoke.

## 3.5 Portfolio-read permissions (precise)

| Role | Access |
|---|---|
| System Manager | Full authorized administration |
| Sales Performance Manager | Performance management and lifecycle actions (review, submit, cancel, revoke) |
| Sales Performance User | Read-only |
| Commission Manager | Scoped portfolio read (document-level + API/report-level, not unrestricted DB reads) |
| Accounts Manager | Scoped portfolio read (document-level + API/report-level, not unrestricted DB reads) |

Commission/Accounts Managers must not receive unrestricted access. Document-level and API/report-level authorization must be enforced server-side, not only hidden UI controls.

## 3.6 Report semantics (target_reconciliation)

Define separate measures (never additive):
- Current projection count (Achievement, is_projection=1, active key set).
- Current measurement status and attainment (from Achievement).
- Native submitted Snapshot count.
- Latest submitted revision (where applicable).
- Legacy-approved provenance count (Snapshots with legacy_achievement set).
- Migration/reversal status where relevant.

Current Achievement amounts must NOT be added to Snapshot amounts — they represent different lifecycle points.

List-view current-projection condition: `is_projection = 1 AND active_projection_key = performance_target`. Archived/inactive records labelled separately.

`performance_measurement_diagnostic`: label as diagnostic/prospective; never present as approved historical evidence.

## 4. Out of scope for B2.4

- Historical migration execution (B2.3, pending).
- Legacy field removal (B2.5).
- Territory/regional scope (B1.8-B1.10).
- Commission engine changes.

## 5. Next steps

B2.4.0 discovery complete. Implementation (B2.4.1+) pending B2.3 closure and B2.4.0 review. No consumer code changes made in this checkpoint.
PYEOF
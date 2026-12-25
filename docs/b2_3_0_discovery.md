# B2.3.0 — Historical Achievement Migration: Discovery & Contract

**Status:** Discovery only. No migration executed. No legacy fields removed.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith, tip b7c7284 + B2.1/B2.2 changes)

## 1. Inventory of legacy Performance Achievements

### 1.1 Counts

| Metric | Value |
|---|---|
| Total Performance Achievement records | 7 |
| Submitted / Approved (approval_status = Approved) | 0 |
| Reviewed (approval_status = Reviewed) | 0 |
| Draft (approval_status = Draft) | 7 |
| Archived (active_projection_key is null/empty) | 1 |
| Active projections (active_projection_key set) | 6 |
| Distinct performance targets | 7 |
| Duplicate (target, as_of_cutoff) groups | 0 |
| Missing measurement_evidence_hash | 0 |
| Missing event_set_hash | 1 (the archived legacy record) |
| Missing knowledge_cutoff | 1 (the archived legacy record) |
| Existing Performance Achievement Snapshots | 6 (all docstatus=1, created during B2.2 testing) |
| Progress Events | 128 |

### 1.2 Records

| Name | Target | approval_status | is_projection | active_projection_key | measurement_status | event_set_hash | Notes |
|---|---|---|---|---|---|---|---|
| PA-2026-0003 | PT-2026-0001 | Draft | 1 | (null) | Complete | (null) | Legacy record from 2026-12-24; pre-B2.1, missing event_set_hash/knowledge_cutoff |
| PA-2026-0004 | PT-2026-0002 | Draft | 1 | PT-2026-0002 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0005 | PT-2026-0003 | Draft | 1 | PT-2026-0003 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0010 | PT-2026-0008 | Draft | 1 | PT-2026-0008 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0011 | PT-2026-0009 | Draft | 1 | PT-2026-0009 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0012 | PT-2026-0010 | Draft | 1 | PT-2026-0010 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0013 | PT-2026-0011 | Draft | 1 | PT-2026-0011 | Complete | EVT-HASH-1 | B2.1 projection |

### 1.3 Legacy approval fields

All 7 records have `approved_by`, `approved_on`, `approved_evidence_hash` = null. None were ever approved under the legacy lifecycle. `review_notes` is null on all.

### 1.4 Existing Snapshots (test artifacts)

6 submitted Snapshots exist (PAS-2026-0001..0002, 0007..0010), all docstatus=1, created during B2.2 testing. These reference PT-2026-0002..0003 and PT-2026-0008..0011. They must not be overwritten by migration (idempotency).

### 1.5 Assessment

In this database there are **no approved legacy Achievements** to migrate. All Performance Achievement records are Draft projections created during B2.1/B2.2 development. The B2.3 migration, when implemented, will find 0 eligible records in this environment. The migration logic is still required for the general case (deployments with approved historical Achievements) and for future data.

## 2. Eligibility policy

### 2.1 Qualifying records

A legacy Performance Achievement qualifies for migration **only if**:
- `approval_status == "Approved"` (legacy approval recorded), AND
- `approved_by` is not null, AND
- `approved_on` is not null, AND
- `measurement_evidence_hash` is not null/empty.

### 2.2 Excluded records

| Record type | Reason | Handling |
|---|---|---|
| Draft (approval_status = Draft) | Never approved; no historical approval to preserve | Excluded from migration; remains as current projection |
| Reviewed only (approval_status = Reviewed) | Review is not approval | Excluded |
| Archived (active_projection_key is null) | Projection replaced; historical record only | Excluded unless explicitly approved for recovery |
| Missing measurement_evidence_hash | Cannot prove what was approved | Excluded; logged as rejected |
| Missing event_set_hash or knowledge_cutoff | Reconstructed evidence incomplete | Excluded or migrated with explicit "incomplete evidence" marker (see §4) |

### 2.3 Incomplete historical evidence

For an approved legacy record that lacks event_set_hash or knowledge_cutoff (pre-B2.1 records), the migration must NOT fabricate these values. Options:
- **Option A (recommended):** Exclude such records from automatic migration; require manual review and a controlled exception path.
- **Option B:** Migrate with null/empty evidence fields and `measurement_status` set to "No Evidence" or "Incomplete", clearly marked as reconstructed with missing provenance.

The migration must never mark reconstructed evidence as Complete/Covered.

## 3. Deterministic migration identity

- Each eligible legacy record maps to **exactly one** Snapshot.
- Idempotency key: `(legacy_achievement_name)` — stored in `legacy_achievement` link on the Snapshot. Re-running migration checks for an existing Snapshot with `legacy_achievement == legacy_name`; if found, skip (do not create duplicate, do not overwrite).
- Migration must not overwrite existing Snapshots (including those created by the normal lifecycle).
- `revision_no` allocation: use `_next_revision(target)` with target-row lock (monotonic, never reused).
- `supersedes_snapshot`: null (migration does not create successor lineage automatically).
- `legacy_achievement`: set to the original Achievement name.

## 4. Evidence provenance

Clearly distinguish:
- **Recorded evidence** (B2.1+ records): event_set_hash, knowledge_cutoff, coverage_run, measurement_evidence_hash all populated from actual Progress Events.
- **Reconstructed evidence** (pre-B2.1 records): some or all of these fields may be null. The migration must preserve nulls as-is, NOT fabricate values. The Snapshot's `measurement_status` should reflect the actual recorded state (Complete/Incomplete/No Evidence) based on what exists, not be upgraded.

Rules:
- Do not manufacture historical event hashes.
- Do not manufacture knowledge cutoffs or coverage evidence.
- If evidence is unavailable, represent it explicitly (null fields + appropriate measurement_status).
- `approved_evidence_hash` captures the legacy record's `measurement_evidence_hash` verbatim (not recomputed).

## 5. Field mapping (legacy Achievement → Snapshot)

| Legacy Achievement field | Snapshot field | Notes |
|---|---|---|
| name | legacy_achievement | Source link |
| performance_target | performance_target | |
| target_version | plan_version | |
| config_hash | config_hash | |
| company | company | |
| owner_type | owner_type | |
| target_owner | target_owner | |
| metric | metric | |
| measurement_basis | measurement_basis | |
| period_from | period_from | |
| period_to | period_to | |
| target_amount | target_value | |
| achieved_amount | achieved_amount | |
| achieved_quantity | achieved_quantity | |
| currency | currency | |
| uom | uom | |
| attainment_raw_pct | attainment_raw_pct | |
| attainment_pct | attainment_pct | |
| measurement_status | measurement_status | Preserved verbatim |
| coverage_status | coverage_status | |
| event_count | active_event_count | |
| complete_event_count | complete_event_count | |
| unresolved_event_count | incomplete_event_count (+ error count if applicable) | |
| as_of_cutoff | effective_cutoff | |
| knowledge_cutoff | knowledge_cutoff | May be null for pre-B2.1 records |
| measurement_evidence_hash | measurement_evidence_hash | Preserved verbatim |
| event_set_hash | event_set_hash | May be null for pre-B2.1 records |
| aggregation_version | aggregation_version | |
| coverage_run | coverage_run | |
| coverage_established_on | coverage_established_on | |
| measurement_diagnostic | measurement_diagnostic | |
| approved_by | approved_by | Preserved |
| approved_on | approved_on | Preserved |
| approved_evidence_hash | approved_evidence_hash | Preserved verbatim |
| review_notes | review_notes | |
| (none) | reviewed_by | Set to approved_by (legacy reviewer ≈ approver) or null |
| (none) | reviewed_on | Set to approved_on |
| (none) | revision_no | Allocated via _next_revision (monotonic) |
| (none) | supersedes_snapshot | null |
| (none) | docstatus | 1 (Submitted) — only if legacy was Approved |

## 6. Rollback and audit design

### 6.1 Dry-run mode

Migration must support a dry-run flag that:
- Computes the full migration report (migrated/skipped/rejected/failed counts).
- Does NOT create any Snapshot records.
- Does NOT modify any Achievement records.
- Logs per-record decisions and reasons.

### 6.2 Migration report

Per-run report containing:
- Run ID, timestamp, operator.
- Counts: total legacy, eligible, migrated, skipped, rejected, failed.
- Per-record entries: legacy name, target, decision (migrated/skipped/rejected/failed), reason, new Snapshot name (if migrated), error (if failed).
- Idempotency: on re-run, already-migrated records are reported as "skipped (already migrated)".

### 6.3 Transaction boundaries

- Each Snapshot creation is its own transaction (commit per record) so a single failure doesn't roll back the entire batch.
- The original legacy Achievement is never modified (no writes to Achievement table).
- Progress Events are never modified.
- If a Snapshot creation fails mid-way, the partial Snapshot must be rolled back (transaction rollback per record).

### 6.4 Rollback

- Since original records are never modified, rollback = delete the migrated Snapshots (by legacy_achievement link) and re-run discovery.
- A `rollback_migration(run_id)` function deletes all Snapshots created by that run (identified by a migration marker) and logs the action.
- Rollback must not delete Snapshots created by the normal lifecycle (only those with legacy_achievement set and a migration run marker).

### 6.5 Audit

- Migration run records stored in a new `Performance Achievement Migration Run` log (or reuse a generic migration log).
- Each migrated Snapshot's `legacy_achievement` link provides traceability.
- Migration is idempotent: re-running produces the same result without duplicates.

## 7. Implementation boundaries (B2.3)

- Do NOT migrate records in B2.3.0 (discovery only).
- Do NOT remove legacy approval fields (approval_status, approved_by, approved_on, approved_evidence_hash, review_notes).
- Do NOT archive original Achievement records.
- Do NOT change reports, APIs, workspaces, or sidebar.
- Do NOT automatically submit migrated Snapshots merely because legacy was approved — migration must explicitly set docstatus=1 only for approved legacy records, preserving the distinction.

## 8. Next checkpoint

B2.3.0 deliverables complete. Awaiting review and authorization to implement B2.3.1 (migration execution) in a separate checkpoint.
PYEOF
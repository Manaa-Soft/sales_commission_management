# B2.4.3.2.1 — Snapshot History Discovery and Contract

**Status:** Discovery only. No production code changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-27

---

## 1. Existing Snapshot Data Model

The `Performance Achievement Snapshot` DocType is already the immutable historical approval record. No new DocTypes or database fields are needed.

### 1.1 Field Inventory (56 data-bearing fields + 8 layout fields = 64 configured definitions)

**Identity / Target fields:**
| Field | Type | Purpose |
|-------|------|---------|
| `performance_achievement` | Link (Performance Achievement) | Source Projection |
| `performance_target` | Link (Performance Target) | Target identity |
| `plan_version` | Link (Performance Plan Version) | Frozen plan version |
| `config_hash` | Data | Frozen configuration identity |
| `company` | Link (Company) | Company scope |
| `owner_type` | Data | Owner type (Sales Person, etc.) |
| `target_owner` | Dynamic Link | Target owner |
| `metric` | Data | Metric name |
| `measurement_basis` | Data | Measurement basis |

**Scope / Period:**
| Field | Type | Purpose |
|-------|------|---------|
| `period_from` | Date | Period start |
| `period_to` | Date | Period end |

**Result / Measurement:**
| Field | Type | Purpose |
|-------|------|---------|
| `target_value` | Float | Target value |
| `achieved_amount` | Float | Achieved amount |
| `achieved_quantity` | Float | Achieved quantity |
| `currency` | Link (Currency) | Currency |
| `uom` | Link (UOM) | Unit of measure |
| `attainment_raw_pct` | Float | Unrounded attainment |
| `attainment_pct` | Percent | Attainment percentage |
| `measurement_status` | Select | No Evidence / Complete / Incomplete |
| `coverage_status` | Select | Covered / Uncovered / Unknown |
| `active_event_count` | Int | Active events in evidence |
| `complete_event_count` | Int | Complete events |
| `incomplete_event_count` | Int | Incomplete events |
| `error_event_count` | Int | Error events |
| `measurement_diagnostic` | Code | Measurement diagnostic |

**Evidence / Cutoffs:**
| Field | Type | Purpose |
|-------|------|---------|
| `effective_cutoff` | Datetime | Effective cutoff (as_of) |
| `knowledge_cutoff` | Datetime | Knowledge cutoff |
| `event_set_hash` | Data | Event population identity |
| `measurement_evidence_hash` | Data | Projection evidence hash |
| `aggregation_version` | Data | Aggregation version |
| `coverage_run` | Link (Performance Measurement Run) | Coverage run |
| `coverage_established_on` | Datetime | Coverage established timestamp |

**Review:**
| Field | Type | Purpose |
|-------|------|---------|
| `reviewed_by` | Link (User) | Reviewer identity |
| `reviewed_on` | Datetime | Review timestamp |
| `reviewed_snapshot_hash` | Data | Reviewed evidence fingerprint |
| `review_notes` | Small Text | Review notes |

**Approval:**
| Field | Type | Purpose |
|-------|------|---------|
| `approved_by` | Link (User) | Approver identity |
| `approved_on` | Datetime | Approval timestamp |
| `approved_evidence_hash` | Data | Approved evidence hash |

**History / Revision:**
| Field | Type | Purpose |
|-------|------|---------|
| `revision_no` | Int | Monotonic revision number |
| `supersedes_snapshot` | Link (Performance Achievement Snapshot) | Previous revision |
| `revision_key` | Data | Composite identity (target:revision) |

**Cancellation:**
| Field | Type | Purpose |
|-------|------|---------|
| `cancellation_reason` | Small Text | Cancellation reason |
| `cancelled_by` | Link (User) | Canceller identity |
| `cancelled_on` | Datetime | Cancellation timestamp |

**Legacy / Migration:**
| Field | Type | Purpose |
|-------|------|---------|
| `legacy_achievement` | Link | Legacy achievement reference |
| `legacy_approval_status` | Data | Legacy approval status |
| `legacy_approved_by` | Link (User) | Legacy approver |
| `legacy_approved_on` | Datetime | Legacy approval timestamp |
| `legacy_approved_evidence_hash` | Data | Legacy evidence hash |
| `migration_status` | Select | Migrated / Reversed |
| `reversed_by` | Link | Reversal reference |
| `reversed_on` | Datetime | Reversal timestamp |
| `reversal_reason` | Small Text | Reversal reason |
| `rollback_run` | Link | Rollback run |
| `migration_run` | Link | Migration run |

### 1.2 Existing Lifecycle

- `validate`: projection link (locking read), immutable evidence, lineage
- `before_submit`: projection link, validate_snapshot_for_submission, populate approval fields
- `on_submit`: populate approved_by, approved_on, approved_evidence_hash (via db_set)
- `before_cancel`: assert_cancel_snapshot + assert_target_access + mandatory reason
- `on_cancel`: record cancelled_by, cancelled_on (via db_set)

### 1.3 Existing Service Functions

| Function | Purpose | Authorization |
|----------|---------|---------------|
| `create_achievement_snapshot(target_name)` | Capture current projection | assert_create_snapshot + assert_target_access |
| `review_snapshot(snapshot_name, review_notes)` | Record authorized review | assert_review_snapshot + assert_target_access + projection validation |
| `validate_snapshot_for_submission(snapshot)` | Verify evidence + freshness | assert_submit_snapshot + assert_target_access + reviewed evidence hash |
| `revoke_snapshot(snapshot_name, reason)` | Authorized cancellation | assert_revoke_snapshot + assert_target_access |
| `create_successor_snapshot(previous_snapshot)` | Create revision | assert_create_snapshot + assert_target_access + lineage validation |

### 1.4 Lineage Relationships

- `supersedes_snapshot` → links to previous submitted Snapshot
- `revision_no` → monotonic revision number (never reused, even after cancellation)
- `revision_key` → composite identity (target:revision)
- `performance_achievement` → link to source Projection
- Cycle detection: walks lineage chain to prevent cycles
- Cross-target lineage prohibited

---

## 2. Proposed Snapshot History Report Specification

### 2.1 Report Columns (29 total: 26 configured Snapshot fields + 3 standard Frappe metadata fields)

*Standard Frappe metadata (not configured DocType fields): `name`, `docstatus`, `creation`.*

| # | Column | Field | Type | Width | Notes |
|---|--------|-------|------|-------|-------|
| 1 | Snapshot ID | `name` | Link | 180 | |
| 2 | Performance Target | `performance_target` | Link | 160 | |
| 3 | Revision No | `revision_no` | Int | 80 | |
| 4 | Revision Key | `revision_key` | Data | 180 | |
| 5 | Supersedes | `supersedes_snapshot` | Link | 180 | |
| 6 | Docstatus | `docstatus` | Select | 90 | Standard Frappe metadata. Draft(0)/Submitted(1)/Cancelled(2) |
| 7 | Reviewer | `reviewed_by` | Link (User) | 140 | |
| 8 | Reviewed On | `reviewed_on` | Datetime | 140 | |
| 9 | Review Notes | `review_notes` | Small Text | 200 | |
| 10 | Approved By | `approved_by` | Link (User) | 140 | |
| 11 | Approved On | `approved_on` | Datetime | 140 | |
| 12 | Cancelled By | `cancelled_by` | Link (User) | 140 | |
| 13 | Cancelled On | `cancelled_on` | Datetime | 140 | |
| 14 | Cancellation Reason | `cancellation_reason` | Small Text | 200 | |
| 15 | Source Projection | `performance_achievement` | Link | 180 | |
| 16 | Plan Version | `plan_version` | Link | 120 | |
| 17 | Event Set Hash | `event_set_hash` | Data | 200 | |
| 18 | Measurement Evidence Hash | `measurement_evidence_hash` | Data | 200 | |
| 19 | Reviewed Snapshot Hash | `reviewed_snapshot_hash` | Data | 200 | |
| 20 | Approved Evidence Hash | `approved_evidence_hash` | Data | 200 | |
| 21 | Achieved Amount | `achieved_amount` | Float | 120 | |
| 22 | Attainment % | `attainment_pct` | Percent | 100 | |
| 23 | Measurement Status | `measurement_status` | Select | 110 | No Evidence / Complete / Incomplete |
| 24 | Coverage Status | `coverage_status` | Select | 110 | Covered / Uncovered / Unknown |
| 25 | Active Events | `active_event_count` | Int | 80 | |
| 26 | Complete Events | `complete_event_count` | Int | 80 | |
| 27 | Incomplete Events | `incomplete_event_count` | Int | 80 | |
| 28 | Error Events | `error_event_count` | Int | 80 | |
| 29 | Created | `creation` | Datetime | 140 | Standard Frappe metadata |

### 2.2 Report Filters

| Filter | Type | Purpose |
|--------|------|---------|
| Company | Link (Company) | Company scope |
| Performance Target | Link (Performance Target) | Target filter |
| Target Owner | Data | Owner filter |
| Status (docstatus) | Select (Draft/Submitted/Cancelled) | Lifecycle filter |
| From Date | Date | Period start |
| To Date | Date | Period end |
| Limit | Int | Page size (default 1000, max 5000) |
| Offset | Int | Pagination offset |

### 2.3 Authorization Requirements

- `assert_read()` at execution start
- `authorized_targets()` scoping — empty scope returns no rows
- User-supplied target filter must not widen scope
- Commission Manager: report=1, read=0 on DocType (same as Progress Register)
- Accounts Manager: report=1, read=0 on DocType (portfolio-scoped, same pattern as Commission Manager). Company scope enforced through `authorized_targets()`.
- Cancelled Snapshots must remain visible to authorized users (audit trail)
- No exposure of review/approval metadata to unauthorized users

### 2.4 Report Role Permission Matrix

| Role | DocType read | DocType report | Report execution | Target scope |
|------|-------------|----------------|------------------|--------------|
| System Manager | Yes | Yes | Yes | All targets |
| Sales Performance Manager | Yes | Yes | Yes | Own/team scoped |
| Sales Performance User | Yes | Yes | Yes | Own targets only |
| Commission Manager | No | Yes | Yes | Portfolio (company) |
| Accounts Manager | No | Yes | Yes | Portfolio (company) |
| Unauthorized | No | No | No | None |

### 2.4 Security Assessment

**Current gaps (same as Progress Register):**
1. Direct SQL requires explicit `authorized_targets()` scoping
2. No automatic Frappe row-level permission filtering on raw SQL
3. Need pagination (no silent truncation)

**Required corrections:**
1. Explicit target authorization using `authorized_targets()`
2. Empty authorized scope returns no records
3. Every returned row restricted to authorized target
4. Pagination with explicit truncation indicator
5. Generic filters (no hardcoded source DocType)

---

## 3. Test Matrix

### 3.1 Snapshot History Tests

| # | Scenario | Expected Result |
|---|----------|-----------------|
| 1 | Draft records show docstatus=0 | Correct |
| 2 | Submitted records show docstatus=1 | Correct |
| 3 | Cancelled records show docstatus=2 | Correct |
| 4 | Multiple revisions retain lineage and ordering | Correct |
| 5 | Historical records visible after successor created | Correct |
| 6 | Reviewer/approver/cancellation provenance displayed | Correct |
| 7 | Unauthorized targets cannot leak through filters | Denied |
| 8 | SPM scope respected | Correct scope |
| 9 | Portfolio scope respected | Correct scope |
| 10 | Pagination has deterministic, non-overlapping pages | Correct |
| 11 | CM/Accounts Manager permissions don't grant ordinary read | Correct |
| 12 | Cancelled Snapshots remain in history | Visible |
| 13 | Successor relationships correctly linked | Correct |

### 3.2 Integration Tests

| # | Scenario | Expected Result |
|---|----------|-----------------|
| 1 | Source → Event → Projection → Snapshot trace | Complete chain |
| 2 | Event_set_hash matches between Projection and Snapshot | Match |
| 3 | Cutoffs preserved through chain | Match |
| 4 | Rebuild does not alter Snapshot history | History unchanged |
| 5 | Large history not silently truncated | Pagination/truncation indicator |
| 6 | Permission-scoped: SPM sees only authorized targets | Correct scope |

---

## 4. Deferred Verification Debt (Carried Forward)

From B2.4.2, these four integration scenarios remain high-priority before production rollout:

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial

B2.4.3 must not weaken the production controls associated with these scenarios.

---

## 5. Accepted Invariants (Baseline Constraints)

1. Progress Events remain the immutable measurement facts.
2. Performance Achievement remains the current event-derived Projection.
3. Performance Achievement Snapshot remains the immutable historical approval record.
4. Frappe native docstatus = 1 remains the sole approval authority.
5. Reviewer and submitter must be different users.
6. Authorization remains target-scoped; Sales Performance Manager is not a full-access role.
7. No alternative API or service may bypass native submission.
8. Supersession replaces evidence; reversal records economic facts.
9. Historical events and Snapshots are never deleted or rewritten.
10. Event-set identity and Projection evidence identity are the anchors for traceability.

---

## 6. Proposed Implementation Sequence

| Checkpoint | Scope | Prerequisite |
|------------|-------|--------------|
| B2.4.3.2.1 | Discovery and contract (this document) | — |
| B2.4.3.2.2 | Report implementation and filters | 2.1 review |
| B2.4.3.2.3 | Authorization and lineage regression tests | 2.2 review |
| B2.4.3.2.4 | UI/pagination and full regression evidence | 2.3 review |

No new DocTypes, database fields, or production service changes during B2.4.3.2.1.
PYEOF
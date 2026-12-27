# B2.4.3.0 — Discovery and Lineage Contract

**Status:** Discovery only. No production code changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-27

---

## 1. Inventory of Existing Lineage Paths

### 1.1 Progress Event Creation

**DocType:** `Performance Target Progress Event` (`performance_target_progress_event.py`)

**Controller:** `PerformanceTargetProgressEvent(Document)`

- `validate()` — immutability guard (new records only), identity validation, reference validation, amount semantics validation
- `before_save()` — immutability guard (rejects non-new saves)
- `on_trash()` — deletion prohibited

**Fields (lineage-relevant):**

| Field | Purpose |
|-------|---------|
| `event_key` | Identity of an immutable event revision |
| `logical_key` | Stable identity of a logical contribution |
| `supersedes_event` | References an earlier event revision being replaced |
| `reverses_event` | References an earlier event being economically reversed |
| `event_type` | Credit / Reversal / Adjustment |
| `calculation_status` | Complete / Incomplete / Error |
| `measurement_run` | Identifies the measurement operation |
| `source_doctype` | Source document type (e.g., Sales Invoice) |
| `source_document` | Source document name |
| `source_row` | Source row identifier |
| `source_revision` | Source revision identity |
| `attribution_reference` | Allocation component identity |
| `company`, `performance_target`, `plan_version`, `config_hash` | Target and policy identity |
| `posting_date` | Event posting date |
| `metric`, `metric_amount`, `credited_amount`, `credited_quantity` | Measurement values |
| `reason_code` | Required for Adjustment events |

**Validation rules:**
- New records only (immutable after creation)
- Reversal events must reference `reverses_event` (same target, same logical key)
- Supersession events must reference `supersedes_event` (same target, same logical key)
- Self-reference prohibited
- Cross-target references prohibited
- Cross-logical-key references prohibited
- Reversal of a Reversal prohibited
- Duplicate reversal prohibited
- Adjustment requires reason code

### 1.2 Event Supersession vs Reversal

| Concept | Field | Semantics | Example |
|---------|-------|-----------|---------|
| **Supersession** | `supersedes_event` | Replaces an earlier evidence revision with a newer one for the same logical contribution. The old event remains in history but is no longer active. | A measurement run produces a corrected credit for the same source line; the new event supersedes the old one. |
| **Reversal** | `reverses_event` | Records an economic reversal (negative contribution) of an earlier event. The original event remains active; the reversal is a separate economic fact. | A sales invoice is cancelled; a Reversal event records the negative credit. |

**Key distinction:** Supersession replaces evidence (the old event is superseded). Reversal records an economic fact (the original event stays, a new negative event is added). These must not be conflated in audit trails or aggregations.

### 1.3 Aggregation Path

**Module:** `performance_ledger.py`

The ledger aggregates Progress Events into measurement summaries:

- Filters by target, period, cutoff
- Groups by logical key
- Computes achieved amounts, quantities, attainment percentages
- Produces `event_set_hash` (deterministic hash over active event population including event identity, event type, calculation status)
- Accounts for effective cutoff and knowledge cutoff
- Returns `active_count`, `complete_count`, `incomplete_count`, `error_count`, `unresolved_count` (incomplete + error), `event_count` (total rows including reversals)

### 1.4 Projection Path

**Module:** `performance_achievement_service.py`

`rebuild_current_achievement(target_name, ...)`:
1. Locks target row
2. Resolves active projection (if any)
3. Calls ledger aggregation
4. Creates or updates Performance Achievement (Projection) with:
   - Identity: target, plan version, company, owner
   - Event-derived amounts: achieved_amount, achieved_quantity, measurement_status
   - Event counts: event_count, active_event_count, complete_event_count, incomplete_event_count, error_event_count, unresolved_event_count
   - Evidence identity: event_set_hash, config_hash, knowledge_cutoff, as_of_cutoff, measurement_evidence_hash, aggregation_version
   - Coverage: coverage_status, coverage_run, coverage_established_on
5. Sets `is_projection=1`, `active_projection_key`
6. Computes `measurement_evidence_hash` via `make_measurement_evidence_hash()`

### 1.5 Snapshot Successor Path

**Module:** `performance_achievement_snapshot_service.py`

`create_successor_snapshot(previous_snapshot_name)`:
1. Validates previous Snapshot is submitted
2. Locks target row for concurrency-safe revision allocation
3. Validates lineage: same target, no self-reference, no cycle (walks lineage chain)
4. Allocates monotonic revision number (`_next_revision`)
5. Creates new Snapshot from current active Projection
6. Sets `supersedes_snapshot = previous_snapshot_name`
7. Copies all evidence fields from Projection

**Existing lineage fields on Snapshot:**
- `revision_no` — monotonic revision number
- `revision_key` — composite identity (target:revision)
- `supersedes_snapshot` — link to previous revision
- `performance_achievement` — link to source Projection
- `performance_target` — link to target

### 1.6 Existing Report

**Module:** `performance_target_progress_register.py`

Current Progress Register Script Report:
- Columns: Event ID, Target, Owner, Event Type, Posting Date, Source Document, Source Row, Item Code, Metric, Amount, Currency, Status, Measurement Run, Reason Code, Company, Owner Type
- Filters: company, performance_target, owner_type, target_owner, source_document, item_code, event_type, calculation_status, from_date, to_date
- SQL: direct query against `tabPerformance Target Progress Event` with `LIMIT 5000`
- **Security gap:** No `authorized_targets()` call; relies on Frappe's built-in permission checks only
- **Completeness gap:** Hard-coded 5000-row limit without truncation indication
- **Source filter:** Configured for Sales Invoice but event model supports generic source DocType

---

## 2. Lineage Contract

### 2.1 Event Identity Layers

| Layer | Field | Stability | Purpose |
|-------|-------|-----------|---------|
| Logical contribution | `logical_key` | Stable across revisions | Identifies what was measured (e.g., "SI-001 line 2") |
| Event revision | `event_key` | Immutable per revision | Identifies a specific measurement event |
| Source evidence | `source_doctype`, `source_document`, `source_row` | Immutable | Traces to ERPNext source |
| Policy identity | `plan_version`, `config_hash` | Frozen at measurement time | Ensures reproducibility |
| Measurement run | `measurement_run` | Per operation | Groups events from one measurement pass |
| Temporal | `posting_date`, `created` | Immutable | When the event was recorded |

### 2.2 Supersession vs Reversal

```
Supersession (evidence replacement):
  Event A (v1) --supersedes_event--> Event B (v2)
  Both events share logical_key and performance_target.
  Event B replaces Event A in active aggregation.
  Event A remains in history (not deleted).

Reversal (economic negation):
  Event A (Credit, +100) --reverses_event--> Event B (Reversal, -100)
  Both events share logical_key and performance_target.
  Both events remain in active aggregation (they cancel out).
  Event B is a separate economic fact, not a replacement.
```

### 2.3 Traceability Chain

```
Source Evidence (Sales Invoice line)
  → Attribution (sales credit allocation)
    → Progress Event (immutable measurement fact)
      → Measurement Run (operation identity)
        → Ledger Aggregation (event_set_hash over active events)
          → Performance Achievement (Projection, current state)
            → Performance Achievement Snapshot (approved historical record)
              → Successor Snapshot (revision lineage)
```

### 2.4 Hash Anchors

| Hash | Scope | Purpose |
|------|-------|---------|
| `event_set_hash` | Active event population | Deterministic hash over event identity, type, calculation status |
| `measurement_evidence_hash` | Projection evidence | Hash over all material measurement/projection fields |
| `reviewed_snapshot_hash` | Reviewed Snapshot | Baseline fingerprint established at review time |
| `approved_evidence_hash` | Approved Snapshot | Evidence hash at approval time |
| `config_hash` | Target configuration | Frozen configuration identity |

### 2.5 Cutoff Anchors

| Cutoff | Purpose |
|--------|---------|
| `effective_cutoff` (as_of_cutoff) | Upper bound for event inclusion in measurement |
| `knowledge_cutoff` | Upper bound for knowledge available at measurement time |

---

## 3. Proposed Progress Register and Snapshot History Specifications

### 3.1 Progress Register — Proposed Columns

| Column | Field | Width | Notes |
|--------|-------|-------|-------|
| Event ID | `name` | 180 | Link to Progress Event |
| Performance Target | `performance_target` | 160 | Link |
| Target Owner | `target_owner` | 140 | |
| Logical Key | `logical_key` | 180 | New column |
| Event Key | `event_key` | 180 | New column |
| Event Type | `event_type` | 90 | Credit/Reversal/Adjustment |
| Supersedes | `supersedes_event` | 160 | Link (new) |
| Reverses | `reverses_event` | 160 | Link (new) |
| Posting Date | `posting_date` | 100 | |
| Source DocType | `source_doctype` | 110 | Hidden |
| Source Document | `source_document` | 150 | Dynamic Link |
| Source Row | `source_row` | 150 | |
| Attribution Ref | `attribution_reference` | 160 | New column |
| Source Revision | `source_revision` | 120 | New column |
| Item Code | `item_code` | 120 | |
| Metric | `metric` | 100 | |
| Metric Amount | `metric_amount` | 120 | |
| Currency/UOM | `currency`/`uom` | 100 | |
| Calculation Status | `calculation_status` | 110 | |
| Measurement Run | `measurement_run` | 170 | Link |
| Reason Code | `reason_code` | 140 | |
| Company | `company` | 120 | |
| Owner Type | `owner_type` | 110 | |
| Plan Version | `plan_version` | 120 | New column |
| Config Hash | `config_hash` | 120 | New column, hidden |
| Logical Key (grouping) | — | — | Group by logical_key for revision chains |

### 3.2 Snapshot History — Proposed Columns

| Column | Field | Width | Notes |
|--------|-------|-------|-------|
| Snapshot ID | `name` | 180 | Link |
| Performance Target | `performance_target` | 160 | Link |
| Revision No | `revision_no` | 80 | |
| Revision Key | `revision_key` | 180 | |
| Supersedes | `supersedes_snapshot` | 180 | Link |
| Docstatus | `docstatus` | 90 | Draft/Submitted/Cancelled |
| Reviewer | `reviewed_by` | 140 | Link (User) |
| Reviewed On | `reviewed_on` | 140 | Datetime |
| Review Notes | `review_notes` | 200 | |
| Approved By | `approved_by` | 140 | Link (User) |
| Approved On | `approved_on` | 140 | Datetime |
| Cancelled By | `cancelled_by` | 140 | Link (User) |
| Cancelled On | `cancelled_on` | 140 | Datetime |
| Cancellation Reason | `cancellation_reason` | 200 | |
| Source Projection | `performance_achievement` | 180 | Link |
| Plan Version | `plan_version` | 120 | |
| Event Set Hash | `event_set_hash` | 200 | |
| Measurement Evidence Hash | `measurement_evidence_hash` | 200 | |
| Reviewed Snapshot Hash | `reviewed_snapshot_hash` | 200 | |
| Approved Evidence Hash | `approved_evidence_hash` | 200 | |
| Achieved Amount | `achieved_amount` | 120 | |
| Attainment % | `attainment_pct` | 100 | |
| Measurement Status | `measurement_status` | 110 | |
| Coverage Status | `coverage_status` | 110 | |
| Active Events | `active_event_count` | 80 | |
| Complete Events | `complete_event_count` | 80 | |
| Incomplete Events | `incomplete_event_count` | 80 | |
| Error Events | `error_event_count` | 80 | |
| Created | `creation` | 140 | |

### 3.3 Security and Completeness Assessment

**Current Progress Register security gaps:**
1. No `authorized_targets()` call — relies on Frappe's built-in permission checks only
2. Hard-coded `LIMIT 5000` without truncation indication
3. Source-document filter hardcoded to Sales Invoice (event model supports generic source DocType)
4. No target-level authorization for Sales Performance Manager scope

**Required corrections before extending:**
1. Add `authorized_targets()` scoping to the report query
2. Add explicit truncation indicator or pagination when results exceed limit
3. Make source-document filter generic (accept any DocType)
4. Verify authorization on every row returned

**Snapshot History security:**
1. Must respect `authorized_targets()` scoping
2. Must not expose Snapshots for targets outside user's scope
3. Cancelled Snapshots must remain visible to authorized users (audit trail)
4. Must not expose review/approval metadata to unauthorized users

---

## 4. Test Matrix

### 4.1 Progress Event Lineage Tests

| # | Scenario | Expected Result |
|---|----------|-----------------|
| 1 | Create Credit event with valid references | Accepted |
| 2 | Create Reversal event referencing valid Credit | Accepted |
| 3 | Create Supersession event referencing valid prior event | Accepted |
| 4 | Reject self-referencing reverses_event | Rejected |
| 5 | Reject self-referencing supersedes_event | Rejected |
| 6 | Reject cross-target reverses_event | Rejected |
| 7 | Reject cross-target supersedes_event | Rejected |
| 8 | Reject cross-logical-key reverses_event | Rejected |
| 9 | Reject cross-logical-key supersedes_event | Rejected |
| 10 | Reject Reversal of a Reversal | Rejected |
| 11 | Reject duplicate reversal | Rejected |
| 12 | Reject Adjustment without reason_code | Rejected |
| 13 | Reject immutable event modification | Rejected |
| 14 | Reject event deletion | Rejected |
| 15 | Historical events retained after projection rebuild | Accepted (events not rewritten) |
| 16 | Active count excludes reversed events | Correct aggregation |

### 4.2 Snapshot History Tests

| # | Scenario | Expected Result |
|---|----------|-----------------|
| 1 | Successor creation from submitted Snapshot | Accepted, monotonic revision |
| 2 | Cycle detection in lineage chain | Rejected |
| 3 | Self-referencing lineage | Rejected |
| 4 | Cross-target successor | Rejected |
| 5 | Cancelled Snapshot remains in history | Visible with docstatus=2 |
| 6 | Superseded Snapshot remains in history | Visible with supersedes link |
| 7 | Authorization: out-of-scope user cannot view | Denied |
| 8 | Revision numbers are monotonic (never reused) | Correct |
| 9 | Native docstatus is authoritative (no competing states) | Correct |

### 4.3 Integration Tests

| # | Scenario | Expected Result |
|---|----------|-----------------|
| 1 | Source → Event → Projection → Snapshot trace | Complete chain verifiable |
| 2 | Event_set_hash matches between Projection and Snapshot | Match |
| 3 | Effective/knowledge cutoffs preserved through chain | Match |
| 4 | Rebuild does not alter event history | Events unchanged |
| 5 | Large history not silently truncated | Pagination or explicit truncation indicator |
| 6 | Permission-scoped: SPM sees only authorized targets | Correct scope |

---

## 5. Deferred Verification Debt (Carried Forward)

From B2.4.2, these four integration scenarios remain high-priority before production rollout:

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial

B2.4.3 must not weaken the production controls associated with these scenarios.

---

## 6. Accepted Invariants (Baseline Constraints)

1. Progress Events remain the immutable measurement facts.
2. Performance Achievement remains the current event-derived Projection.
3. Performance Achievement Snapshot remains the immutable historical approval record.
4. Frappe native docstatus = 1 remains the sole approval authority.
5. Reviewer and submitter must be different users.
6. Authorization remains target-scoped; Sales Performance Manager is not a full-access role.
7. No alternative API or service may bypass native submission.
8. Supersession replaces evidence; reversal records economic facts. These must not be conflated.
9. Historical events and Snapshots are never deleted or rewritten.
10. Event-set identity and Projection evidence identity are the anchors for traceability, not direct foreign keys.

---

## 7. Proposed Implementation Sequence

| Checkpoint | Scope | Prerequisite |
|------------|-------|--------------|
| B2.4.3.0 | Discovery and lineage contract (this document) | — |
| B2.4.3.1 | Progress Event lineage in Progress Register | 3.0 review |
| B2.4.3.2 | Snapshot History report/view | 3.1 review |
| B2.4.3.3 | Integration and regression | 3.2 review |

No new DocTypes, database fields, or production service changes during B2.4.3.0.
PYEOF
# B2.4.4.2 — Dashboard Cards and Charts Implementation Plan

**Status:** Plan only. Not authorized for implementation.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R4 (corrected per reviewer feedback)
**Prerequisite:** B2.4.4.1 formal acceptance (commit `20e6416`) + B2.4.4.2 explicit authorization

---

## 1. Current State Summary

### 1.1 Dashboard Asset Inventory (verified from live system)

**Number Cards: 106 total** (12 relevant to Commission/Performance target domain)

| # | Card Name | Document Type | Currently Attached To | Proposed Owner |
|---|-----------|---------------|----------------------|----------------|
| 1 | Total Earned Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 2 | Total Payable Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 3 | Total Paid Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 4 | Outstanding Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 5 | Total Accrued Commission | Commission Entry | Commission Workspace | Commission (retain) |
| 6 | Total Commission Entries | Commission Entry | Commission Workspace | Commission (retain) |
| 7 | Achieved Targets | Commission Target | Not attached | Commission (retain or retire) |
| 8 | Active Targets | Commission Target | Not attached | Commission (retain or retire) |
| 9 | Average Target Achievement | Commission Target | Not attached | Commission (retain or retire) |
| 10 | Incomplete Target Records | Commission Target | Not attached | Commission (retain or retire) |
| 11 | Targets At Risk | Commission Target | Not attached | Commission (retain or retire) |
| 12 | Targets Not Started | Commission Target | Not attached | Commission (retain or retire) |

**Dashboard Charts: 96 total** (11 relevant to Commission/Performance target domain)

| # | Chart Name | Type | Source | Currently Attached To | Proposed Owner |
|---|-----------|------|--------|----------------------|----------------|
| 1 | Commission Trend | Sum | Commission Entry | Commission Workspace | Commission (retain) |
| 2 | Commission by Beneficiary Type | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 3 | Commission by Status | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 4 | Commission by Sales Person | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 5 | Commission by Sales Partner | Group By | Commission Entry | Commission Workspace | Commission (retain) |
| 6 | Achievement by Sales Partner | Report | Commission Target Variance by Sales Partner | Not attached | Commission (retain or retire) |
| 7 | Achievement by Sales Person | Report | Commission Target Variance by Sales Person | Not attached | Commission (retain or retire) |
| 8 | Target Achievement by Item Group | Report | Commission Target Variance by Item Group | Not attached | Commission (retain or retire) |
| 9 | Target Performance by Commission Plan | Custom | Target Performance by Commission Plan | Not attached | Commission (retain or retire) |
| 10 | Target Status Distribution | Custom | Target Status Distribution | Not attached | Commission (retain or retire) |
| 11 | Target vs Actual by Period | Report | Commission Target Performance | Not attached | Commission (retain or retire) |

### 1.2 Current Workspace Dashboard State

| Workspace | Cards | Charts | Notes |
|-----------|-------|--------|-------|
| Sales Commission Management | 6 | 5 | All 6 cards and 5 charts attached and working |
| Sales Performance | 0 | 0 | No dashboard elements |
| Sales Organization | 0 | 0 | No dashboard elements |
| Sales Credit Governance | 0 | 0 | No dashboard elements |

---

## 2. Scope of B2.4.4.2

### 2.1 Sales Commission Management — Retain existing, decide on unattached

**Attached (retain as-is):** 6 Number Cards + 5 Dashboard Charts (Commission Entry-based)

**Unattached (retain or retire decision required):** 6 Number Cards + 6 Dashboard Charts (Commission Target-based and Commission report-based)

**Restriction:** These assets must NOT be moved to Sales Performance. They are Commission-owned.

### 2.2 Sales Performance — New dashboard (5 cards, 3 charts)

All Performance metrics use the **current authorized measurement projection** (`Performance Achievement`), not historical snapshots (`Performance Achievement Snapshot`). Historical snapshots must not be counted as multiple current achievements.

**Current projection identification rule:**
The projection service (`performance_achievement_service.py`) generates projections with:
- `active_projection_key = target_name` (the Performance Target name, e.g., "PT-2026-0596")
- `projection_version = "proj-v1"` (a service constant, not a target-owned value)
- `is_projection = 1` (boolean flag indicating this is a projection row)

The snapshot service's `_current_projection()` retrieves the most recently modified row for a target with `is_projection = 1`, then checks that `active_projection_key` is populated.

**Dashboard current-projection filter (authoritative rule):**
- `is_projection = 1`
- AND `active_projection_key = <target_name>` (matches the target being counted)
- AND `performance_target = <target being counted>` (ensures the projection belongs to the correct target)
- This is the deterministic key generated by the service. There is no separately defined "current projection version" on the Performance Target; the service uses the constant `proj-v1`.

**Uniqueness assumption:** The projection service reuses an existing projection by looking up `active_projection_key`. If duplicate rows exist (e.g., from a race condition), the most recently modified row is used. The dashboard must apply the same selection rule to avoid counting duplicates.

#### Number Card 1: Active Targets
- **Source:** `Performance Target` DocType
- **Filter:** `status = 'Active'` AND `effective_from <= today` AND (`effective_to` is null OR `effective_to >= today`)
- **Count:** Number of Performance Targets matching the filter
- **Authorization:** Scoped to user's authorized targets (target-scoped access)
- **Note:** Only Active targets. Approved targets are excluded until they become Active (consistent with target lifecycle: Draft → Approved → Active → Superseded → Closed).

#### Number Card 2: Targets Met
- **Source:** `Performance Achievement` DocType (current projection only)
- **Filter:** `attainment_pct >= 100` AND `measurement_status = 'Complete'` AND current projection filter (above)
- **Count:** Number of Performance Achievements matching the filter
- **Treatment of incomplete measurements:** Excluded (measurement_status must be 'Complete')
- **Authorization:** Scoped to user's authorized targets

#### Number Card 3: Average Attainment
- **Source:** `Performance Achievement` DocType (current projection only)
- **Calculation:** Simple average of `attainment_pct` across all current Performance Achievements for Active targets with `measurement_status = 'Complete'`
- **Treatment of targets without evidence:** Excluded from average (not counted as 0%)
- **Treatment of incomplete measurements:** Excluded (measurement_status must be 'Complete')
- **Duplicate projection prevention:** Apply current projection filter to avoid counting historical rows
- **Authorization:** Scoped to user's authorized targets

#### Number Card 4: Pending Reviews
- **Source:** `Performance Achievement Snapshot` DocType
- **Filter:** `docstatus = 0` (Draft) AND `reviewed_by` is null AND `docstatus != 2`
- **Count:** Number of snapshots matching the filter
- **Rationale:** A snapshot is "pending review" when it is in Draft state and has not yet been reviewed (`reviewed_by` is null). Cancelled documents (docstatus=2) are excluded. `cancelled_by` is audit evidence, not an independent lifecycle-state filter.
- **Mutual exclusivity with Pending Approvals:** A snapshot cannot be both pending review and pending approval. Pending review means `reviewed_by` is null; pending approval means `reviewed_by` is set but `approved_by` is null.

**Authority note:** `reviewed_by` records review evidence. `approved_by` records pre-submission approval metadata. Neither constitutes final approval. `docstatus = 1` (native Frappe submission) is the sole approval authority. Pending Review and Pending Approval are workflow queues, not separate approval states.

#### Number Card 5: Pending Approvals
- **Source:** `Performance Achievement Snapshot` DocType
- **Filter:** `docstatus = 0` (Draft) AND `reviewed_by` is not null AND `approved_by` is null AND `docstatus != 2`
- **Count:** Number of snapshots matching the filter
- **Rationale:** A snapshot is "pending approval" when it has been reviewed (`reviewed_by` is set) but not yet approved (`approved_by` is null). Cancelled documents are excluded.

**Lifecycle state transitions:**
- Draft (docstatus=0) + reviewed_by=null → Pending Review
- Draft (docstatus=0) + reviewed_by set + approved_by=null → Pending Approval
- Draft (docstatus=0) + approved_by set → Ready for submission (not a dashboard card)
- Submitted (docstatus=1) → Approved/finalized (not a dashboard card)
- Cancelled (docstatus=2) → Excluded from all cards

#### Dashboard Chart 1: Attainment by Target
- **Source:** `Performance Achievement` DocType (current projection only)
- **Type:** Distribution/histogram of `attainment_pct` values
- **Population:** Active Performance Targets with current projections (current projection filter applied)
- **Aggregation:** Count of targets in each attainment bucket (0-25%, 26-50%, 51-75%, 76-100%, >100%)

#### Dashboard Chart 2: Measurement Status Distribution
- **Source:** `Performance Achievement` DocType (current projection only)
- **Type:** Group By `measurement_status`
- **Population:** Active Performance Targets with current projections (current projection filter applied)
- **Values:** No Evidence, Complete, Incomplete (the three actual Select options)
- **Note:** Reads current projections only. Historical snapshots are not counted. Error-event counts are available via `error_event_count` field but are not a separate measurement_status value.

#### Dashboard Chart 3: Coverage Status
- **Source:** `Performance Achievement` DocType (current projection only)
- **Type:** Group By `coverage_status`
- **Population:** Active Performance Targets with current projections (current projection filter applied)
- **Values:** Covered, Uncovered, Unknown (all three actual Select options)
- **Treatment of Unknown:** Included as a separate category. Not excluded or defaulted.
- **Treatment of targets without current projection:** Excluded from the chart (they have no coverage_status to report).

### 2.3 Sales Organization — New dashboard (4 cards, 2 charts)

#### Number Card 1: Active Positions
- **Source:** `Sales Position` DocType
- **Filter:** `enabled = 1`
- **Count:** Number of enabled Sales Positions

#### Number Card 2: Filled Positions
- **Source:** `Sales Position` DocType + `Sales Position Assignment` DocType
- **Filter:** `enabled = 1` AND has at least one `Sales Position Assignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Count:** Number of enabled positions with an active assignment
- **As-of date:** Today (current date)

#### Number Card 3: Open Positions
- **Source:** `Sales Position` DocType + `Sales Position Assignment` DocType
- **Filter:** `enabled = 1` AND has NO `Sales Position Assignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Count:** Number of enabled positions without an active assignment

#### Number Card 4: Coverage Gaps
- **Source:** `Territory` DocType + `Sales Territory Alignment` DocType
- **Filter:** Count of territories (from `Territory` DocType, including all records — ERPNext Territory has no disabled/enabled field) that have no active `Sales Territory Alignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Population:** All territories in the `Territory` DocType (not just those appearing in alignment records)
- **As-of date:** Today (current date)
- **Note:** The ERPNext Territory model has no disabled/inactive field. All Territory records are included in the population.

#### Dashboard Chart 1: Position Coverage by Territory
- **Source:** `Sales Position` + `Sales Territory Alignment`
- **Type:** Distribution of positions across territories
- **Population:** Enabled positions with active territory alignments

#### Dashboard Chart 2: Assignment Status
- **Source:** `Sales Position` + `Sales Position Assignment`
- **Type:** Group By filled/open status
- **Population:** Enabled positions

### 2.4 Sales Credit Governance — New dashboard (4 cards, 3 charts)

#### Number Card 1: Total Sales Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** `docstatus = 1` (Submitted) AND `event_type = 'Credit'` (not Reversal)
- **Calculation:** Sum of `credited_amount` — **single currency only**. The card must filter to a single currency. Default: company currency resolved from the user's default company settings. If an event has no currency (`currency` is null), it is excluded from the sum.
- **Reversal treatment:** Reversal events (`event_type = 'Reversal'` or `reverses_event` is not null) are excluded from positive totals. `cumulative_reversed_amount` is tracked separately.
- **Split credits:** Each credit event is counted individually. Split percentages are already reflected in `credited_amount`.
- **Roll-ups:** Roll-up events (credit_type = 'Team Roll-up', 'Management Roll-up', 'Partner Overlay') are counted as separate events. Do not double-count by also counting their source events.
- **Attribution classification (redefined):** The `credit_pool` field has values `PRIMARY_SELLER`, `TEAM_ROLLUP`, `PARTNER_OVERLAY`. These are credit categories, NOT attribution status. Attribution is defined as recipient-populated vs recipient-empty:
  - **Recipient-populated:** Credit events where `recipient_id` is not null (has a recipient value)
  - **Recipient-empty:** Credit events where `recipient_id` is null (no recipient assigned)
  - This is a presence/absence rule on a Data field, not a validity check. A populated value is not verified as a valid recipient.

#### Number Card 2: Attributed Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** Same as Total Sales Credit, plus `recipient_id` is not null
- **Calculation:** Sum of `credited_amount` for recipient-populated credits only
- **Currency:** Single currency (same as Total Sales Credit)

#### Number Card 3: Unattributed Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** Same as Total Sales Credit, plus `recipient_id` is null
- **Calculation:** Sum of `credited_amount` for recipient-empty credits only
- **Currency:** Single currency (same as Total Sales Credit)

#### Number Card 4: GL Reconciliation Status
- **Source:** `GL Component Reconciliation` report (existing report in Sales Credit Governance module)
- **Clarification:** This metric does NOT reconcile Sales Credit Event records. It reconciles commission liability GL balances against commission accrual, settlement, and payout components (as defined by the existing `GL Component Reconciliation` report).
- **Ownership:** Sales Credit Governance module (the report already exists there)
- **Calculation:** Count of distinct accounts where at least one applicable component reconciliation for that account is mismatched (GL balance does not match the sum of commission components). An account is counted once, not per row.
- **Filters:** By company and reporting date (as-of date)
- **Rationale for placement:** The `GL Component Reconciliation` report is already in the Sales Credit Governance module. The card surfaces its summary count. It is NOT a sales-credit reconciliation.

#### Dashboard Chart 1: Credit by Source
- **Source:** `Sales Credit Event` DocType
- **Type:** Group By `source_doctype` or `credit_type`
- **Population:** Submitted, non-reversal credit events
- **Currency:** Single currency

#### Dashboard Chart 2: Attribution Coverage
- **Source:** `Sales Credit Event` DocType
- **Type:** Recipient-populated vs recipient-empty credit amounts
- **Population:** Submitted, non-reversal credit events
- **Currency:** Single currency
- **Classification:** Recipient-populated = recipient_id is not null; Recipient-empty = recipient_id is null

#### Dashboard Chart 3: GL Reconciliation Status
- **Source:** `GL Component Reconciliation` report
- **Type:** Reconciled vs unreconciled counts
- **Population:** Commission liability GL balances vs commission components

---

## 3. Implementation Approach

### 3.1 Sales Commission Management
- Retain existing 6 cards and 5 charts (no changes)
- For 12 unattached assets: evaluate each against current business need
- Attach needed assets to Commission Workspace; mark unneeded for retirement
- Do NOT move any asset to Performance Workspace

### 3.2 Sales Performance
- Create 5 new Number Cards (Performance Target-based, definitions above)
- Create 3 new Dashboard Charts (Performance Target-based, definitions above)
- Attach all 8 to Sales Performance Workspace
- Create Performance Dashboard definition (deferred from B2.4.4.1 Option A)
- Add Dashboard link to Performance Sidebar

### 3.3 Sales Organization
- Create 4 new Number Cards (Sales Position-based, definitions above)
- Create 2 new Dashboard Charts (Sales Position-based, definitions above)
- Attach all 6 to Sales Organization Workspace

### 3.4 Sales Credit Governance
- Create 4 new Number Cards (3 Sales Credit Event-based + 1 GL Reconciliation-based, definitions above)
- Create 3 new Dashboard Charts (2 Sales Credit Event-based + 1 GL Reconciliation-based, definitions above)
- Attach all 7 to Sales Credit Governance Workspace

---

## 4. Implementation Boundaries

1. No DocType permission changes.
2. No role changes.
3. No database record changes (except Number Card and Dashboard Chart creation).
4. No ERPNext/Frappe core edits.
5. No business logic changes.
6. Cards and charts must use the correct bounded context data sources.
7. Commission-owned assets must not be moved to Performance.
8. Performance cards/charts must use Performance measurement model, not Commission Target.
9. Currency normalization must be explicit (single currency filter or verified normalization).
10. Reversal events must be excluded from positive credit totals.
11. Current projection filter must be applied to all Performance Achievement-based metrics.
12. Cancelled snapshots must be excluded from all snapshot-based metrics.
13. Attribution is defined as recipient-populated vs recipient-empty (presence rule, not validity check).

---

## 5. Deferred Verification Debt (carried forward)

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification

---

## 6. Prerequisites for Implementation

- B2.4.4.1 formal acceptance (commit `20e6416`) — MET
- B2.4.4.2 explicit authorization — PENDING
- Review of this plan before implementation

**Status:** Plan only. Not authorized for implementation. No files modified.

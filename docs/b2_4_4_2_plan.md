# B2.4.4.2 — Dashboard Cards and Charts Implementation Plan

**Status:** Plan only. Not authorized for implementation.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R6 (corrected per reviewer feedback)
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

All Performance metrics use the **current authorized measurement projection**, not historical snapshots (`Performance Achievement Snapshot`). Historical snapshots must not be counted as multiple current achievements.

**Authorization scope (applies to ALL Performance dashboard elements):**
All Performance dashboard aggregations must be restricted to the current user's authorized Performance Targets before any calculation. This uses the existing `performance_authorization.authorized_targets()` function. The authorized target set must be resolved first; if empty, all cards and charts return zero/no data (fail closed). Do not create new roles, permissions, or a second authorization mechanism.

**Current projection identification rule (MUST match `_current_projection()` in `performance_achievement_snapshot_service.py` exactly):**

The authoritative service function `_current_projection(target_name)` performs:
1. Filter `Performance Achievement` where `performance_target = target_name`
2. Filter `is_projection = 1`
3. Order by `modified desc`
4. Retrieve one row (`limit_page_length=1`)
5. Check that `active_projection_key` is populated (not null/empty)

**The dashboard MUST use this exact same selection logic.** Do not add `active_projection_key = target_name` equality, `projection_version` filter, or any other condition not present in the service.

**Uniqueness assumption:** The service reuses an existing projection by looking up `active_projection_key`. If duplicate rows exist, the most recently modified row is selected. The dashboard must apply the same selection to avoid counting duplicates.

**One selected projection per target:** The dashboard counts one row per target.

#### Number Card 1: Active Targets
- **Source:** `Performance Target` DocType
- **Filter:** `status = 'Active'` AND `effective_from <= today` AND (`effective_to` is null OR `effective_to >= today`)
- **Authorization:** Restricted to authorized Performance Targets (via `authorized_targets()`)
- **Count:** Number of authorized Performance Targets matching the filter
- **Note:** Only Active targets. Approved targets are excluded until they become Active.

#### Number Card 2: Targets Met
- **Source:** `Performance Achievement` DocType (current projection only, per rule above)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Filter:** `attainment_pct >= 100` AND `measurement_status = 'Complete'` AND current projection filter
- **Count:** Number of authorized Performance Achievements matching the filter
- **Treatment of incomplete measurements:** Excluded

#### Number Card 3: Average Attainment
- **Source:** `Performance Achievement` DocType (current projection only, per rule above)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Calculation:** Simple average of `attainment_pct` across all current Performance Achievements for authorized Active targets with `measurement_status = 'Complete'`
- **Treatment of targets without evidence:** Excluded from average (not counted as 0%)
- **Treatment of incomplete measurements:** Excluded
- **Duplicate projection prevention:** Apply current projection filter (one row per target)

#### Number Card 4: Pending Reviews
- **Source:** `Performance Achievement Snapshot` DocType
- **Authorization:** Restricted to authorized Performance Targets (via `performance_target` field on the snapshot)
- **Filter:** `docstatus = 0` (Draft) AND `reviewed_by` is null AND `docstatus != 2`
- **Count:** Number of snapshots for authorized targets matching the filter
- **Rationale:** A snapshot is "pending review" when it is in Draft state and has not yet been reviewed. Cancelled documents (docstatus=2) are excluded by the `docstatus = 0` filter.
- **Mutual exclusivity with Pending Approvals:** A snapshot cannot be both pending review and pending approval.
- **Workflow queue, not approval state:** This card represents a workflow queue. It does not imply that `approved_by` alone constitutes final approval. Native Frappe submission (docstatus=1) is the sole approval authority.
- **Authority note:** `reviewed_by` records review evidence. `approved_by` records pre-submission approval metadata. Neither constitutes final approval.

#### Number Card 5: Pending Approvals
- **Source:** `Performance Achievement Snapshot` DocType
- **Authorization:** Restricted to authorized Performance Targets (via `performance_target` field on the snapshot)
- **Filter:** `docstatus = 0` (Draft) AND `reviewed_by` is not null AND `approved_by` is null AND `docstatus != 2`
- **Count:** Number of snapshots for authorized targets matching the filter
- **Rationale:** A snapshot is "pending approval" when it has been reviewed (`reviewed_by` is set) but not yet approved (`approved_by` is null). Cancelled documents are excluded.

**Lifecycle state transitions:**
- Draft (docstatus=0) + reviewed_by=null → Pending Review
- Draft (docstatus=0) + reviewed_by set + approved_by=null → Pending Approval
- Draft (docstatus=0) + approved_by set → Ready for submission (not a dashboard card)
- Submitted (docstatus=1) → Approved/finalized (not a dashboard card)
- Cancelled (docstatus=2) → Excluded from all cards

#### Dashboard Chart 1: Attainment by Target
- **Source:** `Performance Achievement` DocType (current projection only)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Type:** Distribution/histogram of `attainment_pct` values
- **Population:** Authorized Active Performance Targets with current projections
- **Aggregation:** Count of targets in each attainment bucket (0-25%, 26-50%, 51-75%, 76-100%, >100%)

#### Dashboard Chart 2: Measurement Status Distribution
- **Source:** `Performance Achievement` DocType (current projection only)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Type:** Group By `measurement_status`
- **Population:** Authorized Active Performance Targets with current projections
- **Values:** No Evidence, Complete, Incomplete (the three actual Select options)
- **Note:** Reads current projections only. Historical snapshots are not counted.

#### Dashboard Chart 3: Coverage Status
- **Source:** `Performance Achievement` DocType (current projection only)
- **Authorization:** Restricted to authorized Performance Targets before calculation
- **Type:** Group By `coverage_status`
- **Population:** Authorized Active Performance Targets with current projections
- **Values:** Covered, Uncovered, Unknown (all three actual Select options)
- **Treatment of Unknown:** Included as a separate category. Not excluded or defaulted.
- **Treatment of targets without current projection:** Excluded from the chart.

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
- **Filter:** Count of territories (from `Territory` DocType) that have no active `Sales Territory Alignment` where `valid_from <= today` AND (`valid_to` is null OR `valid_to >= today`)
- **Population:** All territories in the `Territory` DocType. The ERPNext Territory model has no disabled/enabled field, so all Territory records are included.
- **As-of date:** Today (current date)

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
- **Calculation:** Sum of `credited_amount` — **single currency only**.
- **Currency resolution:** The card filters to the company selected in the dashboard's data scope. The company currency is resolved from that company's `default_currency` field (Company.default_currency). If no company is selected, resolve the system default company from `Global Defaults.default_company` (NOT from `get_default_company()` which checks user preferences first), then read that company's `default_currency`. If no global default company is configured, require company selection or show no aggregate. Never fall back to a different currency or silently combine currencies.
- **Reversal treatment:** Reversal events (`event_type = 'Reversal'` or `reverses_event` is not null) are excluded from positive totals. `cumulative_reversed_amount` is tracked separately.
- **Split credits:** Each credit event is counted individually. Split percentages are already reflected in `credited_amount`.
- **Roll-ups:** Roll-up events (credit_type = 'Team Roll-up', 'Management Roll-up', 'Partner Overlay') are counted as separate events. Do not double-count by also counting their source events.

#### Number Card 2: Recipient-Populated Credit
- **Source:** `Sales Credit Event` DocType
- **Filter:** Same as Total Sales Credit, plus `recipient_id` is not null
- **Calculation:** Sum of `credited_amount` for recipient-populated credits only
- **Currency:** Single currency (same as Total Sales Credit)
- **Definition:** "Recipient-populated" means the `recipient_id` Data field contains a value. This is a presence test, not a validity check.

#### Number Card 3: Recipient-Empty Credit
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
14. All Performance dashboard elements must be restricted to authorized Performance Targets via `authorized_targets()`. Fail closed when the authorized set is empty.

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

# B2.4.4.2 — Dashboard Cards and Charts Implementation Plan

**Status:** Plan only. Not authorized for implementation.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R1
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

**Attached (retain as-is):**
- 6 Number Cards: Total Earned Commission, Total Payable Commission, Total Paid Commission, Outstanding Commission, Total Accrued Commission, Total Commission Entries
- 5 Dashboard Charts: Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner

**Unattached (retain or retire decision required):**
- 6 Number Cards: Achieved Targets, Active Targets, Average Target Achievement, Incomplete Target Records, Targets At Risk, Targets Not Started (all Commission Target-based)
- 6 Dashboard Charts: Achievement by Sales Partner, Achievement by Sales Person, Target Achievement by Item Group, Target Performance by Commission Plan, Target Status Distribution, Target vs Actual by Period (all Commission report/custom-based)

**Decision needed:** For each of the 12 unattached assets, determine whether the metric is still needed. If needed, attach to Commission Workspace. If not, mark for retirement (do not delete without explicit authorization).

**Restriction:** These assets must NOT be moved to Sales Performance. They are Commission-owned (Commission Target document_type / Commission report sources).

### 2.2 Sales Performance — New dashboard (5 cards, 3 charts)

**Number Cards (5) — new or existing Performance-based:**
1. Active Targets — count of Performance Targets with active status
2. Targets Met — count of Performance Targets where attainment >= 100%
3. Average Attainment — average attainment_pct across Performance Targets
4. Pending Reviews — count of Performance Achievement Snapshots in Draft/Under Review
5. Pending Approvals — count of Performance Achievement Snapshots pending approval

**Dashboard Charts (3) — new or existing Performance-based:**
1. Attainment by Target — distribution of attainment_pct across Performance Targets
2. Measurement Status Distribution — count of Performance Targets by measurement_status
3. Coverage Status — count of Performance Targets by coverage_status

**Note:** These cards and charts must use the Performance measurement model (Performance Target, Performance Achievement, Performance Achievement Snapshot), NOT the legacy Commission Target model.

### 2.3 Sales Organization — New dashboard (4 cards, 2 charts)

**Number Cards (4):**
1. Active Positions — count of Sales Positions with active status
2. Filled Positions — count of Sales Positions with an active assignment
3. Open Positions — count of Sales Positions without an active assignment
4. Coverage Gaps — count of Sales Territories without alignment

**Dashboard Charts (2):**
1. Position Coverage by Territory — distribution of positions across territories
2. Assignment Status — count of positions by assignment status

### 2.4 Sales Credit Governance — New dashboard (4 cards, 3 charts)

**Number Cards (4):**
1. Total Sales Credit — sum of Sales Credit Event amounts
2. Attributed Credit — sum of attributed Sales Credit
3. Unattributed Credit — sum of unattributed Sales Credit
4. GL Reconciliation Status — count of unreconciled GL entries

**Dashboard Charts (3):**
1. Credit by Source — distribution of Sales Credit by source
2. Attribution Coverage — attributed vs unattributed credit
3. GL Reconciliation Status — reconciled vs unreconciled entries

---

## 3. Implementation Approach

### 3.1 Sales Commission Management
- Retain existing 6 cards and 5 charts (no changes)
- For 12 unattached assets: evaluate each against current business need
- Attach needed assets to Commission Workspace; mark unneeded for retirement
- Do NOT move any asset to Performance Workspace

### 3.2 Sales Performance
- Create 5 new Number Cards (Performance Target-based)
- Create 3 new Dashboard Charts (Performance Target-based)
- Attach all 8 to Sales Performance Workspace
- Create Performance Dashboard definition (deferred from B2.4.4.1 Option A)
- Add Dashboard link to Performance Sidebar

### 3.3 Sales Organization
- Create 4 new Number Cards (Sales Position-based)
- Create 2 new Dashboard Charts (Sales Position-based)
- Attach all 6 to Sales Organization Workspace

### 3.4 Sales Credit Governance
- Create 4 new Number Cards (Sales Credit Event-based)
- Create 3 new Dashboard Charts (Sales Credit Event-based)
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
PYEOF
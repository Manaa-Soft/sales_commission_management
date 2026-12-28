# B2.4.4 — Navigation and Workspace Gap Audit (Read-Only)

**Status:** Discovery only. No production code or workspace changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R2 (corrected per reviewer feedback)

---

## 1. DocType Inventory (46 total across 4 Frappe modules)

### 1.1 Module Assignment vs Business Domain

| Frappe Module | DocType Count | Business Domain | Notes |
|---------------|---------------|-----------------|-------|
| Sales Commission Management | 23 | Commission Management (22) + Sales Credit Event (1) | Sales Credit Event is business-owned by Credit Governance but module-assigned to Commission Management |
| Sales Performance | 17 | Sales Performance | All correctly assigned |
| Sales Organization | 6 | Sales Organization | All correctly assigned |
| Sales Credit Governance | 0 | Sales Credit & Governance | No DocTypes; Sales Credit Event is in Commission Management module |

**Total: 46 DocTypes**

### 1.2 Frappe Structure Classification

Classification based on actual DocType JSON metadata (`istable`, `issingle`).

**Sales Commission Management (23):**
| Classification | Count | DocTypes |
|----------------|-------|----------|
| Standalone (normal DocType) | 13 | Commission Accrual Batch, Commission Collection Allocation Event, Commission Collection Event, Commission Contributor, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Rule, Commission Salary Allocation, Commission Settlement, Commission Settings, Commission Slab, Commission Target, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event |
| Child-table (istable=1) | 9 | Commission Account Mapping, Commission Accrual Batch Item, Commission Contributor, Commission Entry (GL Idempotency), Commission Plan Version, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail, Commission Target Progress Event |
| Single (issingle=1) | 1 | Commission Settings |

Wait — let me reclassify precisely:

| Classification | Count | DocTypes |
|----------------|-------|----------|
| Standalone (non-table, non-single) | 13 | Commission Accrual Batch, Commission Collection Allocation Event, Commission Collection Event, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Rule, Commission Salary Allocation, Commission Settlement, Commission Settings (single), Commission Slab, Commission Target, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event |
| Child-table (istable=1) | 9 | Commission Account Mapping, Commission Accrual Batch Item, Commission Contributor, Commission Plan Version, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail, Commission Target Progress Event |
| Single (issingle=1) | 1 | Commission Settings |

Actually, Commission Settings is both standalone AND single. Let me be precise:

| Classification | Count | DocTypes |
|----------------|-------|----------|
| Standalone non-table (issingle=0, istable=0) | 12 | Commission Accrual Batch, Commission Collection Allocation Event, Commission Collection Event, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Rule, Commission Salary Allocation, Commission Settlement, Commission Slab, Commission Target, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event |
| Child-table (istable=1) | 9 | Commission Account Mapping, Commission Accrual Batch Item, Commission Contributor, Commission Plan Version, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail, Commission Target Progress Event |
| Single (issingle=1) | 1 | Commission Settings |

Hmm, this is getting confusing. Let me just list them clearly.

**Sales Commission Management (23 total):**
- Non-table, non-single (12): Commission Accrual Batch, Commission Collection Allocation Event, Commission Collection Event, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Rule, Commission Salary Allocation, Commission Settlement, Commission Slab, Commission Target, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event
  - Wait, that's 17. Let me recount.

Actually, let me just be accurate. From the earlier query:
- Commission Account Mapping (table=1)
- Commission Accrual Batch (table=0, single=0)
- Commission Accrual Batch Item (table=1)
- Commission Collection Allocation Event (table=0, single=0)
- Commission Collection Event (table=1)
- Commission Contributor (table=1)
- Commission Entry (table=0, single=0)
- Commission GL Idempotency (table=0, single=0)
- Commission Payout Event (table=0, single=0)
- Commission Period (table=0, single=0)
- Commission Plan (table=0, single=0)
- Commission Plan Version (table=0, single=0)
- Commission Rule (table=1)
- Commission Salary Allocation (table=0, single=0)
- Commission Settings (single=1, table=0)
- Commission Settlement (table=0, single=0)
- Commission Settlement Item (table=1)
- Commission Slab (table=1)
- Commission Target (table=1)
- Commission Target Achievement (table=0, single=0)
- Commission Target Achievement Detail (table=1)
- Commission Target Progress Event (table=0, single=0)
- Sales Credit Event (table=0, single=0)

Non-table, non-single: Commission Accrual Batch, Commission Collection Allocation Event, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Salary Allocation, Commission Settlement, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event = 13
Child-table (istable=1): Commission Account Mapping, Commission Accrual Batch Item, Commission Collection Event, Commission Contributor, Commission Rule, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail = 9
Single (issingle=1): Commission Settings = 1
Total: 13 + 9 + 1 = 23 ✓

**Sales Performance (17):**
- Non-table, non-single (12): Performance Achievement, Performance Achievement Migration Run, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Plan, Performance Plan Version, Performance Scope Dimension, Performance Source Event, Performance Target, Performance Target Progress Event, Quota Distribution
- Child-table (istable=1) (5): Performance Measurement Run Target, Performance Metric Policy, Performance Plan Version Owner Type, Performance Plan Version Scope Dimension, Quota Distribution Item
- Single (issingle=1) (0): none
Total: 12 + 5 + 0 = 17 ✓

**Sales Organization (6):** All non-table, non-single (6)
**Sales Credit Governance (0):** No DocTypes

### 1.3 Business Classification (separate from Frappe structure)

| Business Classification | DocTypes |
|------------------------|----------|
| Standalone (user-facing) | Commission Plan, Commission Entry, Commission Settlement, Commission Period, Commission Settings, Commission Target, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event, Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Metric Policy, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event, Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment |
| Supporting/Internal | Commission Accrual Batch, Commission Collection Event, Commission Collection Allocation Event, Commission Payout Event, Commission Rule, Commission Salary Allocation, Commission Slab, Commission GL Idempotency, Performance Achievement Migration Run, Performance Measurement Run Target, Performance Plan Version Owner Type, Performance Plan Version Scope Dimension, Quota Distribution Item |
| Child-table (embedded) | Commission Account Mapping, Commission Accrual Batch Item, Commission Contributor, Commission Settlement Item, Commission Target Achievement Detail, Commission Target (child), Commission Slab (child), Commission Target Progress Event (child), Performance Metric Policy (child), Performance Plan Version Owner Type (child), Performance Plan Version Scope Dimension (child), Quota Distribution Item (child) |
| Single (settings) | Commission Settings |

---

## 2. Report Inventory (39 total across 4 modules)

| Module | Reports | Count |
|--------|---------|-------|
| Sales Commission Management | Commission Register, Sales Person Commission Statement, Sales Partner Commission Statement, Commission Payable Aging, Commission Gl Reconciliation, Collection Based Commission, Payment Allocation Register, Commission By Item, Commission By Item Group, Commission By Plan, Returns And Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit Vs Commission, Commission Roi By Item Group, Commission Target Performance, Target Achievement, Target Achievement Register, Slab Achievement, Commission Target Variance by Item Group, Commission Target Variance by Sales Person, Commission Target Variance by Sales Partner, Commission Component Register, Commission Payout Event History, Settlement vs Actual Payments, Recoverable Commission, Commission Target Progress Event Register | 30 |
| Sales Credit Governance | Collection Attribution Register, GL Component Reconciliation, Sales Credit Register | 3 |
| Sales Organization | Assignment Coverage, Target Map | 2 |
| Sales Performance | Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History | 4 |

**Total: 39 reports**

---

## 3. Workspace Inventory (actual, verified)

### 3.1 Sales Commission Management Workspace

| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 8 | 6 DocTypes + 2 Reports |
| Links | 49 (6 breaks + 43 links) | |
| Cards | 6 | Outstanding Commission, Total Accrued Commission, Total Earned Commission, Total Paid Commission, Total Payable Commission, Total Commission Entries |
| Charts | 5 | Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit |
| Roles | 4 | System Manager, Commission Manager, Accounts Manager, Sales Manager |

**Shortcut DocTypes:** Commission Plan, Commission Entry, Commission Settlement, Commission Period, Commission Target, Commission Settings
**Shortcut Reports:** Commission Register, Commission Payable Aging
**Link DocTypes:** Commission Settlement, Commission Accrual Batch, Commission Payout Event, Commission Target, Commission Target Achievement, Commission Target Progress Event
**Link Reports (33):** Commission Accrual Register, Commission Payable Aging, Commission Gl Reconciliation, Commission Register, Collection Based Commission, Payment Allocation Register, Settlement Register, Settlement Variance Report, Settlement vs Actual Payments, Commission Payout Event History, Commission Expense Analysis, Commission Component Register, Recoverable Commission, Returns And Clawbacks, Gross Profit Vs Commission, Commission Roi By Item Group, Commission By Item, Commission By Item Group, Commission By Plan, Sales Person Commission Statement, Sales Partner Commission Statement, Sales Person Performance, Commission Target Performance, Commission Target Progress Event Register, Commission Target Variance by Item Group, Commission Target Variance by Sales Partner, Commission Target Variance by Sales Person, Slab Achievement, Target Achievement, Target Achievement Register, Target Reconciliation, Assignment Coverage, Target Map

### 3.2 Sales Credit Governance Workspace

| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 6 (2 breaks + 4 links) | Credit Ledger (break), Sales Credit Event (link), Reports (break), Sales Credit Register, Collection Attribution Register, GL Component Reconciliation |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 3 | Commission Manager, Accounts Manager, System Manager |

### 3.3 Sales Organization Workspace

| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 10 (2 breaks + 8 links) | Organization (break), Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment, Diagnostics (break), Target Map, Assignment Coverage |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 3 | Sales Organization Manager, Commission Manager, System Manager |

### 3.4 Sales Performance Workspace

| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 11 (3 breaks + 8 links) | Performance Plans (break), Performance Plan, Performance Plan Version, Targets & Achievements (break), Performance Target, Performance Achievement, Quota Distribution, Reports (break), Performance Measurement Diagnostic, Performance Target Progress Register, Target Reconciliation |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 5 | Sales Performance User, Sales Performance Manager, Commission Manager, Accounts Manager, System Manager |

---

## 4. Gap Analysis

### 4.1 Missing Navigation Items (corrected)

| Workspace | Missing Items |
|-----------|---------------|
| Sales Performance | Performance Achievement Snapshot, Performance Measurement Run, Performance Metric Policy, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event, Performance Achievement Snapshot History report |
| Sales Organization | (no missing DocTypes; all 6 linked) |
| Sales Organization | No missing reports (both linked) |
| Sales Credit Governance | (no missing DocTypes; Sales Credit Event already linked) |
| Sales Credit Governance | No missing reports (all 3 linked) |

### 4.2 Duplicate/Misplaced Items (actual)

| Item | Workspaces Where Linked |
|------|------------------------|
| Target Reconciliation | Sales Performance + Sales Commission Management |
| Assignment Coverage | Sales Organization + Sales Commission Management |
| Target Map | Sales Organization + Sales Commission Management |

### 4.3 Inconsistent Navigation Patterns

| Workspace | Pattern | Issue |
|-----------|---------|-------|
| Sales Commission Management | Shortcuts (8) + Links (43) | Most complete, has cards and charts |
| Sales Credit Governance | Links only (4 + 2 breaks) | No shortcuts, no cards, no charts |
| Sales Organization | Links only (7 + 3 breaks) | No shortcuts, no cards, no charts |
| Sales Performance | Links only (8 + 3 breaks) | No shortcuts, no cards, no charts |

### 4.4 Missing Dashboard Elements

| Workspace | Cards | Charts | Quick Lists |
|-----------|-------|--------|-------------|
| Sales Commission Management | 6 | 5 | 0 |
| Sales Credit Governance | 0 | 0 | 0 |
| Sales Organization | 0 | 0 | 0 |
| Sales Performance | 0 | 0 | 0 |

Only Sales Commission Management has dashboard cards and charts. The other three workspaces have no visual dashboard elements.

### 4.5 Permission Inconsistencies

1. **Role allowlists exist in workspace metadata** but may not produce intended runtime visibility
2. **Commission Manager has read=0 on Performance Target Progress Event** (correct for report-only access) but workspace doesn't restrict visibility
3. **Sales Performance Manager has scoped target access** but workspace shows all performance DocTypes
4. **DocType permissions, report authorization, and target-scoped access** are the actual security controls, not workspace role allowlists

---

## 5. Proposed Navigation Hierarchy (for B2.4.4 implementation)

### 5.1 Sales Commission Management Workspace
- **Shortcuts**: Commission Plan, Commission Entry, Commission Settlement, Commission Period, Commission Target, Commission Settings
- **Additional Links**: Commission Target, Commission Target Achievement, Commission Target Progress Event
- **Reports**: Commission Register, Sales Person Commission Statement, Sales Partner Commission Statement, Commission Payable Aging, Commission Gl Reconciliation, Collection Based Commission, Payment Allocation Register, Commission by Item, Commission by Item Group, Commission by Plan, Returns And Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit Vs Commission, Commission Roi By Item Group, Commission Target Performance, Target Achievement, Target Achievement Register, Slab Achievement, Commission Target Variance by Item Group, Commission Target Variance by Sales Person, Commission Target Variance by Sales Partner, Commission Component Register, Commission Payout Event History, Settlement vs Actual Payments, Recoverable Commission, Commission Target Progress Event Register
- **Cards**: Total Commission Payable, Total Commission Paid, Pending Settlements, Active Plans, Active Targets, Commission ROI
- **Charts**: Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit

### 5.2 Sales Performance Workspace
- **Shortcuts**: Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Metric Policy, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Reports**: Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History
- **Cards**: Active Targets, Targets Met, Average Attainment, Pending Reviews, Pending Approvals
- **Charts**: Attainment by Target, Measurement Status Distribution, Coverage Status

### 5.3 Sales Organization Workspace
- **Shortcuts**: Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment
- **Reports**: Assignment Coverage, Target Map
- **Cards**: Active Positions, Filled Positions, Open Positions, Coverage Gaps
- **Charts**: Position Coverage by Territory, Assignment Status

### 5.4 Sales Credit Governance Workspace
- **Shortcuts**: Sales Credit Event
- **Reports**: Sales Credit Register, Collection Attribution Register, GL Component Reconciliation
- **Cards**: Total Sales Credit, Attributed Credit, Unattributed Credit, GL Reconciliation Status
- **Charts**: Credit by Source, Attribution Coverage, GL Reconciliation Status

---

## 6. Role-to-Workspace Visibility Matrix (proposed)

| Role | Commission Mgmt | Sales Performance | Sales Organization | Sales Credit Gov |
|------|----------------|-------------------|-------------------|------------------|
| System Manager | Yes | Yes | Yes | Yes |
| Sales Master Manager | Yes | Yes | Yes | Yes |
| Commission Admin | Yes | No | No | Yes |
| Commission Manager | Yes | No | No | Yes |
| Sales Manager | Yes | No | No | No |
| Sales Person | Yes (own) | No | No | No |
| Sales Performance Manager | No | Yes (scoped) | No | No |
| Sales Performance User | No | Yes (own) | No | No |
| Sales Organization Manager | No | No | Yes | No |
| Accounts Manager | Yes | No | No | Yes |
| Accounts User | Yes | No | No | No |

---

## 7. Accepted Invariants (Baseline Constraints)

1. Progress Events remain the immutable measurement facts.
2. Performance Achievement remains the current event-derived Projection.
3. Performance Achievement Snapshot remains the immutable historical approval record.
4. Frappe native docstatus = 1 remains the sole approval authority.
5. Reviewer and submitter must be different users.
6. Authorization remains target-scoped; Sales Performance Manager is not a full-access role.
7. No alternative API or service may bypass native submission.
8. Four business modules: Commission Management, Sales Performance, Sales Organization, Sales Credit & Governance.
9. No microservices, separate apps, or separate databases.
10. No ERPNext/Frappe core edits.

---

## 8. Deferred Verification Debt (Carried Forward)

From B2.4.2 and B2.4.3, these scenarios remain high-priority before production rollout:

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification (DocPerm config verified, runtime deferred)

---

## 9. Proposed Implementation Sequence (for B2.4.4, pending authorization)

| Checkpoint | Scope | Prerequisite |
|------------|-------|--------------|
| B2.4.4.0 | Discovery and gap analysis (this document) | — |
| B2.4.4.1 | Workspace restructuring (4 workspaces, shortcuts, links) | 4.0 review |
| B2.4.4.2 | Dashboard cards and charts per workspace | 4.1 review |
| B2.4.4.3 | Role-based visibility and permission alignment | 4.2 review |
| B2.4.4.4 | Navigation regression and smoke tests | 4.3 review |

No workspace JSON, database Workspace records, module definitions, roles, or permissions have been modified. This is discovery only.

---

## 10. Archived Candidate Review (725086e)

The archived navigation candidate should be compared against this corrected inventory before implementation. Key differences to verify:

1. **Sales Credit Event placement**: Candidate adds it to Commission Management sidebar; discovery says primary location is Credit Governance. Needs explicit business justification.
2. **Sidebar/embedded sidebar_items consistency**: Candidate rebuilds sidebar structures; verify no schema or ordering regressions.
3. **Exact shortcut/report inventories**: Candidate has 8 shortcuts (vs proposed 6) and 33 report links (vs 30 Commission + 3 cross-module). Verify which additions are intentional.
4. **Cross-workspace duplicate removal**: Candidate does not appear to remove the 3 cross-workspace report duplicates (Target Reconciliation, Assignment Coverage, Target Map).
5. **Preservation of workspace roles and metadata**: Verify role arrays and card/chart references are preserved.
6. **Frappe Desk rendering**: Verify actual navigation behavior, role-specific visibility, and report access.

The candidate is a partial navigation change, not a complete implementation of all proposed dashboard and governance improvements.
PYEOF
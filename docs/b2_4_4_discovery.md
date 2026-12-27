# B2.4.4 — Workspace and Navigation Discovery

**Status:** Discovery only. No production code changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-27

---

## 1. Existing Workspace Inventory

### 1.1 Custom Workspaces (4)

| Workspace | Module | Public | Shortcuts | Links | Cards | Charts |
|-----------|--------|--------|-----------|-------|-------|--------|
| Sales Commission Management | Sales Commission Management | Yes | 29 | 0 | 6 | 5 |
| Sales Credit Governance | Sales Credit Governance | Yes | 0 | 6 | 0 | 0 |
| Sales Organization | Sales Organization | Yes | 0 | 7 | 0 | 0 |
| Sales Performance | Sales Performance | Yes | 0 | 14 | 0 | 0 |

### 1.2 Workspace Structure Analysis

**Sales Commission Management** (most complete):
- 29 shortcuts (28 DocTypes/Reports + 1 Dashboard URL)
- 6 number cards, 5 charts
- No links section (uses shortcuts only)
- Contains both Commission Management AND Sales Performance items (mixed)

**Sales Credit Governance**:
- 0 shortcuts
- 6 links (1 card break + 2 DocTypes + 1 card break + 3 reports)
- No cards or charts
- Minimal coverage

**Sales Organization**:
- 0 shortcuts
- 7 links (1 card break + 6 DocTypes)
- No cards or charts
- Covers organization DocTypes only

**Sales Performance**:
- 0 shortcuts
- 14 links (2 card breaks + 3 Commission Target DocTypes + 1 card break + 4 Performance DocTypes + 1 card break + 3 reports)
- No cards or charts
- Mixes Commission Target and Performance DocTypes

### 1.3 Workspace Gaps Identified

1. **Sales Commission Management workspace is overloaded**: Contains 29 shortcuts mixing Commission Management and Sales Performance items. No separation between the two business modules.
2. **Sales Credit Governance has no shortcuts**: Only 6 links, no dashboard cards or charts. Underdeveloped.
3. **Sales Organization has no shortcuts**: Only 7 links, no dashboard cards or charts. Underdeveloped.
4. **Sales Performance has no shortcuts**: Only 14 links, no dashboard cards or charts. Underdeveloped.
5. **No Sales Credit & Governance dedicated shortcuts**: Sales Credit Event is in "Sales Commission Management" module, not "Sales Credit Governance".
6. **Inconsistent navigation patterns**: Some workspaces use shortcuts, others use links. No standardization.

---

## 2. Module Boundaries

### 2.1 Four Business Modules (from implementation plan)

| Module | Purpose | DocTypes | Reports |
|--------|---------|----------|---------|
| **Commission Management** | Commission plans, calculations, ledger, collections, accruals, settlements, payouts, recoveries | 23 (Commission Plan, Entry, Settlement, etc.) | 30 |
| **Sales Performance** | Performance plans, targets, quotas, measurement, attainment, reviews, snapshots | 17 (Performance Plan, Target, Achievement, Snapshot, etc.) | 4 |
| **Sales Organization** | Positions, assignments, teams, relationships, territory alignment | 6 (Sales Position, Assignment, Organization Unit, etc.) | 2 |
| **Sales Credit & Governance** | Attribution ledger, credit policies, reconciliation, replay, audit | 1 (Sales Credit Event) + shared services | 3 |

### 2.2 Module-to-Workspace Mapping

| Module | Current Workspace | Status |
|--------|-------------------|--------|
| Commission Management | "Sales Commission Management" | Mixed with Sales Performance items |
| Sales Performance | "Sales Performance" | Exists but underdeveloped (links only) |
| Sales Organization | "Sales Organization" | Exists but underdeveloped (links only) |
| Sales Credit & Governance | "Sales Credit Governance" | Exists but underdeveloped (links only) |

### 2.3 DocType-to-Module Assignment Issues

- `Sales Credit Event` is in `Sales Commission Management` module, but should be in `Sales Credit Governance`
- `Commission Target` DocTypes are in `Sales Commission Management` module, but are referenced in `Sales Performance` workspace
- `Performance Target Progress Event` is in `Sales Performance` module, but is a progress ledger (could belong to either)

---

## 3. Role and Permission Alignment

### 3.1 Custom Roles

| Role | Desk Access | Module Visibility |
|------|-------------|-------------------|
| Sales Performance User | Yes | Sales Performance (scoped) |
| Sales Performance Manager | Yes | Sales Performance (scoped) |
| Sales Organization Manager | Yes | Sales Organization |
| Commission Admin | Yes | Commission Management (admin) |
| Commission Manager | Yes | Commission Management (portfolio) |
| Sales Manager | Yes | Commission Management (manager) |
| Sales Person | Yes | Commission Management (own) |
| Sales Master Manager | Yes | Commission Management (full) |
| Accounts Manager | Yes | Commission Management (portfolio) |
| Accounts User | Yes | Commission Management (user) |

### 3.2 Role-to-Workspace Mapping (Current)

All 4 workspaces are public (public=1), meaning all desk users can see them. There is no role-based workspace filtering currently configured.

### 3.3 Permission Inconsistencies

1. **No role-based workspace visibility**: All workspaces are public. Commission Managers can see Sales Performance workspace, etc.
2. **Commission Manager has read=0 on Progress Event** (correct for report-only access) but no role-based workspace restriction
3. **Sales Performance Manager has scoped target access** but workspace shows all performance DocTypes
4. **No desk access restrictions** on workspaces based on role

---

## 4. Navigation Coverage

### 4.1 Sales Performance Module — DocTypes (17)

| DocType | Current Workspace | Intended Workspace |
|---------|-------------------|-------------------|
| Performance Plan | Sales Performance (links) | Sales Performance |
| Performance Plan Version | Sales Performance (links) | Sales Performance |
| Performance Target | Sales Performance (links) | Sales Performance |
| Quota Distribution | Sales Performance (links) | Sales Performance |
| Performance Achievement | Sales Performance (links) | Sales Performance |
| Performance Achievement Snapshot | (not listed in any workspace) | Sales Performance |
| Performance Measurement Run | (not listed) | Sales Performance |
| Performance Metric Policy | (not listed) | Sales Performance |
| Performance Owner Type | (not listed) | Sales Performance |
| Performance Scope Dimension | (not listed) | Sales Performance |
| Performance Source Event | (not listed) | Sales Performance |
| Performance Target Progress Event | Sales Performance (links) | Sales Performance |
| Commission Target | Sales Performance (links) | Sales Performance (or Commission Management?) |
| Commission Target Achievement | Sales Performance (links) | Sales Performance (or Commission Management?) |
| Commission Target Progress Event | Sales Performance (links) | Sales Performance (or Commission Management?) |

### 4.2 Sales Performance Module — Reports (4)

| Report | Current Workspace | Intended Workspace |
|--------|-------------------|-------------------|
| Performance Target Progress Register | (not in any workspace) | Sales Performance |
| Target Reconciliation | (not in any workspace) | Sales Performance |
| Performance Measurement Diagnostic | (not in any workspace) | Sales Performance |
| Performance Achievement Snapshot History | (not in any workspace) | Sales Performance |

### 4.3 Sales Organization Module — DocTypes (6)

| DocType | Current Workspace | Intended Workspace |
|---------|-------------------|-------------------|
| Sales Position | Sales Organization (links) | Sales Organization |
| Sales Position Assignment | Sales Organization (links) | Sales Organization |
| Sales Organization Unit | Sales Organization (links) | Sales Organization |
| Sales Organization Unit Membership | Sales Organization (links) | Sales Organization |
| Sales Position Relationship | Sales Organization (links) | Sales Organization |
| Sales Territory Alignment | Sales Organization (links) | Sales Organization |

### 4.4 Sales Organization Module — Reports (2)

| Report | Current Workspace | Intended Workspace |
|--------|-------------------|-------------------|
| Assignment Coverage | (not in any workspace) | Sales Organization |
| Target Map | (not in any workspace) | Sales Organization |

### 4.5 Sales Credit Governance Module — DocTypes (1)

| DocType | Current Workspace | Intended Workspace |
|---------|-------------------|-------------------|
| Sales Credit Event | Sales Commission Management (shortcuts) | Sales Credit Governance |

### 4.6 Sales Credit Governance Module — Reports (3)

| Report | Current Workspace | Intended Workspace |
|--------|-------------------|-------------------|
| Sales Credit Register | Sales Credit Governance (links) | Sales Credit Governance |
| Collection Attribution Register | Sales Credit Governance (links) | Sales Credit Governance |
| GL Component Reconciliation | Sales Credit Governance (links) | Sales Credit Governance |

### 4.7 Commission Management Module — DocTypes (23)

All 23 Commission Management DocTypes are in "Sales Commission Management" workspace shortcuts.

### 4.8 Commission Management Module — Reports (30)

All 30 Commission Management reports are in "Sales Commission Management" workspace shortcuts.

---

## 5. Gap Analysis

### 5.1 Missing Shortcuts/Links

| Workspace | Missing Items |
|-----------|---------------|
| Sales Performance | Performance Achievement Snapshot, Performance Measurement Run, Performance Metric Policy, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Quota Distribution, Quota Distribution Item, Performance Target Progress Event |
| Sales Performance | All 4 Sales Performance reports (Progress Register, Target Reconciliation, Measurement Diagnostic, Snapshot History) |
| Sales Organization | Assignment Coverage report, Target Map report |
| Sales Credit Governance | Sales Credit Event DocType (currently in Commission Management) |

### 5.2 Duplicate/Misplaced Items

| Item | Current Location | Issue |
|------|-----------------|-------|
| Commission Target | Sales Performance workspace | Should be in Commission Management (it's a commission concept) |
| Commission Target Achievement | Sales Performance workspace | Should be in Commission Management |
| Commission Target Progress Event | Sales Performance workspace | Should be in Commission Management |
| Sales Credit Event | Sales Commission Management shortcuts | Should be in Sales Credit Governance |
| Performance Target Progress Event | Sales Performance workspace | Correct (it's a performance concept) |

### 5.3 Inconsistent Navigation Patterns

| Workspace | Pattern | Issue |
|-----------|---------|-------|
| Sales Commission Management | Shortcuts (29) | Most complete, has cards and charts |
| Sales Credit Governance | Links only (6) | No shortcuts, no cards, no charts |
| Sales Organization | Links only (7) | No shortcuts, no cards, no charts |
| Sales Performance | Links only (14) | No shortcuts, no cards, no charts |

### 5.4 Missing Dashboard Elements

| Workspace | Cards | Charts | Quick Lists |
|-----------|-------|--------|-------------|
| Sales Commission Management | 6 | 5 | 0 |
| Sales Credit Governance | 0 | 0 | 0 |
| Sales Organization | 0 | 0 | 0 |
| Sales Performance | 0 | 0 | 0 |

Only Sales Commission Management has dashboard cards and charts. The other three workspaces have no visual dashboard elements.

### 5.5 Permission Inconsistencies

1. **No role-based workspace visibility**: All 4 workspaces are public. Any desk user can see all workspaces.
2. **Commission Manager has read=0 on Progress Event** but workspace doesn't restrict visibility
3. **Sales Performance Manager has scoped target access** but workspace shows all performance DocTypes
4. **No desk access restrictions** on workspaces based on role

---

## 6. Proposed Navigation Hierarchy (for B2.4.4 implementation)

### 6.1 Sales Commission Management Workspace
- **Shortcuts**: Commission Plan, Commission Entry, Commission Settlement, Commission Accrual Batch, Commission Period, Commission Settings, Commission Target, Commission Target Achievement, Commission Target Progress Event
- **Reports**: Commission Register, Sales Person Statement, Sales Partner Statement, Commission Payable & Aging, GL Reconciliation, Collection-Based Commission, Payment Allocation Register, Commission by Item, Commission by Item Group, Commission by Plan, Returns & Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit vs Commission, Commission ROI by Item Group, Commission Target Performance
- **Cards**: Total Commission Payable, Total Commission Paid, Pending Settlements, Active Plans, Active Targets, Commission ROI
- **Charts**: Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit

### 6.2 Sales Performance Workspace
- **Shortcuts**: Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Metric Policy, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Reports**: Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History
- **Cards**: Active Targets, Targets Met, Average Attainment, Pending Reviews, Pending Approvals
- **Charts**: Attainment by Target, Measurement Status Distribution, Coverage Status

### 6.3 Sales Organization Workspace
- **Shortcuts**: Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment
- **Reports**: Assignment Coverage, Target Map
- **Cards**: Active Positions, Filled Positions, Open Positions, Coverage Gaps
- **Charts**: Position Coverage by Territory, Assignment Status

### 6.4 Sales Credit Governance Workspace
- **Shortcuts**: Sales Credit Event
- **Reports**: Sales Credit Register, Collection Attribution Register, GL Component Reconciliation
- **Cards**: Total Sales Credit, Attributed Credit, Unattributed Credit, GL Reconciliation Status
- **Charts**: Credit by Source, Attribution Coverage, GL Reconciliation Status

---

## 7. Role-to-Workspace Visibility Matrix (proposed)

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

## 8. Accepted Invariants (Baseline Constraints)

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

## 9. Deferred Verification Debt (Carried Forward)

From B2.4.2 and B2.4.3, these scenarios remain high-priority before production rollout:

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification (DocPerm config verified, runtime deferred)

---

## 10. Proposed Implementation Sequence (for B2.4.4, pending authorization)

| Checkpoint | Scope | Prerequisite |
|------------|-------|--------------|
| B2.4.4.0 | Discovery and gap analysis (this document) | — |
| B2.4.4.1 | Workspace restructuring (4 workspaces, shortcuts, links) | 4.0 review |
| B2.4.4.2 | Dashboard cards and charts per workspace | 4.1 review |
| B2.4.4.3 | Role-based visibility and permission alignment | 4.2 review |
| B2.4.4.4 | Navigation regression and smoke tests | 4.3 review |

No workspace JSON, database Workspace records, module definitions, roles, or permissions have been modified. This is discovery only.
PYEOF
# B2.4.4 — Workspace and Navigation Discovery

**Status:** Discovery only. No production code changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-27
**Revision:** R3 (corrected per reviewer feedback)

---

## 1. Existing Workspace Inventory

### 1.1 Custom Workspaces (4)

| Workspace | Module | Public | Shortcuts | Link Rows (incl. Card Breaks) | Cards | Charts |
|-----------|--------|--------|-----------|-------------------------------|-------|--------|
| Sales Commission Management | Sales Commission Management | Yes | 8 (6 DocTypes + 2 Reports) | 49 (6 Card Breaks + 43 links) | 6 | 5 |
| Sales Credit Governance | Sales Credit Governance | Yes | 0 | 6 (2 Card Breaks + 4 links: 1 DocType + 3 Reports) | 0 | 0 |
| Sales Organization | Sales Organization | Yes | 0 | 10 (2 Card Breaks + 8 links: 6 DocTypes + 2 Reports) | 0 | 0 |
| Sales Performance | Sales Performance | Yes | 0 | 11 (3 Card Breaks + 8 links: 5 DocTypes + 3 Reports) | 0 | 0 |

### 1.2 Workspace Structure Analysis

**Sales Commission Management** (most complete):
- 8 shortcuts: 6 DocType shortcuts + 2 Report shortcuts
- 49 link rows: 6 Card Breaks + 43 actual links (DocTypes, Reports, URL)
- 6 number cards, 5 charts
- Contains both Commission Management AND Sales Performance items (mixed)

**Sales Credit Governance**:
- 0 shortcuts
- 6 link rows: 2 Card Breaks + 4 links (1 DocType: Sales Credit Event + 3 Reports)
- No cards or charts

**Sales Organization**:
- 0 shortcuts
- 10 link rows: 2 Card Breaks + 8 links (6 DocTypes + 2 Reports)
- No cards or charts

**Sales Performance**:
- 0 shortcuts
- 11 link rows: 3 Card Breaks + 8 links (5 DocTypes + 3 Reports)
- No cards or charts

### 1.3 Workspace Visibility (Roles)

All four workspace JSON files contain explicit `roles` arrays in addition to `public: 1`. Per Frappe's Workspace settings logic, a public workspace with role entries is classified as **group access**, not unrestricted public access.

| Workspace | Configured Roles |
|-----------|-----------------|
| Sales Commission Management | System Manager, Commission Manager, Accounts Manager, Sales Manager |
| Sales Credit Governance | System Manager, Commission Manager, Accounts Manager |
| Sales Organization | System Manager, Commission Manager, Sales Organization Manager |
| Sales Performance | System Manager, Commission Manager, Accounts Manager, Sales Performance Manager, Sales Performance User |

**Note:** These role allowlists exist in workspace metadata. Whether they produce the intended runtime visibility has not been verified in this discovery. DocType permissions, report authorization, and target-scoped access remain the actual security controls.

---

## 2. Module Boundaries

### 2.1 Four Business Modules (from implementation plan)

DocType counts below use **Frappe module assignment** (the `module` field in each DocType JSON). Business-domain ownership may differ (see 2.3).

| Module | Purpose | Frappe Module DocTypes | Reports |
|--------|---------|----------------------|---------|
| **Commission Management** | Commission plans, calculations, ledger, collections, accruals, settlements, payouts, recoveries | 23 (including Sales Credit Event) | 30 |
| **Sales Performance** | Performance plans, targets, quotas, measurement, attainment, reviews, snapshots | 17 | 4 |
| **Sales Organization** | Positions, assignments, teams, relationships, territory alignment | 6 | 2 |
| **Sales Credit & Governance** | Attribution ledger, credit policies, reconciliation, replay, audit | 0 (Sales Credit Event assigned to Commission Management module) | 3 |

### 2.2 Module-to-Workspace Mapping

| Module | Current Workspace | Status |
|--------|-------------------|--------|
| Commission Management | "Sales Commission Management" | Mixed with Sales Performance items |
| Sales Performance | "Sales Performance" | Exists but underdeveloped (links only) |
| Sales Organization | "Sales Organization" | Exists but underdeveloped (links only) |
| Sales Credit & Governance | "Sales Credit Governance" | Exists but underdeveloped (links only) |

### 2.3 DocType-to-Module Assignment vs Workspace Placement

**Important distinction:** A DocType's Frappe module assignment (in its JSON definition) is separate from its workspace link placement. A DocType can be assigned to one module but linked in another workspace.

| DocType | Frappe Module | Current Workspace Link | Intended Business Module |
|---------|--------------|----------------------|------------------------|
| Sales Credit Event | Sales Commission Management | Sales Credit Governance | Sales Credit & Governance |
| Commission Target | Sales Commission Management | Sales Commission Management | Commission Management (legacy) |
| Commission Target Achievement | Sales Commission Management | Sales Commission Management | Commission Management (legacy) |
| Commission Target Progress Event | Sales Commission Management | Sales Commission Management | Commission Management (legacy) |
| Performance Target Progress Event | (not linked) | Sales Performance | Sales Performance |
| Performance Achievement Snapshot | Sales Performance | (not linked) | Sales Performance |

### 2.4 DocType-to-Module Assignment Issues

- `Sales Credit Event` is assigned to Frappe module `Sales Commission Management` but linked in `Sales Credit Governance` workspace. Its intended business module is Sales Credit & Governance. For business-domain ownership, it can be classified under Credit Governance, but the Commission Management Frappe module count (23) includes it.
- `Commission Target` family (Commission Target, Commission Target Achievement, Commission Target Progress Event) are commission concepts assigned to `Sales Commission Management` module and linked in `Sales Commission Management` workspace. They are legacy commission-target model, not a reason to merge Performance and Commission bounded contexts.

---

## 3. Role and Permission Alignment

### 3.1 Custom Roles (10)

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

Note: System Manager is an ERPNext-native role, not a custom role. The proposed matrix includes it as a row but it is not counted among the 10 custom roles.

### 3.2 Role-to-Workspace Visibility

All 4 workspaces have explicit `roles` arrays (group access). The allowlists are configured but runtime visibility has not been verified in this discovery.

### 3.3 Permission Inconsistencies

1. **Role allowlists exist in workspace metadata** but may not produce intended runtime visibility
2. **Commission Manager has read=0 on Progress Event** (correct for report-only access) but workspace doesn't restrict visibility
3. **Sales Performance Manager has scoped target access** but workspace shows all performance DocTypes
4. **DocType permissions, report authorization, and target-scoped access** are the actual security controls, not workspace role allowlists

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
| Performance Achievement Snapshot | (not linked) | Sales Performance |
| Performance Measurement Run | (not listed) | Sales Performance |
| Performance Metric Policy | (not listed) | Sales Performance |
| Performance Owner Type | (not listed) | Sales Performance |
| Performance Scope Dimension | (not listed) | Sales Performance |
| Performance Source Event | (not listed) | Sales Performance |
| Performance Target Progress Event | (not linked) | Sales Performance |

### 4.2 Sales Performance Module — Reports (4)

| Report | Current Workspace | Intended Workspace |
|--------|-------------------|-------------------|
| Performance Target Progress Register | Sales Performance (links) | Sales Performance |
| Target Reconciliation | Sales Performance (links) AND Commission Management (shortcuts) | Sales Performance |
| Performance Measurement Diagnostic | Sales Performance (links) | Sales Performance |
| Performance Achievement Snapshot History | (not linked) | Sales Performance |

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
| Assignment Coverage | Sales Organization (links) AND Commission Management (shortcuts) | Sales Organization |
| Target Map | Sales Organization (links) AND Commission Management (shortcuts) | Sales Organization |

### 4.5 Sales Credit Governance Module — DocTypes (1)

| DocType | Current Workspace | Intended Workspace |
|---------|-------------------|-------------------|
| Sales Credit Event | Sales Credit Governance (links) | Sales Credit Governance |

### 4.6 Sales Credit Governance Module — Reports (3)

| Report | Current Workspace | Intended Workspace |
|--------|-------------------|-------------------|
| Sales Credit Register | Sales Credit Governance (links) | Sales Credit Governance |
| Collection Attribution Register | Sales Credit Governance (links) | Sales Credit Governance |
| GL Component Reconciliation | Sales Credit Governance (links) | Sales Credit Governance |

### 4.7 Commission Management Module — DocTypes (23)

The Commission Management workspace contains 6 DocType shortcuts (out of 23 module DocTypes). The remaining 17 are internal/supporting DocTypes not independently exposed in workspace navigation.

DocType shortcuts in workspace: Commission Plan, Commission Entry, Commission Settlement, Commission Period, Commission Target, Commission Settings.

### 4.8 Commission Management Module — Reports (30)

The Commission Management workspace contains 2 Report shortcuts (Commission Register, Commission Payable Aging) plus 33 Report link rows (including 30 Commission reports plus 3 belonging to other business modules: Target Reconciliation, Assignment Coverage, Target Map). Not all 30 Commission reports are independently exposed as shortcuts; many are accessible via the links section.

### 4.9 Cross-Workspace Duplicates (actual)

| Item | Workspaces Where Linked |
|------|------------------------|
| Target Reconciliation | Sales Performance + Sales Commission Management |
| Assignment Coverage | Sales Organization + Sales Commission Management |
| Target Map | Sales Organization + Sales Commission Management |

---

## 5. Gap Analysis

### 5.1 Missing Shortcuts/Links (corrected)

| Workspace | Missing Items |
|-----------|---------------|
| Sales Performance | Performance Achievement Snapshot, Performance Measurement Run, Performance Metric Policy, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Quota Distribution Item, Performance Target Progress Event |
| Sales Performance | Performance Achievement Snapshot History report (only report not linked) |
| Sales Organization | (no missing DocTypes; all 6 linked) |
| Sales Organization | No missing reports (both linked) |
| Sales Credit Governance | (no missing DocTypes; Sales Credit Event already linked) |
| Sales Credit Governance | No missing reports (all 3 linked) |

### 5.2 Duplicate/Misplaced Items (corrected)

| Item | Current Location | Issue |
|------|-----------------|-------|
| Sales Credit Event | Sales Credit Governance (links) | Correctly placed in workspace (module assignment is Sales Commission Management, but workspace link is correct) |
| Commission Target | Sales Commission Management (shortcuts + links) | Correctly placed (legacy commission-target model, not Performance) |
| Commission Target Achievement | Sales Commission Management (shortcuts + links) | Correctly placed |
| Commission Target Progress Event | Sales Commission Management (shortcuts + links) | Correctly placed |
| Target Reconciliation | Sales Performance + Commission Management | Duplicate — should be Sales Performance only |
| Assignment Coverage | Sales Organization + Commission Management | Duplicate — should be Sales Organization only |
| Target Map | Sales Organization + Commission Management | Duplicate — should be Sales Organization only |

### 5.3 Inconsistent Navigation Patterns

| Workspace | Pattern | Issue |
|-----------|---------|-------|
| Sales Commission Management | Shortcuts (8) + Links (43) | Most complete, has cards and charts |
| Sales Credit Governance | Links only (4 + 2 breaks) | No shortcuts, no cards, no charts |
| Sales Organization | Links only (7 + 3 breaks) | No shortcuts, no cards, no charts |
| Sales Performance | Links only (8 + 3 breaks) | No shortcuts, no cards, no charts |

### 5.4 Missing Dashboard Elements

| Workspace | Cards | Charts | Quick Lists |
|-----------|-------|--------|-------------|
| Sales Commission Management | 6 | 5 | 0 |
| Sales Credit Governance | 0 | 0 | 0 |
| Sales Organization | 0 | 0 | 0 |
| Sales Performance | 0 | 0 | 0 |

Only Sales Commission Management has dashboard cards and charts. The other three workspaces have no visual dashboard elements.

### 5.5 Permission Inconsistencies

1. **Role allowlists exist in workspace metadata** but may not produce intended runtime visibility
2. **Commission Manager has read=0 on Progress Event** (correct for report-only access) but workspace doesn't restrict visibility
3. **Sales Performance Manager has scoped target access** but workspace shows all performance DocTypes
4. **DocType permissions, report authorization, and target-scoped access** are the actual security controls, not workspace role allowlists

---

## 6. Proposed Navigation Hierarchy (for B2.4.4 implementation)

### 6.1 Sales Commission Management Workspace
- **Shortcuts**: Commission Plan, Commission Entry, Commission Settlement, Commission Accrual Batch, Commission Period, Commission Settings
- **Additional Links**: Commission Target, Commission Target Achievement, Commission Target Progress Event
- **Reports**: Commission Register, Sales Person Commission Statement, Sales Partner Commission Statement, Commission Payable Aging, Commission Gl Reconciliation, Collection Based Commission, Payment Allocation Register, Commission By Item, Commission By Item Group, Commission By Plan, Returns And Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit Vs Commission, Commission Roi By Item Group, Commission Target Performance, Target Achievement, Target Achievement Register, Slab Achievement, Commission Target Variance by Item Group, Commission Target Variance by Sales Person, Commission Target Variance by Sales Partner, Commission Component Register, Commission Payout Event History, Settlement vs Actual Payments, Recoverable Commission, Commission Target Progress Event Register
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

---

## 11. Navigation Candidate (planned, NOT authorized)

**Status:** Planned candidate only. **Not authorized.** Not merged into the gated feature branch.

- **Archive branch:** `archive/b2.4.4.1-navigation-candidate` (commit `725086e`)
- **Feature branch baseline:** `f850ff7` (candidate reverted; gate preserved)
- **Scope (8 files):**
  - sales_commission_management/sales_commission_management/sidebar/sales_commission_management/sales_commission_management.json
  - sales_commission_management/sales_commission_management/workspace/Sales Commission Management/Sales Commission Management.json
  - sales_commission_management/sales_credit_governance/sidebar/sales_credit_governance/sales_credit_governance.json
  - sales_commission_management/sales_credit_governance/workspace/Sales Credit Governance/Sales Credit Governance.json
  - sales_commission_management/sales_organization/sidebar/sales_organization/sales_organization.json
  - sales_commission_management/sales_organization/workspace/Sales Organization/Sales Organization.json
  - sales_commission_management/sales_performance/sidebar/sales_performance/sales_performance.json
  - sales_commission_management/sales_performance/workspace/Sales Performance/Sales Performance.json
- **Intent (as reported):** workspace/sidebar navigation sync; add Snapshot History navigation in Performance; add Sales Credit Event/Accrual Register navigation in Commission; normalize Credit Governance/Organization naming/structure.
- **Gate:** may be brought back for review/implementation **only after** B2.4.3.2.4 is formally accepted (4 Desk UI smoke checks recorded) and B2.4.4.1 is explicitly authorized.
- **Review note before implementation:** confirm Sales Credit Event placement (business ownership = Credit Governance) and verify no permission/role/ordering regressions.

This section records intent only; it does not authorize implementation.

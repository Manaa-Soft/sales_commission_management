# B2.4.4 — Navigation and Workspace Gap Audit (Read-Only)

**Status:** Discovery only. No production code or workspace changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R4 (corrected per reviewer feedback)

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

Classification based on actual DocType JSON metadata (`istable`, `issingle`). Three concepts are tracked separately:

1. **Frappe structure**: child table (`istable=1`), normal DocType (`istable=0, issingle=0`), or Single (`issingle=1`).
2. **Business classification**: which bounded context owns it.
3. **Navigation decision**: independently exposed, admin-only, embedded, or internal.

**Sales Commission Management (23):**

| Frappe Structure | Count | DocTypes | Navigation Decision |
|------------------|-------|----------|---------------------|
| Standalone (normal) | 13 | Commission Accrual Batch, Commission Collection Allocation Event, Commission Entry, Commission GL Idempotency, Commission Payout Event, Commission Period, Commission Plan, Commission Plan Version, Commission Salary Allocation, Commission Settlement, Commission Target Achievement, Commission Target Progress Event, Sales Credit Event | Independently exposed (user-facing or admin-operational) |
| Child-table (istable=1) | 9 | Commission Account Mapping, Commission Accrual Batch Item, Commission Collection Event, Commission Contributor, Commission Rule, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail | Embedded in parent DocType; not independently navigable |
| Single (issingle=1) | 1 | Commission Settings | Admin-only settings form |

**Sales Performance (17):**

| Frappe Structure | Count | DocTypes | Navigation Decision |
|------------------|-------|----------|---------------------|
| Standalone (normal) | 12 | Performance Achievement, Performance Achievement Migration Run, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Plan, Performance Plan Version, Performance Scope Dimension, Performance Source Event, Performance Target, Performance Target Progress Event, Quota Distribution | Independently exposed (user-facing or admin-operational) |
| Child-table (istable=1) | 5 | Performance Measurement Run Target, Performance Metric Policy, Performance Plan Version Owner Type, Performance Plan Version Scope Dimension, Quota Distribution Item | Embedded in parent DocType; not independently navigable |
| Single (issingle=1) | 0 | — | — |

**Sales Organization (6):** All standalone (non-table, non-single).

**Sales Credit Governance (0):** No DocTypes.

**Key classification notes:**
- `Commission Target` is a child table (istable=1). Its business ownership is Commission Management, but its Frappe structure means it is managed through its owning document. Navigation decision: embedded, not independently exposed as a standalone list shortcut.
- `Performance Metric Policy` is a child table (istable=1). Navigation decision: embedded, not independently exposed.
- `Quota Distribution Item` is a child table. Navigation decision: embedded, not independently exposed.
- `Performance Achievement Migration Run` is a separate operational DocType, but its permissions grant access only to System Manager. It is admin-only, not generally user-facing.
- `Commission Settings` is a Single DocType (issingle=1). It is a settings form, not a list view.
- `Commission Plan Version` is a normal DocType (istable=0, issingle=0). It appears in the standalone list only.
- `Commission Target Progress Event` is a normal, standalone DocType (istable=0, issingle=0). There is no separate child-table DocType with that name.

### 1.3 Authoritative DocType Inventory (one row per DocType)

This table replaces the previous overlapping business classification. Each DocType appears exactly once. Technical structure, business ownership, and navigation disposition are separate dimensions.

| # | DocType | Frappe Module | Business Owner | Structure | Operational Role | Navigation Disposition | Intended Workspace |
|---|---------|---------------|----------------|-----------|-------------------|----------------------|-------------------|
| 1 | Commission Accrual Batch | Commission Mgmt | Commission | Normal | Supporting/Internal | Workspace link + Sidebar (admin-operational) | Commission Mgmt |
| 2 | Commission Account Mapping | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 3 | Commission Accrual Batch Item | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 4 | Commission Collection Allocation Event | Commission Mgmt | Commission | Normal | Supporting/Internal | Not exposed | — |
| 5 | Commission Collection Event | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 6 | Commission Contributor | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 7 | Commission Entry | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 8 | Commission GL Idempotency | Commission Mgmt | Commission | Normal | Supporting/Internal | Not exposed | — |
| 9 | Commission Payout Event | Commission Mgmt | Commission | Normal | Supporting/Internal | Workspace link + Sidebar (admin-operational) | Commission Mgmt |
| 10 | Commission Period | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 11 | Commission Plan | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 12 | Commission Plan Version | Commission Mgmt | Commission | Normal | Supporting/Internal | Workspace link | Commission Mgmt |
| 13 | Commission Rule | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 14 | Commission Salary Allocation | Commission Mgmt | Commission | Normal | Supporting/Internal | Not exposed | — |
| 15 | Commission Settings | Commission Mgmt | Commission | Single | Admin-only | Workspace shortcut to Single settings form; administrator access only | Commission Mgmt |
| 16 | Commission Settlement | Commission Mgmt | Commission | Normal | User-facing | Workspace link + shortcut | Commission Mgmt |
| 17 | Commission Settlement Item | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 18 | Commission Slab | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 19 | Commission Target | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded (managed through owning document) | — |
| 20 | Commission Target Achievement | Commission Mgmt | Commission | Normal | User-facing | Workspace link + additional link | Commission Mgmt |
| 21 | Commission Target Achievement Detail | Commission Mgmt | Commission | Child-table | Supporting/Internal | Embedded | — |
| 22 | Commission Target Progress Event | Commission Mgmt | Commission | Normal | User-facing | Workspace link + additional link | Commission Mgmt |
| 23 | Sales Credit Event | Commission Mgmt | Credit Governance | Normal | User-facing | Workspace link + shortcut | Credit Governance |
| 24 | Performance Achievement | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 25 | Performance Achievement Migration Run | Sales Performance | Performance | Normal | Admin-only (System Manager only) | Not exposed (admin-only) | — |
| 26 | Performance Achievement Snapshot | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 27 | Performance Measurement Run | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 28 | Performance Measurement Run Target | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 29 | Performance Metric Policy | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 30 | Performance Owner Type | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 31 | Performance Plan | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 32 | Performance Plan Version | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 33 | Performance Plan Version Owner Type | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 34 | Performance Plan Version Scope Dimension | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 35 | Performance Scope Dimension | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 36 | Performance Source Event | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 37 | Performance Target | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 38 | Performance Target Progress Event | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 39 | Quota Distribution | Sales Performance | Performance | Normal | User-facing | Workspace link + shortcut | Sales Performance |
| 40 | Quota Distribution Item | Sales Performance | Performance | Child-table | Supporting/Internal | Embedded | — |
| 41 | Sales Position | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 42 | Sales Position Assignment | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 43 | Sales Organization Unit | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 44 | Sales Organization Unit Membership | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 45 | Sales Position Relationship | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |
| 46 | Sales Territory Alignment | Sales Organization | Organization | Normal | User-facing | Workspace link + shortcut | Sales Organization |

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

## 3. Workspace and Sidebar Inventory (actual, verified)

### 3.1 Sales Commission Management

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 8 | 6 DocTypes + 2 Reports |
| Links | 49 (6 breaks + 43 links) | |
| Cards | 6 | Total Earned Commission, Total Payable Commission, Total Paid Commission, Outstanding Commission, Total Accrued Commission, Total Commission Entries |
| Charts | 5 | Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner |
| Roles | 4 | System Manager, Commission Manager, Accounts Manager, Sales Manager |

**Sidebar (26 items):**
Home, Dashboard, Section: Commission Setup (Commission Plan, Commission Period, Commission Settings), Section: Commission Ledger (Commission Entry, Commission Target, Commission Target Achievement, Commission Target Progress Event), Section: Settlements (Commission Settlement, Commission Accrual Batch, Commission Payout Event), Section: Reports (Commission Register, Collection Based Commission, Commission Payable Aging, Commission Gl Reconciliation, Settlement Register, Commission Target Performance, Target Reconciliation), Section: Organization Diagnostics (Target Map, Assignment Coverage)

### 3.2 Sales Credit Governance

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 6 (2 breaks + 4 links) | Credit Ledger (break), Sales Credit Event (link), Reports (break), Sales Credit Register, Collection Attribution Register, GL Component Reconciliation |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 3 | Commission Manager, Accounts Manager, System Manager |

**Sidebar (7 items):**
Home, Section: Credit Ledger (Sales Credit Event), Section: Reports (Sales Credit Register, Collection Attribution Register, GL Component Reconciliation)

### 3.3 Sales Organization

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 10 (2 breaks + 8 links) | Organization (break), Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment, Diagnostics (break), Target Map, Assignment Coverage |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 3 | Sales Organization Manager, Commission Manager, System Manager |

**Sidebar (11 items):**
Home, Section: Organization (Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment), Section: Diagnostics (Target Map, Assignment Coverage)

### 3.4 Sales Performance

**Workspace:**
| Element | Count | Details |
|---------|-------|---------|
| Shortcuts | 0 | — |
| Links | 11 (3 breaks + 8 links) | Performance Plans (break), Performance Plan, Performance Plan Version, Targets & Achievements (break), Performance Target, Performance Achievement, Quota Distribution, Reports (break), Performance Measurement Diagnostic, Performance Target Progress Register, Target Reconciliation |
| Cards | 0 | — |
| Charts | 0 | — |
| Roles | 5 | Sales Performance User, Sales Performance Manager, Commission Manager, Accounts Manager, System Manager |

**Sidebar (17 items):**
Home, Dashboard (Commission Target Performance), Section: Targets (Commission Target, Commission Target Achievement, Commission Target Progress Event), Section: Performance (Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement), Section: Reports (Target Achievement, Commission Target Performance, Slab Achievement, Target Reconciliation)

**Sidebar leak identified:** The Sales Performance standalone sidebar contains Commission-side navigation items: Commission Target, Commission Target Achievement, Commission Target Progress Event, Target Achievement, Commission Target Performance, Slab Achievement. Its Dashboard link points to Commission Target Performance. These should be removed or reconciled during B2.4.4.1.

---

## 4. Gap Analysis

### 4.1 Missing Navigation Items

| Workspace | Missing Items |
|-----------|---------------|
| Sales Performance | Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event, Performance Achievement Snapshot History report |
| Sales Organization | (no missing DocTypes; all 6 linked) |
| Sales Organization | No missing reports (both linked) |
| Sales Credit Governance | (no missing DocTypes; Sales Credit Event already linked) |
| Sales Credit Governance | No missing reports (all 3 linked) |

Note: Quota Distribution Item, Performance Metric Policy, and Commission Target are child/supporting DocTypes and should not be exposed as independent navigation shortcuts.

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

- **Shortcuts**: Commission Plan, Commission Entry, Commission Settlement, Commission Period, Commission Settings
- **Additional Links**: Commission Target Achievement, Commission Target Progress Event
- **Reports**: Commission Register, Sales Person Commission Statement, Sales Partner Commission Statement, Commission Payable Aging, Commission Gl Reconciliation, Collection Based Commission, Payment Allocation Register, Commission by Item, Commission by Item Group, Commission by Plan, Returns And Clawbacks, Sales Person Performance, Commission Accrual Register, Settlement Register, Settlement Variance Report, Commission Expense Analysis, Gross Profit Vs Commission, Commission Roi By Item Group, Commission Target Performance, Target Achievement, Target Achievement Register, Slab Achievement, Commission Target Variance by Item Group, Commission Target Variance by Sales Person, Commission Target Variance by Sales Partner, Commission Component Register, Commission Payout Event History, Settlement vs Actual Payments, Recoverable Commission, Commission Target Progress Event Register
- **Cards**: Total Earned Commission, Total Payable Commission, Total Paid Commission, Outstanding Commission, Total Accrued Commission, Total Commission Entries (existing 6 attached cards; proposed future redesign may add Active Plans, Active Targets, Commission ROI as new cards in B2.4.4.2)
- **Charts**: Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner (existing 5 attached charts; proposed future redesign may add Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit as new charts in B2.4.4.2)

**Note:** Commission Target is NOT proposed as a shortcut or additional link. It is a child table (istable=1) and is managed through its owning document. Commission Target Achievement and Commission Target Progress Event are different, standalone DocTypes and remain as additional links.

### 5.2 Sales Performance Workspace

- **Shortcuts**: Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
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
| B2.4.4.1 | Workspace restructuring (4 workspaces, shortcuts, links, sidebars) | 4.0 review + B2.4.3.2.4 acceptance |
| B2.4.4.2 | Dashboard cards and charts per workspace | 4.1 review |
| B2.4.4.3 | Role-based visibility and permission alignment | 4.2 review |
| B2.4.4.4 | Navigation regression and smoke tests | 4.3 review |

No workspace JSON, database Workspace records, module definitions, roles, or permissions have been modified. This is discovery only.

---

## 10. Archived Candidate Review (725086e)

### Actual comparison results

| Candidate change | Verified finding |
|------------------|------------------|
| Sales Credit Event | Added to both Commission Management Workspace and Sidebar |
| Commission Accrual Register | Added to Commission Management Sidebar |
| Snapshot History | Added to Performance Workspace and Sidebar |
| Performance Measurement Diagnostic | Added to Performance Sidebar |
| Performance Target Progress Register | Added to Performance Sidebar |
| Credit Governance title | Normalized to Sales Credit Governance |
| Workspace role arrays | Preserved |
| Existing card/chart references | Preserved |
| Cross-workspace report duplicates | Still present (not removed) |
| Desk rendering | Not verified |

### Review notes

1. **Sales Credit Event placement**: The candidate adds it to both Commission Management Workspace and Sidebar. Its business ownership is Credit Governance. Adding it to Commission Management as well requires a documented justification. It should not be accepted simply because it exists in that Frappe module.
2. **Sidebar/embedded sidebar_items consistency**: Candidate rebuilds sidebar structures. Verify no schema or ordering regressions.
3. **Exact shortcut/report inventories**: Candidate has 8 shortcuts (vs proposed 6) and 33 report links (vs 30 Commission + 3 cross-module). Verify which additions are intentional.
4. **Cross-workspace duplicate removal**: Candidate does not remove the 3 cross-workspace report duplicates (Target Reconciliation, Assignment Coverage, Target Map).
5. **Preservation of workspace roles and metadata**: Role arrays and card/chart references are preserved.
6. **Frappe Desk rendering**: Not verified. Actual navigation behavior, role-specific visibility, and report access need testing.

The candidate is a partial navigation change, not a complete implementation of all proposed dashboard and governance improvements.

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

---

## 12. Dashboard Asset Reconciliation

### 12.1 Number Cards (12 total)

| # | Card Name | Status | Proposed Action |
|---|-----------|--------|-----------------|
| 1 | Total Earned Commission | Attached (Commission workspace) | Retain |
| 2 | Total Payable Commission | Attached (Commission workspace) | Retain |
| 3 | Total Paid Commission | Attached (Commission workspace) | Retain |
| 4 | Outstanding Commission | Attached (Commission workspace) | Retain |
| 5 | Total Accrued Commission | Attached (Commission workspace) | Retain |
| 6 | Total Commission Entries | Attached (Commission workspace) | Retain |
| 7 | Achieved Targets | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 8 | Active Targets | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 9 | Average Target Achievement | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 10 | Incomplete Target Records | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 11 | Targets At Risk | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |
| 12 | Targets Not Started | Not attached | Retain in Commission Management (Commission Plan document_type) or mark for retirement |

### 12.2 Dashboard Charts (11 total)

| # | Chart Name | Status | Proposed Action |
|---|-----------|--------|-----------------|
| 1 | Commission Trend | Attached (Commission workspace) | Retain |
| 2 | Commission by Beneficiary Type | Attached (Commission workspace) | Retain |
| 3 | Commission by Status | Attached (Commission workspace) | Retain |
| 4 | Commission by Sales Person | Attached (Commission workspace) | Retain |
| 5 | Commission by Sales Partner | Attached (Commission workspace) | Retain |
| 6 | Achievement by Sales Partner | Not attached | Retain in Commission Management (Report: Commission Target Variance by Sales Partner) |
| 7 | Achievement by Sales Person | Not attached | Retain in Commission Management (Report: Commission Target Variance by Sales Person) |
| 8 | Target Achievement by Item Group | Not attached | Retain in Commission Management (Report: Commission Target Variance by Item Group) |
| 9 | Target Performance by Commission Plan | Not attached | Retain in Commission Management (Custom: Target Performance by Commission Plan) |
| 10 | Target Status Distribution | Not attached | Retain in Commission Management (Custom: Target Status Distribution) |
| 11 | Target vs Actual by Period | Not attached | Retain in Commission Management (Report: Commission Target Performance) |

**Note 1:** The previously listed chart names (Commission by Month, Commission by Plan, Commission by Item Group, Settlement Status, Commission vs Gross Profit) do NOT match the actual Chart references in the current Workspace JSON. The correct attached chart names are: Commission Trend, Commission by Beneficiary Type, Commission by Status, Commission by Sales Person, Commission by Sales Partner.

**Note 2:** All six unattached Number Cards have `document_type: Commission Plan` in their JSON definitions. They are Commission-owned assets, not Performance-owned. They should be retained in Commission Management or explicitly marked for retirement. They must NOT be assigned to Sales Performance.

**Note 3:** All six unattached Dashboard Charts are Commission-oriented:
- 4 are Report-based: Commission Target Variance by Sales Partner, Commission Target Variance by Sales Person, Commission Target Variance by Item Group, Commission Target Performance
- 2 are Custom: Target Performance by Commission Plan, Target Status Distribution
They are Commission-owned assets and should be retained in Commission Management or explicitly marked for retirement. They must NOT be assigned to Sales Performance.
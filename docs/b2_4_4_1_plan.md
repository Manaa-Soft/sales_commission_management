# B2.4.4.1 — Workspace Restructuring Implementation Plan (Revised)

**Status:** Plan only. Not authorized for implementation.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith)
**Date:** 2026-12-28
**Revision:** R3 (corrected per reviewer feedback)
**Prerequisite:** B2.4.3.2.4 formal acceptance (4 Desk UI smoke checks) + B2.4.4.0 discovery acceptance

---

## 1. Current State Summary

### 1.1 Workspace Inventory (actual)

| Workspace | Shortcuts | Links (incl. breaks) | Cards | Charts | Roles |
|-----------|-----------|---------------------|-------|--------|-------|
| Sales Commission Management | 8 (6 DocTypes + 2 Reports) | 49 (6 breaks + 43 links) | 6 | 5 | System Manager, Commission Manager, Accounts Manager, Sales Manager |
| Sales Credit Governance | 0 | 6 (2 breaks + 4 links) | 0 | 0 | Commission Manager, Accounts Manager, System Manager |
| Sales Organization | 0 | 10 (2 breaks + 8 links) | 0 | 0 | Sales Organization Manager, Commission Manager, System Manager |
| Sales Performance | 0 | 11 (3 breaks + 8 links) | 0 | 0 | Sales Performance User, Sales Performance Manager, Commission Manager, Accounts Manager, System Manager |

### 1.2 Key Gaps

1. **Sales Performance**: Missing 6 user-facing standalone DocType shortcuts (Snapshot, Measurement Run, Owner Type, Scope Dimension, Source Event, Progress Event) + 1 admin-only DocType (Performance Achievement Migration Run, System Manager only) + 1 report (Snapshot History). Performance Metric Policy and Quota Distribution Item are child tables (no independent shortcut).
2. **Sales Credit Governance**: No shortcuts, no cards/charts. Underdeveloped.
3. **Sales Organization**: No shortcuts, no cards/charts. Underdeveloped.
4. **Sales Commission Management**: Mixes Commission and Performance items (3 cross-workspace report duplicates)
5. **Cross-workspace duplicates**: Target Reconciliation (Performance + Commission), Assignment Coverage (Org + Commission), Target Map (Org + Commission)
6. **Sidebar leak**: Sales Performance sidebar contains 6 Commission-side items (Commission Target, Commission Target Achievement, Commission Target Progress Event, Target Achievement, Commission Target Performance, Slab Achievement) and its Dashboard link points to Commission Target Performance.
7. **Commission Target**: Currently exposed as both a shortcut and an additional link in Commission Management sidebar. It is a child table (istable=1) and must be removed from all independent navigation destinations.

---

## 2. Planned Changes by Checkpoint

### 2.1 B2.4.4.1 — Workspace AND Sidebar restructuring: shortcuts, links, and sidebar items

**No cards, charts, or permission changes in this checkpoint.**

**Scope includes both:**
- Four Workspace JSON definitions (shortcuts, links, section breaks)
- Four standalone Sidebar JSON definitions (items, sections, dashboard link)

#### Sales Commission Management
- **Retain** existing 7 shortcuts (Commission Plan, Entry, Settlement, Period, Register, Payable Aging, Settings)
- **Remove** Commission Target from shortcuts (child table, not independently navigable)
- **Remove** Commission Target from additional links
- **Remove** 3 duplicate cross-workspace report links: Target Reconciliation, Assignment Coverage, Target Map
- **Verify** intended Commission report links against discovery (30 reports, exact names)
- **Commission Target Achievement**: retain as additional link (standalone DocType)
- **Commission Target Progress Event**: retain as additional link (standalone DocType)
- **Sales Credit Event**: keep in Sales Credit Governance as primary location; do NOT add to Commission Management without explicit business justification and authorization

#### Sales Commission Management Sidebar
- **Remove** Commission Target from "Commission Ledger" section (child table, not independently navigable)
- **Retain** Commission Target Achievement and Commission Target Progress Event
- **Remove** duplicate cross-workspace report links (Target Reconciliation, Target Map, Assignment Coverage) from "Reports" and "Organization Diagnostics" sections

#### Sales Performance
- **Add 11 shortcuts**: Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Note**: Quota Distribution Item and Performance Metric Policy are internal/supporting child DocTypes — no independent shortcut
- **Add 4 report links**: Performance Target Progress Register, Target Reconciliation, Performance Measurement Diagnostic, Performance Achievement Snapshot History

#### Sales Performance Sidebar
- **Remove** Commission Target, Commission Target Achievement, Commission Target Progress Event from "Targets" section (Commission-side leak)
- **Remove** Target Achievement, Commission Target Performance, Slab Achievement from "Reports" section (Commission-side leak)
- **Dashboard link**: No Performance Dashboard definition currently exists in the repository (only "Commission Target Performance" and "Sales Commission Management" Dashboards exist).
  - **Selected approach (Option A)**: Remove the incorrect Dashboard link from the Sales Performance Sidebar during B2.4.4.1. Keep the Sales Performance Home link pointing to the Sales Performance Workspace. This eliminates the cross-domain navigation leak immediately.
  - **B2.4.4.2 dependency**: Create the Performance-specific Dashboard definition during B2.4.4.2, attach approved Performance cards and charts, then add the new Dashboard link to the Performance Sidebar.
  - **Rationale**: Deferring removal until B2.4.4.2 would leave an explicitly identified cross-domain navigation leak in place throughout B2.4.4.1. Removing it now makes B2.4.4.1's navigation cleanup internally consistent.
- **Add** Performance Plan, Performance Plan Version, Performance Target, Quota Distribution, Performance Achievement, Performance Achievement Snapshot, Performance Measurement Run, Performance Owner Type, Performance Scope Dimension, Performance Source Event, Performance Target Progress Event
- **Add** report links: Performance Target Progress Register, Performance Measurement Diagnostic, Performance Achievement Snapshot History

#### Sales Organization
- **Add 6 shortcuts**: Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment
- **Add 2 report links**: Assignment Coverage, Target Map

#### Sales Organization Sidebar
- **No changes needed** — already correctly scoped to Organization items

#### Sales Credit Governance
- **Add 1 shortcut**: Sales Credit Event
- **Add 3 report links**: Sales Credit Register, Collection Attribution Register, GL Component Reconciliation

#### Sales Credit Governance Sidebar
- **No changes needed** — already correctly scoped to Credit Governance items

### 2.2 B2.4.4.2 — Dashboard cards and charts (separate checkpoint)

- Sales Commission Management: 6 attached cards + 5 attached charts (already present). 6 additional unattached cards and 6 additional unattached charts are Commission Plan-based and Commission report-based respectively; they remain in Commission Management or are marked for retirement. They are NOT assigned to Performance.
- Sales Performance: 5 cards, 3 charts (new)
- Sales Organization: 4 cards, 2 charts (new)
- Sales Credit Governance: 4 cards, 3 charts (new)

### 2.3 B2.4.4.3 — Role-based visibility and permission alignment (separate checkpoint)

- Role allowlists already exist in workspace metadata
- Verify runtime visibility matches intended matrix
- No DocType permission changes without explicit authorization

### 2.4 B2.4.4.4 — Navigation regression and smoke tests (separate checkpoint)

- Verify all shortcuts/links resolve
- Verify role-based visibility
- Verify no cross-workspace duplicates
- Desk smoke tests

---

## 3. Role-to-Workspace Visibility Matrix (proposed, for B2.4.4.3)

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

## 3.5 Execution Safeguards (non-blocking clarifications)

1. **Preserve Target Reconciliation in Performance Sidebar**: Target Reconciliation is already present in the Sales Performance Sidebar and is being removed only from Commission Management navigation. The implementation must NOT remove it from Performance.
2. **Exclude Performance Achievement Migration Run from general navigation**: This DocType is System Manager-only (admin-operational). It must NOT be added as a user-facing shortcut or link in any workspace or sidebar.

## 4. Implementation Boundaries

1. No microservices, separate apps, or separate databases.
2. No ERPNext/Frappe core edits.
3. No DocType permission changes without explicit authorization.
4. No workspace JSON modifications until B2.4.4.1 is authorized.
5. No role or permission changes without review.
6. Preserve all 10 accepted invariants from B2.4.4.0.
7. Cards and charts are B2.4.4.2 scope, not B2.4.4.1.
8. Role-based visibility is B2.4.4.3 scope, not B2.4.4.1.
9. Sidebar JSON modifications are B2.4.4.1 scope (explicitly included).

---

## 5. Deferred Verification Debt (carried forward)

1. Unauthorized user native submit denial
2. Out-of-scope SPM native submit denial
3. Real review-service-to-submission workflow with different users
4. Out-of-scope SPM native cancellation denial
5. CM/AM effective runtime permission verification

---

## 6. Prerequisites for Implementation

- B2.4.3.2.4 formal acceptance (4 Desk UI smoke checks)
- B2.4.4.1 explicit authorization
- Review of archived candidate (`archive/b2.4.4.1-navigation-candidate`, `725086e`) against accepted discovery

**Status:** Plan only. Not authorized for implementation. No files modified.

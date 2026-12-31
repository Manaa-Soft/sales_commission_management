# Architecture

## Overview

`sales_commission_management` is a Frappe app for ERPNext. It plugs into the Sales Invoice, POS Invoice and Payment Entry lifecycles through `doc_events` hooks. It does not modify core code.

The app has two engines that share the invoice:

- The **commission engine** calculates commission per invoice item and contributor. It persists `Commission Entry` documents and it reverses them on cancellation, return and payment changes. Settlement and accrual documents create HRMS or ERPNext accounting documents.
- The **incentive engines** record what a sale belongs to (dimensions), who gets credit (sales credit), how targets are measured (performance) and what is paid for it (incentive). They implement `docs/plan-sales-performance-incentive.md` as separate service modules with their own contracts. The durable `Sales Credit Event` ledger connects them to real invoices.

## Module layout

```
sales_commission_management/                 # app root (hooks.py lives here)
├── hooks.py                                 # app metadata, doc_events, scheduler, patches
├── modules.txt
└── sales_commission_management/             # Python package (import root)
    ├── api.py                               # whitelisted API endpoints
    ├── utils.py                             # currency precision, privileged roles
    ├── attribution.py                       # historical attribution statuses
    ├── item_attribution.py                  # v7 item-level plan resolution + snapshot
    ├── plan_versioning.py                   # frozen Commission Plan Versions
    ├── target_resolution.py                 # Stage 1: independent target resolution
    ├── target_progress.py                   # target KPI progress events
    ├── target_performance.py                # target achievement aggregation
    ├── effective_dating.py                  # Stage 2: shared date windows
    ├── organization.py                      # Stage 2: organization resolution as of a date
    ├── transaction_dimensions.py            # Stage 3: frozen region/item/attribution
    ├── sales_credit.py                      # Stage 4: credit events, roll-up, reversals
    ├── performance_engine.py                # Stage 5: measurement, attainment, quota
    ├── incentive_engine.py                  # Stage 6: direct commission, override
    ├── incentive_governance.py              # Stage 7: reconcile, replay, period close
    ├── credit_ledger.py                     # durable Sales Credit Event persistence + hooks
    ├── report_utils.py
    ├── status.py
    ├── payout/                              # settlement, payout events, recovery, GL
    ├── doctype/                             # one folder per DocType (see docs/doctypes.md)
    ├── report/                              # 29 Script Reports
    ├── workspace/                           # desk workspace
    ├── print_format/, dashboard_chart/, number_card/, sidebar/
    └── tests/                               # cross-doctype test modules
```

## Data flow: commission

1. A user creates a **Commission Plan** with rules, and optionally slabs, contributors and targets.
2. A Sales Invoice or POS Invoice is submitted.
3. `generate_commission_entries(doc, method)` runs:
   - The native-overlap guard checks for overlapping HRMS commission payouts.
   - **New documents (v7)**: `item_attribution.resolve_item_components` resolves each invoice item against every applicable Commission Plan. Plans compete inside a stack group (`BASE` for No Stacking, or an explicit `stack_group`). Different groups earn together. The winning components are frozen on the invoice with their Plan Version, rule, contributors and earning event. They are then executed per component: On Invoice Submit at submit, On Payment at Payment Entry, On Delivery at Delivery Note, POS at submit. External Sales Partner commission is an independent `EXTERNAL_PARTNER` component.
   - **Historical or pre-cutover documents**: the legacy single-plan resolver `_resolve_plan(customer, customer_group, territory, company, posting_date)` picks one plan, and `_match_rule(plan, item_code, item_group)` matches its rules. This path only interprets old snapshots.
   - Basis (Net Total, Gross Profit, Fixed Amount), commission (percentage, fixed per unit, line or invoice, slabs), floor, cap and currency conversion are shared through `_compute_component_amounts`. Each contributor gets its own `Commission Entry` with plan, Plan Version, stack group and attribution id.
4. On cancellation, `reverse_commission_entries` creates negative clawback entries.
5. On a return invoice, `handle_return_invoice` creates proportional adjustments that reference the original invoice and entry.
6. Payment Entry submit and cancel trigger `update_commission_payment_status`. It updates collection eligibility (`collection_eligible_amount`), which is separate from actual payout (`settled_amount`).
7. **Commission Settlement** documents fetch eligible entries, reserve balances, and create Additional Salary (internal) or Purchase Invoice (external) documents. Cancellation reverses reservations and the accrued-liability Journal Entry.
8. **Commission Accrual Batch** documents create a balanced Journal Entry (debit Commission Expense, credit Accrued Liability) for the selected entries.
9. **Commission Period** documents support open, close and reopen, with audit fields and a mandatory reopen reason.
10. **Commission Target Progress Event** records append-only per-target KPI movements. **Commission Payout Event** tracks beneficiary payouts. **Commission GL Idempotency** enforces database-level uniqueness for recovery postings.

## Data flow: incentive architecture

The stages are independent. Each one consumes the frozen output of the stage before it and never re-resolves live configuration.

| Stage | Module | Contract |
|---|---|---|
| 1 | `target_resolution.py` | Resolve applicable frozen plan versions, targets and beneficiaries independently of commission components. |
| 2 | `effective_dating.py`, `organization.py` + organization DocTypes | Answer organizational questions as of a date: seat holder, unit members, roll-ups, alignment. |
| 3 | `transaction_dimensions.py` | Freeze region, item group, customer group, channel and seller seats of each item row into the v7 snapshot. Ambiguous alignment fails closed. |
| 4 | `sales_credit.py` | Immutable credit events with a deterministic identity. Direct and split credit, partner policy, controlled manager roll-up, reversals and ledger validation. |
| 5 | `performance_engine.py` | Measure each basis, evaluate attainment, validate and resolve quota distribution. |
| 6 | `incentive_engine.py` | Direct commission with accelerators, and the manager override. |
| 7 | `incentive_governance.py` | Reconcile, replay, period-close evidence and batching. |
| Ledger | `credit_ledger.py` + `Sales Credit Event` | Persist Stage 4 events from the frozen snapshot on invoice submit, and post linked reversals on cancel. |

Guiding rule from the plan: a sale is a fact, sales credit is an attribution, target achievement is a measurement, and commission is a financial obligation. They stay four different records.

## Key design decisions

- **No core modification**. All integration uses `doc_events` and scheduler hooks.
- **One entry per invoice item and contributor**, so attribution stays auditable.
- **Read-only generated fields**. `Commission Entry` fields are read-only, and entries are immutable records.
- **Append-only reversal**. Negative entries preserve the audit trail instead of deleting it. A `Sales Credit Event` is never cancelled. Cancellation of its source posts a linked reversal event.
- **Frozen configuration is mandatory**. Historical processing never reads live plan settings, today's organization alignment or a changed policy version.
- **Database-enforced identity**. Ledger rows are unique on their deterministic identity hash, and a retry resolves the existing row instead of inserting a second one.
- **Multi-currency storage**. Commission is stored in company currency, and the transaction currency and exchange rate snapshot are preserved.
- **Separated balance model**. Earned, collection-eligible, reserved, settled and available balances are tracked independently.
- **Collection event audit trail**. Immutable `Commission Collection Event` records track each payment event with proportional eligibility deltas and idempotency keys.

## Extension points

- The `Commission Contributor` child table supports per-plan contributor configuration.
- `recompute_period_slabs()` is the daily slab-attainment recalculation hook.
- Add commission bases by extending the matching logic in `commission_entry`.
- Add settlement methods in `Commission Settlement`.
- Feed the incentive engines from a new source by building the Stage 4 event contract. Do not read live configuration inside a frozen stage.

## Module boundaries (Phase 2)

Four Frappe Modules live in one app. A module is packaging and navigation, never a security boundary.

| Module | Package | Workspace | Scope |
|---|---|---|---|
| Sales Commission Management | `sales_commission_management` | Sales Commission Management | Existing commission, collection, accrual, settlement, payout and recovery DocTypes |
| Sales Performance | `sales_performance` | Sales Performance | Performance plans, targets, quota distribution, achievement and reviews |
| Sales Organization | `sales_organization` | Sales Organization | Positions, assignments, units, relationships and territory alignment |
| Sales Credit Governance | `sales_credit_governance` | Sales Credit Governance | Sales credit ledger, credit policy and governance |

Rules:

- Existing DocTypes keep their module until a dedicated, tested move phase. Phase 2 adds only the modules and their workspace shells.
- `module.txt` files are not used by Frappe v17, so none are created.
- The module is named "Sales Credit Governance" (not "Sales Credit & Governance") because a module name with `&` cannot become a Python package.
- Workspace visibility is public for now. Role-based visibility arrives with the Phase 3 role model, and permissions stay DocType- and record-level.
- `tests.test_module_scaffolding` proves that the modules are discoverable after migrate, that every workspace link resolves to an existing DocType or Report, and that no DocType has moved.

## Target progress ledger (Stage 2 of the commission-target work)

- Immutable ledgers: Commission Target Progress Event (KPI movements) and Commission Collection Allocation Event (collection allocation movements).
- Invoice and POS submit and cancel hooks create or reverse KPI progress events (append-only). Collected Net Sales is driven by allocation events only.
- `target_performance` defaults to legacy Commission Entry aggregation. Explicit Event aggregation (`aggregation_mode="event"`) and Commission Target Progress Event history remain available for diagnostics and controlled evaluation.
- Guards: a target config-hash mismatch or incomplete evidence marks the bucket incomplete. Credit-affecting target changes and target or plan deletion are blocked when progress-event history exists.
- Slab, financial isolation, payout, accrual and settlement behavior remain gated. See `docs/stage2-target-progress-ledger-status.md`.


---

## Migrated from `b2_3_0_discovery.md`

# B2.3.0 — Historical Achievement Migration: Discovery & Contract

**Status:** Discovery only. No migration executed. No legacy fields removed.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith, tip b7c7284 + B2.1/B2.2 changes)

## 1. Inventory of legacy Performance Achievements

### 1.1 Counts

| Metric | Value |
|---|---|
| Total Performance Achievement records | 7 |
| Submitted / Approved (approval_status = Approved) | 0 |
| Reviewed (approval_status = Reviewed) | 0 |
| Draft (approval_status = Draft) | 7 |
| Archived (active_projection_key is null/empty) | 1 |
| Active projections (active_projection_key set) | 6 |
| Distinct performance targets | 7 |
| Duplicate (target, as_of_cutoff) groups | 0 |
| Missing measurement_evidence_hash | 0 |
| Missing event_set_hash | 1 (the archived legacy record) |
| Missing knowledge_cutoff | 1 (the archived legacy record) |
| Existing Performance Achievement Snapshots | 6 (all docstatus=1, created during B2.2 testing) |
| Progress Events | 128 |

### 1.2 Records

| Name | Target | approval_status | is_projection | active_projection_key | measurement_status | event_set_hash | Notes |
|---|---|---|---|---|---|---|---|
| PA-2026-0003 | PT-2026-0001 | Draft | 1 | (null) | Complete | (null) | Legacy record from 2026-12-24; pre-B2.1, missing event_set_hash/knowledge_cutoff |
| PA-2026-0004 | PT-2026-0002 | Draft | 1 | PT-2026-0002 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0005 | PT-2026-0003 | Draft | 1 | PT-2026-0003 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0010 | PT-2026-0008 | Draft | 1 | PT-2026-0008 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0011 | PT-2026-0009 | Draft | 1 | PT-2026-0009 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0012 | PT-2026-0010 | Draft | 1 | PT-2026-0010 | Complete | EVT-HASH-1 | B2.1 projection |
| PA-2026-0013 | PT-2026-0011 | Draft | 1 | PT-2026-0011 | Complete | EVT-HASH-1 | B2.1 projection |

### 1.3 Legacy approval fields

All 7 records have `approved_by`, `approved_on`, `approved_evidence_hash` = null. None were ever approved under the legacy lifecycle. `review_notes` is null on all.

### 1.4 Existing Snapshots (test artifacts)

6 submitted Snapshots exist (PAS-2026-0001..0002, 0007..0010), all docstatus=1, created during B2.2 testing. These reference PT-2026-0002..0003 and PT-2026-0008..0011. They must not be overwritten by migration (idempotency).

### 1.5 Assessment

In this database there are **no approved legacy Achievements** to migrate. All Performance Achievement records are Draft projections created during B2.1/B2.2 development. The B2.3 migration, when implemented, will find 0 eligible records in this environment. The migration logic is still required for the general case (deployments with approved historical Achievements) and for future data.

## 2. Eligibility policy

### 2.1 Qualifying records

A legacy Performance Achievement qualifies for migration **only if**:
- `approval_status == "Approved"` (legacy approval recorded), AND
- `approved_by` is not null, AND
- `approved_on` is not null, AND
- `measurement_evidence_hash` is not null/empty.

### 2.2 Excluded records

| Record type | Reason | Handling |
|---|---|---|
| Draft (approval_status = Draft) | Never approved; no historical approval to preserve | Excluded from migration; remains as current projection |
| Reviewed only (approval_status = Reviewed) | Review is not approval | Excluded |
| Archived (active_projection_key is null) | Projection replaced; historical record only | Excluded unless explicitly approved for recovery |
| Missing measurement_evidence_hash | Cannot prove what was approved | Excluded; logged as rejected |
| Missing event_set_hash or knowledge_cutoff | Reconstructed evidence incomplete | Excluded or migrated with explicit "incomplete evidence" marker (see §4) |

### 2.3 Incomplete historical evidence

For an approved legacy record that lacks event_set_hash or knowledge_cutoff (pre-B2.1 records), the migration must NOT fabricate these values. Options:
- **Option A (recommended):** Exclude such records from automatic migration; require manual review and a controlled exception path.
- **Option B:** Migrate with null/empty evidence fields and `measurement_status` set to "No Evidence" or "Incomplete", clearly marked as reconstructed with missing provenance.

The migration must never mark reconstructed evidence as Complete/Covered.

## 3. Deterministic migration identity

- Each eligible legacy record maps to **exactly one** Snapshot.
- Idempotency key: `(legacy_achievement_name)` — stored in `legacy_achievement` link on the Snapshot. Re-running migration checks for an existing Snapshot with `legacy_achievement == legacy_name`; if found, skip (do not create duplicate, do not overwrite).
- Migration must not overwrite existing Snapshots (including those created by the normal lifecycle).
- `revision_no` allocation: use `_next_revision(target)` with target-row lock (monotonic, never reused).
- `supersedes_snapshot`: null (migration does not create successor lineage automatically).
- `legacy_achievement`: set to the original Achievement name.

## 4. Evidence provenance

Clearly distinguish:
- **Recorded evidence** (B2.1+ records): event_set_hash, knowledge_cutoff, coverage_run, measurement_evidence_hash all populated from actual Progress Events.
- **Reconstructed evidence** (pre-B2.1 records): some or all of these fields may be null. The migration must preserve nulls as-is, NOT fabricate values. The Snapshot's `measurement_status` should reflect the actual recorded state (Complete/Incomplete/No Evidence) based on what exists, not be upgraded.

Rules:
- Do not manufacture historical event hashes.
- Do not manufacture knowledge cutoffs or coverage evidence.
- If evidence is unavailable, represent it explicitly (null fields + appropriate measurement_status).
- `approved_evidence_hash` captures the legacy record's `measurement_evidence_hash` verbatim (not recomputed).

## 5. Field mapping (legacy Achievement → Snapshot)

| Legacy Achievement field | Snapshot field | Notes |
|---|---|---|
| name | legacy_achievement | Source link |
| performance_target | performance_target | |
| target_version | plan_version | |
| config_hash | config_hash | |
| company | company | |
| owner_type | owner_type | |
| target_owner | target_owner | |
| metric | metric | |
| measurement_basis | measurement_basis | |
| period_from | period_from | |
| period_to | period_to | |
| target_amount | target_value | |
| achieved_amount | achieved_amount | |
| achieved_quantity | achieved_quantity | |
| currency | currency | |
| uom | uom | |
| attainment_raw_pct | attainment_raw_pct | |
| attainment_pct | attainment_pct | |
| measurement_status | measurement_status | Preserved verbatim |
| coverage_status | coverage_status | |
| event_count | active_event_count | |
| complete_event_count | complete_event_count | |
| unresolved_event_count | incomplete_event_count (+ error count if applicable) | |
| as_of_cutoff | effective_cutoff | |
| knowledge_cutoff | knowledge_cutoff | May be null for pre-B2.1 records |
| measurement_evidence_hash | measurement_evidence_hash | Preserved verbatim |
| event_set_hash | event_set_hash | May be null for pre-B2.1 records |
| aggregation_version | aggregation_version | |
| coverage_run | coverage_run | |
| coverage_established_on | coverage_established_on | |
| measurement_diagnostic | measurement_diagnostic | |
| approved_by | approved_by | Preserved |
| approved_on | approved_on | Preserved |
| approved_evidence_hash | approved_evidence_hash | Preserved verbatim |
| review_notes | review_notes | |
| (none) | reviewed_by | Set to approved_by (legacy reviewer ≈ approver) or null |
| (none) | reviewed_on | Set to approved_on |
| (none) | revision_no | Allocated via _next_revision (monotonic) |
| (none) | supersedes_snapshot | null |
| (none) | docstatus | 1 (Submitted) — only if legacy was Approved |

## 6. Rollback and audit design

### 6.1 Dry-run mode

Migration must support a dry-run flag that:
- Computes the full migration report (migrated/skipped/rejected/failed counts).
- Does NOT create any Snapshot records.
- Does NOT modify any Achievement records.
- Logs per-record decisions and reasons.

### 6.2 Migration report

Per-run report containing:
- Run ID, timestamp, operator.
- Counts: total legacy, eligible, migrated, skipped, rejected, failed.
- Per-record entries: legacy name, target, decision (migrated/skipped/rejected/failed), reason, new Snapshot name (if migrated), error (if failed).
- Idempotency: on re-run, already-migrated records are reported as "skipped (already migrated)".

### 6.3 Transaction boundaries

- Each Snapshot creation is its own transaction (commit per record) so a single failure doesn't roll back the entire batch.
- The original legacy Achievement is never modified (no writes to Achievement table).
- Progress Events are never modified.
- If a Snapshot creation fails mid-way, the partial Snapshot must be rolled back (transaction rollback per record).

### 6.4 Rollback

- Since original records are never modified, rollback = delete the migrated Snapshots (by legacy_achievement link) and re-run discovery.
- A `rollback_migration(run_id)` function deletes all Snapshots created by that run (identified by a migration marker) and logs the action.
- Rollback must not delete Snapshots created by the normal lifecycle (only those with legacy_achievement set and a migration run marker).

### 6.5 Audit

- Migration run records stored in a new `Performance Achievement Migration Run` log (or reuse a generic migration log).
- Each migrated Snapshot's `legacy_achievement` link provides traceability.
- Migration is idempotent: re-running produces the same result without duplicates.

## 7. Implementation boundaries (B2.3)

- Do NOT migrate records in B2.3.0 (discovery only).
- Do NOT remove legacy approval fields (approval_status, approved_by, approved_on, approved_evidence_hash, review_notes).
- Do NOT archive original Achievement records.
- Do NOT change reports, APIs, workspaces, or sidebar.
- Do NOT automatically submit migrated Snapshots merely because legacy was approved — migration must explicitly set docstatus=1 only for approved legacy records, preserving the distinction.

## 8. Next checkpoint

B2.3.0 deliverables complete. Awaiting review and authorization to implement B2.3.1 (migration execution) in a separate checkpoint.
PYEOF


---

## Migrated from `b2_4_0_consumer_inventory.md`

# B2.4.0 — Consumer Inventory & Integration Contract

**Status:** Discovery only. No consumer implementation changes.
**App:** sales_commission_management (branch feature/enterprise-spm-modular-monolith, tip 5087ff0)

## 1. Authoritative source separation (mandatory)

| Consumer purpose | Authoritative source |
|---|---|
| Current achievement and attainment | `Performance Achievement` projection (`is_projection=1`, `active_projection_key` set) |
| Approved historical result | Submitted `Performance Achievement Snapshot` (`docstatus=1`) |
| Historical approval provenance | Snapshot `legacy_*` fields (legacy_approval_status, legacy_approved_by, legacy_approved_on, legacy_approved_evidence_hash) |
| Measurement history / lineage | Performance Progress Event ledger (`tabPerformance Target Progress Event`) |
| Migration audit | Performance Achievement Migration Run |
| Current projection identity | `active_projection_key`, `event_set_hash`, `projection_version` on Achievement |

**Rule:** A Draft projection must never be treated as an approved historical result. Legacy `approval_status` on Achievement is deprecated and must not be used as the new Snapshot approval authority.

## 1.1 Three result categories (mandatory distinction)

| Result category | Source | Meaning |
|---|---|---|
| Current measured position | `Performance Achievement` projection | Latest current measurement |
| Native approved historical result | Submitted `Performance Achievement Snapshot` | Approved through the new lifecycle |
| Legacy-approved historical provenance | Snapshot `legacy_*` fields | Previously approved under the legacy lifecycle, **not** newly submitted |

A legacy record that was previously approved must **not** appear as natively approved under the new lifecycle. Reports and APIs must label the third category explicitly, not combine it with submitted Snapshots.

## 2. Consumer inventory

### 2.1 Reports

| Report | Location | Current Achievement/Snapshot usage | Required change (B2.4) |
|---|---|---|---|
| `target_reconciliation` | `sales_performance/report/target_reconciliation/` | Queries Achievement counts by performance_target | Query both Achievement (current) and Snapshot (approved) counts; label which is which |
| `performance_measurement_diagnostic` | `sales_performance/report/performance_measurement_diagnostic/` | Uses `_measure_performance_target` (prospective) | Label as prospective measurement; do not persist |
| Progress Register (if exists) | — | Not yet wired | Add event lineage columns (event_key, calculation_status, reverses_event) |

### 2.2 APIs / whitelisted functions

| Function | Location | Purpose | Required change |
|---|---|---|---|
| `measure_performance_target()` | performance_measurement.py | Read-only diagnostic measurement | Clarify as diagnostic (prospective, not persisted); unchanged |
| `rebuild_performance_achievement()` | performance_measurement.py | Rebuild projection (delegates to service) | Keep; unchanged |
| `review_achievement()` | performance_achievement.py | Legacy approval (deprecated) | Replace with `review_snapshot()` + native submit on Snapshot (B2.4) |
| `rebuild_current_achievement()` | performance_achievement_service.py | New projection entry point | New; used by refresh |
| `create_achievement_snapshot()` | performance_achievement_snapshot_service.py | Capture projection | New; expose via API if needed |
| `review_snapshot()` | performance_achievement_snapshot_service.py | Record review | New |
| `validate_snapshot_for_submission()` | performance_achievement_snapshot_service.py | Submission validation | New |
| `revoke_snapshot()` | performance_achievement_snapshot_service.py | Authorized cancellation | New |
| `create_successor_snapshot()` | performance_achievement_snapshot_service.py | Successor revision | New |
| `migrate_legacy_achievements()` | performance_achievement_migration_service.py | Migration (dry-run/execute) | Keep admin-only |
| `rollback_migration()` | performance_achievement_migration_service.py | Reversal | Keep admin-only |

### 2.3 DocType links / workspace / navigation

| Consumer | Location | Current state | Required change (B2.4) |
|---|---|---|---|
| Performance Achievement sidebar | workspace | Linked from Performance Target | Add Snapshot shortcut |
| Performance Target links | Performance Target form | Achievement link group | Add Snapshot link group |
| Workspace sidebar | sidebar config | Achievement navigation | Add Snapshot navigation |
| Achievement `legacy_achievement` link | (none on Achievement) | N/A | Not added (Snapshot has legacy_achievement) |

### 2.4 Permissions

| Role | Current Achievement access | Required Snapshot access |
|---|---|---|
| System Manager | Full (CRUD, submit, cancel) | Full (CRUD, submit, cancel, revoke, migrate) |
| Sales Performance Manager | Full (CRUD, submit, cancel) | Full (CRUD, submit, cancel, revoke) |
| Sales Performance User | Read only | Read only (no review/submit/cancel) |
| Commission Manager | Read (portfolio) | Read (portfolio) |
| Accounts Manager | Read (portfolio) | Read (portfolio) |

Segregation of duties: reviewer ≠ submitter (enforced in controller).

### 2.5 List views / filters

| DocType | Filter needed |
|---|---|
| Performance Achievement Snapshot | Filter by docstatus (Draft/Submitted/Cancelled), performance_target, migration_status |
| Performance Achievement | Filter by is_projection, active_projection_key (current vs archived) |

## 2.5 Measurement lineage vs. Snapshot lineage

- **Progress Event ledger** establishes measurement evidence: source, reversal, supersession, calculation status. Exposed via Progress Register event-lineage columns.
- **Snapshot** `supersedes_snapshot` and `revision_no` establish approval-record revision lineage. Exposed via Snapshot history.
- Neither is a substitute for the other. Reports must not conflate measurement lineage with approval lineage.

## 3. Consumer separation rules

1. **Reports must query Achievement for current position and Snapshot for approved history.** Never use Achievement.approval_status (deprecated) as the approval authority.
2. **APIs exposing approved results** must read from submitted Snapshots, not Draft projections.
3. **List views** must distinguish current projections (Achievement, is_projection=1) from archived ones (active_projection_key null).
4. **Workspace/navigation** must link to both Achievement (current) and Snapshot (approved history).
5. **Permissions** must preserve read-only Performance Users vs authorized Managers for review/submit/cancel/revoke.

## 3.5 Portfolio-read permissions (precise)

| Role | Access |
|---|---|
| System Manager | Full authorized administration |
| Sales Performance Manager | Performance management and lifecycle actions (review, submit, cancel, revoke) |
| Sales Performance User | Read-only |
| Commission Manager | Scoped portfolio read (document-level + API/report-level, not unrestricted DB reads) |
| Accounts Manager | Scoped portfolio read (document-level + API/report-level, not unrestricted DB reads) |

Commission/Accounts Managers must not receive unrestricted access. Document-level and API/report-level authorization must be enforced server-side, not only hidden UI controls.

## 3.6 Report semantics (target_reconciliation)

Define separate measures (never additive):
- Current projection count (Achievement, is_projection=1, active key set).
- Current measurement status and attainment (from Achievement).
- Native submitted Snapshot count.
- Latest submitted revision (where applicable).
- Legacy-approved provenance count (Snapshots with legacy_achievement set).
- Migration/reversal status where relevant.

Current Achievement amounts must NOT be added to Snapshot amounts — they represent different lifecycle points.

List-view current-projection condition: `is_projection = 1 AND active_projection_key = performance_target`. Archived/inactive records labelled separately.

`performance_measurement_diagnostic`: label as diagnostic/prospective; never present as approved historical evidence.

## 4. Out of scope for B2.4

- Historical migration execution (B2.3, pending).
- Legacy field removal (B2.5).
- Territory/regional scope (B1.8-B1.10).
- Commission engine changes.

## 5. Next steps

B2.4.0 discovery complete. Implementation (B2.4.1+) pending B2.3 closure and B2.4.0 review. No consumer code changes made in this checkpoint.
PYEOF


---

## Migrated from `AI_AGENT_ENTERPRISE_SPM_IMPLEMENTATION_PLAN.md`

# AI Coding Agent Implementation Plan
## Evolving `sales_commission_management` into an ERPNext-style Enterprise Sales Performance & Incentive Platform

**Repository:** `Manaa-Soft/sales_commission_management`  
**Starting branch:** `feature/improvment_commission`  
**Repository snapshot reviewed for this plan:** `054388c6262f50efa81ed41008c0e9c56c202bdd` (branch head verified on 2026-12-17)
**Prior architecture baseline:** `c7746ea1fbfee5ada5ab50d90cfe7086d4e7fc08`  
**Architecture:** one Frappe app, one database, modular monolith, separate Frappe Modules and Workspaces  
**Primary rule:** evolve the existing application incrementally. Do not rewrite the commission engine or replace ERPNext core behavior.

---

# 0. Instructions to the coding agent

You are the implementation agent for this repository. Your task is to deliver a production-grade, ERPNext-native Sales Performance and Incentive Management application while preserving the existing commission, collection, accounting, settlement, payout and recovery behavior.

## 0.1 Non-negotiable engineering rules

1. **Modular monolith only.** Keep one installable Frappe app named `sales_commission_management`. Do not create microservices, separate apps, separate databases, network APIs between modules, or duplicated copies of ERPNext transactions.
2. **No ERPNext/Frappe core edits.** Implement through this app's DocTypes, controllers, services, hooks, reports, workspaces, permissions and patches.
3. **Protect the existing commission engine.** `Commission Entry` remains the financial commission ledger. Existing calculation, collection, accrual, settlement, payout, recovery and GL behavior must remain compatible.
4. **Do not conflate business facts.** A source transaction is a fact; sales credit is attribution; performance is measurement; commission is a financial obligation; payout is settlement of that obligation. Each has its own lifecycle and evidence.
5. **Do not double-count sales.** Team/manager roll-ups and multiple targets must never inflate company actual sales. A source line can qualify for multiple targets without becoming multiple company sales.
6. **Frozen evidence only for historical processing.** Never re-resolve current plans, positions, territories, relationships, or policies when replaying an old transaction. Read the source document's immutable snapshot and frozen policy versions.
7. **Append-only financial and attribution evidence.** Do not edit/delete submitted ledger events to correct history. Use linked compensating events/reversals.
8. **Fail closed.** Ambiguous attribution, missing currency/UOM, missing owner evidence, invalid allocation, unsupported scope, missing policy version, or broken identity must produce an explicit error/incomplete result. Never silently coerce, choose the first candidate, or widen scope.
9. **Test first.** Add a failing test before implementation. Preserve RED/GREEN evidence in the commit body or test report.
10. **Small, reviewable changes.** One phase or vertical slice per commit/PR. Do not combine a module reorganization, data migration, and financial workflow rewrite in one patch.
11. **No premature feature enablement.** New production paths are disabled by default and require explicit cutover/configuration, reconciliation and rollback tests before activation.
12. **No unverified claims.** Distinguish tests run on the developer site, tests run in CI, static checks and tests not yet run. A quiet log is not a passing test; require process exit code zero and a final test summary.

## 0.2 Required workflow for every implementation slice

For each slice, follow this sequence:

1. Read the relevant implementation, DocType JSON, controller, hooks, permissions, tests and documentation.
2. Write down the existing behavior and the behavior that must not change.
3. Define the contract and invariants before writing implementation code.
4. Add the smallest failing unit/integration test that demonstrates the required behavior.
5. Run that test and record the expected RED result.
6. Implement the smallest app-only change.
7. Run the focused tests, related regression tests, `ruff`, and applicable Frappe semgrep rules.
8. Inspect the diff for unintended changes, SQL/permission issues, transaction commits, migration hazards and legacy behavior changes.
9. Update the living documentation and migration notes.
10. Commit with the test commands and RED/GREEN evidence. Do not push unless instructed.
11. Move to the next slice only when its acceptance criteria are met.

---

# 1. Target product and architecture

## 1.1 Product outcome

The application should feel like one integrated ERPNext application, but users should see separate business modules appropriate to their work:

1. **Commission Management** — commission plans, calculations, commission ledger, collections, accruals, settlements, payouts, recoveries and finance reconciliation.
2. **Sales Performance** — independent performance plans, targets, quotas, measurement, attainment, reviews and performance dashboards.
3. **Sales Organization** — positions, assignments, teams/organization units, relationships, territory and coverage alignment.
4. **Sales Credit & Governance** — attribution ledger, credit policies, reconciliation, replay, audit evidence and period controls. This is primarily an administrative/manager module, not a normal salesperson workspace.

The modules share services and the same ERPNext source documents. They are not separate applications.

## 1.2 Logical architecture

```text
                         ONE FRAPPE APP
                  sales_commission_management
                                |
       +------------------------+-------------------------+
       |                        |                         |
 Commission Management   Sales Performance       Sales Organization
       |                        |                         |
 Commission Plan          Performance Plan          Position
 Commission Entry         Performance Target        Assignment
 Collection                Quota Distribution        Organization Unit
 Accrual / Settlement      Achievement               Relationships
 Payout / Recovery         Performance Period         Territory Alignment
       |                        |                         |
       +------------------------+-------------------------+
                                |
                      Sales Credit & Governance
                                |
                   Sales Credit Event Ledger
                                |
                  Frozen transaction evidence
                                |
       +------------------------+-------------------------+
       |                        |                         |
 Sales Invoice             POS Invoice              Delivery Note
 Payment Entry             Journal Entry            ERPNext GL / HRMS
```

This is a logical separation, not a requirement that every source passes through every engine. Direct commission eligibility and performance eligibility remain independent.

## 1.3 Domain ownership and source of truth

| Domain | Authoritative record | Must not become |
|---|---|---|
| Commercial fact | ERPNext source document and its submitted item rows | Sales Credit Event or Commission Entry |
| Transaction classification | Frozen item attribution/dimension snapshot | Live current territory/position lookup |
| Sales attribution | Sales Credit Event | A payable commission ledger |
| Target progress | Existing target progress event ledger, extended only after a compatibility audit | A duplicate progress ledger without a migration reason |
| Performance definition | First-class Performance Plan/Version/Target | A Commission Plan child row |
| Performance result | Rebuildable, versioned Performance Achievement | A manually editable substitute for source events |
| Commission obligation | Commission Entry | Sales Credit Event or Performance Achievement |
| Settlement and actual disbursement | Existing settlement and payout records, plus ERPNext accounting/payroll docs | Target achievement |
| Organization history | Effective-dated organization records plus frozen transaction snapshot | Today's organization configuration |

## 1.4 Existing baseline that must be preserved

The verified branch at `054388c6262f50efa81ed41008c0e9c56c202bdd` currently has:

- A single Frappe module in `sales_commission_management/modules.txt`: `Sales Commission Management`.
- A mature existing Commission Plan / Commission Entry / collection / settlement / accrual / payout / period workflow.
- Frozen Commission Plan Versions and v7 item-level attribution snapshots.
- Existing `Commission Target` as a child table under Commission Plan.
- Existing `Commission Target Progress Event` and target achievement reporting. Since the earlier `c7746ea` snapshot, target-progress replay/repair/return handling has been hardened to preserve frozen plan versions; the invoice-level resolved plan set is persisted in `commission_target_plan_versions` by an idempotent patch.
- Frozen partner target allocation is now read from v7 attribution evidence, including stack-group/item attribution and linked-return allocation from the original progress event. Sales Partner presence or the Sales Partner commission rate is not treated as an allocation percentage. Repair paths report unresolved/incomplete outcomes instead of claiming success for missing credit.
- Sales-credit and performance correctness have additional protections: reversal sign and cumulative quantity/amount history validation; mixed-UOM quantities are not combined; organization-unit alignment is company-scoped; target measurements reject incompatible bases and do not borrow currency/UOM evidence from unrelated rows.
- Organization DocTypes and effective-dated organization services.
- Stage 3 transaction dimension resolver.
- Stage 4 sales credit engine and durable `Sales Credit Event` DocType.
- Stage 5 performance calculation service.
- Stage 6 incentive calculation service.
- Stage 7 governance calculation service.
- `credit_ledger.py` hooked to Sales Invoice submit and cancel. The ledger is feature-flag gated (enable_sales_credit_ledger) and currently documents a missing participant-to-position-assignment snapshot mapping.
- Existing Commission workspace and separate Commission Target Performance dashboard.

The new engines are not all complete user-facing workflows. `Performance Target` is still not a first-class independent DocType; the current `Commission Target` remains a child table under `Commission Plan`. The newer `performance_engine.py` and `incentive_engine.py` remain calculation services, not complete user-facing target/incentive workflows. The durable Sales Credit Event path is currently wired to Sales Invoice, while broader POS/Delivery Note/payment/return source support must be individually assessed and tested before being advertised. Do not document the future architecture as fully delivered until the corresponding DocTypes, persistence, hooks, permissions, reports, dashboards and integration tests exist.

### Verified branch changes after the earlier `c7746ea` review

The current branch is six commits ahead of `c7746ea`. Preserve these changes; do not reimplement or regress them:

1. `fd996108`: target-progress replay, repair, return and cancellation reuse plan versions frozen on the original invoice evidence instead of rediscovering current applicable plans.
2. `d3371ae`: additional cross-engine financial and measurement hardening, including correct reversal sign/history handling, strict basis/owner evidence, verified empty-measurement behavior and currency/UOM isolation.
3. `843f2c2`: partner target allocations are derived from frozen v7 contributor evidence (including item/stack context); a partner's presence and commission rate are not allocation evidence. Linked returns use the original event's allocation evidence.
4. `5e06e34`: further sales-credit reversal history, mixed-UOM quantity and company-scoped organization-unit alignment protections.
5. `2cea16c`: the resolved target plan-version set is persisted once on the invoice via `commission_target_plan_versions`; scoped repair no longer changes the frozen plan set based on which events happen to be inserted. Conflicting frozen version evidence fails closed.
6. `054388c`: installation guidance now warns that clearing `snapshot_required_from` blocks Sales Invoice submission and a later `bench migrate` resets a cleared value to the migration date. Restore the original cutover before migration.

The commit messages report focused test results on `manaa-soft`, but this plan does not treat those reports as proof that the full app suite currently passes. Phase 0 must rerun the full suite on a synchronized test site and record the actual exit code and summary.

---

# 2. Phase 0 — Establish the baseline and protect the current product

**Goal:** create an objective, reproducible baseline before changing module metadata, DocTypes or workflows.

## Steps

1. Fetch the latest branch head. Do not assume the starting SHA remains current.
2. Create a dedicated implementation branch from the reviewed branch. Suggested name: `feature/enterprise-spm-modular-monolith`.
3. Confirm the working tree is clean. Record the source SHA and installed app versions.
4. Record Frappe, ERPNext and HRMS versions on the development site and the intended production sites.
5. Run the current full app suite and save:
   - exact command;
   - start/end timestamps;
   - exit code;
   - test count, failures, errors and skips;
   - complete final summary.
6. Run `ruff check .` and the Frappe semgrep rules against the repository.
7. Export a baseline inventory of:
   - DocTypes and their Frappe modules;
   - roles and DocType permissions;
   - hooks and hook ordering;
   - reports, charts, number cards, workspaces and dashboards;
   - patches and fixtures;
   - whitelisted APIs;
   - scheduled jobs;
   - test modules.
8. Capture representative behavior for commission calculation, invoice cancel, return, Payment Entry allocation, settlement, payroll/supplier payout, accrual and period close.
9. Add or update a baseline document: `docs/enterprise-spm-baseline.md`.

## Acceptance gate

- Baseline app suite has an unambiguous result and exit code.
- Existing commission and payout workflows have regression tests or documented gaps.
- The agent can identify every current production hook and its order.
- No code changes to ERPNext/Frappe core.

---

# 3. Phase 1 — Freeze business decisions and architecture contracts

**Goal:** resolve policy questions before persisting them in new DocTypes. Do not invent business rules in code.

Create these documents:

- `docs/adr/0001-modular-monolith.md`
- `docs/adr/0002-domain-boundaries.md`
- `docs/adr/0003-performance-target-model.md`
- `docs/adr/0004-sales-credit-policy.md`
- `docs/adr/0005-incentive-to-commission-entry.md`
- `docs/adr/0006-period-and-close-governance.md`
- `docs/adr/0007-versioning-and-cutover.md`

## Decisions that must be approved

### A. Manager credit roll-up

Decide whether manager measurement is:

- 100% of eligible subordinate sales;
- a configured `rollup_credit_factor_pct` applied to eligible subordinate credit; or
- a different approved rule.

The system must never infer manager credit merely from a Reporting relationship. A roll-up must use an explicitly typed Commission Roll-up relationship and a frozen policy version.

### B. Manager compensation override

Approve:

- Net Sales, Gross Profit or Subordinate Commission as the basis;
- whether own sales are included;
- whether partner-originated sales are included;
- reductions for returns and collection failures;
- Additive or Share mode;
- caps and approval authority.

Keep `management_override_pct` separate from `credit_split_pct` and `rollup_credit_factor_pct`.

### C. Region and transaction dimensions

Decide whether commercial region comes from Territory, a dedicated dimension, a Sales Territory Alignment, or a deterministic combination. Distinguish customer Territory from the region where the item was commercially sold. Define tie handling and scope precedence.

### D. Quota distribution

Approve when a quota distribution group must total 100%. Validate only compatible metric, currency, UOM, period and scope. Define partial allocation, unallocated remainder, approval and effective dates.

### E. Initial target owner types

Select the first production-supported owners. Recommended sequence:

1. Sales Person;
2. Sales Position;
3. Sales Organization Unit;
4. Territory.

Do not enable all owner types until measurement and authorization rules are tested.

### F. Commission calculation ownership

This is a critical decision. The existing Commission Plan/Commission Entry workflow already generates commission. The new `incentive_engine` must not create a second commission for the same transaction.

Define an explicit execution mode by frozen plan version or policy:

- `Legacy Commission Engine` — existing Commission Entry calculation remains authoritative;
- `Incentive Engine` — new calculation adapter is authoritative for that explicitly configured commission stream;
- never both for the same commission entitlement.

The new calculation adapter must ultimately create the existing `Commission Entry` financial record; it must not introduce a second payable ledger.

Also decide whether direct commission's basis is the existing frozen commission component basis or a Sales Credit Event measurement. Do not make direct commission depend on a Sales Credit Event unless the approved policy explicitly requires it. The architecture principle says commission eligibility is independent of target eligibility and the production path must preserve that independence.

## Acceptance gate

- Each decision has an owner, approved value, rationale and examples.
- Examples include returns, multiple contributors, partner overlays, no commission rule but KPI target, manager target, historical role changes and partial quota distribution.
- The agent does not continue to production financial integration while key compensation semantics remain ambiguous.

---

# 4. Phase 2 — Introduce Frappe Module boundaries without breaking existing records

**Goal:** present the product like ERPNext Accounts, Selling and HR without splitting the app or rewriting the existing commission module.

## Proposed Frappe Modules

1. `Sales Commission Management` — retain existing module for all legacy commission and payout DocTypes.
2. `Sales Performance` — new independent performance plans, targets, quotas, achievement and performance periods.
3. `Sales Organization` — position, assignment, units, relationships and territory alignment.
4. `Sales Credit & Governance` — sales credit ledger, credit policy configuration and governance workflows.

The actual package names should follow Frappe's current module scaffolding conventions for the supported branch. For example, use import packages such as `sales_performance`, `sales_organization` and `sales_credit_governance`, while keeping the installed app name unchanged.

## Steps

1. Inspect the exact Frappe version's generated app/module structure. Use a temporary scaffold or a known standard Frappe module as the reference. Do not guess module file placement.
2. Add the additional module names to `modules.txt` using the framework's expected format.
3. Add each module's `module.txt` and Python package structure as required by the installed Frappe version.
4. Create a minimal module smoke test proving the modules are discoverable after `bench migrate`.
5. Do not move existing DocType directories in this phase.
6. Do not change the `module` field of existing DocTypes in this phase.
7. Create the new workspace shell for each module and confirm it appears in Desk.
8. Add navigation links only to existing valid DocTypes, reports and dashboards.
9. Add module-level roles and workspace visibility; retain DocType-level and record-level security as the actual enforcement.
10. Document the boundaries in `docs/architecture.md`.

## Important migration rule

Frappe Module metadata is not a replacement for permission checks. A workspace being hidden does not secure its DocTypes. Permissions must be independently enforced.

Do not reorganize/move existing commission code solely to make folder names aesthetically symmetrical. The stable commission service can remain where it is. New packages may call it through explicit service interfaces.

## Acceptance gate

- Same app installs and migrates.
- Existing DocTypes remain discoverable under their existing module.
- New modules appear in Desk.
- Existing routes, reports, workspace shortcuts and permissions remain intact.
- Fresh-site install and upgrade-site migration both pass.

---

# 5. Phase 3 — Define roles, access matrix and company/owner isolation

**Goal:** support separate salesperson, manager, commission manager, accountant and administrator experiences without leaking data.

## Roles to define or map

- `Sales Performance User`
- `Sales Performance Manager`
- `Sales Organization Manager`
- `Commission Manager` (existing)
- `Accounts Manager` (ERPNext role)
- `Accounts User` (ERPNext role)
- `System Manager`

Reuse an existing role when semantically appropriate; do not create duplicate roles just to rename them.

## Required access matrix

| Record/function | Salesperson | Sales Manager | Commission Manager | Accounts User/Manager | System Manager |
|---|---|---|---|---|---|
| Own performance results | Read | Read | Read if permitted | Normally no | Read |
| Team performance | No | Assigned hierarchy only | Read if permitted | No | Read |
| Performance target setup | No | Propose/request | No unless assigned | No | Manage |
| Commission plans/rules | No | No | Manage | Read/reconcile as approved | Manage |
| Commission Entry | Own summary only | Approved visibility | Manage | Read/reconcile | Manage |
| Settlement/payout | Own status only | No | Prepare/approve per policy | Accounting execution | Manage |
| Sales Credit Event | No raw ledger | Limited diagnostic | Read/reconcile | Read/report | Read/manage technical controls |
| Organization structure | Own profile/assignment | Read relevant scope | Read required scope | No | Manage |
| Period close/reopen | No | Performance sign-off | Commission close | Accounting approval | Controlled override |

## Steps

1. Build a documented role-to-DocType matrix.
2. Add `has_permission`, permission query conditions or controlled API filters for owner/team/company scopes where standard permissions are insufficient.
3. Treat salesperson-owned records differently from position-owned, team-owned and territory-owned targets.
4. Ensure manager visibility follows approved effective-dated relationships, not arbitrary filters supplied by the client.
5. Prevent client-side fields from being used as authorization evidence.
6. Add permission tests for direct document access, list queries, report execution, exports and whitelisted APIs.
7. Test cross-company isolation.
8. Test that a salesperson cannot inspect another salesperson's Commission Entry or raw Sales Credit Event by guessing its document name.

## Acceptance gate

- Permission tests cover direct read, list, report, API and export paths.
- Workspaces do not act as the only security control.
- Manager access follows the intended date-aware hierarchy.

---

# 6. Phase 4 — Complete the Sales Organization evidence model

**Goal:** freeze who held each sales seat when a transaction happened, so future target and credit calculations never depend on today's organization.

Existing organization DocTypes/services are the foundation. Audit them before adding any new tables.

## Steps

1. Audit `Sales Position`, `Sales Position Assignment`, `Sales Organization Unit`, `Sales Organization Unit Membership`, `Sales Position Relationship` and `Sales Territory Alignment`.
2. Define effective-date interval semantics, including inclusive/exclusive end dates, timezone/date handling and open-ended assignments.
3. Enforce that a participant cannot hold incompatible overlapping assignments unless the policy explicitly allows multiple seats.
4. Enforce valid relationship direction and prevent cycles where cycles would make roll-up ambiguous.
5. Keep relationship types distinct:
   - Reporting;
   - Quota Roll-up;
   - Commission Roll-up.
6. Validate unit membership and leader cardinality as approved by the organization policy.
7. Add a resolver that answers organization questions as of the transaction posting date.
8. Add unit tests for boundary dates, overlapping assignments, gaps, multiple seats and hierarchy cycles.
9. Extend the v7 transaction dimension snapshot schema to freeze participant-to-position mapping, including:
   - participant type and ID;
   - position ID;
   - assignment document ID;
   - effective period or assignment version;
   - organization unit/membership evidence if required;
   - resolver/policy version.
10. Add a snapshot schema version bump. Preserve readers for old snapshots.
11. Never backfill missing historical position evidence by looking up current assignments. Older rows should explicitly remain unknown/unavailable.
12. Update credit event generation to copy the frozen mapping into `position` and `position_assignment` only when that evidence exists.
13. Add tests proving a person moving positions later does not change historical transaction evidence.

## Acceptance gate

- New snapshots freeze seller-to-position evidence.
- Old snapshots remain readable without fabricated values.
- `Sales Credit Event` contains frozen position evidence when available.
- Position roll-ups use only frozen event evidence and explicit Commission Roll-up relationships/policy versions.

---

# 7. Phase 5 — Create first-class Sales Performance configuration and data model

**Goal:** remove the conceptual dependency between a target and a Commission Plan while preserving existing historical targets.

## Proposed DocTypes

### 7.1 `Performance Plan`

Top-level performance program. Suggested responsibilities:

- company and enabled state;
- validity dates;
- owning business unit or applicability scope;
- performance purpose/type;
- approval state;
- current approved version pointer;
- links to performance periods where appropriate.

### 7.2 `Performance Plan Version`

Immutable, hashed configuration version. Freeze:

- metrics and measurement basis;
- scope schema;
- owner types allowed;
- target calculation rules;
- target credit factor policy;
- currency/UOM normalization policy;
- effective dates;
- source adapter/policy versions;
- quota distribution policy;
- approval identity and timestamp.

A historical result must be reproducible from the version, frozen transaction facts/credit events and the recorded organization evidence.

### 7.3 `Performance Target`

First-class independent target. Suggested field groups:

- identity: target code/name, company, plan, plan version;
- owner: owner type and owner ID;
- metric: Quantity, Net Sales, Gross Profit, Collected Net Sales, or approved custom metric;
- target value, currency, UOM and precision policy;
- period: performance period and date boundaries;
- scope: region, item group, item code, customer/customer group, channel, company;
- measurement basis: Actual Transaction, Direct Sales Credit, Team Roll-up, Management Roll-up, Partner Credit, Collected Sales, Gross Profit;
- credit factor and allocation policy;
- status, approval and version references;
- legacy source reference when migrated/adapted from `Commission Target`.

Do not put seven different percentage meanings into one field. Keep quota distribution, credit split, target factor, commission rate, manager override, roll-up factor and attainment separate.

### 7.4 `Quota Distribution` and `Quota Distribution Item`

Persist distribution policy and approved allocations:

- parent target;
- child target or child owner/scope;
- allocation method (manual/even/historical/weighted);
- allocation percentage and resulting target value;
- compatible metric/currency/UOM/period/scope evidence;
- prepared by, approved by and approved timestamp;
- version/effective period;
- residual rounding assignment.

Only enforce 100% for groups explicitly configured as complete-allocation groups. Roll-up targets are not quota-distribution children.

### 7.5 `Performance Period`

Create this only if the business needs a lifecycle distinct from Commission Period. It should support open, review, close, reopen with reason, close evidence, approval and audit. Do not reuse Commission Period to govern non-financial performance unless the semantics are genuinely identical.

### 7.6 `Performance Achievement`

Persist a deterministic, rebuildable result projection:

- target and target version;
- owner and scope identity;
- period;
- target amount/quantity;
- achieved amount/quantity;
- attainment percentage (unrounded source retained; display rounded);
- status (Not Started/In Progress/Achieved/At Risk/Incomplete);
- measurement evidence hash and as-of cutoff;
- currency/UOM;
- last rebuild ID/time and approval/review status.

This is a result projection, not a source ledger. It must be reproducible from immutable events/facts.

## Compatibility strategy for `Commission Target`

1. Keep the existing child DocType and old Commission Plan versions readable.
2. Do not rename/delete the child DocType in the first migration.
3. Build an adapter that can expose old targets through the new performance measurement contract.
4. Add explicit source type/source ID and legacy schema information to migrated/adapted data.
5. Define whether old targets are copied once or read through an adapter. Prefer an adapter until correctness and data volume are known.
6. Do not generate both legacy and new target progress events for the same source target.
7. Keep old target reports working while new Performance Target reports are introduced.
8. Backfill only with a controlled, idempotent patch and reconciliation report; never silently infer missing historical owners or dimensions.

## Acceptance gate

- New targets can be created without a Commission Plan.
- Commission Plan targets remain supported for history and compatibility.
- Target definitions are versioned and immutable after approval.
- Target ownership is independent from credit recipients and transaction dimensions.
- Migration/adapter tests prove no duplicate target measurement.

---

# 8. Phase 6 — Consolidate target progress and measurement source adapters

**Goal:** create one defensible source of progress evidence for both legacy targets and new Performance Targets.

## Step 1: audit the existing target event ledger

Inspect the exact schema and controller for `Commission Target Progress Event` and related collection allocation events. Map every field to the new target contract. Determine whether the existing ledger can represent:

- Performance Target ID and Performance Plan Version;
- owner type/owner;
- period and measurement basis;
- frozen transaction dimensions;
- currency/UOM;
- source event identity;
- reversals and partial reversals;
- collected-sales allocation deltas;
- migration/legacy target references.

## Step 2: decide reuse versus a new DocType

Prefer extending/reusing the current append-only target progress ledger if it can represent the required independent target identity without breaking legacy event keys. Create a new `Performance Target Progress Event` only if a documented ADR proves the current schema cannot safely represent the new domain.

Never maintain two event ledgers that both claim to be authoritative for the same progress movement.

### Existing guarantees to preserve at the current branch head

- The invoice-level `commission_target_plan_versions` field is the frozen resolved plan set. Scoped repair, replay, cancellation and linked returns must reuse it (or a bounded, documented legacy fallback for invoices that predate the field); never derive the applicable plan set from whichever event rows a partial repair happened to create.
- A disagreement between the invoice-level frozen plan set and event-level plan versions must fail closed.
- Frozen partner allocations come from the original v7 snapshot/component. For linked returns, use the original target event's saved allocation. Do not infer an allocation from partner presence or `Sales Partner.commission_rate`.
- An external partner pool percentage is a share of that eligible partner pool, not a share of total invoice sales. Keep this distinction visible in evidence and reports.
- A repair that remains `Incomplete`, unresolved or has no valid credited value must not return a success outcome.
- Preserve the existing event keys and legacy compatibility behavior unless an ADR and migration plan explicitly authorize a versioned change.

## Step 3: define source adapters

Build small adapters per ERPNext source type. Start with the supported source(s) required by the agreed release. Each adapter must return a normalized immutable fact contract, not directly create Commission Entry rows.

Potential adapters:

- Sales Invoice item submit/cancel;
- POS Invoice item submit/cancel;
- Delivery Note item submit/cancel (only if target policy measures delivered sales);
- Payment Entry allocation/reversal;
- Unreconcile Payment/allocation changes;
- return/credit note with explicit original-row mapping.

For every source, define exactly which monetary/quantity field is authoritative, sign convention, currency, company currency conversion, UOM normalization and cancellation/return semantics.

## Step 4: independent qualification

- KPI/Target Scope qualification must not require a Commission Entry or commission rule.
- Matched Commission Component qualification must require same-plan, same-version frozen component evidence.
- Commission eligibility must not depend on target eligibility.
- Collected Net Sales must use payment allocation evidence, not invoice gross value or Commission Entry payable amount.
- Gross Profit must use the agreed ERPNext-compatible cost evidence; unresolved cost is incomplete/fail-closed, not zero profit.

## Step 5: idempotency and reversals

- Deterministic source event keys.
- Database uniqueness where the event is persisted.
- Duplicate retries must verify immutable payload equality.
- Reversals reference original events and independently reconcile amount and quantity.
- Reconciliation detects missing, duplicated, out-of-period and unlinked events.

## Acceptance gate

- Each supported source has real submit/cancel/return integration tests.
- No source path creates duplicate progress.
- Target KPI qualification works when no commission rule matches.
- Collection-based targets reconcile to allocation events.
- Existing legacy target event tests and reports remain green.

---

# 9. Phase 7 — Complete the Sales Credit ledger as a production source layer

**Goal:** move from a Sales Invoice-only ledger slice to an explicitly supported, source-by-source durable credit pipeline.

## Steps

1. Re-audit `credit_ledger.py`, `sales_credit.py` and the `Sales Credit Event` controller against the current schema.
2. Keep feature flag disabled by default. Preserve cutover behavior and reversal behavior already implemented.
3. Keep `event_key` database-unique; keep submitted records immutable.
4. Extend snapshot mapping to include position/assignment evidence as completed in Phase 4.
5. Implement a source adapter boundary so source hooks do not duplicate the credit-generation orchestration.
6. Add POS Invoice support only after its attribution snapshot, return and cancellation semantics are proven equivalent or explicitly adapted.
7. Add Delivery Note support only when the business policy says credit is earned on delivery; do not treat it as another sale if the Sales Invoice already created the credit.
8. Add Sales Invoice return/credit-note handling with original source-row matching and quantity/amount reversals.
9. Define partner overlay policy and do not create partner credit just because a Sales Partner is populated. Materialize only when an approved partner target/compensation policy requires it.
10. Add direct/split primary credit, partner overlay, and manager roll-up as separate controlled streams.
11. Require frozen credit rule/version and roll-up policy version on every applicable event.
12. Validate allocation totals within each exclusive stream, not across unrelated streams.
13. Independently reconcile credited money and quantity; quantity uses UOM precision, not GL currency precision.
14. Keep sales credit ledger writes in the same source transaction. Never call `frappe.db.commit()` in hooks/services.
15. Design duplicate-key conflict recovery for retries. Keep the actual multi-transaction concurrency test as an infrastructure/release gate where the test harness supports it; deterministic losing-branch tests do not claim to be true concurrent-race tests.
16. Ensure source cancellation/reversal is driven by persisted originals, never by the current generation flag/cutover setting.
17. Add a ledger register/reconciliation report with read-only access to authorized roles.
18. Add data retention and audit policy; do not expose delete/cancel permissions for submitted ledger events.

## Acceptance gate

- Each supported source has a real lifecycle test.
- New generation is idempotent and rollback-safe.
- Cancellation and returns reverse persisted originals even if the generation flag is now off.
- Position evidence is frozen where available; absent historical evidence remains explicitly absent.
- Ledger reconciliation and replay tests pass.

---

# 10. Phase 8 — Wire the Performance Engine to persisted evidence

**Goal:** turn `performance_engine.py` from a standalone calculation service into the authoritative measurement service for first-class Performance Targets.

## Steps

1. Define a service interface that loads the approved Performance Target version, source events/facts and frozen scope/owner evidence.
2. Do not make the engine query arbitrary live organizational state. The resolver must use a target version plus frozen event evidence and date-effective approved relationships.
3. Implement one measurement adapter per basis:
   - Actual Transaction;
   - Direct Sales Credit;
   - Team Roll-up;
   - Management Roll-up;
   - Partner Credit;
   - Collected Sales;
   - Gross Profit.
4. For credit bases, filter by explicit credit pool/type and recipient owner. Do not add primary credit and roll-up credit together.
5. For fact bases, count each eligible source row once per measurement, regardless of how many target objectives it qualifies for.
6. For Gross Profit, require cost evidence and same-currency/company-currency handling defined by policy.
7. For Collected Sales, measure from allocation events and net reversals/unreconciliations.
8. Require currency equality or an explicit frozen conversion policy. Missing one side must fail closed for monetary targets.
9. Require the measurement to prove the owner for owner-specific credit targets. A missing owner is not a wildcard.
10. Require compatible UOM for quantity targets. Define conversion through an approved ERPNext UOM conversion policy and freeze the conversion evidence.
11. Evaluate target scope against frozen transaction dimensions. Unknown scope keys must reject rather than widen the result.
12. Calculate attainment using unrounded amounts/ratios; round only for display.
13. Support incomplete state where input facts or costs cannot be resolved. Do not convert missing evidence to zero.
14. Persist a Performance Achievement snapshot with a deterministic input evidence hash and calculation version.
15. Make rebuilds idempotent and auditable. A rebuild produces a new revision/snapshot or updates a non-authoritative projection under a documented versioning policy; never mutate source events.
16. Add a bounded batch rebuild for large periods, with checkpoints and resume behavior. Do not put full-company rebuild logic on invoice submit.
17. Expose a read API that uses Frappe permissions and server-side owner/company filters.

## Acceptance gate

- Every measurement basis has unit and integration tests.
- Measurements can be reproduced from frozen evidence.
- Reversals, returns and payment reversals change results exactly once.
- A source row can qualify for multiple targets without inflating company-level actual sales.
- Performance Achievement is rebuildable, and the evidence hash changes when source evidence changes.

---

# 11. Phase 9 — Build quota distribution and performance review workflow

**Goal:** make target assignment an auditable management process, not a direct database edit.

## Steps

1. Add Quota Distribution parent and child records from Phase 5.
2. Support Manual, Even, Historical and Weighted allocation only when the method's input evidence is available.
3. Require compatible metric, UOM, currency, period and scope before allocation.
4. Compute values at configured precision and assign any residual using a deterministic largest-remainder policy.
5. Require approval before an allocation becomes effective.
6. Freeze the approved distribution version and store approver/time/reason.
7. Prevent later edits to approved distributions; create a new version/amendment instead.
8. Ensure roll-up targets remain independent of child allocations and are never summed into their parent.
9. Add target assignment workflow: draft → submitted for review → approved → active → superseded/closed.
10. Add manager review fields/comments only to review records; do not alter source progress events.
11. Add an audit trail for target changes and approvals.

## Acceptance gate

- Complete allocation groups total 100% within tolerance.
- Incomplete groups follow the documented partial policy.
- Quota residuals are deterministically allocated.
- Unapproved drafts do not affect actual target measurement.
- Historical achievements retain the target version/distribution that applied.

---

# 12. Phase 10 — Incentive and Commission Entry integration

**Goal:** connect approved new incentive calculations to the existing financial ledger without double-paying or changing the established commission engine unexpectedly.

This phase is financially sensitive. Do not start until Phase 1 decision E and the prior data/persistence phases are approved.

## Steps

1. Audit the existing Commission Entry calculation and source/event identities one more time.
2. Define a clear commission execution owner for every frozen plan/rule version: legacy or new incentive adapter, never both for the same entitlement.
3. Add the approved incentive policy DocTypes/versions. Use a separate Incentive Plan Version if accelerator/override policy lifecycle differs from Commission Plan Version; do not duplicate fields that are already correctly owned by the existing plan version.
4. Freeze:
   - commission basis source;
   - commission rate;
   - accelerator tiers;
   - manager override policy;
   - own/partner inclusion policy;
   - reduction policy;
   - currency and precision policy;
   - approval evidence.
5. Keep the pure calculation functions in `incentive_engine.py`; put orchestration/persistence in a separate service module.
6. Add a calculation adapter that returns a normalized Commission Entry payload. The adapter must validate plan version, source event, beneficiary, company, currency, amount, policy version and unique identity.
7. For direct commission, decide whether the input is the frozen commission component basis or Sales Credit. Preserve independence from target events. Do not make a required Credit Event an accidental prerequisite for legacy direct commission.
8. For manager override, require the manager's approved eligible subordinate set and frozen Commission Roll-up relationship evidence. A Reporting relationship alone is insufficient.
9. Share mode must not increase total commission cost; Additive mode must be an explicitly approved additional cost.
10. Add a unique event identity strategy so retries cannot create duplicate Commission Entries.
11. Ensure return/cancellation/payment recovery behavior maps back to the original Commission Entry and policy version.
12. Add a dual-run comparison mode only if it is read-only and cannot create financial records. Compare old/new output and record variance.
13. Add a per-policy cutover/feature flag. Default new incentive path off.
14. Enable the new path only for one controlled pilot plan/company after reconciliation and sign-off.
15. Do not edit existing submitted Commission Entries to migrate calculation methods.

## Acceptance gate

- Exactly one engine owns a given commission entitlement.
- New incentive calculations produce normal Commission Entry records, not a new payable ledger.
- Existing commission plan scenarios remain unchanged when the new path is off.
- New-path test proves amount, currency, beneficiary, reversals, idempotency, accrual and settlement compatibility.
- Dual-run comparisons reconcile within the approved monetary precision.

---

# 13. Phase 11 — Period governance, reconciliation, replay and audit

**Goal:** make the system auditable and reproducible at scale.

## Steps

1. Keep Commission Period for the financial commission lifecycle.
2. Add Performance Period only where performance review/close has independent dates, owners or approval semantics.
3. Define period states, cutoff semantics, source document eligibility and late-arriving event policy.
4. Define explicit close prerequisites:
   - all supported source documents reconciled;
   - credit ledger reconciled against regenerated expected events;
   - target progress events reconciled;
   - reversals and returns fully linked;
   - payment allocation/unreconciliation reconciled;
   - performance achievements rebuilt to the close cutoff;
   - no unresolved incomplete measurements unless the approved close policy allows them;
   - incentive/commission entries reconciled where applicable;
   - currency/UOM and FX evidence complete.
5. Persist close evidence with event counts, control totals, discrepancy list, input hashes, code/policy versions, user and timestamp.
6. Hashes prove integrity of the evidence payload, not source authenticity. State this in documentation.
7. Add replay/rebuild commands as controlled server-side operations, with dry-run first and explicit approval for writes.
8. Use bounded batches, checkpoint records and deterministic ordering.
9. Prevent a closed period from being silently modified. Reopen requires authorized role, reason, user/time audit, and a new reconciliation/close cycle.
10. Design retention and export formats for auditors.

## Acceptance gate

- Close refuses unresolved discrepancies under fail-closed rules.
- Replaying identical inputs/policies yields identical output and evidence hash.
- Reopening is explicit and audited.
- Batches can resume safely without duplicate events.

---

# 14. Phase 12 — Workspaces, dashboards, reports and role-specific UX

**Goal:** make the new architecture usable by accountants, commission managers, salespeople and management.

## 14.1 Commission Management workspace

Preserve the current workspace and improve it for finance users.

### Navigation groups

- Plans & Rules;
- Commission Ledger;
- Collection & Eligibility;
- Accruals;
- Settlements & Payouts;
- Periods & Reconciliation;
- Reports;
- Settings.

### Dashboard KPIs

- Earned commission;
- Accrued commission;
- Payable commission;
- Paid commission;
- Outstanding liability;
- Recovery balance;
- Commission expense by period;
- GL reconciliation status;
- settlement queue and overdue payouts.

### Required reports

Retain the existing 29 Script Reports and test them. Add missing finance reports only where the data contract supports them. Examples: commission liability aging, accrual vs payout variance, payout recovery, beneficiary statement and period reconciliation.

## 14.2 Sales Performance workspace

New workspace with role-based landing pages.

### Navigation groups

- Performance Plans;
- Performance Targets;
- Quota Distribution;
- Performance Periods;
- Achievement & Reviews;
- Team Performance;
- Reports;
- Reconciliation (authorized roles only).

### Salesperson view

- My active targets;
- Actual vs target;
- Attainment percentage;
- Trend by week/month;
- Targets at risk;
- Product/category performance;
- My commission summary link (not raw financial details unless permitted).

### Sales Manager view

- Team/region achievement;
- Individual performance;
- Target-at-risk list;
- product/territory/customer scope analysis;
- quota allocation and approved team targets;
- drill-through to authorized contributing facts.

### Performance Administrator view

- incomplete measurements;
- stale achievement snapshots;
- unallocated quotas;
- unresolved source/credit reconciliation;
- close readiness.

## 14.3 Sales Organization workspace

Navigation groups:

- Positions;
- Position Assignments;
- Organization Units;
- Unit Membership;
- Position Relationships;
- Territory Alignments;
- Organization Effective-Date Audit.

Provide a tree/org-chart view only after the hierarchy semantics and access filters are correct. The org chart is a visualization, not the source of truth.

## 14.4 Sales Credit & Governance workspace

For Commission Managers, Accounts Managers and System Managers only:

- Sales Credit Event register;
- event reconciliation;
- replay preview;
- source-to-credit drilldown;
- reversal chain inspection;
- period close evidence;
- failed/incomplete event queues.

Do not expose raw technical ledgers as normal salesperson navigation.

## 14.5 Dashboard implementation rules

1. Use Frappe Workspace, Dashboard, Dashboard Chart, Number Card, Script Report and standard form/list views.
2. Do not build an unnecessary custom SPA when standard Desk components are sufficient.
3. All charts and cards must use permission-checked server-side queries.
4. All amounts show currency; all quantities show UOM; all percentages specify whether they are allocation, attainment or commission rate.
5. Dashboard filters must include company and date/period and must not allow unauthorized cross-company data.
6. Every KPI must have a written definition and a test against known sample data.
7. Drill-down must reconcile to the displayed aggregate.
8. Avoid mixing Sales Credit, company actual sales, Commission Entry and Payout totals on one unlabeled chart.

## Acceptance gate

- Each role sees the correct workspace.
- Cards/charts reconcile to their underlying reports.
- Unauthorized users cannot retrieve hidden data through API/report calls.
- Existing commission workspace shortcuts remain valid during transition.

---

# 15. Phase 13 — APIs, integrations, background processing and performance

**Goal:** provide stable server interfaces and avoid slowing down ERPNext transaction submission.

## Steps

1. Define versioned internal service interfaces for source ingestion, credit generation, measurement, achievement rebuild, incentive calculation and governance.
2. Keep internal Python services separate from whitelisted API endpoints.
3. Whitelist only presentation/administrative operations that need client access. Validate role and record scope inside every endpoint.
4. Never accept owner/company scope from the browser without checking it against server-side permissions.
5. Keep Sales Invoice submit work bounded and deterministic: freeze evidence and persist required synchronous ledger events only.
6. Put large recalculation, historical replay, report aggregation and organization-wide rebuilds into controlled background jobs.
7. Make jobs idempotent, resumable and observable. Store job ID, cutoff, input version, progress, failures and final result.
8. Use pagination/bounded batches; never silently request an unbounded `get_all` for large ledgers.
9. Add indexes based on actual query patterns: company, date/period, owner, source document, event key, target/version and event type. Validate query plans before adding many indexes.
10. Avoid N+1 database reads. Batch-load referenced targets, plans, positions and source documents.
11. Use cached immutable version payloads only where safe. Never cache mutable current settings into historical replay.
12. Define timeout, retry, failure queue and alert policy for background jobs.
13. Measure submit latency before and after integrations. Set an agreed threshold; do not add expensive team-wide computation inside transaction hooks.

## Acceptance gate

- Invoice submission latency remains within the agreed budget.
- Heavy jobs are restartable and idempotent.
- API authorization tests cover client manipulation and cross-company access.
- Query/index design is based on measured report/rebuild patterns.

---

# 16. Phase 14 — Migration, cutover and compatibility

**Goal:** upgrade existing installations without losing commission history or changing old calculations.

## Rules

1. Never delete or rename legacy DocTypes as part of the first rollout.
2. Never rewrite submitted Commission Entry or Sales Credit Event history.
3. Do not infer missing historical positions, territories, owners, UOM conversions or FX rates from current configuration.
4. Migrations must be idempotent and safe to rerun.
5. Data backfills must be separately runnable, bounded and produce dry-run reports first.
6. Cutover dates must be explicit, timezone/date semantics documented, and boundary dates tested.
7. Reversals must work even after feature flags/cutover settings change.
8. Preserve compatibility for all previously supported snapshot schemas.
9. **Do not clear `Commission Settings.snapshot_required_from` during normal operation.** Sales Invoice submission fails closed if it is cleared, and the current migration patch resets a cleared value to the migration date on the next `bench migrate`. Before any migration, verify and restore the site's original snapshot cutover date; otherwise invoices between the original date and the reset date could be routed through the legacy path. Add a pre-migrate/preflight check and back up the setting.

## Steps

1. Build schema patches for new modules/DocTypes and optional links/fields.
2. Test `bench migrate` against a fresh site and an upgraded copy of a representative populated site.
3. Before migration, capture `snapshot_required_from`; compare it with the approved deployment record and abort if the required snapshot cutover has been cleared or unexpectedly changed. Restore the approved original `snapshot_required_from` before proceeding.
4. Add preflight validation reporting missing company, currency, UOM, owner, policy version and source references.
5. Build a dry-run adapter from legacy Commission Target records to the new Performance Target contract.
6. Compare old and new target achievements for a representative period and produce a variance report.
7. Do not auto-enable new target evaluation when the comparison has unexplained differences.
8. Build a separate migration/backfill command with checkpointing and idempotency.
9. Freeze the old-to-new target ownership mapping and record migration metadata.
10. Pilot in one company or controlled plan with new paths disabled for all other records.
11. Run parallel read-only comparison for an agreed period.
12. Obtain Commission Manager, Sales Manager and Accounts approval.
13. Enable via explicit settings only after reconciliation and rollback criteria pass.
14. Keep a documented rollback plan. Rollback means disabling new generation for future transactions; never deleting/reversing already posted events without an audited correction.

## Acceptance gate

- Fresh install passes.
- Upgrade site passes.
- Migration dry-run is repeatable.
- Legacy results remain unchanged outside the explicit cutover scope.
- New and legacy records are distinguishable and drillable.

---

# 17. Phase 15 — Automated test strategy and release gates

**Goal:** test the real business lifecycle, not just isolated calculation functions.

## 17.1 Unit tests

Cover:

- effective dating and overlap rules;
- scope precedence and ambiguity;
- credit allocation and largest-remainder rounding;
- money and quantity precision independently;
- partner shared-primary vs additive-overlay policies;
- direct/manager roll-up and no roll-up-of-roll-up;
- amount-only, quantity-only and combined reversals;
- target basis/owner/currency/UOM validation;
- attainment exact threshold boundaries;
- quota distribution and residual handling;
- accelerator tiers and manager override rules;
- deterministic event identity and evidence hashes.

## 17.2 Database integration tests

Cover:

- all new DocType controllers and mandatory fields;
- database unique identity constraints;
- submitted-record immutability;
- permissions and owner/company isolation;
- patch/migration idempotency;
- event replay and reconciliation;
- achievement persistence and rebuild;
- background-job retry/resume.

## 17.3 Real ERPNext lifecycle tests

At minimum:

- Sales Invoice submit → frozen snapshot → commission path and performance/credit paths independently;
- Sales Invoice cancellation with flag still on and after flag off;
- return/credit note with original item row mapping;
- POS Invoice submit/cancel if included in supported release;
- Delivery Note submit/cancel if On Delivery is supported;
- Payment Entry submit/cancel and allocation changes;
- Unreconcile Payment;
- rollback when a later hook step fails;
- retry after duplicate generation;
- feature flag off preserves legacy output exactly;
- cutover day before/on/after boundaries;
- commission plan with no target and performance target with no commission rule;
- same transaction counted once in company actuals despite multiple targets, recipients or managers;
- Commission Entry settlement/payroll/supplier payout/GL flow after new commission adapter integration.

## 17.4 Concurrency

- Use independent database connections/transactions for true race tests where the harness supports them.
- Deterministic unit tests of the duplicate-key losing branch are useful but must not be reported as proof of simultaneous multi-transaction behavior.
- Test two submissions competing on the same event identity and conflicting payloads.

## 17.5 Role tests

Test direct get_doc, list, report, API and export paths for every role in Phase 3.

## 17.6 Version matrix

- Supported Frappe/ERPNext v15 combination;
- supported Frappe/ERPNext v16 combination;
- matching HRMS versions where payroll integration is enabled.

Do not advertise v15/v16 compatibility until both matrices pass. Record any intentionally unsupported combinations.

## 17.7 Commands

Run focused tests during development, then the full suite:

```bash
cd ~/frappe-bench
bench --site <test-site> run-tests --module <focused.module.path>
bench --site <test-site> run-tests --app sales_commission_management
ruff check .
ruff format --check .
uvx semgrep scan --config /path/to/frappe-semgrep-rules/rules <changed-files>
```

For the full suite, capture the actual process exit code and complete final summary. A non-empty log, a watcher stopping, or a partial test report is not a pass.

## Acceptance gate

- All required focused and integration tests pass.
- Full app suite passes with exit code zero.
- Static checks pass.
- Version matrix evidence is attached to release notes.
- No unexplained payout/commission regression failures are ignored because they are outside the changed files; investigate whether they are pre-existing by reproducing on a synchronized clean site.

---

# 18. Phase 16 — Documentation, operations and release

**Goal:** leave maintainers with an accurate explanation of what is implemented and how to operate it.

## Required living documentation

Update:

- `README.md` — product overview, supported version matrix and setup;
- `docs/README.md` — document index;
- `docs/architecture.md` — module and domain boundaries plus data flows;
- `docs/doctypes.md` — every new DocType and field ownership;
- `docs/hooks.md` — exact hook registrations and ordering;
- `docs/calculation.md` — formulas, measurement bases and financial integration;
- `docs/api.md` — permitted service endpoints;
- `docs/testing.md` — module tests and full release commands;
- `docs/installation.md` — migration and configuration steps;
- `docs/change.md` — versioned changes;
- runbooks for period close, reconciliation, replay, cutover, recovery and rollback.

Historical audit/decision records should remain point-in-time records. Do not rewrite history to make an earlier design look as if it had already been implemented.

## Operational runbooks

1. Configure company, commission accounts, roles and feature flags.
2. Configure performance plan/version/targets and approval flow.
3. Configure organization hierarchy and effective dates.
4. Set cutover dates and validate preflight controls.
5. Reconcile source documents to Sales Credit Events and target progress.
6. Run performance rebuild and inspect incomplete targets.
7. Close/reopen Commission Period and Performance Period.
8. Perform controlled replay and event correction.
9. Recover from failed jobs, failed submit transactions and duplicate identity conflicts.
10. Roll back new generation without deleting historical events.

## Acceptance gate

- Documentation distinguishes delivered, partially delivered and planned features.
- Fresh install and upgrade instructions are tested.
- A system administrator can configure the application from docs alone.
- An accountant can complete the commission lifecycle from docs alone.
- A sales manager can configure and review performance targets from docs alone.

---

# 19. Recommended implementation order and commit plan

Do not try to implement everything in one enormous agent run. Use these milestones in order:

| Milestone | Deliverable | Typical commit boundary |
|---|---|---|
| M0 | Baseline tests, inventory, branch and compatibility record | `docs: record enterprise SPM baseline` |
| M1 | Approved architecture decisions/ADRs | `docs: define SPM domain and policy contracts` |
| M2 | Frappe module discovery and workspace shells | `feat: add modular monolith business modules` |
| M3 | Role matrix and permission tests | `feat: add SPM role and data-scope policies` |
| M4 | Frozen participant-position snapshot evidence | `feat: freeze seller position evidence in attribution snapshots` |
| M5 | First-class Performance Plan/Version/Target | `feat: add independent performance target model` |
| M6 | Legacy target adapter and shared target progress contract | `feat: connect legacy and independent performance targets` |
| M7 | Source adapters and durable credit coverage | `feat: extend durable credit source integration` |
| M8 | Persisted performance measurement and achievements | `feat: persist reproducible performance achievements` |
| M9 | Quota distribution and review workflow | `feat: add approved quota distribution workflow` |
| M10 | Incentive policy versions and Commission Entry adapter | `feat: integrate approved incentives with commission ledger` |
| M11 | Period close/reconciliation/replay controls | `feat: add performance governance and close evidence` |
| M12 | Workspaces, dashboards, reports and APIs | `feat: add role-based performance and organization workspaces` |
| M13 | Migrations, compatibility matrix and release runbooks | `release: validate enterprise SPM rollout` |

The actual scope of each commit must stay small enough to review. Split a milestone into multiple commits/PRs if it changes multiple lifecycle concerns.

---

# 20. Definition of done for the whole product

The application is ready to be described as an enterprise Sales Performance and Incentive Management platform only when all of the following are true:

## Architecture

- One installable Frappe app with clear business modules.
- Commission, sales credit, performance, organization and payout ownership are explicit.
- No duplicate source of truth or duplicate financial ledger.
- Frozen versions and transaction snapshots support historical reproducibility.

## Business workflow

- Salesperson can see personal performance and permitted commission information.
- Sales manager can see authorized team/region results and manage approved targets/quotas.
- Commission manager can configure and review commission plans, entries and settlements.
- Accountant can reconcile accruals, liabilities, payouts and GL.
- Administrator can manage organization, access, policies and governance.

## Data and controls

- Performance Targets exist independently of Commission Plans.
- Position assignment and territory evidence are frozen on transactions.
- Sales Credit Events are durable, immutable, reversible and reconciled.
- Performance achievements are reproducible from facts/events and policy versions.
- Commission Entry remains the only commission payable ledger.
- Period close/reopen and replay are audited.
- Company/owner/role access is enforced server-side.

## Engineering quality

- All lifecycle integration tests pass.
- Full app suite exits zero.
- Frappe v15/v16 compatibility is proven for advertised releases.
- Migration and rollback runbooks are tested.
- No core framework edits and no unsafe transaction commits.
- Dashboards reconcile to underlying records and reports.

---

# 21. Immediate first task for the coding agent

Do not start by moving DocTypes or creating dashboards.

Start with **Phase 0 and Phase 1 only**:

1. Refresh the branch and report the current SHA.
2. Run the baseline full app suite and static checks on a synchronized test site.
3. Produce the DocType/module/hook/permission/workspace inventory.
4. Write the seven ADRs, including explicit proposed defaults for the business decisions, and mark decisions that require business approval.
5. Return a concise implementation proposal with:
   - exact existing files to preserve;
   - proposed new module/package structure following the installed Frappe version;
   - new DocTypes and their owners;
   - data migration risks;
   - test strategy;
   - small first PR scope.

Do not implement Phase 2 until the baseline and architecture decisions have been reviewed. Do not change `Commission Entry`, legacy commission generation, settlement, payout or GL behavior during the initial module-structure work.

**End of plan.**


---

## Migrated from `b2_4_3_0_discovery.md`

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
| `logical_key` | Identity of a logical contribution (stable under same target/policy/attribution; not stable across plan-version or config changes) |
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

| Concept | Field | Direction | Semantics | Example |
|---------|-------|-----------|-----------|---------|
| **Supersession** | `supersedes_event` | New event -> previous event | References a previous event revision. Does NOT by itself deactivate the previous contribution; an associated Reversal performs the exclusion. | A measurement run produces a corrected credit; the new Credit references the previous Credit via `supersedes_event`, and a Reversal referencing the previous Credit excludes it from active aggregation. |
| **Reversal** | `reverses_event` | New event -> original event | Records an economic reversal. The original event is excluded from active aggregation; the Reversal row itself is also excluded. | A sales invoice is cancelled; a Reversal event references the original Credit via `reverses_event`, excluding both from active sums. |

**Key distinction:** Supersession replaces evidence (the old event is excluded via an associated Reversal). Reversal records an economic fact (the original is excluded, the reversal itself is also excluded from active sums). These must not be conflated in audit trails or aggregations.

**Paired sequence:** When evidence changes, `_record_credit_for_row()` creates: (1) Reversal referencing the previous Credit, (2) new Credit with `supersedes_event` referencing the previous Credit. The `supersedes_event` reference alone does not deactivate the previous contribution; the associated Reversal performs the exclusion.

### 1.3 Aggregation Path

**Module:** `performance_ledger.py`

The ledger aggregates Progress Events into measurement summaries:

- Filters by target, policy, period, and cutoffs
- Identifies original events referenced by Reversal records
- Excludes reversed originals and Reversal rows from the active population
- Sums the remaining active contributions
- Does NOT perform explicit logical-key grouping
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
- **Security gap (production-sensitive):** Direct SQL (`frappe.db.sql`) does NOT automatically apply row-level permission filtering. Role checks restrict who can open the report, but do not enforce each user's authorized Performance Target scope. This is an effective target-level data exposure risk. See section 3.3 for full assessment.
- **Completeness gap:** Hard-coded 5000-row limit without truncation indication
- **Source filter:** Configured for Sales Invoice but event model supports generic source DocType

---

## 2. Lineage Contract

### 2.1 Event Identity Layers

| Layer | Field | Stability | Purpose |
|-------|-------|-----------|---------|
| Logical contribution | `logical_key` | Stable only under same target, plan version, config hash, owner, source identity, metric, measurement basis, and attribution identity | Identifies what was measured (e.g., "SI-001 line 2"). Not stable across plan-version or configuration changes. |
| Event revision | `event_key` | Immutable per revision | Identifies a specific measurement event |
| Source evidence | `source_doctype`, `source_document`, `source_row` | Immutable | Traces to ERPNext source |
| Policy identity | `plan_version`, `config_hash` | Frozen at measurement time | Ensures reproducibility |
| Measurement run | `measurement_run` | Per operation | Groups events from one measurement pass |
| Temporal | `posting_date` | Immutable | Business posting date; used in period filtering |
| Temporal | `effective_at` | Immutable | Business-effective timestamp; used for effective cutoff |
| Temporal | `recorded_at` | Immutable | Application-level event recording timestamp; used for knowledge-cutoff filter (falls back to `creation` if absent) |
| Temporal | `creation` | Immutable (system) | Frappe system creation timestamp; fallback for `recorded_at` |

### 2.2 Supersession vs Reversal

**Direction:** The new event references the previous event. `supersedes_event` and
`reverses_event` both point from the newly created event to the existing event.

**Supersession (evidence replacement):**
When evidence changes, `_record_credit_for_row()` performs:
1. Finds the latest Credit for the logical key.
2. Sets the new Credit's `supersedes_event` = previous Credit.
3. Creates a Reversal event referencing the previous Credit (`reverses_event` = previous Credit).
4. Creates the new Credit event.

Resulting sequence (creation chronology):
  Event A (Old Credit) exists first.
  Event C (Reversal) is created: Event C.reverses_event -> Event A.
  Event B (New Superseding Credit) is created: Event B.supersedes_event -> Event A.

Reference direction (new -> existing):
  Event C.reverses_event  --> Event A
  Event B.supersedes_event --> Event A

  The Reversal (Event C) causes the aggregator to exclude Event A from the
  active population. Event B (new Credit) is the active contribution.
  The `supersedes_event` reference itself does NOT deactivate the previous
  contribution; the associated Reversal does.

**Reversal (economic negation):**
  Event A (Credit, +100)
  Event B (Reversal, -100) --reverses_event = Event A--
  The Reversal does not replace Event A; it records a separate economic fact
  that negates the original contribution.

**Aggregation semantics (actual implementation):**

`aggregate_target_from_events()` performs the following:
1. Filters events by target, policy, period, and cutoffs.
2. Identifies original events referenced by `reverses_event` in Reversal rows.
3. EXCLUDES those original events from the active population.
4. EXCLUDES Reversal rows themselves from the active population.
5. Sums the remaining active contributions.
6. Retains all historical rows (including reversed originals and Reversals) in
   the filtered source population; `event_count` reflects total rows.

A reversal is an immutable historical record of an economic reversal. Its negative
value is NOT added to the active achievement total; instead, the original event
is excluded from active aggregation.

**Key distinction:** Supersession replaces evidence (the old event is excluded via
an associated Reversal). Reversal records an economic fact (the original is
excluded, the reversal itself is also excluded from active sums). These must not
be conflated in audit trails or aggregations.

**Logical key stability:** `make_logical_key()` includes Performance Target, Plan
Version, Config Hash, Owner and source identity, Metric and measurement basis,
and Attribution reference (where present). It is stable for revisions of the
same logical contribution under the same target, policy/configuration, and
attribution identity. It is NOT necessarily stable across plan-version or
configuration changes.

### 2.3 Traceability Chain

```
Source Evidence (Sales Invoice line)
  → Attribution (sales credit allocation)
    → Measurement Run (operation identity, associated with event creation)
      → Progress Event (immutable measurement fact, linked to Measurement Run)
        → Ledger Aggregation (event_set_hash over active events)
          → Performance Achievement (Projection, current state)
            → Performance Achievement Snapshot (approved historical record)
              → Successor Snapshot (revision lineage)
```

### 2.4 Hash Anchors

| Hash | Scope | Purpose |
|------|-------|---------|
| `event_set_hash` | Active event population + measurement scope | Deterministic hash over active event population (event identity, type, calculation status) AND aggregation version, target, plan version, config hash, period boundaries, effective cutoff, and knowledge cutoff |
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
| Posting Date | `posting_date` | 100 | Business posting date |
| Effective At | `effective_at` | 140 | New column; business-effective timestamp |
| Recorded At | `recorded_at` | 140 | New column; application recording timestamp |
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

**Current Progress Register security gaps (production-sensitive):**
1. Direct SQL (`frappe.db.sql`) does NOT automatically apply row-level permission filtering.
   Role checks restrict who can open the report, but do not enforce each user's
   authorized Performance Target scope. A Sales Performance User or Manager permitted
   to open the report could receive rows for targets outside their authorized scope.
   This is an effective target-level data exposure risk.
2. Hard-coded `LIMIT 5000` without truncation indication — older lineage records hidden.
3. Source-document filter configured for Sales Invoice only, despite generic source DocType support.
4. No `authorized_targets()` call or equivalent fail-closed scope.

**Required implementation corrections:**
1. Explicit target authorization using `authorized_targets()` or equivalent fail-closed scope.
2. Empty authorized scope returns no records.
3. Every returned row restricted to an authorized target.
4. Report access and supported roles aligned with centralized authorization policy.
5. Tests verify out-of-scope events never appear in results.
6. Pagination or explicit truncation indicator for large result sets.
7. Generic source DocType filter support.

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
| 17 | Evidence correction: existing Credit (A) retained, Reversal (C) references A via reverses_event, replacement Credit (B) references A via supersedes_event. Active aggregate contains B only. | event_count=3, active_event_count=1, only B is active, A and C excluded, event_set_hash represents B not A or C |
| 18 | Historical knowledge cutoff: cutoff before C and B were recorded reconstructs A as active; cutoff after both reconstructs B as active | Earlier cutoff yields A; later cutoff yields B. Later reversal does not rewrite earlier knowledge. |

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


---

## Migrated from `b2_4_3_2_1_discovery.md`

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

### 2.1 Report Columns (59 total: 56 configured Snapshot fields + 3 standard Frappe metadata fields)

*Standard Frappe metadata (not configured DocType fields): `name`, `docstatus`, `creation`.*

| # | Column | Field | Type | Width | Notes |
|---|--------|-------|------|-------|-------|
| 1 | Snapshot ID | `name` | Link | 180 | Standard Frappe metadata (primary key) |
| 2 | Performance Target | `performance_target` | Link | 160 | |
| 3 | Company | `company` | Link | 120 | Company associated with the historical result |
| 4 | Owner Type | `owner_type` | Data | 110 | Owner dimension |
| 5 | Target Owner | `target_owner` | Dynamic Link | 140 | Actual target owner |
| 6 | Metric | `metric` | Data | 100 | What was measured |
| 7 | Measurement Basis | `measurement_basis` | Data | 120 | |
| 8 | Period From | `period_from` | Date | 100 | Measured period start |
| 9 | Period To | `period_to` | Date | 100 | Measured period end |
| 10 | Revision No | `revision_no` | Int | 80 | |
| 11 | Revision Key | `revision_key` | Data | 180 | |
| 12 | Supersedes | `supersedes_snapshot` | Link | 180 | Previous revision |
| 13 | Docstatus | `docstatus` | Select | 90 | Standard Frappe metadata. Draft(0)/Submitted(1)/Cancelled(2) |
| 14 | Reviewer | `reviewed_by` | Link (User) | 140 | |
| 15 | Reviewed On | `reviewed_on` | Datetime | 140 | |
| 16 | Review Notes | `review_notes` | Small Text | 200 | |
| 17 | Approved By | `approved_by` | Link (User) | 140 | |
| 18 | Approved On | `approved_on` | Datetime | 140 | |
| 19 | Cancelled By | `cancelled_by` | Link (User) | 140 | |
| 20 | Cancelled On | `cancelled_on` | Datetime | 140 | |
| 21 | Cancellation Reason | `cancellation_reason` | Small Text | 200 | |
| 22 | Source Projection | `performance_achievement` | Link | 180 | |
| 23 | Plan Version | `plan_version` | Link | 120 | |
| 24 | Target Value | `target_value` | Float | 120 | Frozen target value |
| 25 | Achieved Amount | `achieved_amount` | Float | 120 | |
| 26 | Achieved Quantity | `achieved_quantity` | Float | 120 | Essential for quantity-based targets |
| 27 | Currency | `currency` | Link | 100 | |
| 28 | UOM | `uom` | Link | 80 | |
| 29 | Attainment (unrounded) | `attainment_raw_pct` | Float | 100 | |
| 30 | Attainment % | `attainment_pct` | Percent | 100 | |
| 31 | Measurement Status | `measurement_status` | Select | 110 | No Evidence / Complete / Incomplete |
| 32 | Coverage Status | `coverage_status` | Select | 110 | Covered / Uncovered / Unknown |
| 33 | Active Events | `active_event_count` | Int | 80 | |
| 34 | Complete Events | `complete_event_count` | Int | 80 | |
| 35 | Incomplete Events | `incomplete_event_count` | Int | 80 | |
| 36 | Error Events | `error_event_count` | Int | 80 | |
| 37 | Measurement Diagnostic | `measurement_diagnostic` | Code | 120 | |
| 38 | Effective Cutoff | `effective_cutoff` | Datetime | 140 | Frozen measurement cutoff |
| 39 | Knowledge Cutoff | `knowledge_cutoff` | Datetime | 140 | Frozen knowledge cutoff |
| 40 | Event Set Hash | `event_set_hash` | Data | 200 | |
| 41 | Measurement Evidence Hash | `measurement_evidence_hash` | Data | 200 | |
| 42 | Reviewed Snapshot Hash | `reviewed_snapshot_hash` | Data | 200 | |
| 43 | Approved Evidence Hash | `approved_evidence_hash` | Data | 200 | |
| 44 | Config Hash | `config_hash` | Data | 120 | Frozen configuration identity |
| 45 | Aggregation Version | `aggregation_version` | Data | 120 | |
| 46 | Coverage Run | `coverage_run` | Link | 140 | |
| 47 | Coverage Established On | `coverage_established_on` | Datetime | 140 | |
| 48 | Legacy Achievement | `legacy_achievement` | Link | 160 | Legacy migration provenance |
| 49 | Legacy Approval Status | `legacy_approval_status` | Data | 120 | |
| 50 | Legacy Approved By | `legacy_approved_by` | Link (User) | 140 | |
| 51 | Legacy Approved On | `legacy_approved_on` | Datetime | 140 | |
| 52 | Legacy Approved Evidence Hash | `legacy_approved_evidence_hash` | Data | 200 | |
| 53 | Migration Status | `migration_status` | Select | 110 | Migrated / Reversed |
| 54 | Reversed By | `reversed_by` | Link | 140 | |
| 55 | Reversed On | `reversed_on` | Datetime | 140 | |
| 56 | Reversal Reason | `reversal_reason` | Small Text | 200 | |
| 57 | Rollback Run | `rollback_run` | Link | 140 | |
| 58 | Migration Run | `migration_run` | Link | 140 | |
| 59 | Created | `creation` | Datetime | 140 | Standard Frappe metadata |

*Standard Frappe metadata (not configured DocType fields): `name`, `docstatus`, `creation`.*
*All other 56 columns map to configured Snapshot DocType fields.*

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

### 2.5 Security Assessment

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
| 14 | Quantity-based target: achieved_quantity and uom preserved | Correct |
| 15 | Historical cutoffs (effective_cutoff, knowledge_cutoff) preserved | Correct |
| 16 | Legacy migration provenance visible (migration_status, reversed_by, rollback_run) | Correct |
| 17 | Reversal provenance visible (reversed_on, reversal_reason) | Correct |
| 18 | Legacy approval provenance visible (legacy_achievement, legacy_approval_status, legacy_approved_by, legacy_approved_on, legacy_approved_evidence_hash, migration_run) | Correct |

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


---

## Migrated from `b2_4_4_discovery.md`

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


---

## Migrated from `enterprise-spm-access-matrix.md`

# Enterprise SPM Access Matrix

Phase 3 planning reference. It maps each record or function to who may see or act on it, and states how each rule is enforced today or what is still missing. Roles are not security by themselves: DocType permissions, record rules and server-side checks enforce access. Workspace visibility is navigation only.

## Roles

| Role | Purpose | Shipped by the app |
|---|---|---|
| Sales Performance User | Own performance results | Yes (fixture) |
| Sales Performance Manager | Team performance and target proposals | Yes (fixture) |
| Sales Organization Manager | Organization structure and alignment | Yes (fixture) |
| Commission Manager | Commission plans, ledger and settlement preparation | Referenced (existing role on sites) |
| Accounts Manager, Accounts User | Accounting execution and reconciliation | ERPNext roles |
| Sales Manager, Sales Person | Existing commission roles | ERPNext roles |
| System Manager | Administration | Frappe role |

## Matrix

| Record / function | Salesperson | Sales Manager | Commission Manager | Accounts User/Manager | System Manager | Enforced today by |
|---|---|---|---|---|---|---|
| Own performance results | Read | Read | Read if permitted | Normally no | Read | DocType permissions (planned: record rule on owner) |
| Team performance | No | Assigned hierarchy only | Read if permitted | No | Read | Enforced: effective-dated Reporting line, company-scoped. Unit members are visible only to the unit leader |
| Performance target setup | No | Propose | No unless assigned | No | Manage | DocType permissions |
| Commission plans and rules | No | No | Manage | Read as approved | Manage | DocType permissions |
| Commission Entry | Own summary only | Approved visibility | Manage | Read/reconcile | Manage | DocType permissions. **Gap**: a Sales Person can read another's entry by name |
| Settlement and payout | Own status only | No | Prepare | Execute | Manage | DocType permissions |
| Sales Credit Event | No raw ledger | Limited diagnostic | Read/reconcile | Read/report | Manage | DocType permissions (read-only for all listed roles) |
| Organization structure | Own profile | Read relevant scope | Read required scope | No | Manage | DocType permissions. **Gap**: needs company scoping in queries |
| Period close/reopen | No | Sign-off | Close | Approve | Override | Role checks in `commission_period.py` |
| Workspace Sales Commission Management | No | Visible | Visible | Manager only | Visible | Workspace roles (ADR-0008 decision 4) |
| Workspace Sales Performance | Visible | Visible | Visible | No | Visible | Workspace roles (Phase 3) |
| Workspace Sales Organization | No | No | Visible | No | Visible | Workspace roles (Phase 3) |
| Workspace Sales Credit Governance | No | No | Visible | No | Visible | Workspace roles (Phase 3) |

## Enforcement rules

1. Client-side fields are never authorization evidence. Every check runs on the server.
2. Manager visibility follows approved effective-dated relationships, not client filters. It follows the **Reporting** line (oversight), never Commission Roll-up (compensation), is **company-scoped** to the seat that grants it, and unit membership grants peer visibility only to the **unit leader** (least privilege).
3. Cross-company isolation is tested, not assumed. The same Sales Person in another company is not disclosed.
4. Guessing a document name must not grant access.

## Recorded policy notes

- **Unit membership**: ordinary members do not see each other's commission records. Only the unit leader's seat expands to unit members. This is a least-privilege decision and can be revisited only by an approved policy change.
- **Accounts User API**: `api.py` uses `is_commission_privileged()`, which excludes Accounts User, while the Commission Entry DocType grants Accounts User portfolio read. The summary APIs are therefore narrower than document access. This is recorded, tested, and not changed here (the shared helper governs other operations too).

## Required tests (Phase 3)

- Direct read, list query, report, API and export for each role.
- A salesperson cannot read another salesperson's Commission Entry or Sales Credit Event by name.
- Cross-company isolation.
- Manager access follows the intended date-aware hierarchy.

## Open work

- Performance results owner rule (own/team read on the achievement records).
- Organization company scoping in list queries (beyond the frozen attribution path).
- API policy for Accounts User (see Recorded policy notes).
- Every **Gap** row above is a record-level rule that still has to be implemented (`has_permission` or `permission_query_conditions`), together with its permission tests. They change record access, so each needs its own approved slice.


---

## Migrated from `enterprise-spm-implementation-plan.md`

# AI Coding Agent Implementation Plan
## Evolving `sales_commission_management` into an ERPNext-style Enterprise Sales Performance & Incentive Platform

**Repository:** `Manaa-Soft/sales_commission_management`  
**Starting branch:** `feature/improvment_commission`  
**Repository snapshot reviewed for this plan:** `054388c6262f50efa81ed41008c0e9c56c202bdd` (branch head verified on 2026-12-17)
**Prior architecture baseline:** `c7746ea1fbfee5ada5ab50d90cfe7086d4e7fc08`  
**Architecture:** one Frappe app, one database, modular monolith, separate Frappe Modules and Workspaces  
**Primary rule:** evolve the existing application incrementally. Do not rewrite the commission engine or replace ERPNext core behavior.

---

# 0. Instructions to the coding agent

You are the implementation agent for this repository. Your task is to deliver a production-grade, ERPNext-native Sales Performance and Incentive Management application while preserving the existing commission, collection, accounting, settlement, payout and recovery behavior.

## 0.1 Non-negotiable engineering rules

1. **Modular monolith only.** Keep one installable Frappe app named `sales_commission_management`. Do not create microservices, separate apps, separate databases, network APIs between modules, or duplicated copies of ERPNext transactions.
2. **No ERPNext/Frappe core edits.** Implement through this app's DocTypes, controllers, services, hooks, reports, workspaces, permissions and patches.
3. **Protect the existing commission engine.** `Commission Entry` remains the financial commission ledger. Existing calculation, collection, accrual, settlement, payout, recovery and GL behavior must remain compatible.
4. **Do not conflate business facts.** A source transaction is a fact; sales credit is attribution; performance is measurement; commission is a financial obligation; payout is settlement of that obligation. Each has its own lifecycle and evidence.
5. **Do not double-count sales.** Team/manager roll-ups and multiple targets must never inflate company actual sales. A source line can qualify for multiple targets without becoming multiple company sales.
6. **Frozen evidence only for historical processing.** Never re-resolve current plans, positions, territories, relationships, or policies when replaying an old transaction. Read the source document's immutable snapshot and frozen policy versions.
7. **Append-only financial and attribution evidence.** Do not edit/delete submitted ledger events to correct history. Use linked compensating events/reversals.
8. **Fail closed.** Ambiguous attribution, missing currency/UOM, missing owner evidence, invalid allocation, unsupported scope, missing policy version, or broken identity must produce an explicit error/incomplete result. Never silently coerce, choose the first candidate, or widen scope.
9. **Test first.** Add a failing test before implementation. Preserve RED/GREEN evidence in the commit body or test report.
10. **Small, reviewable changes.** One phase or vertical slice per commit/PR. Do not combine a module reorganization, data migration, and financial workflow rewrite in one patch.
11. **No premature feature enablement.** New production paths are disabled by default and require explicit cutover/configuration, reconciliation and rollback tests before activation.
12. **No unverified claims.** Distinguish tests run on the developer site, tests run in CI, static checks and tests not yet run. A quiet log is not a passing test; require process exit code zero and a final test summary.

## 0.2 Required workflow for every implementation slice

For each slice, follow this sequence:

1. Read the relevant implementation, DocType JSON, controller, hooks, permissions, tests and documentation.
2. Write down the existing behavior and the behavior that must not change.
3. Define the contract and invariants before writing implementation code.
4. Add the smallest failing unit/integration test that demonstrates the required behavior.
5. Run that test and record the expected RED result.
6. Implement the smallest app-only change.
7. Run the focused tests, related regression tests, `ruff`, and applicable Frappe semgrep rules.
8. Inspect the diff for unintended changes, SQL/permission issues, transaction commits, migration hazards and legacy behavior changes.
9. Update the living documentation and migration notes.
10. Commit with the test commands and RED/GREEN evidence. Do not push unless instructed.
11. Move to the next slice only when its acceptance criteria are met.

---

# 1. Target product and architecture

## 1.1 Product outcome

The application should feel like one integrated ERPNext application, but users should see separate business modules appropriate to their work:

1. **Commission Management** — commission plans, calculations, commission ledger, collections, accruals, settlements, payouts, recoveries and finance reconciliation.
2. **Sales Performance** — independent performance plans, targets, quotas, measurement, attainment, reviews and performance dashboards.
3. **Sales Organization** — positions, assignments, teams/organization units, relationships, territory and coverage alignment.
4. **Sales Credit & Governance** — attribution ledger, credit policies, reconciliation, replay, audit evidence and period controls. This is primarily an administrative/manager module, not a normal salesperson workspace.

The modules share services and the same ERPNext source documents. They are not separate applications.

## 1.2 Logical architecture

```text
                         ONE FRAPPE APP
                  sales_commission_management
                                |
       +------------------------+-------------------------+
       |                        |                         |
 Commission Management   Sales Performance       Sales Organization
       |                        |                         |
 Commission Plan          Performance Plan          Position
 Commission Entry         Performance Target        Assignment
 Collection                Quota Distribution        Organization Unit
 Accrual / Settlement      Achievement               Relationships
 Payout / Recovery         Performance Period         Territory Alignment
       |                        |                         |
       +------------------------+-------------------------+
                                |
                      Sales Credit & Governance
                                |
                   Sales Credit Event Ledger
                                |
                  Frozen transaction evidence
                                |
       +------------------------+-------------------------+
       |                        |                         |
 Sales Invoice             POS Invoice              Delivery Note
 Payment Entry             Journal Entry            ERPNext GL / HRMS
```

This is a logical separation, not a requirement that every source passes through every engine. Direct commission eligibility and performance eligibility remain independent.

## 1.3 Domain ownership and source of truth

| Domain | Authoritative record | Must not become |
|---|---|---|
| Commercial fact | ERPNext source document and its submitted item rows | Sales Credit Event or Commission Entry |
| Transaction classification | Frozen item attribution/dimension snapshot | Live current territory/position lookup |
| Sales attribution | Sales Credit Event | A payable commission ledger |
| Target progress | Existing target progress event ledger, extended only after a compatibility audit | A duplicate progress ledger without a migration reason |
| Performance definition | First-class Performance Plan/Version/Target | A Commission Plan child row |
| Performance result | Rebuildable, versioned Performance Achievement | A manually editable substitute for source events |
| Commission obligation | Commission Entry | Sales Credit Event or Performance Achievement |
| Settlement and actual disbursement | Existing settlement and payout records, plus ERPNext accounting/payroll docs | Target achievement |
| Organization history | Effective-dated organization records plus frozen transaction snapshot | Today's organization configuration |

## 1.4 Existing baseline that must be preserved

The verified branch at `054388c6262f50efa81ed41008c0e9c56c202bdd` currently has:

- A single Frappe module in `sales_commission_management/modules.txt`: `Sales Commission Management`.
- A mature existing Commission Plan / Commission Entry / collection / settlement / accrual / payout / period workflow.
- Frozen Commission Plan Versions and v7 item-level attribution snapshots.
- Existing `Commission Target` as a child table under Commission Plan.
- Existing `Commission Target Progress Event` and target achievement reporting. Since the earlier `c7746ea` snapshot, target-progress replay/repair/return handling has been hardened to preserve frozen plan versions; the invoice-level resolved plan set is persisted in `commission_target_plan_versions` by an idempotent patch.
- Frozen partner target allocation is now read from v7 attribution evidence, including stack-group/item attribution and linked-return allocation from the original progress event. Sales Partner presence or the Sales Partner commission rate is not treated as an allocation percentage. Repair paths report unresolved/incomplete outcomes instead of claiming success for missing credit.
- Sales-credit and performance correctness have additional protections: reversal sign and cumulative quantity/amount history validation; mixed-UOM quantities are not combined; organization-unit alignment is company-scoped; target measurements reject incompatible bases and do not borrow currency/UOM evidence from unrelated rows.
- Organization DocTypes and effective-dated organization services.
- Stage 3 transaction dimension resolver.
- Stage 4 sales credit engine and durable `Sales Credit Event` DocType.
- Stage 5 performance calculation service.
- Stage 6 incentive calculation service.
- Stage 7 governance calculation service.
- `credit_ledger.py` hooked to Sales Invoice submit and cancel. The ledger is feature-flag gated (enable_sales_credit_ledger) and currently documents a missing participant-to-position-assignment snapshot mapping.
- Existing Commission workspace and separate Commission Target Performance dashboard.

The new engines are not all complete user-facing workflows. `Performance Target` is still not a first-class independent DocType; the current `Commission Target` remains a child table under `Commission Plan`. The newer `performance_engine.py` and `incentive_engine.py` remain calculation services, not complete user-facing target/incentive workflows. The durable Sales Credit Event path is currently wired to Sales Invoice, while broader POS/Delivery Note/payment/return source support must be individually assessed and tested before being advertised. Do not document the future architecture as fully delivered until the corresponding DocTypes, persistence, hooks, permissions, reports, dashboards and integration tests exist.

### Verified branch changes after the earlier `c7746ea` review

The current branch is six commits ahead of `c7746ea`. Preserve these changes; do not reimplement or regress them:

1. `fd996108`: target-progress replay, repair, return and cancellation reuse plan versions frozen on the original invoice evidence instead of rediscovering current applicable plans.
2. `d3371ae`: additional cross-engine financial and measurement hardening, including correct reversal sign/history handling, strict basis/owner evidence, verified empty-measurement behavior and currency/UOM isolation.
3. `843f2c2`: partner target allocations are derived from frozen v7 contributor evidence (including item/stack context); a partner's presence and commission rate are not allocation evidence. Linked returns use the original event's allocation evidence.
4. `5e06e34`: further sales-credit reversal history, mixed-UOM quantity and company-scoped organization-unit alignment protections.
5. `2cea16c`: the resolved target plan-version set is persisted once on the invoice via `commission_target_plan_versions`; scoped repair no longer changes the frozen plan set based on which events happen to be inserted. Conflicting frozen version evidence fails closed.
6. `054388c`: installation guidance now warns that clearing `snapshot_required_from` blocks Sales Invoice submission and a later `bench migrate` resets a cleared value to the migration date. Restore the original cutover before migration.

The commit messages report focused test results on `manaa-soft`, but this plan does not treat those reports as proof that the full app suite currently passes. Phase 0 must rerun the full suite on a synchronized test site and record the actual exit code and summary.

---

# 2. Phase 0 — Establish the baseline and protect the current product

**Goal:** create an objective, reproducible baseline before changing module metadata, DocTypes or workflows.

## Steps

1. Fetch the latest branch head. Do not assume the starting SHA remains current.
2. Create a dedicated implementation branch from the reviewed branch. Suggested name: `feature/enterprise-spm-modular-monolith`.
3. Confirm the working tree is clean. Record the source SHA and installed app versions.
4. Record Frappe, ERPNext and HRMS versions on the development site and the intended production sites.
5. Run the current full app suite and save:
   - exact command;
   - start/end timestamps;
   - exit code;
   - test count, failures, errors and skips;
   - complete final summary.
6. Run `ruff check .` and the Frappe semgrep rules against the repository.
7. Export a baseline inventory of:
   - DocTypes and their Frappe modules;
   - roles and DocType permissions;
   - hooks and hook ordering;
   - reports, charts, number cards, workspaces and dashboards;
   - patches and fixtures;
   - whitelisted APIs;
   - scheduled jobs;
   - test modules.
8. Capture representative behavior for commission calculation, invoice cancel, return, Payment Entry allocation, settlement, payroll/supplier payout, accrual and period close.
9. Add or update a baseline document: `docs/enterprise-spm-baseline.md`.

## Acceptance gate

- Baseline app suite has an unambiguous result and exit code.
- Existing commission and payout workflows have regression tests or documented gaps.
- The agent can identify every current production hook and its order.
- No code changes to ERPNext/Frappe core.

---

# 3. Phase 1 — Freeze business decisions and architecture contracts

**Goal:** resolve policy questions before persisting them in new DocTypes. Do not invent business rules in code.

Create these documents:

- `docs/adr/0001-modular-monolith.md`
- `docs/adr/0002-domain-boundaries.md`
- `docs/adr/0003-performance-target-model.md`
- `docs/adr/0004-sales-credit-policy.md`
- `docs/adr/0005-incentive-to-commission-entry.md`
- `docs/adr/0006-period-and-close-governance.md`
- `docs/adr/0007-versioning-and-cutover.md`

## Decisions that must be approved

### A. Manager credit roll-up

Decide whether manager measurement is:

- 100% of eligible subordinate sales;
- a configured `rollup_credit_factor_pct` applied to eligible subordinate credit; or
- a different approved rule.

The system must never infer manager credit merely from a Reporting relationship. A roll-up must use an explicitly typed Commission Roll-up relationship and a frozen policy version.

### B. Manager compensation override

Approve:

- Net Sales, Gross Profit or Subordinate Commission as the basis;
- whether own sales are included;
- whether partner-originated sales are included;
- reductions for returns and collection failures;
- Additive or Share mode;
- caps and approval authority.

Keep `management_override_pct` separate from `credit_split_pct` and `rollup_credit_factor_pct`.

### C. Region and transaction dimensions

Decide whether commercial region comes from Territory, a dedicated dimension, a Sales Territory Alignment, or a deterministic combination. Distinguish customer Territory from the region where the item was commercially sold. Define tie handling and scope precedence.

### D. Quota distribution

Approve when a quota distribution group must total 100%. Validate only compatible metric, currency, UOM, period and scope. Define partial allocation, unallocated remainder, approval and effective dates.

### E. Initial target owner types

Select the first production-supported owners. Recommended sequence:

1. Sales Person;
2. Sales Position;
3. Sales Organization Unit;
4. Territory.

Do not enable all owner types until measurement and authorization rules are tested.

### F. Commission calculation ownership

This is a critical decision. The existing Commission Plan/Commission Entry workflow already generates commission. The new `incentive_engine` must not create a second commission for the same transaction.

Define an explicit execution mode by frozen plan version or policy:

- `Legacy Commission Engine` — existing Commission Entry calculation remains authoritative;
- `Incentive Engine` — new calculation adapter is authoritative for that explicitly configured commission stream;
- never both for the same commission entitlement.

The new calculation adapter must ultimately create the existing `Commission Entry` financial record; it must not introduce a second payable ledger.

Also decide whether direct commission's basis is the existing frozen commission component basis or a Sales Credit Event measurement. Do not make direct commission depend on a Sales Credit Event unless the approved policy explicitly requires it. The architecture principle says commission eligibility is independent of target eligibility and the production path must preserve that independence.

## Acceptance gate

- Each decision has an owner, approved value, rationale and examples.
- Examples include returns, multiple contributors, partner overlays, no commission rule but KPI target, manager target, historical role changes and partial quota distribution.
- The agent does not continue to production financial integration while key compensation semantics remain ambiguous.

---

# 4. Phase 2 — Introduce Frappe Module boundaries without breaking existing records

**Goal:** present the product like ERPNext Accounts, Selling and HR without splitting the app or rewriting the existing commission module.

## Proposed Frappe Modules

1. `Sales Commission Management` — retain existing module for all legacy commission and payout DocTypes.
2. `Sales Performance` — new independent performance plans, targets, quotas, achievement and performance periods.
3. `Sales Organization` — position, assignment, units, relationships and territory alignment.
4. `Sales Credit & Governance` — sales credit ledger, credit policy configuration and governance workflows.

The actual package names should follow Frappe's current module scaffolding conventions for the supported branch. For example, use import packages such as `sales_performance`, `sales_organization` and `sales_credit_governance`, while keeping the installed app name unchanged.

## Steps

1. Inspect the exact Frappe version's generated app/module structure. Use a temporary scaffold or a known standard Frappe module as the reference. Do not guess module file placement.
2. Add the additional module names to `modules.txt` using the framework's expected format.
3. Add each module's `module.txt` and Python package structure as required by the installed Frappe version.
4. Create a minimal module smoke test proving the modules are discoverable after `bench migrate`.
5. Do not move existing DocType directories in this phase.
6. Do not change the `module` field of existing DocTypes in this phase.
7. Create the new workspace shell for each module and confirm it appears in Desk.
8. Add navigation links only to existing valid DocTypes, reports and dashboards.
9. Add module-level roles and workspace visibility; retain DocType-level and record-level security as the actual enforcement.
10. Document the boundaries in `docs/architecture.md`.

## Important migration rule

Frappe Module metadata is not a replacement for permission checks. A workspace being hidden does not secure its DocTypes. Permissions must be independently enforced.

Do not reorganize/move existing commission code solely to make folder names aesthetically symmetrical. The stable commission service can remain where it is. New packages may call it through explicit service interfaces.

## Acceptance gate

- Same app installs and migrates.
- Existing DocTypes remain discoverable under their existing module.
- New modules appear in Desk.
- Existing routes, reports, workspace shortcuts and permissions remain intact.
- Fresh-site install and upgrade-site migration both pass.

---

# 5. Phase 3 — Define roles, access matrix and company/owner isolation

**Goal:** support separate salesperson, manager, commission manager, accountant and administrator experiences without leaking data.

## Roles to define or map

- `Sales Performance User`
- `Sales Performance Manager`
- `Sales Organization Manager`
- `Commission Manager` (existing)
- `Accounts Manager` (ERPNext role)
- `Accounts User` (ERPNext role)
- `System Manager`

Reuse an existing role when semantically appropriate; do not create duplicate roles just to rename them.

## Required access matrix

| Record/function | Salesperson | Sales Manager | Commission Manager | Accounts User/Manager | System Manager |
|---|---|---|---|---|---|
| Own performance results | Read | Read | Read if permitted | Normally no | Read |
| Team performance | No | Assigned hierarchy only | Read if permitted | No | Read |
| Performance target setup | No | Propose/request | No unless assigned | No | Manage |
| Commission plans/rules | No | No | Manage | Read/reconcile as approved | Manage |
| Commission Entry | Own summary only | Approved visibility | Manage | Read/reconcile | Manage |
| Settlement/payout | Own status only | No | Prepare/approve per policy | Accounting execution | Manage |
| Sales Credit Event | No raw ledger | Limited diagnostic | Read/reconcile | Read/report | Read/manage technical controls |
| Organization structure | Own profile/assignment | Read relevant scope | Read required scope | No | Manage |
| Period close/reopen | No | Performance sign-off | Commission close | Accounting approval | Controlled override |

## Steps

1. Build a documented role-to-DocType matrix.
2. Add `has_permission`, permission query conditions or controlled API filters for owner/team/company scopes where standard permissions are insufficient.
3. Treat salesperson-owned records differently from position-owned, team-owned and territory-owned targets.
4. Ensure manager visibility follows approved effective-dated relationships, not arbitrary filters supplied by the client.
5. Prevent client-side fields from being used as authorization evidence.
6. Add permission tests for direct document access, list queries, report execution, exports and whitelisted APIs.
7. Test cross-company isolation.
8. Test that a salesperson cannot inspect another salesperson's Commission Entry or raw Sales Credit Event by guessing its document name.

## Acceptance gate

- Permission tests cover direct read, list, report, API and export paths.
- Workspaces do not act as the only security control.
- Manager access follows the intended date-aware hierarchy.

---

# 6. Phase 4 — Complete the Sales Organization evidence model

**Goal:** freeze who held each sales seat when a transaction happened, so future target and credit calculations never depend on today's organization.

Existing organization DocTypes/services are the foundation. Audit them before adding any new tables.

## Steps

1. Audit `Sales Position`, `Sales Position Assignment`, `Sales Organization Unit`, `Sales Organization Unit Membership`, `Sales Position Relationship` and `Sales Territory Alignment`.
2. Define effective-date interval semantics, including inclusive/exclusive end dates, timezone/date handling and open-ended assignments.
3. Enforce that a participant cannot hold incompatible overlapping assignments unless the policy explicitly allows multiple seats.
4. Enforce valid relationship direction and prevent cycles where cycles would make roll-up ambiguous.
5. Keep relationship types distinct:
   - Reporting;
   - Quota Roll-up;
   - Commission Roll-up.
6. Validate unit membership and leader cardinality as approved by the organization policy.
7. Add a resolver that answers organization questions as of the transaction posting date.
8. Add unit tests for boundary dates, overlapping assignments, gaps, multiple seats and hierarchy cycles.
9. Extend the v7 transaction dimension snapshot schema to freeze participant-to-position mapping, including:
   - participant type and ID;
   - position ID;
   - assignment document ID;
   - effective period or assignment version;
   - organization unit/membership evidence if required;
   - resolver/policy version.
10. Add a snapshot schema version bump. Preserve readers for old snapshots.
11. Never backfill missing historical position evidence by looking up current assignments. Older rows should explicitly remain unknown/unavailable.
12. Update credit event generation to copy the frozen mapping into `position` and `position_assignment` only when that evidence exists.
13. Add tests proving a person moving positions later does not change historical transaction evidence.

## Acceptance gate

- New snapshots freeze seller-to-position evidence.
- Old snapshots remain readable without fabricated values.
- `Sales Credit Event` contains frozen position evidence when available.
- Position roll-ups use only frozen event evidence and explicit Commission Roll-up relationships/policy versions.

---

# 7. Phase 5 — Create first-class Sales Performance configuration and data model

**Goal:** remove the conceptual dependency between a target and a Commission Plan while preserving existing historical targets.

## Proposed DocTypes

### 7.1 `Performance Plan`

Top-level performance program. Suggested responsibilities:

- company and enabled state;
- validity dates;
- owning business unit or applicability scope;
- performance purpose/type;
- approval state;
- current approved version pointer;
- links to performance periods where appropriate.

### 7.2 `Performance Plan Version`

Immutable, hashed configuration version. Freeze:

- metrics and measurement basis;
- scope schema;
- owner types allowed;
- target calculation rules;
- target credit factor policy;
- currency/UOM normalization policy;
- effective dates;
- source adapter/policy versions;
- quota distribution policy;
- approval identity and timestamp.

A historical result must be reproducible from the version, frozen transaction facts/credit events and the recorded organization evidence.

### 7.3 `Performance Target`

First-class independent target. Suggested field groups:

- identity: target code/name, company, plan, plan version;
- owner: owner type and owner ID;
- metric: Quantity, Net Sales, Gross Profit, Collected Net Sales, or approved custom metric;
- target value, currency, UOM and precision policy;
- period: performance period and date boundaries;
- scope: region, item group, item code, customer/customer group, channel, company;
- measurement basis: Actual Transaction, Direct Sales Credit, Team Roll-up, Management Roll-up, Partner Credit, Collected Sales, Gross Profit;
- credit factor and allocation policy;
- status, approval and version references;
- legacy source reference when migrated/adapted from `Commission Target`.

Do not put seven different percentage meanings into one field. Keep quota distribution, credit split, target factor, commission rate, manager override, roll-up factor and attainment separate.

### 7.4 `Quota Distribution` and `Quota Distribution Item`

Persist distribution policy and approved allocations:

- parent target;
- child target or child owner/scope;
- allocation method (manual/even/historical/weighted);
- allocation percentage and resulting target value;
- compatible metric/currency/UOM/period/scope evidence;
- prepared by, approved by and approved timestamp;
- version/effective period;
- residual rounding assignment.

Only enforce 100% for groups explicitly configured as complete-allocation groups. Roll-up targets are not quota-distribution children.

### 7.5 `Performance Period`

Create this only if the business needs a lifecycle distinct from Commission Period. It should support open, review, close, reopen with reason, close evidence, approval and audit. Do not reuse Commission Period to govern non-financial performance unless the semantics are genuinely identical.

### 7.6 `Performance Achievement`

Persist a deterministic, rebuildable result projection:

- target and target version;
- owner and scope identity;
- period;
- target amount/quantity;
- achieved amount/quantity;
- attainment percentage (unrounded source retained; display rounded);
- status (Not Started/In Progress/Achieved/At Risk/Incomplete);
- measurement evidence hash and as-of cutoff;
- currency/UOM;
- last rebuild ID/time and approval/review status.

This is a result projection, not a source ledger. It must be reproducible from immutable events/facts.

## Compatibility strategy for `Commission Target`

1. Keep the existing child DocType and old Commission Plan versions readable.
2. Do not rename/delete the child DocType in the first migration.
3. Build an adapter that can expose old targets through the new performance measurement contract.
4. Add explicit source type/source ID and legacy schema information to migrated/adapted data.
5. Define whether old targets are copied once or read through an adapter. Prefer an adapter until correctness and data volume are known.
6. Do not generate both legacy and new target progress events for the same source target.
7. Keep old target reports working while new Performance Target reports are introduced.
8. Backfill only with a controlled, idempotent patch and reconciliation report; never silently infer missing historical owners or dimensions.

## Acceptance gate

- New targets can be created without a Commission Plan.
- Commission Plan targets remain supported for history and compatibility.
- Target definitions are versioned and immutable after approval.
- Target ownership is independent from credit recipients and transaction dimensions.
- Migration/adapter tests prove no duplicate target measurement.

---

# 8. Phase 6 — Consolidate target progress and measurement source adapters

**Goal:** create one defensible source of progress evidence for both legacy targets and new Performance Targets.

## Step 1: audit the existing target event ledger

Inspect the exact schema and controller for `Commission Target Progress Event` and related collection allocation events. Map every field to the new target contract. Determine whether the existing ledger can represent:

- Performance Target ID and Performance Plan Version;
- owner type/owner;
- period and measurement basis;
- frozen transaction dimensions;
- currency/UOM;
- source event identity;
- reversals and partial reversals;
- collected-sales allocation deltas;
- migration/legacy target references.

## Step 2: decide reuse versus a new DocType

Prefer extending/reusing the current append-only target progress ledger if it can represent the required independent target identity without breaking legacy event keys. Create a new `Performance Target Progress Event` only if a documented ADR proves the current schema cannot safely represent the new domain.

Never maintain two event ledgers that both claim to be authoritative for the same progress movement.

### Existing guarantees to preserve at the current branch head

- The invoice-level `commission_target_plan_versions` field is the frozen resolved plan set. Scoped repair, replay, cancellation and linked returns must reuse it (or a bounded, documented legacy fallback for invoices that predate the field); never derive the applicable plan set from whichever event rows a partial repair happened to create.
- A disagreement between the invoice-level frozen plan set and event-level plan versions must fail closed.
- Frozen partner allocations come from the original v7 snapshot/component. For linked returns, use the original target event's saved allocation. Do not infer an allocation from partner presence or `Sales Partner.commission_rate`.
- An external partner pool percentage is a share of that eligible partner pool, not a share of total invoice sales. Keep this distinction visible in evidence and reports.
- A repair that remains `Incomplete`, unresolved or has no valid credited value must not return a success outcome.
- Preserve the existing event keys and legacy compatibility behavior unless an ADR and migration plan explicitly authorize a versioned change.

## Step 3: define source adapters

Build small adapters per ERPNext source type. Start with the supported source(s) required by the agreed release. Each adapter must return a normalized immutable fact contract, not directly create Commission Entry rows.

Potential adapters:

- Sales Invoice item submit/cancel;
- POS Invoice item submit/cancel;
- Delivery Note item submit/cancel (only if target policy measures delivered sales);
- Payment Entry allocation/reversal;
- Unreconcile Payment/allocation changes;
- return/credit note with explicit original-row mapping.

For every source, define exactly which monetary/quantity field is authoritative, sign convention, currency, company currency conversion, UOM normalization and cancellation/return semantics.

## Step 4: independent qualification

- KPI/Target Scope qualification must not require a Commission Entry or commission rule.
- Matched Commission Component qualification must require same-plan, same-version frozen component evidence.
- Commission eligibility must not depend on target eligibility.
- Collected Net Sales must use payment allocation evidence, not invoice gross value or Commission Entry payable amount.
- Gross Profit must use the agreed ERPNext-compatible cost evidence; unresolved cost is incomplete/fail-closed, not zero profit.

## Step 5: idempotency and reversals

- Deterministic source event keys.
- Database uniqueness where the event is persisted.
- Duplicate retries must verify immutable payload equality.
- Reversals reference original events and independently reconcile amount and quantity.
- Reconciliation detects missing, duplicated, out-of-period and unlinked events.

## Acceptance gate

- Each supported source has real submit/cancel/return integration tests.
- No source path creates duplicate progress.
- Target KPI qualification works when no commission rule matches.
- Collection-based targets reconcile to allocation events.
- Existing legacy target event tests and reports remain green.

---

# 9. Phase 7 — Complete the Sales Credit ledger as a production source layer

**Goal:** move from a Sales Invoice-only ledger slice to an explicitly supported, source-by-source durable credit pipeline.

## Steps

1. Re-audit `credit_ledger.py`, `sales_credit.py` and the `Sales Credit Event` controller against the current schema.
2. Keep feature flag disabled by default. Preserve cutover behavior and reversal behavior already implemented.
3. Keep `event_key` database-unique; keep submitted records immutable.
4. Extend snapshot mapping to include position/assignment evidence as completed in Phase 4.
5. Implement a source adapter boundary so source hooks do not duplicate the credit-generation orchestration.
6. Add POS Invoice support only after its attribution snapshot, return and cancellation semantics are proven equivalent or explicitly adapted.
7. Add Delivery Note support only when the business policy says credit is earned on delivery; do not treat it as another sale if the Sales Invoice already created the credit.
8. Add Sales Invoice return/credit-note handling with original source-row matching and quantity/amount reversals.
9. Define partner overlay policy and do not create partner credit just because a Sales Partner is populated. Materialize only when an approved partner target/compensation policy requires it.
10. Add direct/split primary credit, partner overlay, and manager roll-up as separate controlled streams.
11. Require frozen credit rule/version and roll-up policy version on every applicable event.
12. Validate allocation totals within each exclusive stream, not across unrelated streams.
13. Independently reconcile credited money and quantity; quantity uses UOM precision, not GL currency precision.
14. Keep sales credit ledger writes in the same source transaction. Never call `frappe.db.commit()` in hooks/services.
15. Design duplicate-key conflict recovery for retries. Keep the actual multi-transaction concurrency test as an infrastructure/release gate where the test harness supports it; deterministic losing-branch tests do not claim to be true concurrent-race tests.
16. Ensure source cancellation/reversal is driven by persisted originals, never by the current generation flag/cutover setting.
17. Add a ledger register/reconciliation report with read-only access to authorized roles.
18. Add data retention and audit policy; do not expose delete/cancel permissions for submitted ledger events.

## Acceptance gate

- Each supported source has a real lifecycle test.
- New generation is idempotent and rollback-safe.
- Cancellation and returns reverse persisted originals even if the generation flag is now off.
- Position evidence is frozen where available; absent historical evidence remains explicitly absent.
- Ledger reconciliation and replay tests pass.

---

# 10. Phase 8 — Wire the Performance Engine to persisted evidence

**Goal:** turn `performance_engine.py` from a standalone calculation service into the authoritative measurement service for first-class Performance Targets.

## Steps

1. Define a service interface that loads the approved Performance Target version, source events/facts and frozen scope/owner evidence.
2. Do not make the engine query arbitrary live organizational state. The resolver must use a target version plus frozen event evidence and date-effective approved relationships.
3. Implement one measurement adapter per basis:
   - Actual Transaction;
   - Direct Sales Credit;
   - Team Roll-up;
   - Management Roll-up;
   - Partner Credit;
   - Collected Sales;
   - Gross Profit.
4. For credit bases, filter by explicit credit pool/type and recipient owner. Do not add primary credit and roll-up credit together.
5. For fact bases, count each eligible source row once per measurement, regardless of how many target objectives it qualifies for.
6. For Gross Profit, require cost evidence and same-currency/company-currency handling defined by policy.
7. For Collected Sales, measure from allocation events and net reversals/unreconciliations.
8. Require currency equality or an explicit frozen conversion policy. Missing one side must fail closed for monetary targets.
9. Require the measurement to prove the owner for owner-specific credit targets. A missing owner is not a wildcard.
10. Require compatible UOM for quantity targets. Define conversion through an approved ERPNext UOM conversion policy and freeze the conversion evidence.
11. Evaluate target scope against frozen transaction dimensions. Unknown scope keys must reject rather than widen the result.
12. Calculate attainment using unrounded amounts/ratios; round only for display.
13. Support incomplete state where input facts or costs cannot be resolved. Do not convert missing evidence to zero.
14. Persist a Performance Achievement snapshot with a deterministic input evidence hash and calculation version.
15. Make rebuilds idempotent and auditable. A rebuild produces a new revision/snapshot or updates a non-authoritative projection under a documented versioning policy; never mutate source events.
16. Add a bounded batch rebuild for large periods, with checkpoints and resume behavior. Do not put full-company rebuild logic on invoice submit.
17. Expose a read API that uses Frappe permissions and server-side owner/company filters.

## Acceptance gate

- Every measurement basis has unit and integration tests.
- Measurements can be reproduced from frozen evidence.
- Reversals, returns and payment reversals change results exactly once.
- A source row can qualify for multiple targets without inflating company-level actual sales.
- Performance Achievement is rebuildable, and the evidence hash changes when source evidence changes.

---

# 11. Phase 9 — Build quota distribution and performance review workflow

**Goal:** make target assignment an auditable management process, not a direct database edit.

## Steps

1. Add Quota Distribution parent and child records from Phase 5.
2. Support Manual, Even, Historical and Weighted allocation only when the method's input evidence is available.
3. Require compatible metric, UOM, currency, period and scope before allocation.
4. Compute values at configured precision and assign any residual using a deterministic largest-remainder policy.
5. Require approval before an allocation becomes effective.
6. Freeze the approved distribution version and store approver/time/reason.
7. Prevent later edits to approved distributions; create a new version/amendment instead.
8. Ensure roll-up targets remain independent of child allocations and are never summed into their parent.
9. Add target assignment workflow: draft → submitted for review → approved → active → superseded/closed.
10. Add manager review fields/comments only to review records; do not alter source progress events.
11. Add an audit trail for target changes and approvals.

## Acceptance gate

- Complete allocation groups total 100% within tolerance.
- Incomplete groups follow the documented partial policy.
- Quota residuals are deterministically allocated.
- Unapproved drafts do not affect actual target measurement.
- Historical achievements retain the target version/distribution that applied.

---

# 12. Phase 10 — Incentive and Commission Entry integration

**Goal:** connect approved new incentive calculations to the existing financial ledger without double-paying or changing the established commission engine unexpectedly.

This phase is financially sensitive. Do not start until Phase 1 decision E and the prior data/persistence phases are approved.

## Steps

1. Audit the existing Commission Entry calculation and source/event identities one more time.
2. Define a clear commission execution owner for every frozen plan/rule version: legacy or new incentive adapter, never both for the same entitlement.
3. Add the approved incentive policy DocTypes/versions. Use a separate Incentive Plan Version if accelerator/override policy lifecycle differs from Commission Plan Version; do not duplicate fields that are already correctly owned by the existing plan version.
4. Freeze:
   - commission basis source;
   - commission rate;
   - accelerator tiers;
   - manager override policy;
   - own/partner inclusion policy;
   - reduction policy;
   - currency and precision policy;
   - approval evidence.
5. Keep the pure calculation functions in `incentive_engine.py`; put orchestration/persistence in a separate service module.
6. Add a calculation adapter that returns a normalized Commission Entry payload. The adapter must validate plan version, source event, beneficiary, company, currency, amount, policy version and unique identity.
7. For direct commission, decide whether the input is the frozen commission component basis or Sales Credit. Preserve independence from target events. Do not make a required Credit Event an accidental prerequisite for legacy direct commission.
8. For manager override, require the manager's approved eligible subordinate set and frozen Commission Roll-up relationship evidence. A Reporting relationship alone is insufficient.
9. Share mode must not increase total commission cost; Additive mode must be an explicitly approved additional cost.
10. Add a unique event identity strategy so retries cannot create duplicate Commission Entries.
11. Ensure return/cancellation/payment recovery behavior maps back to the original Commission Entry and policy version.
12. Add a dual-run comparison mode only if it is read-only and cannot create financial records. Compare old/new output and record variance.
13. Add a per-policy cutover/feature flag. Default new incentive path off.
14. Enable the new path only for one controlled pilot plan/company after reconciliation and sign-off.
15. Do not edit existing submitted Commission Entries to migrate calculation methods.

## Acceptance gate

- Exactly one engine owns a given commission entitlement.
- New incentive calculations produce normal Commission Entry records, not a new payable ledger.
- Existing commission plan scenarios remain unchanged when the new path is off.
- New-path test proves amount, currency, beneficiary, reversals, idempotency, accrual and settlement compatibility.
- Dual-run comparisons reconcile within the approved monetary precision.

---

# 13. Phase 11 — Period governance, reconciliation, replay and audit

**Goal:** make the system auditable and reproducible at scale.

## Steps

1. Keep Commission Period for the financial commission lifecycle.
2. Add Performance Period only where performance review/close has independent dates, owners or approval semantics.
3. Define period states, cutoff semantics, source document eligibility and late-arriving event policy.
4. Define explicit close prerequisites:
   - all supported source documents reconciled;
   - credit ledger reconciled against regenerated expected events;
   - target progress events reconciled;
   - reversals and returns fully linked;
   - payment allocation/unreconciliation reconciled;
   - performance achievements rebuilt to the close cutoff;
   - no unresolved incomplete measurements unless the approved close policy allows them;
   - incentive/commission entries reconciled where applicable;
   - currency/UOM and FX evidence complete.
5. Persist close evidence with event counts, control totals, discrepancy list, input hashes, code/policy versions, user and timestamp.
6. Hashes prove integrity of the evidence payload, not source authenticity. State this in documentation.
7. Add replay/rebuild commands as controlled server-side operations, with dry-run first and explicit approval for writes.
8. Use bounded batches, checkpoint records and deterministic ordering.
9. Prevent a closed period from being silently modified. Reopen requires authorized role, reason, user/time audit, and a new reconciliation/close cycle.
10. Design retention and export formats for auditors.

## Acceptance gate

- Close refuses unresolved discrepancies under fail-closed rules.
- Replaying identical inputs/policies yields identical output and evidence hash.
- Reopening is explicit and audited.
- Batches can resume safely without duplicate events.

---

# 14. Phase 12 — Workspaces, dashboards, reports and role-specific UX

**Goal:** make the new architecture usable by accountants, commission managers, salespeople and management.

## 14.1 Commission Management workspace

Preserve the current workspace and improve it for finance users.

### Navigation groups

- Plans & Rules;
- Commission Ledger;
- Collection & Eligibility;
- Accruals;
- Settlements & Payouts;
- Periods & Reconciliation;
- Reports;
- Settings.

### Dashboard KPIs

- Earned commission;
- Accrued commission;
- Payable commission;
- Paid commission;
- Outstanding liability;
- Recovery balance;
- Commission expense by period;
- GL reconciliation status;
- settlement queue and overdue payouts.

### Required reports

Retain the existing 29 Script Reports and test them. Add missing finance reports only where the data contract supports them. Examples: commission liability aging, accrual vs payout variance, payout recovery, beneficiary statement and period reconciliation.

## 14.2 Sales Performance workspace

New workspace with role-based landing pages.

### Navigation groups

- Performance Plans;
- Performance Targets;
- Quota Distribution;
- Performance Periods;
- Achievement & Reviews;
- Team Performance;
- Reports;
- Reconciliation (authorized roles only).

### Salesperson view

- My active targets;
- Actual vs target;
- Attainment percentage;
- Trend by week/month;
- Targets at risk;
- Product/category performance;
- My commission summary link (not raw financial details unless permitted).

### Sales Manager view

- Team/region achievement;
- Individual performance;
- Target-at-risk list;
- product/territory/customer scope analysis;
- quota allocation and approved team targets;
- drill-through to authorized contributing facts.

### Performance Administrator view

- incomplete measurements;
- stale achievement snapshots;
- unallocated quotas;
- unresolved source/credit reconciliation;
- close readiness.

## 14.3 Sales Organization workspace

Navigation groups:

- Positions;
- Position Assignments;
- Organization Units;
- Unit Membership;
- Position Relationships;
- Territory Alignments;
- Organization Effective-Date Audit.

Provide a tree/org-chart view only after the hierarchy semantics and access filters are correct. The org chart is a visualization, not the source of truth.

## 14.4 Sales Credit & Governance workspace

For Commission Managers, Accounts Managers and System Managers only:

- Sales Credit Event register;
- event reconciliation;
- replay preview;
- source-to-credit drilldown;
- reversal chain inspection;
- period close evidence;
- failed/incomplete event queues.

Do not expose raw technical ledgers as normal salesperson navigation.

## 14.5 Dashboard implementation rules

1. Use Frappe Workspace, Dashboard, Dashboard Chart, Number Card, Script Report and standard form/list views.
2. Do not build an unnecessary custom SPA when standard Desk components are sufficient.
3. All charts and cards must use permission-checked server-side queries.
4. All amounts show currency; all quantities show UOM; all percentages specify whether they are allocation, attainment or commission rate.
5. Dashboard filters must include company and date/period and must not allow unauthorized cross-company data.
6. Every KPI must have a written definition and a test against known sample data.
7. Drill-down must reconcile to the displayed aggregate.
8. Avoid mixing Sales Credit, company actual sales, Commission Entry and Payout totals on one unlabeled chart.

## Acceptance gate

- Each role sees the correct workspace.
- Cards/charts reconcile to their underlying reports.
- Unauthorized users cannot retrieve hidden data through API/report calls.
- Existing commission workspace shortcuts remain valid during transition.

---

# 15. Phase 13 — APIs, integrations, background processing and performance

**Goal:** provide stable server interfaces and avoid slowing down ERPNext transaction submission.

## Steps

1. Define versioned internal service interfaces for source ingestion, credit generation, measurement, achievement rebuild, incentive calculation and governance.
2. Keep internal Python services separate from whitelisted API endpoints.
3. Whitelist only presentation/administrative operations that need client access. Validate role and record scope inside every endpoint.
4. Never accept owner/company scope from the browser without checking it against server-side permissions.
5. Keep Sales Invoice submit work bounded and deterministic: freeze evidence and persist required synchronous ledger events only.
6. Put large recalculation, historical replay, report aggregation and organization-wide rebuilds into controlled background jobs.
7. Make jobs idempotent, resumable and observable. Store job ID, cutoff, input version, progress, failures and final result.
8. Use pagination/bounded batches; never silently request an unbounded `get_all` for large ledgers.
9. Add indexes based on actual query patterns: company, date/period, owner, source document, event key, target/version and event type. Validate query plans before adding many indexes.
10. Avoid N+1 database reads. Batch-load referenced targets, plans, positions and source documents.
11. Use cached immutable version payloads only where safe. Never cache mutable current settings into historical replay.
12. Define timeout, retry, failure queue and alert policy for background jobs.
13. Measure submit latency before and after integrations. Set an agreed threshold; do not add expensive team-wide computation inside transaction hooks.

## Acceptance gate

- Invoice submission latency remains within the agreed budget.
- Heavy jobs are restartable and idempotent.
- API authorization tests cover client manipulation and cross-company access.
- Query/index design is based on measured report/rebuild patterns.

---

# 16. Phase 14 — Migration, cutover and compatibility

**Goal:** upgrade existing installations without losing commission history or changing old calculations.

## Rules

1. Never delete or rename legacy DocTypes as part of the first rollout.
2. Never rewrite submitted Commission Entry or Sales Credit Event history.
3. Do not infer missing historical positions, territories, owners, UOM conversions or FX rates from current configuration.
4. Migrations must be idempotent and safe to rerun.
5. Data backfills must be separately runnable, bounded and produce dry-run reports first.
6. Cutover dates must be explicit, timezone/date semantics documented, and boundary dates tested.
7. Reversals must work even after feature flags/cutover settings change.
8. Preserve compatibility for all previously supported snapshot schemas.
9. **Do not clear `Commission Settings.snapshot_required_from` during normal operation.** Sales Invoice submission fails closed if it is cleared, and the current migration patch resets a cleared value to the migration date on the next `bench migrate`. Before any migration, verify and restore the site's original snapshot cutover date; otherwise invoices between the original date and the reset date could be routed through the legacy path. Add a pre-migrate/preflight check and back up the setting.

## Steps

1. Build schema patches for new modules/DocTypes and optional links/fields.
2. Test `bench migrate` against a fresh site and an upgraded copy of a representative populated site.
3. Before migration, capture `snapshot_required_from`; compare it with the approved deployment record and abort if the required snapshot cutover has been cleared or unexpectedly changed. Restore the approved original `snapshot_required_from` before proceeding.
4. Add preflight validation reporting missing company, currency, UOM, owner, policy version and source references.
5. Build a dry-run adapter from legacy Commission Target records to the new Performance Target contract.
6. Compare old and new target achievements for a representative period and produce a variance report.
7. Do not auto-enable new target evaluation when the comparison has unexplained differences.
8. Build a separate migration/backfill command with checkpointing and idempotency.
9. Freeze the old-to-new target ownership mapping and record migration metadata.
10. Pilot in one company or controlled plan with new paths disabled for all other records.
11. Run parallel read-only comparison for an agreed period.
12. Obtain Commission Manager, Sales Manager and Accounts approval.
13. Enable via explicit settings only after reconciliation and rollback criteria pass.
14. Keep a documented rollback plan. Rollback means disabling new generation for future transactions; never deleting/reversing already posted events without an audited correction.

## Acceptance gate

- Fresh install passes.
- Upgrade site passes.
- Migration dry-run is repeatable.
- Legacy results remain unchanged outside the explicit cutover scope.
- New and legacy records are distinguishable and drillable.

---

# 17. Phase 15 — Automated test strategy and release gates

**Goal:** test the real business lifecycle, not just isolated calculation functions.

## 17.1 Unit tests

Cover:

- effective dating and overlap rules;
- scope precedence and ambiguity;
- credit allocation and largest-remainder rounding;
- money and quantity precision independently;
- partner shared-primary vs additive-overlay policies;
- direct/manager roll-up and no roll-up-of-roll-up;
- amount-only, quantity-only and combined reversals;
- target basis/owner/currency/UOM validation;
- attainment exact threshold boundaries;
- quota distribution and residual handling;
- accelerator tiers and manager override rules;
- deterministic event identity and evidence hashes.

## 17.2 Database integration tests

Cover:

- all new DocType controllers and mandatory fields;
- database unique identity constraints;
- submitted-record immutability;
- permissions and owner/company isolation;
- patch/migration idempotency;
- event replay and reconciliation;
- achievement persistence and rebuild;
- background-job retry/resume.

## 17.3 Real ERPNext lifecycle tests

At minimum:

- Sales Invoice submit → frozen snapshot → commission path and performance/credit paths independently;
- Sales Invoice cancellation with flag still on and after flag off;
- return/credit note with original item row mapping;
- POS Invoice submit/cancel if included in supported release;
- Delivery Note submit/cancel if On Delivery is supported;
- Payment Entry submit/cancel and allocation changes;
- Unreconcile Payment;
- rollback when a later hook step fails;
- retry after duplicate generation;
- feature flag off preserves legacy output exactly;
- cutover day before/on/after boundaries;
- commission plan with no target and performance target with no commission rule;
- same transaction counted once in company actuals despite multiple targets, recipients or managers;
- Commission Entry settlement/payroll/supplier payout/GL flow after new commission adapter integration.

## 17.4 Concurrency

- Use independent database connections/transactions for true race tests where the harness supports them.
- Deterministic unit tests of the duplicate-key losing branch are useful but must not be reported as proof of simultaneous multi-transaction behavior.
- Test two submissions competing on the same event identity and conflicting payloads.

## 17.5 Role tests

Test direct get_doc, list, report, API and export paths for every role in Phase 3.

## 17.6 Version matrix

- Supported Frappe/ERPNext v15 combination;
- supported Frappe/ERPNext v16 combination;
- matching HRMS versions where payroll integration is enabled.

Do not advertise v15/v16 compatibility until both matrices pass. Record any intentionally unsupported combinations.

## 17.7 Commands

Run focused tests during development, then the full suite:

```bash
cd ~/frappe-bench
bench --site <test-site> run-tests --module <focused.module.path>
bench --site <test-site> run-tests --app sales_commission_management
ruff check .
ruff format --check .
uvx semgrep scan --config /path/to/frappe-semgrep-rules/rules <changed-files>
```

For the full suite, capture the actual process exit code and complete final summary. A non-empty log, a watcher stopping, or a partial test report is not a pass.

## Acceptance gate

- All required focused and integration tests pass.
- Full app suite passes with exit code zero.
- Static checks pass.
- Version matrix evidence is attached to release notes.
- No unexplained payout/commission regression failures are ignored because they are outside the changed files; investigate whether they are pre-existing by reproducing on a synchronized clean site.

---

# 18. Phase 16 — Documentation, operations and release

**Goal:** leave maintainers with an accurate explanation of what is implemented and how to operate it.

## Required living documentation

Update:

- `README.md` — product overview, supported version matrix and setup;
- `docs/README.md` — document index;
- `docs/architecture.md` — module and domain boundaries plus data flows;
- `docs/doctypes.md` — every new DocType and field ownership;
- `docs/hooks.md` — exact hook registrations and ordering;
- `docs/calculation.md` — formulas, measurement bases and financial integration;
- `docs/api.md` — permitted service endpoints;
- `docs/testing.md` — module tests and full release commands;
- `docs/installation.md` — migration and configuration steps;
- `docs/change.md` — versioned changes;
- runbooks for period close, reconciliation, replay, cutover, recovery and rollback.

Historical audit/decision records should remain point-in-time records. Do not rewrite history to make an earlier design look as if it had already been implemented.

## Operational runbooks

1. Configure company, commission accounts, roles and feature flags.
2. Configure performance plan/version/targets and approval flow.
3. Configure organization hierarchy and effective dates.
4. Set cutover dates and validate preflight controls.
5. Reconcile source documents to Sales Credit Events and target progress.
6. Run performance rebuild and inspect incomplete targets.
7. Close/reopen Commission Period and Performance Period.
8. Perform controlled replay and event correction.
9. Recover from failed jobs, failed submit transactions and duplicate identity conflicts.
10. Roll back new generation without deleting historical events.

## Acceptance gate

- Documentation distinguishes delivered, partially delivered and planned features.
- Fresh install and upgrade instructions are tested.
- A system administrator can configure the application from docs alone.
- An accountant can complete the commission lifecycle from docs alone.
- A sales manager can configure and review performance targets from docs alone.

---

# 19. Recommended implementation order and commit plan

Do not try to implement everything in one enormous agent run. Use these milestones in order:

| Milestone | Deliverable | Typical commit boundary |
|---|---|---|
| M0 | Baseline tests, inventory, branch and compatibility record | `docs: record enterprise SPM baseline` |
| M1 | Approved architecture decisions/ADRs | `docs: define SPM domain and policy contracts` |
| M2 | Frappe module discovery and workspace shells | `feat: add modular monolith business modules` |
| M3 | Role matrix and permission tests | `feat: add SPM role and data-scope policies` |
| M4 | Frozen participant-position snapshot evidence | `feat: freeze seller position evidence in attribution snapshots` |
| M5 | First-class Performance Plan/Version/Target | `feat: add independent performance target model` |
| M6 | Legacy target adapter and shared target progress contract | `feat: connect legacy and independent performance targets` |
| M7 | Source adapters and durable credit coverage | `feat: extend durable credit source integration` |
| M8 | Persisted performance measurement and achievements | `feat: persist reproducible performance achievements` |
| M9 | Quota distribution and review workflow | `feat: add approved quota distribution workflow` |
| M10 | Incentive policy versions and Commission Entry adapter | `feat: integrate approved incentives with commission ledger` |
| M11 | Period close/reconciliation/replay controls | `feat: add performance governance and close evidence` |
| M12 | Workspaces, dashboards, reports and APIs | `feat: add role-based performance and organization workspaces` |
| M13 | Migrations, compatibility matrix and release runbooks | `release: validate enterprise SPM rollout` |

The actual scope of each commit must stay small enough to review. Split a milestone into multiple commits/PRs if it changes multiple lifecycle concerns.

---

# 20. Definition of done for the whole product

The application is ready to be described as an enterprise Sales Performance and Incentive Management platform only when all of the following are true:

## Architecture

- One installable Frappe app with clear business modules.
- Commission, sales credit, performance, organization and payout ownership are explicit.
- No duplicate source of truth or duplicate financial ledger.
- Frozen versions and transaction snapshots support historical reproducibility.

## Business workflow

- Salesperson can see personal performance and permitted commission information.
- Sales manager can see authorized team/region results and manage approved targets/quotas.
- Commission manager can configure and review commission plans, entries and settlements.
- Accountant can reconcile accruals, liabilities, payouts and GL.
- Administrator can manage organization, access, policies and governance.

## Data and controls

- Performance Targets exist independently of Commission Plans.
- Position assignment and territory evidence are frozen on transactions.
- Sales Credit Events are durable, immutable, reversible and reconciled.
- Performance achievements are reproducible from facts/events and policy versions.
- Commission Entry remains the only commission payable ledger.
- Period close/reopen and replay are audited.
- Company/owner/role access is enforced server-side.

## Engineering quality

- All lifecycle integration tests pass.
- Full app suite exits zero.
- Frappe v15/v16 compatibility is proven for advertised releases.
- Migration and rollback runbooks are tested.
- No core framework edits and no unsafe transaction commits.
- Dashboards reconcile to underlying records and reports.

---

# 21. Immediate first task for the coding agent

Do not start by moving DocTypes or creating dashboards.

Start with **Phase 0 and Phase 1 only**:

1. Refresh the branch and report the current SHA.
2. Run the baseline full app suite and static checks on a synchronized test site.
3. Produce the DocType/module/hook/permission/workspace inventory.
4. Write the seven ADRs, including explicit proposed defaults for the business decisions, and mark decisions that require business approval.
5. Return a concise implementation proposal with:
   - exact existing files to preserve;
   - proposed new module/package structure following the installed Frappe version;
   - new DocTypes and their owners;
   - data migration risks;
   - test strategy;
   - small first PR scope.

Do not implement Phase 2 until the baseline and architecture decisions have been reviewed. Do not change `Commission Entry`, legacy commission generation, settlement, payout or GL behavior during the initial module-structure work.

**End of plan.**


---

## Migrated from `enterprise-spm-module-inventory.md`

# Enterprise SPM Module Mapping Inventory

Phase 2 planning artifact. It maps every existing asset to its current owner, its proposed module and a migration decision. **No DocType is moved by this document.** It is the reviewed plan for later moves.

Reconciled with the repository at `93ce806` (the module scaffolding), not assumed from the Phase 0 counts.

## Rules

1. **Metadata ownership is not physical location.** A DocType's Frappe `module` field decides where its controller folder lives (`<module_package>/doctype/<name>/`). A plain Python service module (`target_progress.py`, `credit_ledger.py`, `sales_credit.py`) has no module metadata, so its file can stay in its current package until a separate code-move phase. Only DocTypes move in a DocType-move phase.
2. **Identity is invariant.** A DocType move never renames the DocType or its database table. No data migration is involved.
3. **Permissions are not module-based.** Roles live on the DocType; workspace visibility is navigation, never security.
4. **One owner per asset.** Every asset has exactly one proposed module.
5. **Moves are deferred, never silently done.** A `Defer` row waits for its own approved phase.

Role legend: SM System Manager, CM Commission Manager, AM Accounts Manager, AU Accounts User, SLM Sales Manager, SP Sales Person, CA Commission Admin.

## Summary (reconciled at `93ce806`)

| Asset | Count | Note |
|---|---|---|
| Frappe Modules | 4 | 1 existing + 3 scaffolded |
| Workspaces | 4 | 1 existing + 3 scaffolded |
| DocTypes | 29 | none moved yet |
| Script Reports | 30 | The Phase 0 baseline recorded 31 because the folder listing included `__pycache__`. The real count is 30. |
| Dashboard Charts | 11 | |
| Dashboard Chart Sources | 2 | |
| Number Cards | 13 | |
| Print Formats | 24 | |
| Dashboards | 2 | |
| Sidebars | 1 | |
| Whitelisted functions | 41 | |
| Test modules | 56 | 55 baseline + `test_module_scaffolding` |
| Patch entries | 15 | |
| Daily scheduler jobs | 2 | |

## 1. DocTypes

`Deps` lists the main DocTypes and services used. `Tests` lists the main existing modules. Proposed modules: SCM = Sales Commission Management, PERF = Sales Performance, ORG = Sales Organization, SCG = Sales Credit Governance.

| Kind | DocType | Current | Proposed | Source | Deps | Roles | Tests | Decision | Risk |
|---|---|---|---|---|---|---|---|---|---|
| Child | Commission Account Mapping | SCM | SCM | `doctype/commission_account_mapping` | Company, Account | (child) | settlement tests | Retain | Low |
| Submittable | Commission Accrual Batch | SCM | SCM | `doctype/commission_accrual_batch` | Commission Entry, Journal Entry, Account | AM, AU, CM, SLM, SP, SM | `doctype.commission_entry.*` | Retain | Medium: GL posting |
| Child | Commission Accrual Batch Item | SCM | SCM | `doctype/commission_accrual_batch_item` | Commission Entry, Account, Project | (child) | same | Retain | Low |
| Document | Commission Collection Allocation Event | SCM | **PERF** | `doctype/commission_collection_allocation_event` | target progress service, Payment Entry | AM, CM, SM | `doctype.commission_collection_allocation_event.*`, `tests.test_collection_entry_scoping` | **Defer** (target-progress phase) | Medium: ledger evidence |
| Child | Commission Collection Event | SCM | SCM | `doctype/commission_collection_event` | Commission Entry, Payment Entry | (child) | `doctype.commission_entry.test_commission_collection_delta` | Retain | Low |
| Child | Commission Contributor | SCM | SCM | `doctype/commission_contributor` | Sales Person, Sales Partner | (child) | `tests.test_item_attribution` | Retain | Low |
| Submittable | Commission Entry | SCM | SCM | `doctype/commission_entry` | Plan, Rule, Plan Version, Settings, Payout | AM, AU, CM, SLM, SP, SM | `doctype.commission_entry.*` (12 modules) | **Retain** (financial ledger) | High: core ledger |
| Document | Commission GL Idempotency | SCM | SCM | `doctype/commission_gl_idempotency` | Journal Entry | AM, AU, CM, SLM, SP, SM | `payout.test_recovery` | Retain | Medium: GL uniqueness |
| Submittable | Commission Payout Event | SCM | SCM | `doctype/commission_payout_event` | Settlement, Salary Slip, Payroll Entry | AM, AU, CM, SLM, SP, SM | `doctype.commission_payout_event.*` | Retain | Medium: payout ledger |
| Document | Commission Period | SCM | SCM | `doctype/commission_period` | Company, Fiscal Year | AM, AU, CM, SLM, SP, SM | `tests.test_commission_period_governance`, `tests.test_period_reconciliation` | Retain | Medium: period gate |
| Document | Commission Plan | SCM | SCM | `doctype/commission_plan` | Rules, Slabs, Contributors, Targets, Settings | AM, AU, CM, SLM, SP, SM | `doctype.commission_plan.*`, `tests.test_item_attribution` | Retain | High: config root |
| Submittable | Commission Plan Version | SCM | SCM | `doctype/commission_plan_version` | Commission Plan | CM, SM | `tests.test_plan_versioning` | Retain | High: frozen config |
| Child | Commission Rule | SCM | SCM | `doctype/commission_rule` | Commission Plan, Item | (child) | `doctype.commission_plan.*` | Retain | Low |
| Document | Commission Salary Allocation | SCM | SCM | `doctype/commission_salary_allocation` | Salary Slip, Commission Entry | AM, CA, CM, SM | `payout.test_payroll_salary_allocation` | Retain | Medium: payroll |
| Single | Commission Settings | SCM | SCM | `doctype/commission_settings` | Company, Account, Currency | AM, AU, CM, SLM, SP, SM | `tests.test_commission_settings_migration`, `doctype.commission_settings.*` | Retain | High: global config |
| Submittable | Commission Settlement | SCM | SCM | `doctype/commission_settlement` | Entry, Payout Event, PI, Additional Salary | AM, AU, CM, SLM, SP, SM | `doctype.commission_settlement.*` | Retain | High: payout |
| Child | Commission Settlement Item | SCM | SCM | `doctype/commission_settlement_item` | Commission Entry | (child) | same | Retain | Low |
| Child | Commission Slab | SCM | SCM | `doctype/commission_slab` | Commission Plan | (child) | `doctype.commission_entry.*` | Retain | Low |
| Child | Commission Target | SCM | SCM | `doctype/commission_target` | Commission Plan | (child) | `tests.test_target_resolution`, `tests.test_target_progress_v7` | **Defer** (adapter until Performance Target exists) | Medium |
| Document | Commission Target Achievement | SCM | **PERF** | `doctype/commission_target_achievement` | Target, Progress Event, Plan | AM, CM, SLM, SM | `doctype.commission_target_achievement.*` | **Defer** | Medium |
| Child | Commission Target Achievement Detail | SCM | **PERF** | `doctype/commission_target_achievement_detail` | Achievement, Progress Event | (child) | same | **Defer** | Low |
| Document | Commission Target Progress Event | SCM | **PERF** | `doctype/commission_target_progress_event` | Plan, Target, Invoice, Payment | AM, CM, SLM, SM | `tests.test_target_progress_v7`, `tests.test_target_progress_frozen_versions`, `tests.test_target_progress_partner_allocation` | **Defer** (single-ledger audit) | High: measurement evidence |
| Submittable | Sales Credit Event | SCM | **SCG** | `doctype/sales_credit_event` | `sales_credit`, `credit_ledger`, Commission Settings | AM, AU, CM, SM | `tests.test_credit_ledger` | **Move** (dedicated phase, after activation review) | High: durable credit-ledger DocType. 0 rows at baseline, activation and reconciliation still required |
| Document | Sales Organization Unit | SCM | **ORG** | `doctype/sales_organization_unit` | Company | AM, AU, CM, SLM, SP, SM | `tests.test_sales_organization` | **Move** | Medium: cross-company links |
| Document | Sales Organization Unit Membership | SCM | **ORG** | `doctype/sales_organization_unit_membership` | Unit, Position | AM, AU, CM, SLM, SP, SM | `tests.test_sales_organization` | **Move** | Medium |
| Document | Sales Position | SCM | **ORG** | `doctype/sales_position` | Company | AM, AU, CM, SLM, SP, SM | `tests.test_sales_organization` | **Move** | Medium |
| Document | Sales Position Assignment | SCM | **ORG** | `doctype/sales_position_assignment` | Position, Sales Person, Sales Partner | AM, AU, CM, SLM, SP, SM | `tests.test_sales_organization`, `tests.test_organization_service` | **Move** | Medium |
| Document | Sales Position Relationship | SCM | **ORG** | `doctype/sales_position_relationship` | Position (parent/child) | AM, AU, CM, SLM, SP, SM | `tests.test_sales_organization` | **Move** | Medium: cycle checks |
| Document | Sales Territory Alignment | SCM | **ORG** | `doctype/sales_territory_alignment` | Position or Unit, Territory | AM, AU, CM, SLM, SP, SM | `tests.test_sales_organization`, `tests.test_transaction_dimensions` | **Move** | High: frozen region |

Result: **17 Retain, 5 Defer, 7 Move** (6 Organization DocTypes and `Sales Credit Event`). Total 29.

Scope of detail: the DocType table carries every dimension per row (owner, source, dependencies, roles, tests, decision, risk). The other sections are module-mapping records: they name each asset, its current owner, its proposed module and its decision. Where an asset class has no permissions, dependencies or tests of its own (a chart, a print format), that is stated rather than shown as empty columns. The whitelisted functions are named individually in section 6, and test modules are grouped by the area they test because they move with their code.

## 2. Script Reports

Each report's folder follows its module directory. Moves are deferred with their code.

| Report | Proposed | Decision |
|---|---|---|
| collection_based_commission | SCM | Retain |
| commission_accrual_register | SCM | Retain |
| commission_by_item | SCM | Retain |
| commission_by_item_group | SCM | Retain |
| commission_by_plan | SCM | Retain |
| commission_component_register | SCM | Retain |
| commission_expense_analysis | SCM | Retain |
| commission_gl_reconciliation | SCM | Retain |
| commission_payable_aging | SCM | Retain |
| commission_payout_event_history | SCM | Retain |
| commission_register | SCM | Retain |
| commission_roi_by_item_group | SCM | Retain |
| gross_profit_vs_commission | SCM | Retain |
| payment_allocation_register | SCM | Retain |
| recoverable_commission | SCM | Retain |
| returns_and_clawbacks | SCM | Retain |
| sales_partner_commission_statement | SCM | Retain |
| sales_person_commission_statement | SCM | Retain |
| settlement_register | SCM | Retain |
| settlement_variance_report | SCM | Retain |
| settlement_vs_actual_payments | SCM | Retain |
| commission_target_performance | **PERF** | Defer |
| commission_target_progress_event_register | **PERF** | Defer |
| commission_target_variance_by_item_group | **PERF** | Defer |
| commission_target_variance_by_sales_partner | **PERF** | Defer |
| commission_target_variance_by_sales_person | **PERF** | Defer |
| sales_person_performance | **PERF** | Defer |
| slab_achievement | **PERF** | Defer |
| target_achievement | **PERF** | Defer |
| target_achievement_register | **PERF** | Defer |

Result: 21 SCM, 9 PERF (deferred). Total 30. The Phase 0 baseline said 31 because the folder listing counted `__pycache__`; this inventory reconciles it to 30.

## 3. Dashboard Charts, Chart Sources, Number Cards, Dashboards

| Asset | Type | Proposed | Decision |
|---|---|---|---|
| achievement_by_sales_partner | Chart | PERF | Defer |
| achievement_by_sales_person | Chart | PERF | Defer |
| commission_by_beneficiary_type | Chart | SCM | Retain |
| commission_by_sales_partner | Chart | SCM | Retain |
| commission_by_sales_person | Chart | SCM | Retain |
| commission_by_status | Chart | SCM | Retain |
| commission_trend | Chart | SCM | Retain |
| target_achievement_by_item_group | Chart | PERF | Defer |
| target_performance_by_commission_plan | Chart | PERF | Defer |
| target_status_distribution | Chart | PERF | Defer |
| target_vs_actual_by_period | Chart | PERF | Defer |
| target_performance_by_commission_plan | Chart Source | PERF | Defer |
| target_status_distribution | Chart Source | PERF | Defer |
| achieved_targets | Number Card | PERF | Defer |
| active_targets | Number Card | PERF | Defer |
| average_target_achievement | Number Card | PERF | Defer |
| incomplete_target_records | Number Card | PERF | Defer |
| targets_at_risk | Number Card | PERF | Defer |
| targets_not_started | Number Card | PERF | Defer |
| outstanding_commission | Number Card | SCM | Retain |
| total_accrued_commission | Number Card | SCM | Retain |
| total_commission_entries | Number Card | SCM | Retain |
| total_earned_commission | Number Card | SCM | Retain |
| total_paid_commission | Number Card | SCM | Retain |
| total_payable_commission | Number Card | SCM | Retain |
| Sales Commission Management | Dashboard | SCM | Retain |
| Commission Target Performance | Dashboard | PERF | Defer |

## 4. Print Formats

| Print Format | Proposed | Decision |
|---|---|---|
| collection_based_commission, commission_accrual_register, commission_by_item, commission_by_item_group, commission_by_plan, commission_expense_analysis, commission_gl_reconciliation, commission_payable_aging, commission_payout_event_history, commission_register, commission_roi_by_item_group, gross_profit_vs_commission, payment_allocation_register, recoverable_commission, returns_and_clawbacks, sales_partner_commission_statement, sales_person_commission_statement, settlement_register, settlement_variance_report, settlement_vs_actual_payments | SCM | Retain |
| commission_target_performance | PERF | Defer |
| slab_achievement | PERF | Defer |
| target_achievement | PERF | Defer |
| sales_person_performance | PERF | Defer |

Print formats follow the module of the report they print.

## 5. Workspaces and Sidebars

| Asset | Current | Proposed | Decision |
|---|---|---|---|
| Sales Commission Management | SCM | SCM | Retain |
| Sales Performance | PERF (scaffolded) | PERF | Retain |
| Sales Organization | ORG (scaffolded) | ORG | Retain |
| Sales Credit Governance | SCG (scaffolded) | SCG | Retain |
| sidebar `sales_commission_management` | SCM | SCM | Retain |

## 6. Whitelisted functions (41, every one named)

| Source | Functions | Proposed | Decision |
|---|---|---|---|
| `api.py` | get_commission_summary, get_commission_totals | SCM | Retain |
| `plan_versioning.py` | refreeze_commission_plan_versions | SCM | Retain |
| `target_performance.py` | get_target_progress_reconciliation, chart_target_performance_by_commission_plan, chart_target_status_distribution, chart_target_variance_by_dimension, get_target_performance_details, rebuild_target_achievements, get_target_achievement_rebuild_job_status, number_card_active_targets, number_card_achieved_targets, number_card_at_risk_targets, number_card_not_started_targets, number_card_incomplete_targets, number_card_average_target_achievement | PERF | Defer |
| `target_progress.py` | repair_invoice_target_progress_events | PERF | Defer |
| `doctype/commission_settlement/commission_settlement.py` | hrms_available, get_eligible_commission_entries, record_manual_payout, refresh_settlement_payout_status, record_manual_payout_event, manual_payout, create_manual_payout, record_manual_payment, process_manual_payout, manual_payment, make_commission_payment_entry, create_purchase_invoice, repair_settlement_fx, repair_commission_settlement_fx, repair_settlement_fx_snapshot, repair_fx | SCM | Retain |
| `doctype/commission_accrual_batch/commission_accrual_batch.py` | fetch_unaccrued_entries | SCM | Retain |
| `doctype/commission_period/commission_period.py` | reopen_commission_period | SCM | Retain |
| `doctype/commission_plan/commission_plan.py` | contributor_source_migration_audit | SCM | Retain |
| `payout/status.py`, `payout/migration_audit.py` | get_payout_status_for_settlement, get_payout_status_for_settlements, get_payout_status_map, run_audit_api | SCM | Retain |
| `report/commission_target_performance/commission_target_performance.py` | get_report_chart | PERF | Defer |

API paths are preserved in every case: a code move keeps the dotted path or adds a forwarding alias.

## 7. Hooks and service boundaries

| Hook group | Registered in | Stays in | Calls into |
|---|---|---|---|
| Sales Invoice / POS Invoice submit and cancel | SCM (`hooks.py`) | SCM | `target_progress` (PERF), `credit_ledger` (SCG) |
| Payment Entry / Journal Entry / Unreconcile Payment | SCM | SCM | `target_progress` collection events (PERF) |
| Salary Slip / Delivery Note | SCM | SCM | - |
| Daily scheduler | SCM | SCM | `commission_entry.recompute_period_slabs` (SCM), `target_performance` refresh (PERF) |

The ERPNext source hooks stay in the Sales Commission Management module (ADR-0002). They call the single event-writing services. Moving a service file is a code phase, not a DocType move.

## 8. Permissions

- No `has_permission` or `permission_query_conditions` hooks are registered. Access is DocType-role based (see the Roles column), plus record links and workspace visibility.
- Workspace visibility is navigation only. It is not a permission.
- The new workspaces are public during scaffolding. Phase 3 adds role-based visibility.
- Child tables inherit their parent's permissions.

## 9. Patches

All 15 patch entries (pre and post model sync) operate on commission schema and data (`rename_hashed_to_series`, settings migration, settlement link fields, attribution snapshot fields, collection event dedup and backfills, target achievement backfill, dashboard chart sources, snapshot cutover default, plan version preflight). Proposed module: SCM. Decision: Retain. Risk: Medium (data patches are the highest-risk, least-tested area). They run from `hooks.py` in the app's current package.

## 10. Test modules (56)

| Area | Modules | Proposed | Decision |
|---|---|---|---|
| Commission Entry, settlement, payout, period, plan, settings, reports | `doctype.commission_*`, `payout.*`, `tests.test_commission_*`, `tests.test_period_*`, `tests.test_role_policy`, `tests.test_dn_per_item`, `report.*` | SCM | Retain |
| Target progress, performance, frozen versions, partner allocation | `tests.test_target_*`, `doctype.commission_target_achievement.*`, `doctype.commission_target_progress_event.*` | PERF | Retain until the code moves |
| Organization | `tests.test_sales_organization`, `tests.test_organization_service`, `tests.test_transaction_dimensions` | ORG | Retain until the code moves |
| Sales credit and governance | `tests.test_sales_credit`, `tests.test_incentive_governance`, `tests.test_credit_ledger`, `tests.test_performance_engine`, `tests.test_incentive_engine` | SCG | Retain until the code moves |
| Module scaffolding | `tests.test_module_scaffolding` | - | Retain |

Tests move with their code, never ahead of it.

## 11. Migration order and rollback

Each step is its own reviewed phase. No step moves data.

| Order | Phase | Assets | Why this order | Rollback |
|---|---|---|---|---|
| 1 | Organization move | 6 organization DocTypes, workspace links | Lowest coupling: new records, few links, no financial entries | Reverse patch restores `module`; controller folder returns; no table renamed |
| 2 | Sales Credit Event move | `Sales Credit Event` | The durable credit-ledger DocType (0 rows at baseline). A separate activation and ledger-reconciliation review comes first | Same. Ledger rows are untouched because the DocType name is unchanged |
| 3 | Target and performance move | Target Progress Event, Achievement, Achievement Detail, Collection Allocation Event | Largest dependency: the single-ledger compatibility audit must come first | Same |
| - | Commission Target adapter | `Commission Target` child | Stays in SCM until the Performance Target model replaces it | Not moved |

Rollback properties:

- A DocType move changes only the `module` field and the controller folder location. The DocType name and therefore the database table stay identical.
- The reverse patch sets the old module and the folder is restored by reverting the commit.
- Permissions, report names, API paths and hooks do not change in a DocType move.
- This is necessary but not sufficient. Every move phase, and its rollback, must also verify controller imports, metadata synchronization, workspace links, caches and existing-site migration behavior, with fresh-site install and upgraded-site evidence.

## 12. Stop-condition checklist

| Condition | State |
|---|---|
| 1. Every asset has an explicit current and proposed owner | Met at module-mapping level. Every DocType is fully traced; other assets carry name, owner, proposed module and decision |
| 2. Every asset has a move, retain or defer decision | Met |
| 3. All cross-module service dependencies identified | Met (section 7) |
| 4. API paths, database identities, hooks, permissions and report names preserved | Recorded as invariants. Enforced by tests when a move happens |
| 5. Workspace visibility is not treated as permissions | Stated (section 8) |
| 6. Sales Credit Event placement reconciled with ADR-0001 | Met (ADR-0001 corrected, move proposed but not approved) |
| 7. Migration order and rollback strategy documented | Met (section 11), with rollback required to verify imports, metadata sync, workspace links, caches and upgraded-site behavior |

## 14. Move approvals

| Move | Decision | Condition |
|---|---|---|
| Organization (6 DocTypes) | Conditionally approved | Strictly behavior-preserving: module ownership and controller folders only, with fresh-site and upgraded-site migration evidence plus a tested rollback |
| Sales Credit Event (1 DocType) | Not approved | Needs a separate activation and ledger-reconciliation review |
| Target and Performance (4 ledger DocTypes) | Not approved | Needs the single-ledger and compatibility audit first |

## 13. Open decisions

- Approve the three DocType move phases (organization, sales credit event, target and performance).
- Assign the `Sales Credit Governance` workspace role visibility in Phase 3.
- Decide whether the service files (`target_progress.py`, `credit_ledger.py`) physically move with their DocTypes or later.


---

## Migrated from `enterprise-spm-single-ledger-audit.md`

# Single-Ledger Compatibility Audit

Stage 5 to Stage 6 boundary. Read-only analysis at commit `55d86f1`. It decides whether the existing target progress ledger can represent the new Performance Target domain, or whether a second ledger would be needed (ADR-0002 and ADR-0003 prefer reuse, and forbid a second ledger without a documented reason).

## What exists

| Ledger | DocType | Role |
|---|---|---|
| Target progress | `Commission Target Progress Event` | Append-only per-target KPI movements (invoice credit, return and cancellation reversals, collection credit, corrections) |
| Collection allocation | `Commission Collection Allocation Event` | Append-only customer collection/allocation movements that drive Collected Net Sales progress |
| Achievement projection | `Commission Target Achievement` (+ Detail) | Aggregated result snapshot per beneficiary and period |

The new contract (ADR-0003, plan section 7.6) adds `Performance Achievement` as the new projection; the question here is only the **event ledger**.

## Contract checklist

The plan's Phase 6 Step 1 asks whether the existing ledger can represent each item. Status values: **Represented** (an existing field carries it), **Extend** (an additive field is needed), **N/A**.

| Contract requirement | Existing evidence | Status | Proposed field |
|---|---|---|---|
| Performance Target ID | `commission_target_row_id` points at the legacy child row | **Extend** | `performance_target` (Link Performance Target) |
| Performance Plan Version | `plan_version` (Link Commission Plan Version) | **Extend** | `performance_plan_version` (Link Performance Plan Version) |
| Owner type / owner | `beneficiary_type` (Sales Person/Sales Partner), `sales_person`, `sales_partner` | **Extend** | `owner_type` (Data), `owner` (Dynamic Link) - keep the legacy fields |
| Period | `target_period_type`, `target_fiscal_year`, `target_monthly_distribution`, `posting_date` | **Extend** | `period_from`, `period_to` (Date) |
| Measurement basis | none | **Extend** | `measurement_basis` (Select, the performance engine's seven bases) |
| Frozen transaction dimensions | `attribution_snapshot` (Code JSON), `target_scope_type`, `target_item_group`, `target_item_code` | **Extend** | `transaction_dimensions` (Code JSON) for the v8 dimension block (region, customer group, channel, seats) |
| Currency / UOM | `source_currency`, `company_currency`, `target_currency`, `source_uom`, `target_uom`, with amounts per currency | **Represented** | - |
| Source event identity | `event_key`, `source_event_key`, `source_doctype`, `source_document`, `source_row`, `source_payment_entry`, `source_payment_reference`, `source_collection_allocation_event` | **Represented** | - |
| Reversals and partial reversals | `is_reversal`, `reverses_event`, `event_type` (Return Reversal, Cancellation Reversal, Collection Reversal, Correction), correction chain | **Represented** | - |
| Collected-sales allocation deltas | `Commission Collection Allocation Event` (`allocation_delta`, `collection_ratio_delta`, currency fields) plus progress rows linking it | **Represented** | - |
| Migration / legacy target references | `commission_plan`, `commission_target_row_id` | **Represented** | - |
| Idempotent identity | `event_key` unique, immutable payload comparison, DB uniqueness | **Represented** | - |

## Decision

**Reuse the existing target progress ledger. Do not create a second one.**

It represents every identity, currency, reversal and allocation concern already, and it has the append-only, idempotent, database-unique contract the new domain needs. Six additive fields (plus two owner fields) extend it to the Performance Target domain:

1. `performance_target` (Link Performance Target)
2. `performance_plan_version` (Link Performance Plan Version)
3. `owner_type` (Data) and `owner` (Dynamic Link)
4. `measurement_basis` (Select)
5. `period_from`, `period_to` (Date)
6. `transaction_dimensions` (Code JSON)

The legacy fields stay. Legacy rows keep `performance_target` empty and continue to be interpreted exactly as before (the frozen plan version is the compatibility path).

## What must not change

- Existing `event_key` values and the identity inputs of legacy events.
- The single event writer: invoice, payment and repair paths call the same service. A new adapter must not write progress rows directly.
- Legacy and new measurement must never run for the same source target at the same time (one active path per target, recorded by a migration id).
- The target progress cutover behavior and the target progress event immutability.

## Risks

| Risk | Mitigation |
|---|---|
| A new field changes the immutable-payload comparison of old events | The comparison only inspects keys present in the payload; new fields are compared only for new events |
| Two writers after the adapter arrives | One service entry point, and a test that the adapter does not write |
| Backfilled legacy rows gain a fabricated plan version | Never backfill `performance_plan_version`; leave it empty and keep the frozen-path fallback |
| Performance Achievement and Commission Target Achievement disagree | The adapter phase defines which projection is authoritative per target; the audit recommends the new projection for new targets only |

## Tests required before the adapter

- A legacy event with the new columns empty still loads and aggregates identically.
- A new-style event written through the adapter carries the Performance Target, version, owner, basis, period and dimensions.
- The same source target cannot produce both a legacy and a new-style progress row.
- Replaying an invoice produces no duplicate rows (identity).
- The collection allocation path keeps its existing events.

## Open decisions

- Which projection is authoritative for a target while both exist (`Commission Target Achievement` or `Performance Achievement`). Recommended: new targets use the new projection, legacy targets keep the old one until migrated.
- Whether `owner_type`/`owner` replace the legacy beneficiary fields for new rows or are written alongside them. Recommended: alongside, for one release.


---

## Migrated from `plan-sales-performance-incentive.md`

# Sales Performance & Incentive Architecture Plan

Status: proposed (2026-12-16). Branch: `docs/spm-incentive-architecture-plan`.
Scope: evolve `sales_commission_management` from a commission-with-targets app into a
multi-dimensional sales performance and incentive platform, without rewriting the
commission engine.

## 1. Current foundation

Already in the codebase and reused by this plan:

- **Frozen Plan Versions** (`Commission Plan Version`): immutable, hashed, effective-dated
  configuration. Every engine reads them instead of today's live plan.
- **Item-level attribution (v7)**: per invoice row, per stack group, with contributor
  identity, allocation and partner info frozen in `Commission Attribution Snapshot`.
- **Commission Entry**: the financial ledger (earned, accrued, eligible, payable,
  outstanding), with reversals as compensating entries.
- **Target Progress Event**: append-only KPI evidence with a deterministic event key.
- **Commission Settlement / Payout Event / collection allocation**: the payment lifecycle.
- **Commission Period**: period governance (close, audited reopen).
- Sales Person is already a nested set; Territory is already a tree; the invoice Sales Team
  child table already carries transaction-level splits.

## 2. Design principle

A sale is a fact. Sales credit is an attribution. Target achievement is a measurement.
Commission is a financial obligation. They are four different things and stay four
different records:

```
                 ERPNext source documents (Sales Invoice, Payment Entry)
                                  |
                   frozen transaction classification
                                  |
              +-------------------+-------------------+
              |                                       |
      commission engine                       sales credit engine
              |                                       |
      direct commission                       sales credit events
              |                                       |
              |                               performance engine
              |                                       |
              |                               attainment results
              |                                       |
              +-------------------+-------------------+
                                  |
                          incentive engine
                                  |
                    Commission Entry ledger
                                  |
                        settlement / payout
```

This is a directed processing architecture, not a requirement that every transaction
pass through every stage: direct commission generation never depends on a credit or
target event existing.

Commission eligibility and target eligibility are **independent decisions**. They may read
the same invoice and the same frozen plan version, but neither depends on the other
producing a record. An item can qualify for a target without earning commission, and earn
commission without qualifying for a particular target.

**Governing rule:** a source transaction is never counted as additional company sales
because it has multiple credit recipients, managers or performance objectives.

## 3. Organization and coverage

Four distinct concepts - never collapsed into Sales Person / Sales Partner:

| Concept | Example | Implementation |
|---|---|---|
| Participant | Salesperson A | existing `Sales Person` / `Sales Partner` |
| Position | Western Region Sales Manager | new `Sales Position` |
| Team | Western Sales Team | new `Sales Organization Unit` (never named `Sales Team` - ERPNext already uses that name for the transaction child table) |
| Territory | Western Region | existing `Territory` tree |

New doctypes:

- `Sales Position` - organizational seat.
- `Sales Position Assignment` - participant assigned to a seat, effective-dated.
- `Sales Organization Unit` + `Sales Organization Unit Membership` - persistent
  organizational group, independent of invoice attribution.
- `Sales Position Relationship` - relationship type: `Reporting`, `Quota Roll-up`,
  `Commission Roll-up`. HR reporting never implies commission eligibility.
- `Sales Territory Alignment` - position/unit aligned to region, product family, item
  group, customer group, channel - effective-dated.

A salesperson moving regions in July must not reassign January sales.

**Region source decision:** the customer `Territory` and the commercial region in which an
item is sold are not necessarily the same. The resolved region is frozen on each
transaction line.

## 4. Three-way distinction (architecture invariant)

| Concept | Question | Example | Stored on |
|---|---|---|---|
| Quota owner | Who is accountable for the target? | Western Region Manager | `Performance Target.owner_type/owner` |
| Credit recipient | Who receives credit for this sale? | Salesperson A, 60% | `Sales Credit Event.recipient` |
| Transaction dimension | What does the sale belong to? | Western Region, Tomato F1 | frozen fields on the transaction/credit |

Invariants:

1. An owner is not necessarily a credit recipient.
2. A dimension is never a commission recipient (region is measured, not paid) - it may
   still be a quota owner (for example a Territory owning a regional target).
3. One recipient can be measured by several owners' targets.
4. One source row may appear in many objectives, but company actual sales counts it once.

**Attribution granularity is explicit**: `attribution_granularity = Invoice | Item`.
Invoice-level Sales Team fallback applies the invoice-wide percentage to every qualifying
item and must be recorded as invoice-level evidence - never reported as proof that a
particular salesperson sold a particular item. Item-level attribution belongs to the
credit engine (Stage 4).

## 5. Sales Credit Event contract

Immutable evidence record:

```
Source:      source_doctype, source_document, source_row
Policy:      credit_rule, credit_rule_version (frozen), credit_type, credit_pool
Recipient:   recipient_type (Participant|Position|Team), recipient_id,
             position, position_assignment
Dimensions:  company, region, item_code, item_group, customer
Measurement: metric, credit_split_pct, credited_quantity, credited_amount,
             currency, uom
Audit:       event_key, event_type, reverses_event, derived_from_credit_event,
             calculation_snapshot
```

Identity hash input:

```
{ source_doctype, source_document, source_row,
  credit_rule_version, recipient_type, recipient_id,
  position_assignment, credit_pool, credit_type, metric,
  credit_stream_key, event_type, derived_from_credit_event,
  reverses_event }
```

- `credit_stream_key` distinguishes genuinely different credit streams; it is never the
  old Commission Component ID.
- `recipient_type` + `recipient_id` are part of the identity: a participant or partner may
  have no position assignment at all.
- `position_assignment` (not just position) is stored: history must know who held the seat.
- `credit_rule_version` is frozen: a changed rule never rewrites history.
- `derived_from_credit_event` is empty for directly allocated credits and identifies the
  originating event for derived management credits. It makes roll-ups traceable and blocks
  roll-up of roll-up unless the rule explicitly allows it.

Credit types: `Direct`, `Split`, `Team Roll-up`, `Management Roll-up`, `Partner Overlay`.
Credit pools: `PRIMARY_SELLER` (exclusive), `TEAM_ROLLUP`, `PARTNER_OVERLAY` (independent).

Invariants:
- `PRIMARY_SELLER` events sum to the pool total (100%) **within one exclusive allocation
  stream**: `(source row, credit rule version, credit stream, credit pool, metric)`.
  Unrelated streams are never combined.
- Partner participation follows an explicit policy: `ADDITIVE_OVERLAY` grants independent
  `PARTNER_OVERLAY` credit (not consuming the seller total) while `SHARED_PRIMARY` puts the
  partner into the exclusive `PRIMARY_SELLER` allocation - it never creates an additional
  partner pool credit.
- Reversals follow a precise lifecycle: original credits must satisfy the allocation total
  per stream; each reversal references exactly one original event and is its exact signed
  inverse at accounting precision; a partial correction references the original and keeps a
  defined remaining balance; repeated processing never creates duplicate reversals.
- A roll-up never becomes a primary credit.

Target events keep the existing Stage 1 event-key contract for compatibility. The
long-term Performance Target event additionally identifies the Performance Plan Version
and beneficiary type.

**Versioning ownership.** Every frozen reference has an owner: `Commission Plan Version`
(existing), `Sales Credit Rule Version`, `Performance Plan Version`, an approved
`Quota Distribution` version, the effective `Sales Territory Alignment`, and a versioned
`Management Override Rule` (inside an Incentive Plan Version or its own model). A historical
credit or incentive must be reproducible without reading today's live organization or
compensation settings.

## 6. Materialization policy

Do not create a credit event for every dimension. Materialize only when there is a
genuine attribution or compensation reason:

| Need | Materialize? | Why |
|---|---|---|
| Direct / split seller credit | Yes | Attribution, settlement and target measurement |
| Partner overlay | Only if a partner target or compensation exists | Otherwise a report dimension |
| Team / manager roll-up | Only if a manager commission needs an auditable rolled basis | Team targets can aggregate primary credits |
| Region / territory | No | Measure qualifying facts by frozen dimension |
| Collected sales | No | Measure from payment allocations |

Reporting must never add roll-up credits to company actual sales.

## 7. Performance targets

`Performance Target` becomes first-class (eventually outside the Commission Plan child
table):

| Field | Example |
|---|---|
| Owner type / owner | Position / Western Region Manager |
| Metric | Quantity, Net Sales, Gross Profit, Collected Net Sales |
| Period | Q1 2027 |
| Value / UOM / currency | 10,000 / Package / YER |
| Scope | region, product family, item group, item code |
| Measurement basis | see below |
| Credit policy version | frozen reference |

Measurement bases: `Actual Transaction`, `Direct Sales Credit`, `Team Roll-up`,
`Management Roll-up`, `Partner Credit`, `Collected Sales`, `Gross Profit`. The basis decides
whether a manager target measures regional sales or the eligible credit of direct reports.

Owner and scope are separate: a manager can own a target scoped to tomato seeds in their
region.

## 8. Quota distribution

`Quota Distribution` stores parent, child, distribution %, resulting value, method
(manual / even / historical / weighted), approver, approved on, version, effective period.

- 100% validation applies only to complete-allocation groups with compatible metric, UOM,
  period and scope.
- A roll-up target is not a distributed child and never adds into the parent.

## 9. Manager overrides

`Management Override Rule`: eligible positions, basis (`Net Sales`, `Gross Profit`,
`Subordinate Commission`), include own sales, include partner sales, reduce on returns or
collection failures, additive vs share. `management_override_pct` is never a sales-credit
allocation.

## 10. Percentage semantics

Seven distinct percentages, seven distinct fields: `quota_distribution_pct`,
`credit_split_pct`, `target_credit_factor_pct`, `commission_rate_pct`,
`management_override_pct`, `rollup_credit_factor_pct`, `attainment_pct`. Never reuse one
field for another.

`rollup_credit_factor_pct` scales the manager's credited basis; `management_override_pct`
separately calculates compensation:

| Calculation | Value |
|---|---|
| Team qualifying sales | 100,000 YER |
| Manager roll-up factor | 50% |
| Manager credited basis | 50,000 YER |
| Manager commission override | 1% |
| Manager commission | 500 YER |

`attainment_pct` is a calculated result, not an allocation policy: it belongs on the
attainment result or projection, not in configuration.

## 11. Roadmap

| Stage | Deliverable | Scope |
|---|---|---|
| 1 | Independent target resolution | Existing doctypes only (see §12) |
| 2 | Organization model | Position, Assignment, Sales Organization Unit, Relationships |
| 3 | Effective-dated transaction dimensions | Frozen region, item and attribution |
| 4 | Sales Credit Engine | Direct, split, partner, controlled manager roll-up |
| 5 | Independent Performance Engine | Targets, measurements, quota distribution |
| 6 | Commission integration | Direct commission, manager override, accelerators |
| 7 | Enterprise governance | Reconciliation, reversal, period close, replay, performance |

No stage introduces all the doctypes at once. Contracts and event identities come first.

## 12. Stage 1 (approved with corrections): independent target resolution

New service `target_resolution.py` so `target_progress.py` (2,355 lines) does not grow:

| Service | Expected behavior |
|---|---|
| `resolve_applicable_plan_versions(doc)` | Uses `_discover_frozen_candidates()`; returns effective-dated plan configurations - header applicability only, never commission components. |
| `load_frozen_targets(candidate)` | Reads target rows directly from the frozen configuration. |
| `qualify_targets_for_item(...)` | Applies KPI or Matched qualification independently. |
| `resolve_target_beneficiaries(...)` | Frozen contributors, no internal contributors, or invoice Sales Team according to the frozen `contributor_source`; records `attribution_granularity`. |
| `_iter_invoice_target_events()` | Processes each plan/item/target once; KPI targets do not depend on commission components. |

Five enforced rules:

1. A `NO_MATCH` item snapshot row is still eligible for KPI target evaluation.
2. A Matched target requires **same-plan, same-version frozen component evidence** on the
   item. `_resolve_eligible_commission_rule()` re-evaluates the live plan, so it is used
   only on the legacy path where no frozen component evidence exists.
3. Repeated stack-group components never produce duplicate target credits.
4. Conflicting beneficiary allocation information produces an explicit incomplete/error
   outcome - never an arbitrary percentage.
5. Every generated invoice target event stores the selected Plan Version and
   attribution-source evidence.
6. The v7 snapshot freezes the invoice-level Sales Team attribution, and every target
   event records whether its beneficiary source was frozen invoice-level or item-level
   attribution:

   ```
   { "attribution_granularity": "Invoice",
     "sales_team": [ {"sales_person": "Salesperson A", "allocated_percentage": 60.0},
                     {"sales_person": "Salesperson B", "allocated_percentage": 40.0} ] }
   ```

   This keeps three things distinct: what the invoice recorded, what the commission
   component resolved, and what the target engine used. No new DocType is required.

Acceptance tests:

| Scenario | Required result |
|---|---|
| KPI target and `NO_MATCH` item | Target event created when other eligibility conditions pass |
| Matched target with live rule but no frozen component | No v7 event |
| Matched target with frozen same-plan component | Event created |
| Frozen plan contributor source | Uses frozen contributors |
| Invoice Sales Team source | Invoice-wide attribution explicitly recorded (`attribution_granularity = Invoice`) |
| Multiple components, identical beneficiary splits | One event per target and beneficiary |
| Multiple components, conflicting beneficiary splits | Incomplete/error, no arbitrary allocation |
| Two different recipients with no position assignments | Distinct event identities |
| Historical replay | Original Plan Version retained |
| Collection and return paths | No regression |

Stage 1 is also a prerequisite for the credit engine: it establishes the frozen-plan,
basis-aware target resolution that later stages feed from credit events.

## 13. Open decisions (business, before Stage 2)

1. Does the manager roll-up equal full team sales or a percentage?
2. Is management override applied to team Net Sales or to subordinate commissions?
3. Is the region a Territory, a custom dimension, or both?
4. Which distribution groups must sum to 100%?
5. Which target owner types are enabled first?

## 14. Non-goals and risks

- Not a rewrite: `Commission Entry`, settlement and payout stay the financial ledger.
- No credit event per dimension; double counting is an architecture invariant, not a report
  fix.
- Frozen configuration is mandatory: historical processing never reads live plan config.
- The target-progress cutover stays disabled until Stage 1 and reconciliation controls are
  complete.
- Cross-version validation (Frappe v15/v16) remains a release gate.


---

## Migrated from `stage2-target-progress-ledger-status.md`

﻿# Stage 2 - Commission Target Progress Ledger (WIP Status)

**Branch:** `feat/commission-target-progress-ledger`  
**Baseline:** `fix/target-uniqueness-scope` (e9749765dc964277ea9b674ac1c2bc0f5d23bb2d)  
**Spec:** `STAGE_2_COMMISSION_TARGET_PROGRESS_LEDGER.md` (design source; keep the reviewed copy in a reviewer-accessible shared location or repository path)

## Status
WIP code slices implemented and pushed. **Not release-ready. Do not enable cutover / do not merge as production-complete.** Stage 3 (slab/financial isolation) remains Finance/Product-gated.

## Implemented (code)
- **2.1 (partial):** New immutable DocTypes: Commission Target Progress Event, Commission Collection Allocation Event (controllers/validation/indexes/basic tests). Idempotent inserts + conflict checks in service layer.
- **2.2 (partial):** Shared plan resolution uses commission eligibility resolver (get_applicable_commission_plans) and winning-plan selection (plans[:1]) to avoid plan-stacking drift. Attribution prefers frozen snapshot; falls back to plan contributors / sales team. Missing genuine allocation % preserved as None (Allocated Share fail-closed).
- **2.3 (partial):** SI/POS submit hooks create KPI progress events (invoice credit). Return/cancel create append-only reversals. Collected Net Sales is excluded from invoice/return progress generation (allocation events are authoritative).
- **2.4a (partial):** Standalone collection allocation event plumbing in commission entry/unreconcile/reconcile paths (idempotent, shared key shape).
- **2.4b (partial):** Collection Credit/Reversal target progress events generated from standalone allocation events (signed ratio delta, capped to [0,1] cumulative bounds, idempotent deterministic keys).
- **2.5:** Target progress defaults to legacy Commission Entry aggregation. Explicit Event aggregation (`aggregation_mode="event"`) and Commission Target Progress Event history remain available for diagnostics and controlled evaluation. Event aggregation uses Commission Target Progress Event; config-hash mismatch/missing credited values mark bucket incomplete. Dry-run reconciliation compares legacy vs event and reports missing/unverifiable source diagnostics (read-only, bounded).
- **Safety guards:** target credit-affecting field changes blocked after progress events exist; target-row removal blocked when events exist; plan deletion blocked when progress events exist; malformed existing attribution snapshot fails closed; cutover read errors fail closed (missing schema field treated as pre-migration).

## Known gaps / pending
- 2.0 characterization and v15/v16 field-diff evidence not completed.
- DB integration tests/migrations not run in this environment (no bench). Need v15/v16 migrate + runtime evidence.
- Dry-run missing-source diagnostic is best-effort; collection check is per target-row (not per source item row) and may miss some per-item gaps.
- Collected-return/refund reversal policy for collected targets needs Finance/Product definition (no automatic invoice-return collection reversal created).
- Cutover is global (not per-company). Resolved as superseded by ADR-0009: the `target_progress_cutover_date` and `sales_credit_cutover_date` settings were removed; legacy Commission Entry aggregation is the default path and explicit Event aggregation remains available for diagnostics. No per-company transition control is currently required.
- No automatic backfill/history reconciliation write path.
- Semgrep rules-loaded scan not completed in this environment.

## Required before merge/cutover
- v15/v16 bench migrate + targeted Frappe tests (submit/cancel/retry/multi-ref/zero-CE/unreconcile, return mapping, cutover boundaries, hash mismatch, target/plan deletion guards, dry-run no writes).
- Finance/Product sign-off on Stage 2 semantics/cutover and collected-return/refund policy.
- Stage 3 remains gated (no payout/accrual/settlement/slab behavior changes).

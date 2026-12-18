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

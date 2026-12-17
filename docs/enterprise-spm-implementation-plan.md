# AI Coding Agent Implementation Plan
## Evolving `sales_commission_management` into an ERPNext-style Enterprise Sales Performance & Incentive Platform

**Repository:** `Manaa-Soft/sales_commission_management`  
**Starting branch:** `docs/spm-incentive-architecture-plan`  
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
- `credit_ledger.py` hooked to Sales Invoice submit and cancel. The ledger is feature-flag/cutover gated and currently documents a missing participant-to-position-assignment snapshot mapping.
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
3. Before migration, capture `snapshot_required_from`, `target_progress_cutover_date` and `sales_credit_cutover_date`; compare them with the approved deployment record and abort if the required snapshot cutover has been cleared or unexpectedly changed. Restore the approved original `snapshot_required_from` before proceeding.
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
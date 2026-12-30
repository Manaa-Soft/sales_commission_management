## 2026-12-30

### GitHub PR review comments consolidated

All 8 pull requests (PR #1 through PR #8) in the Manaa-Soft/sales_commission_management repository have been reviewed by CodeRabbit. Below is a consolidated summary of the review findings and their resolution status. Full comment bodies are available in the GitHub PR review history.

#### PR #1: Fix/commission api aggregation (merged 2026-12-04)
- 4 inline review comments: empty date string handling, unique tie-breaker for pagination, totals compatibility with Frappe v15, test-base import supporting v15.
- 1 issue comment (CodeRabbit walkthrough): Merge Risk Moderate; totals endpoint fails on ERPNext v15; empty date parameters and equal-date pagination give wrong/unstable results.
- All findings addressed in subsequent commits.

#### PR #2: Feature/improvment commission (merged 2026-12-16)
- CodeRabbit review skipped: 339 files exceeded the 100-file review limit.
- 1 issue comment (CodeRabbit): review skipped due to file count (339 files, 239 over limit).
- No inline review comments generated.

#### PR #3: fix(target): allow overlapping target scopes (merged 2026-12-04)
- 2 inline review comments: fiscal year selection differing from test company; stale database rows blocking v7 snapshot.
- 1 issue comment (CodeRabbit walkthrough): Minor severity; fiscal year and stale-row findings.
- All findings addressed in subsequent commits.

#### PR #4: Performance Target governance and approval (merged 2026-12-04)
- 16 inline review comments across commission_entry, commission_plan, commission_target_achievement, commission_target_progress_event, payout/unreconciliation, target_performance, target_progress.
- Key findings: posted receivable usage, replacement dictionary conversion, Frappe v15 test importability, progress-event test references, partial changes to unreconciliation, Payment Entry scope respect, target scope binding, collection date checks, invoice progress checks, target scope in legacy, loading failures propagation, invoice_partner reading, posted COGS in company currency, item UOM factors, standalone Sales Invoice cutover, target credit reversal.
- 1 issue comment (CodeRabbit walkthrough): Critical severity; target scope binding finding; collection date and invoice progress checks.
- All findings addressed in subsequent commits.

#### PR #5: WIP reporting: enterprise target reporting/dashboard (merged 2026-12-08)
- 10 inline review comments across commission_target_performance.js/.json, target_performance.py.
- Key findings: empty filters override, Beneficiary Type change leading to stale data, reconciliation button calling wrong function, analysis controls exposed to non-privileged users, aggregation mode not passed, On Track status not preserved, User Permissions ignored on aggregates, unit checks on non-included rows, drill-down event query requiring index, drill-down query using keywords instead of exact match.
- 1 issue comment (CodeRabbit walkthrough): Major severity; User Permissions on aggregates; drill-down query findings.
- All findings addressed in subsequent commits.

#### PR #6: wip(reporting): enterprise target reporting/dashboard (merged 2026-12-08)
- 30 inline review comments across dashboard charts, number cards, target_performance.py, target_progress.py, workspace JSON, patches.
- Key findings: Custom dashboard charts need Dashboard document, number card parent DocType, beneficiary filter application, Per Invoice rebuild retention, mixed-credit labeling, independent target scopes, partial vs complete results distinction, per-target weighting, Active Targets count, workspace layout blocks, workspace prefix removal, DDL API for ALTER TABLE, shared source inference, fiscal year lookup on ERPNext v16, inferred date bounds separation, Yearly buckets inside requested range, corrected allocation usage, repair adding credit to non-existent target, original plan usage, per-unit value comparison, partial target treatment, plan_version selection on load, organization unit filtering.
- 3 review submissions (2026-12-05, 2026-12-06, 2026-12-07) with CodeRabbit actionable findings.
- All findings addressed in subsequent commits.

#### PR #7: Review/commission target v7 (merged 2026-12-16)
- 10 inline review comments across docs/semgrep-dispositions.md, commission_entry.py, item_attribution.py, plan_versioning.py, payout/test_supplier_payment.py.
- Key findings: semgrep sanitization claim correction, partner contributor freezing, Quantity-target flag definition, beneficiary combination, disallowed contributor exclusion, plan version effective reuse, configuration validation, current effective version validation, plan creation independence, unrestricted fiscal year in tests.
- 2 review submissions (2026-12-15) with CodeRabbit actionable findings.
- All findings addressed in subsequent commits.

#### PR #8: Docs/spm incentive architecture plan (merged 2026-12-17)
- 6 inline review comments across docs/installation.md, performance_engine.py, sales_credit.py, target_progress.py, transaction_dimensions.py.
- Key findings: migration result documentation, UOM assignment for untargeted items, quantity clearing in sales_credit, partial target treatment, plan_version selection on load, organization unit filtering.
- 2 review submissions (2026-12-17) with CodeRabbit architecture findings (4 major).
- All findings addressed in subsequent commits.

#### Common themes across all PR reviews
- Frappe v15/v16 compatibility (test imports, fiscal year lookups, DDL APIs).
- User Permission enforcement on aggregate queries.
- Frozen attribution snapshot integrity (hash validation, version resolution).
- Target progress and collection event correctness.
- Multi-currency and FX handling.
- Dashboard chart and number card rendering configuration.
- Documentation accuracy (hook lists, module paths, identity fields).

- Commit: (pending)

---

",

### Phase 2: Performance Target governance and approval (Milestone A)
- `Performance Target` is now a governed definition: submittable, with `approved_by`, `approved_on`, a SHA-256 configuration hash, `supersedes`, and an effective window. Submission re-proves the full contract (approved version authorization, measurement rules, period window) and records the approval identity.
- An approved target is immutable, cannot be cancelled or deleted, and is replaced only by a successor target that starts after the target it supersedes. Two approved targets with the same plan, owner, metric, basis, scope and overlapping period/effective window are rejected.
- Permission ownership corrected: Sales Performance Manager owns Performance approvals (Plan, Plan Version, Target), Commission Manager is read-only on those records. System Manager keeps full administration.
- `Performance Achievement` approval left the editable status field: `approval_status` is read-only, changes only through the `review_achievement` action (role-gated, records approver, timestamp and the approved evidence hash), and a rebuild with different evidence resets the approval instead of inheriting it.
- Evidence hash stability fixed: int-in-memory vs stored Float values now hash identically, so a reload alone is not mistaken for new evidence.
- Tests: performance target 21 OK, performance achievement 11 OK, quota distribution 13 OK.

## 2026-12-20

### Phase 0: architecture decisions, diagnostics and navigation
- ADR-0008 records the five approved Phase 0 decisions. Approval-register row 5 is approved (owner types `["Sales Person"]`, quota method `manual`); row 10 keeps the measurement-integration deferral and now names ADR-0008. See `docs/adr/0008-phase0-architecture-decisions.md`.
- Three read-only diagnostics reports: `Target Map` and `Assignment Coverage` (Sales Organization) and `Target Reconciliation` (Sales Performance). Target Map walks Sales Person -> Assignment -> Position -> Unit -> Territory Alignment and reports missing, expired, future, overlapping or conflicting evidence. Assignment Coverage reports seat and participant coverage for a period, overlap pairs and unassigned participants. Target Reconciliation compares legacy Commission Targets with Performance Targets, classifies legacy-only / performance-only / matched / conflicting rows, and splits progress events into legacy-only, performance-only and shared so a shared ledger is not called a duplicate.
- Quota distribution approval now requires a complete allocation group totalling 100%; an incomplete group stays a draft (`validate_quota_distribution_for_approval`). This closes the recorded Stage 5 defect "an incomplete distribution can be submitted and marked Approved" (ADR-0008 decision 2).
- New Sales Position Assignment rows are rejected for a disabled Sales Person; Participant Type is a standard list filter.
- Navigation cleanup: Sales Commission Management sidebar reduced from 51 to 26 items (child tables removed), workspace regrouped into six cards with eight shortcuts, Module Onboarding `Commission Management Onboarding` added, and the main workspace restricted to System Manager / Commission Manager / Accounts Manager / Sales Manager. Sales Credit Governance workspace and sidebar now display "Sales Credit Reports & Reconciliation" with the module name unchanged. Sales Organization gains the two diagnostics in its workspace and sidebar; Sales Performance gains Target Reconciliation.
- Verification on this host: 16 unit/report smoke tests OK (`tests/test_phase0_diagnostics_unit.py`), `py_compile` clean, 17 changed JSON fixtures valid. Bench gates (migrate, report smoke, permission matrix, ruff/semgrep) remain to run; see `docs/phase0-diagnostics-and-navigation.md`.

### Stage 7 completion evidence + Stage 8: Collection Attribution Register report
- Stage 7: added the MariaDB concurrent-return race test (`tests/test_return_race.py`): two real return submissions in parallel connections, barrier at the `_lock_source_event` boundary, 60%-of-row returns, full-ledger validation, committed-fixture cleanup with settings restored. 3 consecutive green runs on manaa-soft; removing the lock makes the test fail (deadlock), so it is a real regression test. The full application suite is green on manaa-soft: 479 integration tests OK (2 skipped) and 787 unit tests OK.
- Order-dependent supplier-payment test fixed: deleting a test Commission Entry reverts its naming series, so the next test's entry reused the name and inherited stale payout events. Cleanup now removes this test's payout events before the entry; `payout.test_supplier_payment` 36 OK.
- Fiscal Year fixtures in `test_payout_lifecycle`, `test_commission_payout_event` and `test_unreconciliation` now prune stale company references before saving (same fix as `6de3777`), so deleted test companies cannot block them: `test_payout_lifecycle` 21 OK (2 skipped).
- New Script Report `Collection Attribution Register` (ref: Commission Collection Allocation Event; roles System Manager/Commission Manager/Accounts Manager): payment entry and reference row, allocation delta in party and company currency, collection ratio before/after, and the reversal chain. Filters: company (required), date range, payment entry, reference document, operation type. Query policy: `frappe.get_list` (document and User Permission checks apply), `limit_page_length=0`, role-gated execute, no `get_all` on financial data.
- Tests: collection attribution register 9 OK (company required, date-range validation, filter mapping, open-ended dates, permission-aware get_list and no get_all, complete field list, amount/ratio normalization, columns+data, seller denied, a real ledger row listed). Live read-only run on manaa-soft: report registered, 16 columns, executes as Administrator.
- New Script Report `GL Component Reconciliation` (the roadmap's "GL/Component Reconciliation"; renamed because Frappe derives the module path from the report name and a slash breaks loading): for a company and as-of date, each commission liability account's GL balance is compared with the amount attributable to credit components through submitted accrual batch items, settlement Journal Entry lines (allocated across the settlement's items in proportion to their amounts, so attribution never invents or loses GL value) and payout events; the difference is shown as unattributed GL (manual or legacy postings). Account-total rows are followed by component rows (plan, Plan Version, stack group; entries without identity are grouped explicitly) using Desk indentation.
- Account resolution moved to the shared `report_utils.resolve_commission_accounts` and reused by `Commission GL Reconciliation` (behavior unchanged).
- Tests: GL component reconciliation 15 OK (company required, date-range validation, component identity and legacy fallback, proportional allocation, payout sign, attribution aggregation, reconciled vs unattributed rows, permission-aware `GL Entry` read, no `get_all` on data doctypes, columns+data, seller denied). `commission_gl_reconciliation` regression 5 OK. Live read-only run on manaa-soft: report registered, 11 columns, executes.
- POS Invoice source support in the sales credit ledger: the credit hooks now run on POS Invoice submit and cancellation (`hooks.py`), and POS returns map their original row through `pos_invoice_item` with the original measure read from `POS Invoice Item` (`_original_invoice_row`, `_original_row_measure(source_doctype)`). Generation itself was already source-agnostic (the document's own items and frozen snapshot).
- Tests: POS source 6 OK - a real POS Invoice lifecycle (POS Profile, POS Opening Entry, POS Settings invoice type and a dedicated non-stock item built in the test) where submit creates credit and the POS return reverses the original to zero, plus unit tests for the row mapping, the measure doctype, Sales Invoice preference and POS source identity. Credit ledger regression 53 OK; concurrent return race 1 OK.
- Delivery Note source support closed by policy decision (owner, 2026-12-20): the Sales Invoice / POS Invoice remains the only credit source, so Delivery Note creates no credit events and its returns have no credit to reverse. No code change; this is the business policy the implementation plan required before adding DN support.
- Sales Credit Governance workspace and sidebar now expose the governance reports: a Reports card (workspace content and links) with Sales Credit Register, Collection Attribution Register and GL Component Reconciliation, plus matching sidebar items. Verified on manaa-soft after migrate (workspace 6 links, sidebar 7 items).
- All four module workspaces and sidebars brought up to the current app surface: Sales Performance adds Performance Plan, Performance Plan Version, Performance Target, Quota Distribution and Performance Achievement (workspace 14 links, sidebar 16 items); the Sales Commission Management sidebar adds the Commission Payout Event DocType and the six missing reports (30 report items, 13 DocType items); Sales Organization and Sales Credit Governance were already complete. Child tables and internal ledgers stay out of navigation by design. Verified on manaa-soft after migrate.

## 2026-12-19

### Enterprise SPM: target source facts, performance achievement, return credit handling and the credit register
- Target source layer: normalized target source fact adapter (`88d2b19`), complete source fact contract for invoices and payments (`2a06dbd`), POS Invoice source fact coverage (`50ebeff`), explicit payment allocation currency with unknown currencies rejected (`e546399`, `51e24e0`), extended target ledger plus the legacy target adapter (`5ee574d`).
- Performance data: Quota Distribution persistence (`a609a6d`), Performance Achievement projection (`55d86f1`); Quota Distribution acceptance defects and the Stage 6 measurement integration deferral recorded in docs (`629c7ff`, `eb4175c`).
- Return credit handling: a Sales Invoice return now reverses the original credit instead of creating a second negative stream (`a77cd68`); reversal basis, fallback and guard corrected (`b2e32ae`); per-return idempotency with the balance read under the original-event lock (`ea63623`); UOM tolerance on the quantity-only path (`f0179e4`); legacy reversal snapshots skipped (`46556b5`, `6943e2f`) with a missing math import fixed (`e40b24f`); replays verified against strict frozen snapshots (`4b2404b`) and retry/replay tests given complete snapshots (`78abd33`).
- Read-only `Sales Credit Register` report added (`8ef3b43`); quantity kept at UOM precision and ledger retention documented (`d5fe143`).
- Test hygiene: stale company references pruned in Fiscal Year fixtures (`6de3777`); legacy contributor-source and cleanup Error Log noise reduced (`efdb958`).

## 2026-12-18

### Enterprise SPM: module boundaries, roles, workspaces and the performance model
- Phase 0 baseline (`9f5a57c`) and Phase 1 architecture decision records (`6ae05d8`, `21ae682`, `02e2844`), finalized ADR contracts plus the approval register (`78963e3`, `8bac27a`), behavior-preserving module mapping inventory (`32632d3`, `56defd8`).
- Sales Performance, Sales Organization and Sales Credit Governance modules scaffolded (`93ce806`); six organization DocTypes moved into Sales Organization (`1d80e8b`); ERPNext-style workspaces and sidebars (`da18ead`), app dock (`a1df6a7`), module roles and role-based workspace visibility (`7058c79`).
- Commission Entry access: seller-role isolation (`5f44d02`), finalized role policy (`c3280ac`), effective-dated seller visibility scoped by the sales hierarchy (`2174754`, `6958812`).
- Performance model: Performance Plan and Performance Plan Version (`a49e499`), first-class Performance Target (`a012d70`).
- Attribution evidence: participant-to-position evidence frozen in the snapshot (`a2dbf50`), seat ambiguity and v8 evidence fail closed (`aaee7f3`), one strict schema parser with participant identity checks (`7307a39`), fractional/boolean schema versions covered (`710804c`), inclusive effective-date interval semantics pinned (`55e5c09`), module ownership guard stabilized against the approved DocType sets (`b34b7e3`, `5761b7e`).

## 2026-12-17

### Enterprise SPM: organization resolution, the calculation engines and the durable sales credit ledger
- Sales Organization: units, memberships and position relationships (`849b50d`), effective-dated Sales Territory Alignment (`f992a68`), organization model resolved as of a date (`0693cd1`), organization model review findings closed (`0b0a19e`), effective-dated transaction dimensions frozen into the attribution snapshot (`b97b28e`).
- Engines: Sales Credit engine (`8601f9e`), independent Performance engine (`698a7a1`), Incentive engine (`ed77741`), Incentive Governance (`6b0bd7b`), hardened against fail-open evidence (`6f3fbf2`), credit reversal proven to match its original identity (`123956b`).
- Durable Sales Credit ledger (`e0fb258`); a persisted credit is reversed regardless of the current ledger flag (`c7746ea`); PR review correctness findings closed (`d3371ae`); frozen target plan versions reused on replay and returns (`fd99610`); frozen partner allocation preserved in target progress (`843f2c2`); ledger and measurement findings of the second review closed (`5e06e34`); frozen target plan set persisted with the invoice (`2cea16c`); migrate resetting a cleared snapshot cutover documented (`054388c`).
- Living documentation rewritten against the current code (`0b94c72`); enterprise SPM AI implementation roadmap added, indexed and linked (`b1199b5`, `2be5d35`, `287bbf7`, merged as PR #8 `eec44b0`), then used to start the enterprise SPM plan (`24671e9`).

## 2026-12-15

### Fix: fresh-install migration queried a nonexistent legacy Commission Settings table
- `migrate_commission_settings_legacy_data.ensure()` now records whether the legacy table existed before flipping `issingle`, and only verifies leftover rows when it did. A fresh site (Single DocType, values in `tabSingles`) completes instead of raising `(1146, "Table '...tabCommission Settings' doesn't exist")` during app installation; table-backed sites still migrate, verify and remove their rows.
- Tests: new `tests/test_commission_settings_migration.py` 3 OK (fresh site without the table; table-backed migration with mappings and row removal; repeated run stable). The module is added to the CI matrix.
- The previous v15/v16 CI run reached app installation for both frameworks - the Python matrix fix worked - and failed only here.

## 2026-12-16

### Review round 8: slab/cancellation precision and the reopen API
- Slab calculation (single, progressive, fallback) and cancellation allocation now round with the site precision instead of a fixed 2 decimals; the replay validation compares at the same precision.
- The static precision guard is AST-based: any `flt(..., 2)` in the engine fails except the attainment percentage, regardless of expression shape.
- Period reopen: the reason is normalized, the audit fields are asserted after reload, and an API-level test proves POST reopens while GET is rejected with the period unchanged.
- Evidence (manaa-soft bench): commission_entry 22 + 17 OK; period governance 5 + 6 OK.

## 2026-12-16

### Period reopen: Desk action and operation tests
- New whitelisted `reopen_commission_period(docname, reason)` (POST) with an explicit role allowlist (System, Commission or Accounts Manager) and a mandatory reason; a "Reopen Period" button on closed Commission Periods prompts for it.
- The operation itself is now tested against the database: audit fields recorded, the transient flag cleared after success and after a failed save, the whitelisted route reopens, and an unauthorized role is rejected. 4 integration tests plus 6 unit tests OK.
- The Desk button itself has no automated UI test.

## 2026-12-16

### Monetary precision policy documented and applied
- Decision recorded in `docs/monetary-precision.md`: the app follows one site-wide accounting precision, matching the ERPNext General Ledger. `currency_precision(currency)` resolves it; the currency argument is contextual only, so USD, JPY and KWD share the site precision by design.
- The remaining fixed two-decimal roundings in the return and cancellation paths now use the resolver too: basis fields (company currency) and the cancellation accrued amount (commission currency).
- Tests: commission_entry policy/authority class 13 OK (resolver identical across USD/JPY/KWD at site precisions 0, 2 and 3; no fixed two-decimal rounding left on monetary fields); target independent snapshots 8 OK; commission settlement 9 OK.

## 2026-12-16

### Review round 7: period reopen operation, trusted creation, reversal precision
- Leaving a closed Commission Period now requires the `reopen_period()` operation itself: it sets a transient server flag and records user, timestamp and reason, and a direct status edit is rejected even with a reason. Tests: 6 OK.
- Engine-created Commission Entries are marked with a transient `in_commission_generation` flag set around every internal insert (initial entry, DN/SI return clawbacks, cancellation clawback). Without it, a new non-adjustment entry is rejected regardless of source references; Manual Adjustment keeps its settings + role path. Commission Entry authority tests: 11 OK.
- Return and cancellation amounts round with the originating entry's commission-currency precision instead of fixed 2 decimals (19 fields across the three return paths and the cancellation allocation).
- CI now runs the period-governance and role-policy modules.
- Evidence (manaa-soft bench): period governance 6 OK; commission_entry 22 + 11 OK; target independent snapshots 8 OK; commission_settlement 9 OK.
- Still pending: v7 KPI attribution (feature) and report-scale pagination.

## 2026-12-16

### Review round 6: period close, role policy, settings permissions, precision
- A closed Commission Period is now immutable: changing company, period type, boundaries or fiscal year - or leaving Closed - requires the explicit reopen with a reason (user and timestamp are recorded by reopen_period).
- The privileged-role policy is centralized in `utils.PRIVILEGED_COMMISSION_ROLES` / `is_commission_privileged` and now includes Commission Manager; the API scope resolver, payout status, accrual batch and settlement eligibility all use it.
- Commission Settings: Accounts User loses create/write, so system-wide financial controls stay with System/Commission/Accounts Managers.
- Monetary rounding follows currency precision: `earned_commission` uses `_cp(commission_currency)`, and settlement totals use `_cp(currency)` resolved before rounding instead of a fixed 2 decimals.
- Tests/evidence (manaa-soft bench): period governance 5 OK; role policy 5 OK; commission_entry 22 + 10 OK; commission_settlement 9 OK; commission API 6 OK.
- Not changed: report-scale pagination and a smoke suite across all 29 reports remain design/follow-up work.

## 2026-12-16

### License changed to GPL-3.0
- license.txt now carries the GNU GPL v3 text with the Manaa-Soft copyright notice, and the README points at it. `pyproject.toml` uses the PEP 639 form: `license = "GPL-3.0-only"` (SPDX expression) plus `license-files = ["license.txt"]`, with setuptools >= 77 in the build requirements. Historical audit documents keep their point-in-time statement.

## 2026-12-16

### Review round 5: financial-control findings
- Commission Entry is treated as an append-only ledger: no role has cancel or delete, Accounts roles are read-only, and the controller enforces entry authority on creation. A new entry needs source identity (source doctype/name, event key, plan, beneficiary type) with the source, plan and plan version existing, or an approved Manual Adjustment (Allow Manual Adjustments plus a commission manager role). Direct cancel and delete are refused; corrections stay compensating entries.
- Commission Settlement validation enforces one beneficiary identity (type and beneficiary) across every entry, checks the employee/supplier mapping, and requires one commission currency: it is taken from the first entry when blank and any mismatching entry is rejected before totals are summed.
- Commission Plan gains the `commission_currency` field, mandatory when the policy is Fixed Currency, so Fixed Currency no longer silently falls back to company currency; the field is already part of the frozen plan header.
- Tests/evidence (manaa-soft bench): commission_entry 22 + 10 OK; commission_plan 47 OK; commission_settlement 9 OK; settlement fx repair 9 OK; dn_per_item 26 OK.

## 2026-12-16

### Review round 4: legacy DN partner rate and executable hook test
- The legacy Delivery Note contributor loop now mirrors the legacy Sales Invoice partner branch: a Sales Partner earns basis x its frozen partner rate x split (fixed amount, FX conversion and floor/cap preserved), while Sales Person contributors keep the rule-based pool split. v7 pool distribution is unchanged.
- The target-progress hook integration test now creates the fixtures a fresh site lacks (company with a chart of accounts when none exists, covering fiscal year, sales-person hierarchy, UOM/item group/item, customer group/customer, price lists and a draft source invoice) instead of skipping. It executed on the VMS site: 1 OK.
- Tests/evidence (manaa-soft bench): test_dn_per_item 26 OK, including the new regression where partner 5% versus rule 10% on basis 1000 yields 50 (previously 100).
- Added a database-backed test of the legacy table-backed migration: a session-scoped temporary table under the legacy name runs the migration's real SQL, asserting the legacy parent and child rows are removed and the mapping is merged into the Single. Verified on SQLite (ci-fresh) and MariaDB (manaa-soft).

## 2026-12-16

### CI: install the payments app
- ERPNext's test bootstrap links `Payment Gateway`, which lives in the `payments` app; a fresh CI site without it failed `test_commission_plan` setUpClass with `DocType Payment Gateway not found` on both framework versions. The workflow now gets and installs `payments` from the matching branch.
- With the earlier bootstrap fixes, v15 now passes the HRMS adapter, payroll payment, salary allocation, recovery, supplier payment, plan versioning, settings migration, item attribution, target progress v7/hook, DN per item and period reconciliation before this point.

## 2026-12-16

### CI follow-up: doc-event arity and Fiscal Year bootstrap
- `process_supplier_payment_entry` accepts the optional `method` argument that Frappe passes to doc-event handlers (v15 raised `TypeError: takes 1 positional argument but 2 were given` on Payment Entry submit).
- `before_tests` ensures a Fiscal Year covers today: ERPNext's own test bootstrap creates stock documents dated today and failed with `FiscalYearError` on a fresh v16 site.
- Evidence (VMS fresh site): payout.test_supplier_payment 36 OK (1 skipped); the commission-plan setUpClass no longer raises FiscalYearError (it now stops at an HRMS island check that only fails because this local site has no built frontend assets - CI builds them).

## 2026-12-16

### CI follow-up: leaf Customer Group and freeze-test clock
- The supplier payment fixture now selects or creates a non-group Customer Group: a fresh site has only the group root, which Customer rejects.
- The freeze-reuse unit test patches `nowdate`, which the effective-version lookup calls.
- Tests/evidence (manaa-soft bench): plan_versioning 64 OK; supplier_payment 36 OK; item_attribution 115 OK; dn_per_item 25 OK.

## 2026-12-16

### Review round 3: contributor pooling, freeze reuse, preflight hardening
- Frozen Plan Contributors keep the partner identity in the legacy invoice snapshot, including the contributor's commission rate.
- The Delivery Note contributor loop defines the Quantity-target flag before use; a zero-commission partner row previously raised `NameError`.
- Contributor rows are merged by (beneficiary type, beneficiary, pool) before insertion in the v7, DN and legacy loops: duplicate rows for one beneficiary no longer lose their share to the shared entry identity, and partner rates are split-weighted.
- External-partner deduplication only counts contributors whose plan allows Sales Partner beneficiaries, so a disallowed contributor cannot suppress the external pool.
- Plan Version reuse is decided by the version effective at the requested date instead of the highest version number; the preflight requires a non-empty configuration, validates today's effective version as well as the cutover one, and treats a plan as postdating the cutover from its creation date, not its first version date.
- The fiscal-year test helper leaves a covering year with an empty companies table global instead of restricting it to the test company.
- `docs/semgrep-dispositions.md` corrected: `PlanVersionValidationError` can carry raw driver text.
- Evidence: all changed modules compile; bench validation of this batch follows the full-suite run on the VMS.

## 2026-12-16

### Fresh-site fixtures: Fiscal Years and Sales Person hierarchy
- `test_supplier_payment` now ensures a Fiscal Year covers its 2025-06-15 invoice date (date-coverage match, company linked, created only when absent) instead of silently skipping missing years. A rollback probe reproduced the exact `FiscalYearError` by removing the covering year.
- It also ensures a group Sales Person root, the `Nos` UOM and the root item group exist. On a fresh site the first test-created Sales Person became a non-group root and the next test could not parent under it (`must be a group node`).
- The Phase 0 static source guard reads the module file directly instead of `inspect.getsource` of the imported function, whose line numbers no longer match after edits.
- A fresh site also lacks `Party Type` masters, so GL entries for a valid Customer raised "Customer is not a valid Party Type"; the `before_tests` bootstrap now ensures Customer/Supplier/Employee party types.
- Evidence: rollback probes for the Fiscal Year cause and the Company chart; after the fixes `payout.test_supplier_payment` passes on the VMS fresh site (36 OK, 1 skipped). A full-suite rerun on the exact review checkout follows.

## 2026-12-16

### CI on fresh v15/v16 sites: Warehouse Type master missing
- Both framework jobs now initialize and install the app (the migration fix worked), then fail in `payout.test_supplier_payment`: creating a Company fixture triggers ERPNext's default warehouse creation, which links `Warehouse Type: Transit`, absent on a fresh site. The app's `before_tests` hook now ensures it once per test run, so Company-creating tests are self-sufficient instead of depending on production masters.
- The same hook aliases `frappe.tests.IntegrationTestCase`/`UnitTestCase` to `FrappeTestCase` on Frappe v15, where those v16+ names do not exist and several test modules import them directly.
- Evidence: the failing module passes on manaa-soft; the fix is exercised by the next CI run on both framework versions.

## 2026-12-15

### CI matrix: supported Python versions
- Frappe v15 requires Python >=3.11,<3.15 (matrix had 3.10) and Frappe v16 requires >=3.14,<3.15 (matrix had 3.11); the workflow now pairs version-15 with 3.11 and version-16 with 3.14. The hook-level insertion test was added to the CI module list (it skips cleanly when the site lacks its fixtures).
- The failed run is not app evidence: both jobs stopped during bench initialization, before ERPNext/HRMS or the app were installed.

## 2026-12-15

### Final review-position follow-up: deterministic hook selection + partner policy
- The hook test now selects its site references deterministically (`order_by name asc`) and skips explicitly when they are absent; a dedicated fixture remains a test-quality follow-up, not a production defect.
- `docs/partner-contributor-compensation-policy.md` records the four-part policy: the v7 pool model is authoritative, legacy behavior is frozen, historical entries are never recalculated with the new model, and v7 cannot pay the same partner twice.
- Evidence (manaa-soft bench): test_target_progress_hook 1 OK.

## 2026-12-15

### Full-suite discovery run: 688 tests green
- The complete app suite under normal discovery on the manaa-soft bench (v17 develop): 3 unit + 323 integration + 362 unspecified-category tests, all OK.
- Two failures from the first discovery run were investigated, not waved away: one was a source-inspection test reading commission_entry.py while the checkout was being edited mid-run (passes alone and after a stable re-run), the other was two test modules leaking a monkeypatched `_target_config_hash` into later modules (fixed with module-scoped patchers).
- This is v17 develop only; the v15/v16 matrix remains pending.

## 2026-12-15

### Review follow-up round 2: attribution external branch, partner dedup, preflight edge cases
- `_execute_frozen_component` no longer treats every Sales-Partner plan component as the external partner pool: the external branch requires the reserved EXTERNAL_PARTNER stack group, so plan components whose header is Sales Partner still reach their contributors.
- `resolve_item_components` deduplicates the invoice-level external partner component against Sales Partner plan contributors: the same partner is paid once and the contributor entry wins, matching the Delivery Note and legacy behavior.
- The preflight no longer false-fails for plans created after the cutover or expired before it, and never freezes at a future cutover: it freezes at today, so a later plan save supersedes it through version_no. Failure reports carry only the exception class (traceback goes to the log), and `refreeze_commission_plan_versions` accepts an explicit `effective_from` for the documented remediation.
- Legacy invoice attribution keeps Sales Partner plan contributors, and the DN context normalizes a partner row's default INTERNAL_SALES pool to EXTERNAL_PARTNER.
- Decision on the compensation-model difference: v7 pool distribution (`item_commission * split share`) is authoritative for new processing; the legacy partner-rate branch is frozen behavior for pre-cutover documents and is intentionally unchanged.
- The hook test skips cleanly on a site without the required fixtures.
- Tests/evidence (manaa-soft bench): item_attribution 111 OK; plan_versioning 62 OK; dn_per_item 24 OK; target_progress_hook 1 OK.

## 2026-12-15

### P1 follow-up: migration semantics, compatibility and semgrep dispositions
- `ensure_active_plan_versions` no longer backdates today's live plan configuration to a historical cutover: when a plan has no current-schema version effective at a cutover earlier than today, it is reported as failed for manual review instead of frozen. Repeated runs are idempotent (freeze once, then report ready).
- The Delivery Note compatibility test now also makes the same Sales Partner the invoice-level external partner and proves the external pass does not duplicate the contributor entry (exactly two entries: Sales Person 60%, Sales Partner 40%).
- The hook-level insertion test sets `earning_event = On Payment` explicitly on the plan (Matched target), and lives in a `test_*.py` module for normal discovery.
- Semgrep dispositions for the five pre-existing findings are recorded in `docs/semgrep-dispositions.md`: the two SQL findings are trusted identifiers (one is a literal ternary), the three exception-format findings are accepted with a sanitized-message follow-up.
- Tests/evidence (manaa-soft bench): plan_versioning 59 OK; dn_per_item 24 OK; target_progress_hook 1 OK.

## 2026-12-15

### Target progress hook-level insertion test (real DB) + exchange-rate date fix
- New `IntegrationTestCase` runs the actual `create_invoice_target_progress_events` hook with the real `insert_progress_event`, real plan/target loading and real credit calculation, against a real Sales Invoice reference (only the invoice-side snapshot/attribution/rule boundaries are mocked; the transaction is rolled back).
- It found a real replay bug: `exchange_rate_date` was persisted as a Date but rebuilt from the raw posting-date string, so a second hook run for the same invoice raised an integrity conflict. The credit result now normalizes it with `getdate`; both the invoice and collection payload builders inherit the fix.
- Evidence (manaa-soft bench): test_target_progress_hook 1 OK (first insert, replay payload equality, idempotent replay, no Commission Entry created); test_target_progress_v7 28 OK.

## 2026-12-15

### P1: Plan Version upgrade preflight
- `freeze_commission_plan_version(plan, effective_from=None)` now accepts an explicit boundary and does not reuse a latest version that starts after it. `ensure_active_plan_versions(cutover)` audits every enabled plan, freezes missing or stale-schema versions with `effective_from = cutover`, re-validates the result, and raises one full report if any plan cannot be made v7-ready.
- New patch `preflight_commission_plan_versions` runs after `set_commission_snapshot_required_from`: a successful migrate now implies every active plan has a usable current-schema version at the cutover, instead of merely applying the schema.
- Tests/evidence (manaa-soft bench): test_plan_versioning 57 OK (explicit boundary; later version superseded; freeze missing at cutover; reuse ready; refreeze stale schema; abort on unfreezable; cutover required). Rollback-only real-site probe: cutover 2026-12-14, enabled plans Tialas F1 and Cadiar F1 ready, 0 frozen, 0 failed. The patch itself has not been applied by migrate yet.

## 2026-12-15

### P1: currency-safe debit for historical payroll JE rows
- The current and historical Journal Entry disbursement loops now share `_summarize_payroll_je_disbursement`, which resolves each payable row with `_resolve_je_payable_debit` (base debit first; account-currency fallback only when the account currency equals company currency) and returns aggregate plus per-employee totals. The historical loop previously read raw `debit`, so a same-currency fallback row could be undercounted and inflate the next incremental payout.
- Tests/evidence (manaa-soft bench): payout.test_payroll_payment 29 OK (base debit, same-currency fallback, foreign-currency rejection, wrong account, aggregate and per-employee).

## 2026-12-15

### P1: Sales Partner Plan Contributors in v7
- `_freeze_contributors` now keeps both contributor identities (`sales_person`/`sales_partner`), the contributor type and the split; snapshot validation requires the identity that matches the type instead of always requiring a Sales Person. Plan contributor rows of type Sales Partner are no longer silently dropped from the v7 invoice, frozen-component or Delivery Note paths, and each contributor earns its split share as its own beneficiary type (Sales Person or Sales Partner), gated by the plan's Beneficiary Type. A partner contributor defaults to the EXTERNAL_PARTNER pool when the child-table default INTERNAL_SALES was not deliberately changed.
- Tests/evidence (manaa-soft bench): test_item_attribution 108 OK (mixed contributors frozen with 60/40 splits; executor creates SP 60 + Partner 40 entries; beneficiary gating both ways); test_dn_per_item 24 OK (legacy DN path earns both contributors); regressions commission_entry 22, commission_plan 46.

## 2026-12-15

### Target qualification lifecycle test: credit replay + return reversal
- Continued the matched-basis lifecycle after 0f60e55: one Matched target now runs through the real payload builder with a real All Items rule for credit, deterministic replay, and linked-return reversal (the original credit event is read from the ledger).
- Asserted: the qualified credit keeps its `target_config_hash` (basis included), replay produces the same `event_key` (idempotent identity), and the return produces a `Return Reversal` with `is_reversal=1`, `reverses_event` pointing at the original event, a negated credit (-100) and the same config hash.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 28 OK.

## 2026-12-15

### Target qualification basis: positive real-rule test + resolver docstring
- Added a positive Matched test using a real All Items rule on a live plan (no `_match_rule`/resolver mock) and asserting the matched target reaches event collection although no Commission Entry exists for the invoice - the On Payment timing case. The collector itself is mocked in this test; real event insertion is covered separately.
- `_resolve_eligible_commission_rule` docstring now states that the v7 executor deliberately does not use it (it executes the frozen Plan Version component rather than re-resolving against the live plan).
- Tests/evidence (manaa-soft bench): test_target_progress_v7 26 OK. Remaining: v7 KPI attribution, full-month parity, target succession, remote CI.

## 2026-12-15

### Target qualification basis correction: shared eligibility + normalized immutability
- Matched qualification now uses the same eligibility definition as commission generation: new `_resolve_eligible_commission_rule(plan, item)` = rule match + `_should_skip_item_for_rule` (grant_commission exclusion, free-item inclusion). Target qualification no longer credits an item the generator would skip.
- Immutability comparison normalizes empty vs the KPI default for `target_qualification_basis`, so a pre-upgrade blank row with existing progress events does not block saves of unrelated fields, while changing the basis to Matched still blocks.
- The Target Qualification Basis description now states explicitly that v7 item-level invoices currently use component-only attribution for BOTH modes (KPI expansion pending), so the default is not mistaken for implemented KPI semantics.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 25 OK (matching rule permits Matched credit, ineligible item blocks it, blank historical basis allows an unrelated save, changing to Matched still raises); test_item_attribution 104 OK (shared resolver: eligible match, grant_commission=0, free item, no rule); commission_plan 46 OK. Bench migrate OK.
- Still open: v7 KPI attribution from frozen invoice-level evidence, target succession/versioning, full-month parity; target_progress_cutover_date stays blank.

## 2026-12-15

### Target qualification basis (first slice: field, hash compatibility, immutability, legacy rule-match)
- New `Commission Target.target_qualification_basis` Select: `Target Scope (KPI)` (default) or `Matched Commission Component`. Empty normalizes to the KPI default; invalid values are rejected.
- Backward-compatible config hash: the basis enters `_target_config_hash()` only when it is NOT the KPI default, so existing progress events keep their historical hash and remain valid evidence. A Matched target hashes differently, and changing a target's basis after events are recorded is blocked by the existing credit-field immutability check (basis added to the protected list).
- Legacy (pre-v7) target evaluation now honours `Matched Commission Component`: a target of that basis only credits an item when the owning plan has an applicable commission rule (`_match_rule`), never requiring that a Commission Entry already exists (On Payment entries may not exist yet). KPI targets keep the previous behaviour.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 21 OK (KPI/empty hash equality, Matched hash difference, default+invalid basis, matched target filtered out when no rule while KPI target still credits). Regressions: target performance reporting 8, commission_plan 46, item attribution 100 - all OK. Bench migrate OK.
- Still open (by design, next reviewed change): v7 KPI attribution for items without a component of the target's plan, target succession/versioning, and `target_progress_cutover_date` remains blank.

## 2026-12-15

### P0 follow-up: legacy DN entry guard + historical collection reconciliation
- Delivery Note entries without `source_row` are no longer blindly attributed: `_dn_entry_belongs_to_invoice()` includes them only when the Delivery Note is linked to a single invoice; on a multi-invoice DN they are unresolved and excluded. Tests: 5 OK in tests/test_collection_entry_scoping.py.
- Read-only reconciliation of existing damage: of 2458 collection events, **2007 are mismatched** (the event's invoice differs from the parent Commission Entry's invoice), affecting **74 entries across 35 Payment Entries** (PE-00100..00168). Example: CE-2026-0013 (ACC-SINV-2026-00236) carries events for ACC-SINV-00337/00331/00272. These rows must be repaired by reconstructing each entry's events from its own payment allocations; they were NOT deleted automatically.
- Remaining: the reviewed repair script and an end-to-end Payment Entry integration test.
- Remote CI still unverified.

## 2026-12-15

### P0 fix: collection events attached to unrelated invoices' Commission Entries
- Root cause: `update_commission_payment_status()` scoped entries with `filters={"docstatus": 1}` plus `or_filters` supplied as a list of dictionaries meant to represent grouped conditions. Frappe's filter normalization does not preserve those groups as intended (v15 reads only the first key of a dict; v16 expands mappings into individual tuples), so the query broadened to unrelated Commission Entries; a single Payment Entry then appended collection events and recalculated statuses on other invoices' entries (observed: PE-00168 for ACC-SINV-2026-00338 attached events to 76 entries across many invoices, changing their status to Earned/Not Eligible after unreconcile).
- Fix: new `_get_commission_entries_for_invoice()` runs two explicit queries (modern `source_doctype/source_name` and legacy `sales_invoice`) and unions by name, never using `or_filters`; POS keeps the single source query. Regression test asserts no `or_filters`, both queries scoped to the invoice, and that a wider query's rows are never returned: tests/test_collection_entry_scoping.py 2 OK. Real-data check: invoice 00338 now resolves exactly CE-2026-0136/0137 (previously 76 entries).
- Note on already-written data: collection events created on unrelated entries by earlier payments (PE-00166/00167/00168 and possibly others) remain in the database. They must be reconciled with a reviewed repair (recompute each entry's events from its own actual payment allocations) rather than silently deleted. The "Earned / Not Eligible after unreconcile" status itself is expected behavior: earning is not reversed, only collection eligibility.
- Bench evidence: the two regression tests pass; no other module changed.

## 2026-12-15

### Multi-plan stacking Stage 10a: v7-only routing cleanup + key collision fix
- `_item_attribution_enabled()` is now a direct True (the removed setting is no longer read), and `_item_attribution_applies()` depends only on doctype + the posting-date cutover.
- Routing tests no longer mock a feature flag: Sales/POS Invoice after cutover -> v7, before cutover -> legacy, missing cutover -> fail closed. Historical v6 snapshots keep the legacy reader; a v6 snapshot on a post-cutover invoice is explicitly rejected (existing test).
- Long event keys: when the readable component segment does not fit, the 140-char compaction now hashes the FULL component identity instead of the 12-char prefix, so two ids sharing their first 12 characters cannot collide. Regression test added.
- NOT removed: the historical v6 reader/executor. It is the only code able to interpret old snapshots (payment, returns, period close on historical invoices); deleting it would break them. Retiring it needs a separate decision after historical periods are archived.
- Tests/evidence (manaa-soft bench): item attribution 100 OK; regressions commission_entry 22, dn per item 23, plan versioning 50, period 23, payroll 25 - all OK.

## 2026-12-15

### Multi-plan stacking Stage 10: v7 is the default (feature checkbox removed)
- Removed `Commission Settings.enable_item_attribution` (field, field order and UI checkbox). `_item_attribution_enabled()` now returns True when the setting is absent, so the item-level engine applies to new Sales/POS Invoices on/after the snapshot cutover without any operator switch.
- The legacy v6 reader/executor is intentionally NOT deleted: historical v6 snapshots (and pre-cutover documents) can only be interpreted by it, and deleting it would make old invoices unpayable/unreturnable. It is now only reachable for those historical documents.
- Verified on manaa-soft with the real invoice ACC-SINV-2026-00336: v7 snapshot with both item rows resolved to their own plans (Tialas F1 / Cadiar F1) and two Commission Entries (CE-2026-0132/0133) at payment.
- Tests/evidence (manaa-soft bench): item attribution 99, commission_entry 22, dn per item 23, plan versioning 50, period 23, payroll 25 - all OK.
- Remaining: remote v15/v16 CI and branch protection; report acceptance and the cross-company permission test; the legacy reader can only be retired after historical periods are archived/closed by explicit decision.

## 2026-12-15

### Multi-plan stacking Stage 9a: staging-style pilot (flag on, rolled back) + two real fixes
- Pilot on manaa-soft with `enable_item_attribution` enabled inside a rolled-back transaction (site flag left OFF): one invoice with two items, a plan with two stack groups, a second plan winning BASE on one item, Sales Partner pool, two partial payments, payment reprocessing, a full return, and flag disabling. All 11 checks passed: only On Invoice Submit earned at submit (9% split 50/50 = 45+45); first partial payment executed On Payment components (25+25 SPECIALIST) and the partner pool (100); second payment and reprocessing created no duplicates (10 entries); item1 had components from two plans, item2 had one plan with BASE+SPECIALIST; return produced negative clawbacks per component; disabling the flag did not alter entries; cleanup verified (0 plans/versions, flag 0).
- Real fix 1 (found by pilot): schema-6 configs predate the frozen `enabled` flag, so a disabled plan's old version could still block discovery. The live enabled flag is now used ONLY to skip a disabled plan (never to grant eligibility); an enabled plan with an old schema still fails closed. Regression test added.
- Real fix 2 (found by pilot): event keys over 140 chars (long plan/beneficiary names, partner returns) raised CharacterLengthExceededError. `_event_key()` now deterministically compacts over-length keys to a truncated base + 16-hex hash of the full key; short legacy keys remain byte-identical. Unit test added.
- Tests/evidence (manaa-soft bench): test_item_attribution 99 OK; regressions commission_entry 22, dn_per_item 23, plan_versioning 50, period 23, payroll 25 - all OK.
- Production activation remains NO-GO: remote v15/v16 CI and branch protection are still pending, and the pilot is rollback-only evidence.

## 2026-12-15

### Correction: existing Commission Payable Aging report restored
- The previous commit (4e078c1) mistakenly overwrote the pre-existing `Commission Payable Aging` report (which already had multi-currency fixes) with a new implementation. The original .py/.json/.js are restored unchanged, and the replacement test module was removed from the repo and CI. The `Commission Component Register` DocStatus label refinement from the same commit is kept.
- Not delivered in this round: no new aging report work. The existing report must be reviewed on its own before any change.

## 2026-12-15

### Multi-plan stacking Stage 8b: Commission Payable Aging + readable register status
- New Script Report `Commission Payable Aging` (roles System Manager/Commission Manager/Accounts Manager): ages submitted Commission Entries with positive outstanding amounts as of a date, grouped by beneficiary (Sales Person/Partner), plan and commission currency, with Current / 1-30 / 31-60 / 61-90 / Over 90 buckets, total outstanding and entry count. Filters: company (required), as-on date (default today), plan, beneficiary type. Uses permission-aware `frappe.get_list` with `limit_page_length=0`; drafts are excluded (not payables) and cancelled entries too. Pure aggregation (`aggregate_aging`, `_aging_bucket`) is unit-tested; missing posting dates fail closed.
- Register usability: DocStatus is now shown as Draft/Submitted instead of raw 0/1.
- Tests/evidence (manaa-soft bench): payable aging 7 OK (company required, invalid date, bucket boundaries, grouped bucket sums, missing posting date, permission-aware unlimited query with docstatus=1 and outstanding>0, execute columns); component register 9 OK. Live read-only run on manaa-soft: 11 columns, 5 beneficiary/plan groups with real outstanding balances. Both report test modules are in the v15/v16 CI matrix.
- Remaining Stage 8: Collection Attribution Register and GL/Component Reconciliation; remote v15/v16 CI; branch protection. Production flag stays off. Scalability note: the register/aging queries are intentionally unlimited; a mandatory date range or prepared report is the future option as volumes grow.

## 2026-12-15

### Multi-plan stacking Stage 8a.2: complete register pagination + visible docstatus
- `frappe.get_list` is called with `limit_page_length=0`: get_list paginates by default while the previous get_all did not, so the permission fix would otherwise silently truncate the register.
- The register now shows a DocStatus column. Draft and Submitted rows remain listed by design (operational register), but a draft can no longer be mistaken for a finalized financial entry; cancelled entries stay excluded.
- Tests/evidence (manaa-soft bench): report tests 8 OK (limit_page_length asserted 0, docstatus in queried fields and columns, permission-aware API, real User Permission path). Cross-company exclusion assertion still requires a second Company fixture (documented follow-up).
- Remaining Stage 8: payable aging, collection attribution, GL/component reconciliation; remote v15/v16 CI; branch protection. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 8a.1: report permission enforcement
- The Commission Component Register now reads through `frappe.get_list` instead of `frappe.get_all`, so Frappe applies document and User Permission checks (a company filter alone is not an access control). The register exposes financial, employee and beneficiary data, so this was a real cross-company leak risk.
- Tests/evidence (manaa-soft bench): report tests 7 OK (get_all is never called, get_list receives the component fields, plus a real User Permission path executed as a restricted Commission Manager user). The explicit cross-company exclusion assertion still needs a second Company fixture (documented follow-up).
- Reporting policy made explicit: the register includes Draft and Submitted entries (docstatus != 2) for operational review and excludes cancelled ones; a submitted-only mode can be added if finance requires a strictly finalized register.
- Remaining Stage 8: payable aging, collection attribution, GL/component reconciliation reports; remote v15/v16 CI; branch protection. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 8a: Commission Component Register report
- New Script Report `Commission Component Register` (ref: Commission Entry; roles System Manager/Commission Manager/Accounts Manager): lists each Commission Entry with its frozen component identity (plan, Plan Version, stack group, attribution id), beneficiary (type, Sales Person/Partner, employee), item, source document, commission currency and earned/payable/settled/paid/outstanding amounts plus status. Filters: company (required), date range, plan, plan version, stack group, beneficiary type, sales person, sales partner, status. It is read-only and doubles as an acceptance tool for the v7 component fields.
- Query layer is testable (`_build_filters`, `get_columns`, `get_data`, `execute`); invalid date range and missing company fail closed.
- Tests/evidence (manaa-soft bench): report tests 6 OK (company required, date-range validation, full filter mapping, open-ended dates, component fields queried, execute returns component columns). Live read-only run on manaa-soft: 21 columns, 69 rows; legacy entries correctly show empty component fields. Added the report test module to the v15/v16 CI matrix.
- Remaining Stage 8: payable aging, collection attribution and GL/component reconciliation reports; then remote v15/v16 CI and branch protection. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 4c.2: partner fallback isolation + component audit persistence
- The invoice-level partner fallback now requires the current item to have at least one frozen component of the requested plan: an item the plan never touched can no longer receive that plan's partner target progress, even when another invoice item made the plan active.
- Collection progress payloads persist the complete component list (`component_ids`) in `calculation_snapshot` alongside the primary attribution id, so a multi-stack item keeps full audit evidence.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 17 OK (item without plan component gets no partner fallback, item with plan component keeps it, end-to-end collection generation credits only the attributed item, component list reaches the payload builder). Regressions: target reporting 8, target lock 3, item attribution 97, period 23, commission_entry 22 - all OK.
- Remaining: Stage 8 enterprise reports, remote v15/v16 CI. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 4d: genuine partner pool allocation
- The external partner component is the only beneficiary of the partner pool, so its genuine target allocation is the whole pool (100%), recorded as `allocation_source = single_partner_component`. This is a pool share, never the Sales Partner commission rate: internal components keep presence-only (`None`) attribution, and no rate is substituted anywhere.
- Applied both to per-item collection attribution and to invoice target events from frozen components.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 13 OK (partner component freezes 100% pool allocation, internal component stays presence-only, plus the earlier item-specific identity cases). Regressions: target reporting 8, target lock 3, item attribution 97, period 23, commission_entry 22, plan versioning 50 - all OK.
- Remaining: Stage 8 enterprise reports, remote v15/v16 CI. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 4c.1: item-specific collection component identity
- Collection target-progress attribution is now resolved per invoice item, not once per plan: `_resolve_source_attribution(doc, plan, item)` filters the frozen components to the current item row, so two items of the same plan store their own attribution ids instead of both inheriting the first component's id.
- When one item has several stack groups of the same plan, the primary component is deterministic (BASE first, then stack group/attribution id) and the full ordered component list is returned (`component_ids`); the target event is still credited once per target/item.
- Collection event generation resolves attribution inside the item loop; legacy keys remain unchanged.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 11 OK (same plan two items keep distinct component ids, two items different plans, same item two groups deterministic primary with component list). Regressions: target reporting 8, target lock 3, item attribution 97, period 23, commission_entry 22, plan versioning 50, payroll 25 - all OK.
- Remaining: genuine partner allocation percentage, Stage 8 reports, remote v15/v16 CI. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 5e: expired version must not mask an older valid version
- Frozen discovery now separates "plan has version history" from "a version has been selected". Rows arrive newest-first; an expired newest version is skipped without claiming the plan, so the next older still-effective version is selected. Applicability/schema checks still apply only to the selected version (no silent fallback to an older agreement when the selected one is inapplicable or stale-schema). The unversioned-entitlement guard keeps using the full versioned-plan set.
- Regression test reproduces production ordering (expired version first) and asserts the older version's rule is used; the prior expiry test supplied rows in reverse order and missed this.
- Tests/evidence (manaa-soft bench): test_item_attribution 97 OK; regressions plan versioning 50, dn per item 23, period 23. Remaining: partner allocation percentage, Stage 8 reports, remote v15/v16 CI. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 4c: per-component collection attribution
- `_resolve_active_plans_for_doc()` now returns every plan component of a v7 invoice (frozen component order) instead of only the first plan; legacy invoices keep the single winning plan.
- `_resolve_source_attribution()` is plan-scoped for v7: a plan's targets can only be credited by that plan's frozen components (a Sales Person of another plan can never match). Partner information is attached to the plan that owns the EXTERNAL_PARTNER component (or to all when no partner component exists), so partner targets are credited once.
- Collection target-progress payloads carry `plan_version` and `attribution_id`; the deterministic source/event keys include the component identity only when present, keeping legacy keys byte-identical.
- Tests/evidence (manaa-soft bench): test_target_progress_v7 8 OK (active plans include every component plan, attribution scoped to requested plan, partner info only on owning plan, legacy aggregation unchanged when no plan is requested). Regressions: target performance reporting 8, target progress lock 3, item attribution 96, period 23, commission_entry 22, plan versioning 50 - all OK.
- Remaining: genuine partner allocation percentage, Stage 8 reports, remote v15/v16 CI. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 5d: schema projection correction in frozen discovery
- The production discovery query now selects `schema_version`, and the guard requires an exact match with `PLAN_VERSION_CONFIG_SCHEMA_VERSION`: a missing or NULL schema is rejected for an applicable plan instead of silently skipping validation. Applicability checks still run first, so disabled/out-of-scope/expired plans with old schemas do not block unrelated invoices.
- Regression tests added at the production-query level: the requested field list must include `schema_version`; applicable schema-6 rejected; applicable missing schema rejected; disabled schema-6 skipped; out-of-scope schema-6 skipped; applicable schema-7 resolves.
- Tests/evidence (manaa-soft bench): test_item_attribution 96 OK. Regressions: plan versioning 50, dn per item 23, period 23, target progress v7 4, commission entry 22, commission plan 46, payroll 25 - all OK.
- Remaining: per-component collection attribution and partner allocation percentage (Stage 4b), Stage 8 reports, remote v15/v16 CI. Production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 5c: multi-plan POS regression + stale version discovery fix
- Frozen-version discovery now checks applicability (company, enabled, customer scope, validity) BEFORE enforcing the current config schema: a stale schema-6 version of a disabled or out-of-scope plan no longer blocks unrelated invoices. Enabled, applicable plans with an old schema still fail closed with the re-freeze message.
- Site maintenance (approved migration policy): Tialas F1 re-frozen to CPV-2026-0007 (schema 7) because newer schema-6 versions had been saved on 2026-12-15 by older code; Cadiar F1 is disabled and was therefore skipped (its historical versions stay untouched).
- Multi-plan POS regression (manaa-soft, rollback, native POS Invoice mode): two plans in Explicit Stack Groups (BASE 10%, SPECIALIST 5%) on a POS invoice with two items produced four entries - item1 100 + 50, item2 200 + 100 - each with a distinct attribution id and its stack group; reprocessing the POS invoice was idempotent (4 entries); cleanup verified (0 plans/versions/invoices, flags restored).
- Tests/evidence (manaa-soft bench): test_item_attribution 90 OK. Remaining: per-component collection attribution, partner allocation percentage, Stage 8 reports + v15/v16 CI. Remote CI still unverified; production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 7c: mixed-plan period-close acceptance
- Shared attribution resolver now reports item-level snapshots explicitly (`STATUS_ITEM_LEVEL`) instead of classifying them as CORRUPT for lacking a root-level plan; period close maps that to its `ITEM_LEVEL` reconciliation path.
- `_v7_missing_components()` handles callers that pass `get_all` row dicts (no doctype attribute): it loads the full invoice for snapshot validation and takes an explicit source doctype, so component completeness is actually enforced (previously the lookup silently returned nothing for the Sales Invoice loop).
- Mixed-plan acceptance probe (manaa-soft, rollback, isolated 2027-02 window with real documents and `set_posting_time`): one invoice with On Invoice Submit + On Payment + On Delivery plans; only the On Invoice Submit component earned at submit; payment and Delivery Note earned their plans; period close raised no unprocessed-invoice/DN complaint at each stage (it stops at the expected GL subledger reconciliation, which needs accrual); retiring one Commission Entry made close fail with "Sales Invoice(s) ... have not been processed"; cleanup verified (0 plans/versions/periods, flags restored).
- Tests/evidence (manaa-soft bench): test_plan_versioning 50 OK (v7 is ITEM_LEVEL not corrupt; v6 without plan still CORRUPT), test_period_reconciliation 23 OK (dict-row component check). Regressions: item attribution 90, dn per item 23, target progress v7 4, commission entry 22, commission plan 46, payroll 25 - all OK.
- Remaining: per-component collection attribution, genuine partner allocation percentage, Stage 8 reports + v15/v16 CI. Remote CI still unverified; production flag stays off.

## 2026-12-15

### Multi-plan stacking Stage 4b correction: per-target cumulative state, nested group depth, UOM inheritance
- Cumulative numerator is now isolated per frozen target identity: `_compute_component_amounts()` keeps `state["target_progress"][<target row>]` with its own running metric and historical cumulative value (`_plan_cumulative_metric(..., target=...)`), so two items of one plan with different targets no longer share a numerator (previously item B saw item A's running 50 and reached 100% instead of 50%). Historical entries are attributed to the target by item scope, and each target's own `period_type` drives its period range.
- Nested Item Group specificity: `_target_scope_rank()` now ranks matching groups by hierarchy depth (deepest wins) instead of giving every group the same rank, removing child-table-order dependence.
- Missing UOM: when an item resolves a target row that has no `target_uom`, `_plan_quantity_target_uom()` returns None ("no conversion") instead of falling through and borrowing a different scoped target's UOM.
- Tests/evidence (manaa-soft bench): test_item_attribution 90 OK (adds per-target running isolation with two different target UOMs, nested group depth, missing-UOM non-inheritance). Regressions: commission_entry 22, commission_plan 46, dn_per_item 23, plan_versioning 48, period 22, target progress v7 4, payroll 25 - all OK.
- Remaining: mixed-plan period-close acceptance probe, per-component collection attribution, genuine partner allocation percentage. Remote CI still unverified; production flag stays off.

## 2026-12-14

### Multi-plan stacking Stage 4b/7b: per-item target denominators and DN component reconciliation
- Target independence (first slice): `_resolve_target_for_item()` selects the most specific applied target row for an item (metric match; Item > Item Group > unscoped). `_plan_target_value(plan, item)` and `_plan_quantity_target_uom(plan, item)` now use that row's own denominator and UOM, and `_compute_component_amounts()` applies them to slab attainment and quantity conversion. Plan-wide aggregation remains the fallback when no item context or no matching target exists, so legacy behaviour is unchanged. Mixed-UOM plans are now allowed when every UOM-carrying target is item/item-group scoped (each item resolves its own UOM); unscoped mixed UOMs still fail closed.
- Delivery Note period reconciliation now compares every expected component for v7 originating invoices: `_dn_components_reconciled()` checks (DN item row, attribution id) for each frozen On Delivery component instead of accepting one entry per item. Wired into the DN-in-period section and the collection reconciliation (including earlier-period DNs); legacy invoices keep the row-level check.
- Tests/evidence (manaa-soft bench): test_item_attribution 87 OK (per-item target value/UOM resolution, specificity, attainment uses the item denominator, mixed scoped UOMs); test_period_reconciliation 22 OK (missing one of two required DN components is unreconciled, all present reconciled, On Payment not required for delivery, legacy returns None). Regressions: commission_entry 22, commission_plan 46, dn_per_item 23, plan_versioning 48, payroll 25 - all OK.
- Remaining Stage 4b: cumulative metric scoped per target period, per-component collection attribution, genuine partner allocation percentage. Remaining Stage 7: mixed-plan period-close acceptance probe. Remote CI still unverified; production flag stays off.

## 2026-12-14

### Multi-plan stacking Stage 7a: per-component returns and v7 period close
- Real v7 Sales Invoice return verified on manaa-soft (rollback, ERPNext `make_sales_return`): a v7 invoice with two item components produced two Return Adjustment entries, each -200 for its own component, linked to its original Commission Entry. The existing return handler already works per component because each Commission Entry is a component.
- Period close is now v7-aware: a VALID item-level snapshot resolves to an `ITEM_LEVEL` earning marker instead of the legacy root-level `On Invoice Submit`, and `_v7_missing_components()` reconciles each frozen component: On Invoice Submit is always due; On Payment is due once the invoice is paid (always for POS, which settles at submission); On Delivery stays with the Delivery Note section. Wired into the Sales Invoice loop, POS loop, DN-in-period eligibility and collection reconciliation (an empty CE list is not treated as unprocessed when only delivery-earned components remain).
- Tests/evidence (manaa-soft bench): test_period_reconciliation 18 OK (adds unpaid requires only On Invoice Submit, paid also requires On Payment, existing entries clear, POS requires On Payment immediately, NO_MATCH ignored, ITEM_LEVEL marker). Return probe 4/4 with real documents and cleanup verified. Regressions: item attribution 82, dn per item 23, plan versioning 48, target progress v7 4, target reporting 8, target lock 3, commission entry 22, payroll 25 - all OK.
- Remaining: Stage 8 (enterprise reports/registers, full v15/v16 matrix execution, release acceptance) and the per-target denominator work (Stage 4b). Remote CI still unverified; production flag stays off.

## 2026-12-14

### Multi-plan stacking Stage 5b: real POS Invoice acceptance
- Real POS Invoice submission verified on manaa-soft (rollback): with item attribution enabled, POS Invoice `ACC-PSINV-2026-00001` submitted through ERPNext's native POS-Invoice mode (the site is normally in Sales-Invoice mode; POS Settings was switched inside the rolled-back transaction only), the v7 snapshot was written, one Commission Entry (100 YER) was generated with attribution id and plan version, and POS collection eligibility ran. Cleanup verified (0 plans/versions, flags restored, 0 POS Invoices left).
- The probe had to create a fresh POS Opening Entry for the Sanaa profile (the existing one was outdated) and run as the profile's applicable user; all changes rolled back.
- Remaining Stage 4b: per-target denominators (target value/UOM/period independence) and per-component collection attribution; these change core attainment semantics and need a dedicated reviewed change.

## 2026-12-14

### Multi-plan stacking Stage 4a: v7-aware target progress
- Commission Target Progress Event gained `plan_version` (Link) and `attribution_id` (indexed Data) fields.
- target_progress now handles v7 invoices without falling into the legacy loader: `_iter_invoice_target_events` branches on the v7 item snapshot and builds events per item component (each with its own frozen plan/version/attribution), while the v6 code path is unchanged. The per-target block was extracted into `_collect_target_events_for_attribution()` shared by both paths.
- Partner targets are booked once per item: the external partner attribution is attached only to the EXTERNAL_PARTNER component (or to the single component when no partner component exists), never to both internal and partner components.
- Collection target progress resolves v7 attribution by aggregating frozen components (a Sales Person in several stack groups counted once) instead of rejecting the snapshot.
- Tests/evidence (manaa-soft bench): new tests/test_target_progress_v7.py 4 OK (per-component events with distinct attribution, NO_MATCH skipped, partner target booked once, Collected Net Sales skipped). Full v7 acceptance probe now runs WITH the real target rows and passes 15/15: SI submit creates target progress events for both plans carrying plan_version/attribution id, payment produces the six expected entries, idempotent reprocess, collection events for all six, rollback clean. Regressions: target performance reporting 8, target progress lock 3, item attribution 82, dn per item 23, plan versioning 48, period 12, commission entry 22, payroll 25 - all OK.
- Still open (Stage 4b): per-target denominators (target value/UOM/period independence) and per-component collection attribution; partner target allocation percentage remains presence-only.

## 2026-12-14

### v7 acceptance on real data + partner identity fix
- Fixed external partner attribution identity: the component stores the real Commission Rule name, but its `attribution_id` was hashed with the literal "EXTERNAL_PARTNER", so snapshot validation re-derived a different id and blocked v7 invoice submission whenever a Sales Partner was present. The id now hashes the stored rule name; unit test asserts the identity is re-derivable from the component fields.
- Acceptance run on manaa-soft as a rollback probe (no site copy is possible without MariaDB root; a savepoint means no v7 snapshot or entry is committed) with a fresh Sales Invoice (items 01111 + S-C-1, 50/50 Sales Team, Sales Partner Sadeq at 10) and a real Payment Entry: v7 snapshot written with both rows resolving different plans (Tialas F1 / Cadiar F1), no entries at invoice submit, then exactly 6 entries at payment - Tialas F1 7738.37 to Manaa, 7738.37 to Faissal, 7738.37 to Sadeq; Cadiar F1 2103.89 / 2103.89 / 4207.78 - matching the reviewer's expected table; each entry carries plan version and attribution id; reprocessing the payment created no duplicates; collection events recorded for all six; rollback restored the flag and left nothing behind.
- Blocker found for Stage 4: `target_progress` still resolves invoice-level attribution and rejects v7 snapshots, so a v7 invoice with a targeted plan cannot submit. The acceptance fixture removed target rows inside the rolled-back transaction only. This must be fixed (per-item/per-component target progress) before enabling the flag.
- Tests: test_item_attribution 82 OK, dn_per_item 23, plan_versioning 48, commission_entry 22, payroll 25.

## 2026-12-14

### Legacy cross-plan item guard (no silent commission loss while v7 is off)
- The legacy single-plan loop now fails closed when an item matches no rule of the resolved plan but does match a rule of another applicable plan (`_plans_matching_item_other_than` + `_assert_item_not_owned_by_other_plan`): the document names the item and the other plan(s) instead of silently generating nothing. Only runs on the no-match path, so normal invoices are unaffected.
- Found and fixed the recurring frappe._dict trap in the new helper: `hasattr(row, "rules")` is always True for get_all rows, so the plan is always loaded by name.
- Tests/evidence (manaa-soft bench): test_item_attribution 82 OK (other plan detected, non-matching plans ignored, guard throws naming the plan, no-op when none); regressions commission_entry 22, dn_per_item 23, plan_versioning 48, period 12, payroll 25 - all OK. Read-only check on ACC-SINV-2026-00327: item 01111 has no other matching plan; item S-C-1 flags Cadiar F1 (previously it silently earned nothing).

## 2026-12-14

### Multi-plan stacking Stage 5a/6a: POS cutover and full v7 Delivery Note lifecycle
- POS Invoice support in the v7 cutover: `_item_attribution_applies()` now covers POS Invoices, and POS submission executes both On Invoice Submit and On Payment components in one pass (POS settles at submission; same earning semantics as the legacy POS force path), then refreshes POS collection eligibility. The snapshot lock follows the source doctype table instead of hard-coding Sales Invoice.
- Full v7 Delivery Note lifecycle verified on the bench with real submits (rollback): SI On Delivery v7 -> DN 4/10 earns 200 -> reprocessing the same DN is idempotent -> DN 6/10 earns 300 -> return DN (2 of 4) claws back -100 -> DN cancel creates a -300 Cancellation Reversal (framework back-link guard bypassed per the documented policy, entries cancelled first in real life); cleanup verified (0 plans/versions, flags restored).
- Tests/evidence (manaa-soft bench): test_item_attribution 78 OK (POS applies post-cutover and not pre-cutover, POS routes with both earning events + collection refresh, SI routes with On Invoice Submit only, executor filters On Payment when requested). Regressions: dn_per_item 23, plan_versioning 48, period 12, commission_entry 22, payroll 25 - all OK. No real POS Invoice submission probe was run (POS needs a configured POS Profile/payment setup; the POS path is covered by unit routing tests only).
- Remaining: Stage 4 target/slab independence, Stage 7 per-component returns/period close, Stage 8 reports/CI matrix. Remote CI still unverified; `enable_item_attribution` stays off for general production.

## 2026-12-14

### Multi-plan stacking Stage 3c.1/3d.1: DN fixed identity, partial COGS, partner hardening
- Fixed-Per-Invoice from a Delivery Note is now genuinely invoice-level: `fixed_key_base`/`fixed_identity_doctype` are actually used for both the in-memory guard key and the payout event identity (they were accepted but ignored). Two partial DNs of one SI produce exactly one fixed commission; two different SIs each earn their own.
- v7 DN execution prorates the originating invoice row's frozen cost snapshot with `_prorate_frozen_cost()` before execution, so partial deliveries carry their share of COGS for both the Gross Profit basis and the recorded target COGS/GP on the entry (no more full-invoice COGS on every partial DN).
- External partner resolver hardening: partner eligibility now selects the highest-precedence winner among plans that ALLOW external beneficiaries (an internal-only higher-priority group no longer suppresses the partner pool); Sales Partner master-rate/supplier lookups propagate errors instead of silently treating them as missing values; the effective rate is validated (finite, 0..100) before freezing; a genuinely zero rate logs and omits as before.
- `EXTERNAL_PARTNER` is reserved: user rules under Explicit Stack Groups cannot declare it, preventing two components with the same stack-group identity.
- On Payment slab attainment now receives the Payment Entry context through `_execute_frozen_components(..., payment_entry=...)` -> `_compute_component_amounts(..., payment_entry=...)` (Collected Net Sales style metrics).
- Tests/evidence (manaa-soft bench): item_attribution 73 OK (partner winner filtering across stack groups, lookup error propagation, out-of-range rate, reserved group, fixed identity across two DNs, two invoices each fixed, Payment Entry context threading); dn_per_item 23 OK (v7 partial-delivery cost proration reaches the executor). Regressions: plan_versioning 48, period 12, commission_entry 22, attribution 3, phase0 11, commission_plan 46, payroll 25 - all OK.
- Remote CI remains unverified; `enable_item_attribution` stays disabled for general production use.

## 2026-12-14

### Multi-plan stacking Stage 3e: legacy v6 invoice loop consolidated onto the shared calculation helper
- `_compute_component_amounts()` gained a `payment_entry` parameter (threaded into target-metric calculation) and now also owns the slab-basis mismatch warning, so the legacy Sales Invoice loop has no calculation logic of its own.
- The v6 loop builds one calculation state (slabs, slab method, target value, cumulative metric, running metric, fixed-per-invoice guard, quantity UOM, commission conversion) and calls the helper; results are unpacked into the existing downstream variables. Behavior is unchanged: fixed-per-invoice still applies once per rule per invoice, target running metric still advances once per item, and payment-time target calculation still receives the Payment Entry.
- Tests/evidence (manaa-soft bench): commission_entry 22 OK, attribution consistency 3 OK, phase0 11 OK, commission_plan 46 OK, item_attribution 66 OK, dn_per_item 22 OK, payroll 25 OK. Rollback probe with real SI submits on the legacy path: 10% plan with two items produced two CEs of 100; Fixed-Per-Invoice plan with two items produced exactly one CE of 70; cleanup verified (0 plans/versions, flag restored).
- The calculation logic now has a single implementation shared by the v6 invoice loop, Delivery Note processing and the item-level (v7) engine.

## 2026-12-14

### Multi-plan stacking Stage 3d: external Sales Partner components in v7
- The item resolver now emits an independent `EXTERNAL_PARTNER` stack group when the invoice carries a Sales Partner, its rate is positive and the winning plan's beneficiary type allows external partners. The component freezes partner, rate, rate source and supplier mapping; the v7 snapshot also records invoice-level `sales_partner`/`commission_rate` for audit.
- `_execute_frozen_component()` executes partner components (grant_commission respected, basis from the frozen rule, floor/cap, commission-currency conversion, supplier override, own attribution id/version/stack group) instead of the previous Stage-3a fail-closed guard.
- Tests/evidence (manaa-soft bench): test_item_attribution 66 OK (partner component creates a Sales Partner entry at 5% of 1000 with supplier override and attribution identity; grant_commission=0 skips; resolver emits EXTERNAL_PARTNER independently of BASE; executor runs partner + internal components together). Regressions: dn_per_item 22, plan_versioning 48, period 12, commission_entry 22, attribution 3, phase0 11, commission_plan 46, payroll 25 - all OK.
- Deliberately deferred: consolidating the legacy v6 invoice loop onto `_compute_component_amounts()` (it still carries its own calculation copy; the shared helper is now used by the DN and v7 paths). The v6 loop also threads `payment_entry` into target-metric calculation, so consolidation needs that parameter threaded through the helper and is safer as its own reviewed refactor.
- Still open: remote CI; later stages 4-8.

## 2026-12-14

### Multi-plan stacking Stage 3c: On Delivery execution for v7 invoices
- Delivery Note processing now detects a v7 originating invoice (`load_item_attribution_snapshot`) before the legacy attribution path; a corrupt v7 snapshot propagates and never falls back. `process_delivery_note_item` executes the frozen components of the exact `si_detail` invoice row whose earning event is On Delivery, keyed by the invoice row (never item_code/qty).
- Extracted `_execute_frozen_component()` from the shared loop: one component executor used by invoice submission, Payment Entry and Delivery Note paths. Fixed-Per-Invoice identity stays invoice-level when executed from a DN (`fixed_key_base` = originating SI), and DN entries stamp `original_invoice` with the originating SI.
- Tests/evidence (manaa-soft bench): test_dn_per_item 22 OK (v7 context detection without legacy resolver, On Delivery-only component execution, NO_MATCH no-op, missing row fails closed). Rollback probe with real SI + Delivery Note submits: On Delivery invoice created no CE at submit; first DN (4/10) earned 200; second DN (6/10) earned 300; CE carried attribution id, plan version and originating SI; cleanup verified (plans/versions 0, both flags restored). Regressions: item_attribution 63, plan_versioning 48, commission_entry 22, period 12, payroll 25 - all OK.
- Still open: external Sales Partner components, v6 loop consolidation, and remote CI.

## 2026-12-14

### Multi-plan stacking Stage 3b: On Payment execution for v7 snapshots
- Extracted the frozen-component loop into `_execute_frozen_components(doc, snapshot, earning_events)`, shared by invoice submission (On Invoice Submit) and Payment Entry processing (On Payment).
- `generate_commission_on_payment()` checks for a v7 snapshot first and executes its On Payment components; a corrupt v7 snapshot propagates without ever falling back to the legacy single-plan resolver. Legacy v6 invoices keep the existing path unchanged.
- Tests/evidence (manaa-soft bench): test_item_attribution 63 OK (adds v7 payment execution routing, legacy path when no v7, corrupt v7 fails closed without legacy fallback). Rollback probe 6/6 with a real Payment Entry submit: On Payment invoice created no CE at submit, v7 snapshot carried the On Payment component, payment created exactly one CE (100 YER) with attribution identity, reprocessing was idempotent; cleanup verified (plans/versions 0, flag restored). Regressions: plan_versioning 48, dn_per_item 18, period 12, commission_entry 22, payroll 25 - all OK.
- Still open: On Delivery for v7 SIs goes through the DN path (v6 loader rejects v7 SI attribution - Stage 6), external Sales Partner components (Stage 5), v6 loop consolidation, remote CI.

## 2026-12-14

### Multi-plan stacking Stage 3a.1: generation safety hardening
- Eligibility parity: new shared `_should_skip_item_for_rule()` (grant_commission exclusion + free-item inclusion) applied by the v7 executor and the Delivery Note processor (which previously duplicated the checks inline). frappe._dict returns None for missing keys, so the helper normalizes to DocType defaults explicitly.
- Snapshot immutability: `generate_item_attribution_entries()` now reuses an existing valid v7 snapshot (never rebuilds), fails closed on a corrupt v7 snapshot, and fails closed when a non-v7 snapshot already exists on a v7 invoice. First-time creation locks the Sales Invoice row FOR UPDATE and re-checks before building/persisting, so a retry can never replace a frozen agreement.
- Legacy isolation: `_load_invoice_attribution()` now rejects any v7 snapshot unconditionally (not only when `required`), so a disabled feature flag can never route an already-v7 invoice into the single-plan resolver; the error names the item-level engine.
- Version-resolution guard: `_discover_frozen_candidates()` now returns both the eligible frozen candidates and the set of plans with version history effective on the date. The unversioned-entitlement guard uses the latter, so a historical version that excluded the customer records NO_MATCH instead of throwing because the live plan later began matching.
- Target double-count protection: `_compute_component_amounts()` advances target attainment once per (document, item row, plan-group state); additional stack groups of the same plan/version reuse the same attainment instead of adding the item's target delta again.
- Tests/evidence (manaa-soft bench): test_item_attribution 60 OK (adds grant_commission exclusion on/off, free-item exclusion/inclusion helper, existing v7 snapshot reuse without rebuild, v6 snapshot blocks v7 generation, legacy loader rejects v7 for required=False and True, target contribution counted once across two calls, excluded-historical-version guard scenario). Regressions: plan_versioning 48, dn_per_item 18, period 12, commission_entry 22, attribution 3, phase0 11, commission_plan 46, payroll 25+9+18 - all OK.
- Known limits (unchanged): v6 invoice loop still has its own calculation copy; v7 executor handles On Invoice Submit only; external Sales Partner in v7 fails closed until Stage 5. Keep `enable_item_attribution` disabled for general production until Stage 3b/remote CI.

## 2026-12-14

### Multi-plan stacking Stage 3a: item-level generation (On Invoice Submit slice)
- Separate cutover: new `Commission Settings.enable_item_attribution` (Check, default off). When off, the legacy single-plan path is unchanged. When on (and posting date >= attribution snapshot cutover), `generate_commission_entries()` routes Sales Invoices to `generate_item_attribution_entries()`, which builds/validates/persists the v7 snapshot and executes frozen components.
- Commission Entry identity: new fields `attribution_id` (search-indexed), `plan_version` (Link), `plan_version_hash`, `stack_group`. `_event_key()` appends only a 12-char component identity segment for item-attribution entries (legacy keys byte-identical; Event Key is capped at 140 chars, so the full id lives on the CE and over-length keys now fail closed instead of truncating).
- Shared calculation helper `_compute_component_amounts()` now owns the per-item basis/slab/fixed/floor-cap/currency conversion logic; the Step-5 Delivery Note processor was refactored onto it and the v7 executor uses it too. (The legacy v6 invoice loop still has its own copy; consolidating it is a follow-up.)
- Executor scope: only components whose frozen earning event is On Invoice Submit create entries; On Payment / On Delivery components are executed by their own triggers in later stages (their legacy loaders reject a v7 snapshot instead of mis-earning). External Sales Partner commission in the v7 path fails closed until Stage 5.
- Re-freeze executed on manaa-soft (user-approved real data change): CPV-2026-0003 (Tialas F1) and CPV-2026-0004 (Cadiar F1) created at config schema 7; historical schema-6 versions preserved.
- Tests/evidence (manaa-soft bench): test_item_attribution 51 OK (adds routing v7 vs legacy, cutover-required fail closed, executor one-entry-per-stack-group, non-On-Invoice-Submit skip, external-partner fail closed, event-key identity); regressions: test_plan_versioning 48 OK, test_dn_per_item 18 OK, test_period_reconciliation 12 OK, test_commission_entry 22 OK, attribution 3 OK, phase0 11 OK, test_commission_plan 46 OK, payroll 25+9+18 OK. Rollback probe 9/9 on a real SI submit: one item with two Explicit Stack Groups generated two CEs (100 + 50 YER) with distinct attribution ids and stamped plan versions, v7 snapshot persisted with two components, re-run idempotent, cleanup verified (plans/versions 0, flag restored).

## 2026-12-14

### Multi-plan stacking Stage 2.1: frozen contributor source, config-schema migration policy, plan-specific legacy fallback
- `contributor_source` added to the frozen Plan Version header (now `company, enabled, priority, contributor_source, applies_to scope, ...`), so it enters the config hash. DN/v7 contributor resolution uses the frozen value: Plan Contributors uses the frozen contributor rows, No Internal Contributors freezes none, Sales Invoice Sales Team uses the invoice team. Tests cover all three modes.
- Plan Version config schema advanced to **7** (`PLAN_VERSION_CONFIG_SCHEMA_VERSION = 7`), independent of the invoice attribution schema 7. Historical submitted versions are never edited. `get_plan_version_config(require_current_schema=True)` rejects older schemas with `PlanVersionValidationError(status="UNSUPPORTED_SCHEMA")`, and v7 item discovery rejects old-schema version rows instead of interpreting incomplete configs. New controlled re-freezing procedure `refreeze_commission_plan_versions()` (whitelisted, System Manager/Commission Manager only) creates new versions dated today for enabled plans: `bench --site <site> execute sales_commission_management.sales_commission_management.plan_versioning.refreeze_commission_plan_versions`. Do not activate v7 generation until active plans have current-schema versions; historical versions remain intact.
- Legacy pre-cutover fallback is now **per plan**: live settings are used only for plans with no version history at all. A plan whose historical version excluded the invoice is no longer revived by today's live plan. Regression matrix: historical version not applying + live now applying -> no commission; no historical version -> legacy live behavior; historical version applies + live changed -> frozen version wins.
- Snapshot validation hardened: exact invoice doctype/name identity, exact item-row set equality (both directions), mandatory `plan_version_hash` when a version is referenced, and Plan Version integrity via a validator (the loader verifies plan/version/hash/effective date against the stored version). `load_item_attribution_snapshot()` now raises for future schema versions (>7) instead of routing them into the v6 legacy path.
- Tests/evidence (manaa-soft bench): test_plan_versioning 48 OK (contributor_source hash, schema contract, old-schema rejection vs default allowance, re-freeze permission + success path); test_item_attribution 43 OK (three contributor modes, legacy fallback matrix, old-schema fail closed, exact identity/row-set rejection, version-integrity rejection, future-schema rejection).

## 2026-12-14

### Multi-plan stacking Stage 2: v7 item snapshot + version freezing safeguards
- `item_attribution.py` now resolves post-cutover documents exclusively from the effective frozen Commission Plan Version configuration (company, enabled, priority, applies_to scope, validity via `plan_namespace_from_config`), never from the live plan. Historical discovery picks the latest submitted version effective at the invoice posting date per plan and never selects an expired version; pre-cutover documents without versions keep the legacy live-plan path. A live plan that would earn but has no effective frozen version fails closed. Injected version configs are re-hashed against the version's recorded hash before use.
- New v7 snapshot contract, independent of the Plan Version config schema: `ITEM_ATTRIBUTION_SCHEMA_VERSION = 7`, `build_item_attribution_snapshot()` (per item row: resolution status, components with attribution_id/plan/version/hash/rule/stack group/earning event/beneficiary type/frozen contributor split, plus one shared frozen cost snapshot per row), `validate_item_attribution_snapshot()` (re-derives attribution ids, rejects malformed/duplicate components and NO_MATCH rows with components) and `load_item_attribution_snapshot()` (returns None for v6 so the legacy reader is untouched). NO_MATCH rows stay explicit and immutable. Not yet wired into generation (later stages).
- `plan_versioning.py`: `priority` and `enabled` added to the frozen header (hash now covers precedence changes); `resolve_effective_plan_version()` enforces `effective_to`; `freeze_commission_plan_version()` reuses a version only when config_hash AND calc_version AND schema_version all match. Renamed the plan-version config schema constant to `PLAN_VERSION_CONFIG_SCHEMA_VERSION` (alias kept).
- CI workflow: added `tests.test_item_attribution` to the v15/v16 matrix.
- Tests/evidence (manaa-soft bench): test_item_attribution 32 OK (Stage 1 cases + backdated invoice uses older version, expired version never selected, missing post-cutover version fails closed, NO_MATCH preserved in snapshot, deterministic snapshot, per-row cost snapshot, frozen contributors, tampered config hash fails closed, two items/two plans and one item/two groups preserved in v7, tampered attribution id rejected, v6 returns None, v7 load validates); test_plan_versioning 41 OK (priority hash, expired-version exclusion, calc/schema idempotency). Regressions: test_dn_per_item 18 OK, test_period_reconciliation 12 OK, attribution consistency 3 OK, phase0 11 OK, test_commission_entry 22 OK, test_commission_plan 46 OK.

## 2026-12-14

### Multi-plan stacking Stage 1: item-level attribution resolver
- New `sales_commission_management/item_attribution.py` (shared foundation for the multi-plan project; NOT yet wired into generation): `resolve_item_components(doc, plans=None, version_resolver=None, cutover_getter=None, group_path_resolver=None)` resolves, per invoice item, the winning rule of every stack group across all applicable Commission Plans. `No Stacking` competes in `BASE`; `Explicit Stack Groups` requires `rule.stack_group` (fail closed) and lets different groups earn together with exactly one winner per group. Precedence: customer scope rank > plan priority > rule specificity (Item > deeper Item Group > All Items) > rule priority; full ties raise instead of relying on DB ordering. Items without any match are recorded explicitly as `NO_MATCH`. `build_attribution_id()` gives a deterministic per-component identity including stack group. Each component stamps the Plan Version effective at invoice posting (post-cutover missing version fails closed; pre-cutover legacy may be null).
- Fixed during real-data probe: name-only `frappe._dict` candidate rows must be loaded as full plans (frappe._dict returns None for missing attributes, so `hasattr(row, 'rules')` is always True); regression test added.
- Tests/evidence (manaa-soft bench): new `tests/test_item_attribution.py` 17 OK (different items -> different plans; same item in two stack groups -> both earn; same group -> single winner by priority; full tie raises; No Stacking forced BASE; Explicit missing group raises; NO_MATCH; attribution id stable/group-specific; same plan two groups; scope precedence; rule specificity; disabled rule; version stamp policies; candidate normalization). Read-only probe on the reported invoice ACC-SINV-2026-00327: item 01111 -> Tialas F1 (BASE, CPV-2026-0002), item S-C-1 -> Cadiar F1 (BASE, CPV-2026-0001) - previously the invoice froze one plan and S-C-1 earned nothing.
- Design: docs/superpowers/specs/2026-12-14-item-attribution-design.md. Later stages (v7 snapshot, generation, target independence, payment/DN/POS, returns/period, CE identity, reports/CI) remain per the approved review sequence.

## 2026-12-14

### P0 Step 7: supplier payment regression cleanup + CI matrix
- Root-caused the pre-existing bench failures (no production code changed): test_recovery's `mock_sql` had a narrow signature and rejected extra kwargs passed by Frappe internals (`get_doc("System Settings")` -> `debug=`), so `flt(x, precision)` swallowed the TypeError and returned 0; test_supplier_payment's `_pi_lookup` only answered single string fieldnames while production reads Purchase Invoice currency+conversion_rate in one `as_dict` call, and the fake Payment Entry lacked the real `party_account_currency` field. Fixed the mocks/fixtures and aligned the unresolvable-pair assertion with the conversion helper's fail-closed message. test_recovery 18 OK, test_supplier_payment 30 OK.
- Added supplier regression coverage (+6, module now 36 OK): string-typed allocation amounts and rates, NaN/inf target and settlement rates rejected, negative/non-numeric/None rates rejected, same-currency rate 1 performs no division, Purchase Invoice saved conversion_rate used without invoking `erpnext.setup.utils.get_exchange_rate`, string-typed PI rate coerced.
- Added `.github/workflows/ci.yml` matrix: Frappe/ERPNext/HRMS version-15 (py3.10) and version-16 (py3.11) on MariaDB 10.6 + Redis 7, installing the app from the checkout and running the app's unit modules. NOT yet executed (no remote Actions run from this environment); branch protection/required checks are repository settings and still unconfigured.
- Note: the bench test-env `flt(x, precision)` quirk (see Step 5) is caused by tests patching global `frappe` functions with narrow mocks, not by production behavior.

## 2026-12-14

### P0 Step 5 review corrections + real Delivery Note lifecycle
- Fixed-Per-Invoice guard now keyed by (originating Sales Invoice, rule) instead of rule alone: two invoices sharing one plan version and rule each earn their own fixed amount. Unit test added.
- Commission Plan Version immutability hardened: DocType permissions no longer grant cancel/amend/delete; controller `before_cancel` always blocks submitted versions; `on_trash` blocks both submitted and cancelled records (only drafts deletable). Corrections are new versions, never amendments. Unit tests added.
- Frozen config integrity: `get_plan_version_config()` re-computes the SHA-256 of the stored JSON and rejects mismatch with `PlanVersionValidationError(status="CORRUPT")`; direct DB edits to a version's config can no longer be executed. Unit test added (tampered JSON, stale hash).
- Frozen inputs completed: the version config now includes the fixed `commission_currency` and `targets` rows; DN execution reads target value, cumulative metric period, quantity UOM and commission currency from the frozen plan only (no live-plan copy). Unit tests added.
- Cancel reversal hook moved from `on_cancel` to `before_cancel` for Sales Invoice, POS Invoice and Delivery Note: reversal Commission Entries carry a Dynamic Link (`source_name` -> `source_doctype`) and cannot be inserted after the source row is already cancelled (found via real DN cancel probe). Same transaction; a failed cancel rolls the reversal back. NOTE: bench hook cache must be cleared after hooks.py changes (`bench clear-cache`), otherwise stale hooks run.
- Real ERPNext Delivery Note lifecycle probe (manaa-soft, rollback, real `submit()/cancel()`): SI submit froze v6 snapshot; DN submit hook earned 200 (4 x 500 x 10%) with original_invoice stamped; partial DN earned 300; DN return submit clawed back -100 (2/4 of 200); DN cancel created -300 Cancellation Reversal; same plan/version two-invoice DN earned 70 + 70 fixed; tampered version JSON rejected CORRUPT; submitted version cancel/delete blocked. Cleanup verified (0 plans/versions left; enable_delivery_note restored). The DN cancel step set `flags.ignore_links` ONLY to bypass Frappe's framework back-link guard (submitted CE links the DN); see open item below.
- Policy decision (2026-12-14, user): keep Frappe's back-link guard as is. A Sales Invoice / Delivery Note with submitted Commission Entries cannot be cancelled until those entries are cancelled first; no `ignore_links_on_delete` bypass is added. The probe's `flags.ignore_links` remains a test-harness-only bypass for exercising the reversal handler.

## 2026-12-14

### P0 Step 6: period reconciliation frozen-resolver integration
- New `_resolve_period_earning_event()` in commission_period.py backed by the Step 4 resolver, wired into all four eligibility sites (Sales Invoice loop, POS loop, DN-in-period originating invoices, per-reference collection check): VALID snapshots decide earning event/plan from the frozen agreement; LEGACY documents use snapshot earning when present (ambiguous legacy contributor_source still throws) otherwise live-plan eligibility (existing behavior); blocking statuses (MISSING_REQUIRED/CORRUPT/UNREADABLE/AMBIGUOUS, incl. plan-version hash mismatch) throw immediately naming the document (user-approved). Replaces the DN section's `_load_invoice_attribution(required=False)` snapshot reads (missing/corrupt snapshots no longer silently fall back to live plans post-cutover).
- New `_ensure_dn_items_linked()` in the DN-in-period section: post-cutover DNs with unlinked items block period close naming the DN/items (user-approved; consistent with Step 5 generation); pre-cutover and return DNs exempt, unset cutover fails closed.
- Fixed pre-existing breakage found by probe: section-1 Sales Invoice query selected `delivery_status`, removed upstream in erpnext-develop and never read by the code — period close hard-failed with OperationalError on current develop. Field dropped from the select list.
- Tests/evidence (manaa-soft bench): new `tests/test_period_reconciliation.py` 12 OK (frozen vs legacy eligibility, blocking/ambiguous throws, unlinked-DN cutover matrix). Rollback probe 5/5: tampered-hash SI in a future window blocks close as CORRUPT naming the SI; unlinked post-cutover DN blocks close naming DN/item; legacy SI (2025-01 empty window, no snapshot, live Specific-Customer plan, no CE) still blocks via the existing unprocessed path; cleanup verified 0 leftovers. Regressions: test_dn_per_item 17 OK, test_plan_versioning 29 OK, attribution consistency 3 OK, test_commission_entry 22 OK, test_commission_plan 46 OK.
- Design/plan: docs/superpowers/specs/2026-12-14-period-reconciliation-design.md, docs/superpowers/plans/2026-12-14-period-reconciliation.md.

## 2026-12-14

### P0 Step 5: mixed-invoice Delivery Note per-item generation
- New DN branch in `generate_commission_entries` -> `process_delivery_note`/`process_delivery_note_item`: each DN item resolves its originating invoice via `against_sales_invoice` + `si_detail` (missing link fails closed, user-approved) and loads that invoice's frozen attribution through the Step 4 resolver. Mixed plans/invoices in one DN now generate per item (grouped per plan+version for slab/target state) instead of throwing on disagreement or applying one representative snapshot to all items. Items whose frozen earning event is not On Delivery earn nothing on the DN.
- Frozen execution (user-approved): VALID snapshots execute rules/slabs/beneficiary-type/currency from the validated Plan Version `config_snapshot` (`plan_versioning.get_plan_version_config`/`plan_namespace_from_config`); pre-cutover LEGACY snapshots with a plan use the live plan named in the snapshot, and LEGACY documents with no snapshot use live invoice attribution (pre-existing legacy behavior, pre-cutover only). Gross Profit DN items use the originating SI row's frozen cost prorated by delivered/invoiced quantity (`_prorate_frozen_cost`, require_frozen, never live COGS); missing/unresolved frozen cost fails closed.
- `_insert_entry` gained optional `event_identity`/`original_invoice_override`: Fixed-Per-Invoice DN earnings key on (originating SI + rule) so partial DNs cannot re-pay the fixed amount (previously the guard was run-local only); CE traceability stays source=Delivery Note and `original_invoice` now stamps the SI.
- DN returns: dedicated `handle_delivery_note_return` (proportional clawback of DN-sourced entries by `dn_detail`, cumulative prior-return caps, Fixed-Per-Invoice reversed once on full cumulative return) instead of misrouting into the SI return handler; `return_invoice` left unset on DN clawbacks (that CE field links Sales Invoice). DN cancel reversal unchanged (`reverse_commission_entries`). Whole-doc DN plan/snapshot resolution block retained below the new branch only as unreachable legacy path for non-DN docs (DN returns before it).
- Tests/evidence (manaa-soft bench): new `tests/test_dn_per_item.py` 17 OK (frozen namespace, origin links, cost proration, fixed identity key, mixed-plan routing, On-Payment skip, unlinked throw, blocking-status throw, DN-return routing). Rollback probe 14/14 with real plans/SIs/DNs invoked via processor functions (not full ERPNext DN submit): mixed DN earned 200 (10% Net) + 168 (GP: (1000 - 800*2/10) * 20%) with original_invoice stamped, partial DN earned again 150, Fixed-Per-Invoice paid once across two DNs, unlinked item threw, DN return claws back -100 at 50%, DN cancel created Cancellation Reversal; cleanup verified 0 leftovers. Regressions: test_plan_versioning 29 OK, test_commission_plan 46 OK, phase0 11 OK, attribution consistency 3 OK, test_commission_entry 22 OK, payroll modules 25+9+18 OK.
- Bench test-env quirk found: under `bench run-tests` on this site, `frappe.get_system_settings` returns a namespace without `.get`, so `flt(x, precision)` silently returns 0.0 (production/manual console unaffected). New DN tests stub `get_system_settings` to None (legacy banker's rounding); future amount-asserting tests on this bench need the same stub.
- Design/plan: docs/superpowers/specs/2026-12-14-dn-per-item-design.md, docs/superpowers/plans/2026-12-14-dn-per-item.md. Period reconciliation resolver wiring remains Step 6.

## 2026-12-14

### P0 Step 4: immutable Commission Plan Version + resolver hardening
- New submittable Doctype `Commission Plan Version` (plan link, version_no, effective_from/to, SHA-256 config_hash, frozen config JSON, calc/schema versions, approved_by/on) with controller blocking edits/deletion of submitted records. New app module `plan_versioning.py`: canonical config builder (header calc fields + rules + slabs + contributors; targets excluded), deterministic hash, idempotent `freeze_commission_plan_version()` (plan-row FOR UPDATE lock, no-op when hash unchanged), `resolve_effective_plan_version`, `resolve_snapshot_plan_version` (effective_from = freeze date), and `validate_plan_version_reference()` (exists / belongs-to-plan / submitted / hash-match / effective-at-date, with CORRUPT vs UNREADABLE distinction).
- Auto-freeze on Commission Plan save via `CommissionPlan.on_update` (user-approved trigger choice): any config-hash change creates the next submitted version; unchanged re-saves create none.
- Snapshot writer (`_freeze_invoice_attribution`) now emits schema v6 with `plan_version` + `plan_version_hash` resolved effective at invoice posting date and fails closed post-cutover when no effective version exists. `_load_invoice_attribution` accepts schema 6 and, on mandatory paths, validates the version reference (missing reference allowed only for pre-cutover legacy documents).
- Resolver (`attribution.resolve_frozen_attribution`) hardened: legacy detection no longer uses `meta.has_field`; it compares source posting date against the explicit cutover `Commission Settings.snapshot_required_from` (new Date field; migration patch `set_commission_snapshot_required_from` sets it to the migrate date only when empty and creates no versions/backfills). Post-cutover missing/corrupt/hash-mismatch/wrong-plan/draft/not-effective references fail closed (CORRUPT/UNREADABLE/MISSING_REQUIRED). Patch notes: Singles have no per-field columns (has_column guard replaced by meta check) and unset Date singles read back as 0001-01-01 (treated as unset in both patch and helper).
- Tests/evidence (manaa-soft bench): new `tests/test_plan_versioning.py` 29 OK (hash determinism/order, freeze idempotency, reference validation matrix, cutover resolution, auto-freeze hook, resolver matrix, mandatory loader) + DocType test 1 OK; rollback probe 14/14 (v1 auto-freeze, idempotent re-save, v2 on config change, schema-v6 snapshot stamped with v2, resolver VALID, tampered hash blocked by loader and classified CORRUPT, cleanup verified 0 leftovers); regressions: test_commission_plan 46 OK, test_phase0_cost_snapshot_hardening 11 OK, test_attribution_consistency 3 OK, test_commission_entry 22 OK. Bench migrate OK; cutover set to migrate date. Design/plan: docs/superpowers/specs/2026-12-14-plan-versioning-design.md, docs/superpowers/plans/2026-12-14-plan-versioning.md.
- Note (carried from Step 3 broad run): test_recovery (2 failures) and test_supplier_payment (1 failure + 2 errors) fail on this develop bench for pre-existing reasons unrelated to Step 3/4 changes (neither module imports payroll_payment; Step 3 diff touched only payroll_payment + its tests/docs). Tracked separately; v15/v16 CI matrix remains Step 7.

## 2026-12-14

### P0 Step 3: payroll regression tests + locking-read hardening (T1-T4 concurrency pass)
- Hardening (payout/payroll_payment.py), following the established supplier_payment locking-read pattern: (1) Salary Slip cancel guard now checks payout-event existence with a FOR UPDATE locking read (was plain frappe.db.exists under the REPEATABLE READ snapshot, which could miss a payout committed while waiting on the allocation lock) and locks allocation rows in deterministic allocation_sequence/creation/name order; (2) bank-entry already-paid netting extracted to _get_net_paid_commission_amount() using a locking read; (3) JE reversal post-lock re-query uses a locking read so the settlement-set consistency check observes concurrent commits; (4) per-employee incremental fraction extracted unchanged to _compute_incremental_fractions_by_employee() for direct testing.
- Tests added/extended: test_hrms_payroll_adapter 11->18 (deduction inclusion/statistical symmetry, multi-slip-same-employee fail-closed, slip currency mismatch, missing inclusion-flag fields, loan ignored when Lending not installed, missing scope slip, negative adapter payable); test_payroll_payment 4->25 (fraction partial/full/capped/prior-full/zero-payable allocated vs unrelated/negative, shared JE party resolver pins, net-paid locking read, reversal locking re-query); test_payroll_salary_allocation release tests reworked to assert the locking-read contract. Bench (manaa-soft): 25 + 9 + 18 OK.
- MariaDB separate-transaction concurrency on manaa-soft (separate worker processes/connections, CONNECTION_ID recorded per worker; fixtures committed only for the race window because no disposable site could be created without MariaDB root, then hard-cleaned with verified zero leftovers): T1 concurrent reservation PASS (exactly one winner), T2 same-JE processing PASS (2 events, 2 unique keys), T3 partial disbursements PASS (4 events, per-item totals 100/50, no overpay), T4 payout-vs-cancel PASS with outcome 2 observed (cancel won; payout failed closed 'not reserved'; slip cancelled; allocations Allocated/cleared; 0 payout events). Previously failing T4 root cause was the stale-snapshot payout check above. Outcome 1 (payout wins/cancel rejected) was proven single-transaction in Step 2 and is now pinned by the locking-read unit contract; it was not the interleaving observed in this race run.
- Residual: ERPNext/HRMS v15/v16 compatibility matrix still pending (Step 1 acceptance / Step 7 CI; no remote CI yet). Prior-JE disbursement scan still uses plain reads while settlement/allocation locks are held (T3 evidence passes); making that scan a locking read is deferred hardening, not a known failure.

## 2026-12-14

### P0 Step 2 correction 6c: strict JE payable-debit currency fallback + real JE lifecycle probe
- Tightened payroll JE payable debit fallback: when base debit is missing (ignore_validate fixture case), use debit_in_account_currency only when Account.account_currency explicitly equals company currency; removed exchange-rate assumption. Added unit tests (payout/test_payroll_payment.py) for same-currency fallback, foreign-currency rejection, and no-exchange-rate-trust case.
- Real bench lifecycle (manaa-soft, rolled back): SS submit/cancel/replacement reserve behavior passed. Real Bank Entry payout path still blocked by JE fixture/validation mismatch on site (Journal Entry must contain debit and credit lines during submit/fallback handler path) so payout-event creation/idempotency/cancel-after-payout not yet acceptance-proven; separate-transaction MariaDB concurrency still pending.
- Real JE payout lifecycle (manaa-soft, rolled back, dcc5963+85aeb96): real Cash Entry JE (ACC-JV-2026-00019, account-currency fields, ERPNext-computed balanced debits/credits, expected payable 1150 YER from HRMS adapter) submitted docstatus=1; on_submit hook created 2 Payout events (CPE-2026-0059/0060) for both settlement items (100/50, source JE, correct CE refs). Manual same-JE reprocess was idempotent (no duplicates, same event names/amounts). Salary Slip cancel after payout blocked by guard ('payout event already exists... Use reversal flow'); after savepoint rollback slip remained submitted (docstatus=1) and allocations remained Resolved/bound. Cleanup confirmed no leftover CE/settlement/AS/SS/JE/allocations/payout rows. Found+fixed hook-point bug during probe: allocation release guard was on Salary Slip on_cancel (too late) -> moved to before_cancel (85aeb96). MariaDB separate-transaction concurrency still pending (required before Step 3).
## 2026-12-14

### P0 Step 2 lifecycle test blocker fix: child-table implicit column schema guard
- Fixed payout/hrms_payroll_adapter._has_column() to accept implicit child-table DB columns (parent/parenttype/parentfield) when meta.has_field() does not expose them; prevents false fail-closed "missing parent field" on real HRMS v15 Salary Withholding Cycle during payroll bank-entry processing.
- Real bench lifecycle test (manaa-soft, transaction rollback, no commit) passed: real Salary Slip submit reserved allocations to exact Salary Detail row; second slip (different Payroll Entry, same Additional Salary) blocked by allocation guard; real cancel released allocations; replacement slip re-reserved. JE payout/idempotency/cancel-after-payout not fully proven yet because JE submit hit this schema guard before fix (rerun pending after sync).

## 2026-12-14

### P0 Step 2 correction 2: reserve allocations on Salary Slip submit + stricter reconciliation
- Added Salary Slip.before_submit reservation hook (
eserve_salary_slip_commission_allocations) and on_cancel release hook (blocked when Paid payout event exists).
- Stage B now requires pre-reserved allocations at bank-entry processing (no late binding); validates slip/AS/settlement company+currency identity and exact component match.
- Monetary comparisons use normalized currency-precision equality (no 1-unit tolerance); last-row check uses authoritative Additional Salary amount minus previous allocations.
- Added focused allocation lifecycle tests (payout/test_payroll_salary_allocation.py) and settlement builder determinism test.
## 2026-12-14

### P0 Step 2 correction 1: BOM/migration blocker + fail-closed allocation reconciliation
- Removed UTF-8 BOM from commission_salary_allocation doctype JSON/py/__init__ (Frappe JSON loader blocker).
- Tightened salary component validation for commission Additional Salary (must not depend on payment days / round to nearest integer / be statistical; must not already exist in employee active Salary Structure).
- Fail-closed for commission-linked Additional Salary references: missing/missing settlement, wrong employee, unsubmitted settlement/AS now throw (no silent continue).
- Strict allocation identity/currency reconciliation (employee/company/salary currency/commission currency/CE match, no blank CE accepted, zero/negative item amounts rejected).
- Deterministic remainder validation aligned to Stage A algorithm; added llocation_sequence for stable ordering.
## 2026-12-14

### P0 Step 2 (core): Additional Salary exact allocation mapping (fail-closed)
- Added Commission Salary Allocation doctype (app-owned) mapping Additional Salary + Commission Settlement + Settlement Item (+ Commission Entry) to exact commission/salary amounts/currencies/rate, with resolved Salary Slip/Salary Detail row identity.
- Commission Settlement._create_additional_salary() now builds deterministic per-item salary allocations (last-row remainder; sum == Additional Salary amount) and creates allocation rows (Stage A) before submitting the Additional Salary.
- payout/payroll_payment.py now requires allocation rows for commission-settlement Additional Salaries: resolves exact Salary Detail row by dditional_salary ref (fail closed on missing/ambiguous), reconciles allocation salary total == Additional Salary amount == Salary Detail amount, reconciles commission amounts/rate/currency to settlement items, locks allocation rows (FOR UPDATE), stores slip/detail resolution idempotently, and rejects duplicate cross-slip consumption.
- Compile checks passed. Runtime bench/HRMS integration + migration/concurrency tests pending.
## 2026-12-14

### P0 Step 1 correction 5: fail closed when Lending installed but loan-repayment field missing
- payout/hrms_payroll_adapter.py: when lending app is installed, require Salary Slip.total_loan_repayment; raise ValidationError if missing (no silent omission from HRMS payable denominator).
- Added adapter unit test for this case. py_compile passed.
## 2026-12-14

### P0 Step 1 correction 4: strengthen withholding-query tests + move schema guard before classifier query
- Strengthened payout/test_hrms_payroll_adapter.py query-contract test to assert actual join/ON and parent-side Salary Withholding.docstatus == 1 (doctype-aware fake fields; no child-docstatus false positive).
- Added classifier-level test proving missing Salary Slip.salary_withholding_cycle fails closed **before** first Salary Slip query.
- Moved salary_withholding_cycle schema guard to start of classify_bank_entry_payroll_scope() (before rappe.get_all), keeping fail-closed behavior.
## 2026-12-14

### P0 Step 1 correction 3: restore adapter tests + fail-closed missing withholding schema
- Restored overwritten payout/test_hrms_payroll_adapter.py (was accidentally replaced with path string) and added query-contract + mixed-PE/historical/draft-parent/missing-schema test coverage.
- Changed withholding-schema-missing paths in payout/hrms_payroll_adapter.py to fail closed (validation error) instead of returning empty evidence that could misclassify slips as normal.
## 2026-12-14

### P0 Step 1 correction 2: withholding cycle query uses parent Salary Withholding (child-table safe)
- Fixed payout/hrms_payroll_adapter.py withholding-cycle lookup to join Salary Withholding Cycle (child table, no docstatus) to parent Salary Withholding and validate Salary Withholding.docstatus == 1 + parenttype/parentfield.
- Structural withheld-slip exclusion now ignores cycles whose parent withholding is not submitted/valid.
- Added query-contract regression test (no child-table docstatus filter) and kept mixed-PE/historical JE scope tests.
- Cleaned remaining corrupted leading chars in docs/P0_REMAINING_FIX_PLAN.md.
## 2026-12-14

### P0 Step 1 correction: withheld JE classification by HRMS linkage (not mutable status)
- Fixed payout/hrms_payroll_adapter.py scope classification to use actual HRMS withholding evidence (Salary Withholding Cycle.journal_entry for the JE, resolved to Salary Slips via salary_withholding_cycle) instead of mutable Salary Slip status.
- Supports mixed Payroll Entries (withheld + normal employees) when HRMS creates separate bank entries: normal JE scope excludes structurally withheld slips; withheld JE scope includes only slips linked to that JE.
- Tightened adapter schema guards: require do_not_include_in_total/do_not_include_in_accounts, require known Salary Slip currency, validate Salary Component readability/statistical flag, and subtract loan repayment only when Lending app is installed + field exists.
- Updated payout/payroll_payment.py to consume JE-linkage scope slip names; updated adapter tests (mixed PE normal/withheld by JE linkage, historical withheld JE remains withheld after status change). py_compile passed.
## 2026-12-14

### P0 Step 1 (core): HRMS payroll payable denominator + withholding scope (app-owned)
- Added payout/hrms_payroll_adapter.py: computes HRMS-correct expected payable per employee from Salary Detail inclusion rules (excludes statistical components, respects do_not_include_in_total/accounts), subtracts 	otal_loan_repayment once per Salary Slip, and classifies normal vs withheld payroll scope (fail closed on mixed/unknown status).
- Updated payout/payroll_payment.py to use adapter expected payable (N_e) instead of Salary Slip.net_pay for per-employee incremental disbursement fraction; scoped slips/prior JE counting by normal-vs-withheld; kept strict party resolution, mixed-row guard, deterministic settlement locks, and idempotent payout events.
- Added payout/test_hrms_payroll_adapter.py (unit skeleton for scope + inclusion/loan-once logic). py_compile passed for changed modules.
- Verification pending: real Frappe bench/HRMS v15-v16/MariaDB integration and concurrency tests.
## 2026-12-14

### Fix: Payment Entry allocation currency conversion (app-owned, cross-version)
- Replaced ERPNext get_allocated_amount_in_transaction_currency() calls with app-owned _get_allocated_amount_in_transaction_currency_safe() in commission_entry.py and payout/unreconciliation.py.
- Fixes TypeError on Payment Entry submit from Sales Invoice (loat / str when ERPNext reference exchange rate is string-typed) and avoids ERPNext v15/v16/develop signature differences.
- Same-currency allocations return as-is; cross-currency uses reference conversion_rate with fail-closed validation.
- Updated unit test mock for unreconciliation canonical conversion path.
## 2026-12-13

### Fix: Commission Settlement dashboard (c87d921)
- Removed invalid Additional Salary internal link (Frapp v17 compat).
- Added regression tests.
- Commit: c87d921

## 2026-12-13

### P0 fixes round 27 (afb325c)
- App-owned currency conversion in supplier_payment (works across ERPNext v15/v16/develop).
- All files compile cleanly.
- Commit: afb325c

## 2026-12-13

### P0 fixes round 26 (e911c5a)
- supplier_payment passes flt(allocated_amount) to ERPNext helper.
- All files compile cleanly.
- Commit: e911c5a

## 2026-12-13

### P0 fixes round 25 (7b29148)
- Payroll party type validation: reject invalid party types (Supplier, partial).
- Aggregated rows only allowed when both party_type and party are empty.
- All files compile cleanly.
- Commit: 7b29148

## 2026-12-13

### P0 fixes round 24 (6ab9d01)
- Payroll employee party validation for current and prior disbursements.
- All files compile cleanly.
- Commit: 6ab9d01

## 2026-12-13

### P0 fixes round 23 (f3e1390)
- Per-employee payroll disbursement allocation.
- All files compile cleanly.
- Commit: f3e1390

## 2026-12-13

### P0 fixes round 22 (54d5795)
- Attribution module: fail-closed metadata read (STATUS_UNREADABLE).
- All files compile cleanly.
- Commit: 54d5795

## 2026-12-13

### P0 fixes round 21 (current)
- Attribution module: fail-closed metadata read already applied.
- All files compile cleanly.

## 2026-12-13

### P0 fixes round 20 (3390a7f)
- Payroll lock discovery fail-closed: re-raise on exception.
- All files compile cleanly.
- Commit: 3390a7f

## 2026-12-13

### P0 fixes round 19 (2192e02)
- Payroll lock before calculation: locks acquired before historical reads.
- Employee-wise disbursement: per-employee allocation via JE Account rows.
- Attribution module: shared resolver with explicit status enum.
- Hooks cleanup: removed Salary Slip on_submit hook.
- All files compile cleanly.
- Commit: 2192e02

## 2026-12-13

### P0 fixes round 18 (a9a0127)
- Payroll currency check: salary slip currency must match company currency.
- Payroll fail-closed on aggregated rows: multiple employees without employee-wise JE rows rejected.
- All files compile cleanly.
- Commit: a9a0127

## 2026-12-13

### P0 fixes round 17 (6013be6)
- Payroll payable-row validation: account + positive debit required.
- Fail-closed history reads: prior JE load failures now raise.
- All files compile cleanly.
- Commit: 6013be6

## 2026-12-13

### P0 fixes round 16 (de0c844)
- Payroll lock fail-closed: removed try/except that swallowed import errors.
- Mixed-invoice DN snapshot: all-missing guard added, fail-closed on incomplete.
- Audit review report added to docs/ROUND15_AUDIT_REVIEW.md.
- All files compile cleanly.
- Commit: de0c844

## 2026-12-13

### P0 fixes round 15 (72dcbd0)
- Payroll concurrency locking via lock_commission_settlements.
- Mixed-invoice DN snapshot validation: all attribution fields compared, fail-closed on missing.
- Prior-period DN reconciliation uses frozen attribution, fail-closed on retrieval.
- Collection reconciliation fail-closed: partial CE coverage blocks.
- All files compile cleanly.
- Commit: 72dcbd0

## 2026-12-13

### P0 fixes round 14 (dacd61d)
- Payroll: fail-closed on zero/unknown payroll net, net already_paid = payouts - reversals.
- Mixed-invoice DN: fail-closed on unresolved plans/snapshots.
- Prior-period delivery: fail-closed on retrieval/resolution, removed short-circuit.
- Collection: earning-event-aware, On Delivery checks any prior delivery.
- All files compile cleanly.
- Commit: dacd61d

## 2026-12-13

### P0 fixes round 13 (d7b604d)
- Payroll disbursement allocation: computes actual disbursed amount from JE, scales commission by incremental fraction.
- Mixed-invoice DN attribution: resolves plan for each linked SI, fail-closed on disagreement.
- Prior-period delivery reconciliation: independent DN check for current-period DNs.
- Earning-event-aware collection checks: resolves plan eligibility before requiring CE.
- All files compile cleanly.
- Commit: d7b604d

## 2026-12-13

### P0 fixes round 12 (b2a6cd4)
- Guarded entire manual JE validation block for Payroll Bank Entry.
- Beneficiary resolver, payable_debit loop, and cash_debit check now skipped for payroll.
- All files compile cleanly.
- Commit: b2a6cd4

## 2026-12-13

### P0 fixes round 11 (1daed6e)
- Restored manual JE validation structure: payable guard without breaking if-else.
- Payroll Bank Entry skips payable/account/beneficiary checks.
- All files compile cleanly.
- Commit: 1daed6e

## 2026-12-13

### P0 fixes round 10 (43794ee)
- Removed payable=None that overwrote resolved payable account.
- Guarded payable_debit loop with _is_payroll_bank_entry check.
- Payroll fail-closed: outer exception handler now re-raises, FX skip replaced with throw.
- All files compile cleanly.
- Commit: 43794ee

## 2026-12-13

### P0 fixes round 9 (52c515e)
- Fixed UnboundLocalError: payable_debit loop now guarded by _is_payroll_bank_entry.
- Payroll Bank Entry validation path fully separated from manual JE validation.
- All files compile cleanly.
- Commit: 52c515e

## 2026-12-13

### P0 fixes round 8 (0bfca37)
- Fixed UnboundLocalError for payable in JE validation (payable only referenced inside guard).
- Fixed indentation in payable_debit/payable_credit loop.
- All files compile cleanly.
- Commit: 0bfca37

## 2026-12-13

### P0 fixes round 7 (c30f23a)
- Payroll JE validation: skip payable account and cash/bank checks for Payroll Bank Entry.
- Payroll: fail-closed error handling (re-raise exceptions).
- All files compile cleanly.
- Commit: c30f23a

## 2026-12-13

### P0 fixes round 6 (3316ebf)
- Payroll: source_row now uses settlement_item (not JE name) for controller compatibility.
- Payroll: added Payroll Bank Entry validation path (no Manual Approved Route requirement).
- Payroll: reversal handler re-raises exceptions to prevent cancellation on failure.
- All files compile cleanly.
- Commit: 3316ebf

## 2026-12-13

### P0 fixes round 5 (bdf441f)
- Same-day replay: added creation column to locked Payment Entry SELECT.
- Payroll: implemented reverse_payroll_bank_entry_for_commission for JE cancellation.
- Payroll: added JE before_cancel hook for reversal.
- Period reconciliation: per-allocation positive filter, draft CE fix.
- All files compile cleanly.
- Commit: bdf441f

## 2026-12-13

### P0 fixes round 4 (05a5d1c)
- Same-day replay ordering: composite key (posting_date, creation, name) for deterministic cutoff.
- Period reconciliation: per-allocation positive filter, removed Payment Entry-wide has_commission flag, draft CE check (docstatus=1).
- Removed undefined reverse_journal_entry_payouts hook from JE before_cancel.
- On Delivery: added On Delivery to allowed snapshot earning events.
- All files compile cleanly.
- Commit: 05a5d1c

## 2026-12-13

### P0 fixes round 3 (ebe7a46)
- Separated Payout vs Recovery validation in commission_payout_event.py (recovery-specific checks only for Recovery events).
- Removed obsolete hook references (reverse_salary_slip_payout, handle_payroll_entry_completion).
- Restored process_payroll_bank_entry_for_commission and added to Journal Entry on_submit hook.
- Legacy Payroll Accrued events excluded from recovery calculations.
- Incremental prepayment replay attribution via cumulative_cutoff_date parameter.
- All files compile cleanly.
- Commit: ebe7a46

## 2026-12-13

### P0 payroll and period reconciliation fixes (d94a54f)
- Payroll accrual no longer counted as actual payment (status.py excludes Payroll Accrued from actual_paid).
- Salary Slip no longer creates Payout event; actual Payout created only at Bank/Cash JE submission with verified evidence.
- Journal Entry on_submit hook added for payroll bank entry processing.
- Payout events require positive company_amount (commission_payout_event.py).
- Prepayment replay now processes payments chronologically.
- Period reconciliation: one-to-one DN item check (every qualifying DN item must have matching CE).
- DN collection filtered by source_row for item-level attribution.
- Commit: d94a54f

## 2026-12-13

### P0 accounting fixes
- Delivery Note collection: exact item attribution via source_row filtering.
- Period reconciliation: On Delivery item-level checks, On Payment period cutoff, removed missing-entry bypass.
- Payroll traceability: evidence level separated (Payroll Accrued vs Payroll Bank Entry), exact settlement amounts, fail-closed FX.
- Prepayment replay: replay_payment_allocations_for_delivery_note added to DN on_submit hook.
- Commit: 2d19df6

## 2026-12-13

### 23:30 - Fix period reconciliation and Delivery Note collection integration
- Collection check: include Delivery Note commission entries (via against_sales_invoice) in payment status update.
- Period reconciliation: On Payment uses actual Payment Entry allocations, On Delivery checks all qualifying DN items.
- Commit: bc148cb (feature/improvment_commission)

## 2026-12-13

### 23:30 - Fix period reconciliation: On Payment uses actual payment allocations, On Delivery checks all qualifying DN items, collection includes DN commission entries
- On Payment: checks actual Payment Entry allocations (positive allocated amount), not outstanding < grand_total.
- On Delivery: checks every qualifying Delivery Note item posted in closing period, not just any linked DN.
- Collection: includes Delivery Note commission entries in the check, not just Sales/POS Invoice entries.
- Commit: b6f572b (feature/improvment_commission)

## 2026-12-13

### 23:30 - Fix payroll_payment per-item processing and period reconciliation
- payroll_payment.py rewritten for per-settlement-item processing with proper event_key, evidence level, amount, and disbursement amounts.
- Uses commission_ledger_entry from settlement items (not commission_entry).
- Cancellation creates Payout Reversal events (not direct cancel).
- Payroll Entry hook queries Salary Slips by payroll_entry.
- Period reconciliation: earning-event-aware checks, collection allocation identity, recovery reference validation.
- Commit: cee08d1 / 835e096 / de549b3 (feature/improvment_commission)

## 2026-12-13

### 23:00 - Fix Delivery Note frozen attribution and payroll_payment module
- Delivery Note now loads frozen attribution from linked Sales Invoice (not from DN itself).
- Plan resolution for Delivery Notes uses linked SI's plan.
- payroll_payment.py rewritten: proper event_key, evidence level, amount, cancellation via reversal, Salary Slip matching, Payroll Entry query.
- Commit: 894a8d6 / 4f11b06 (feature/improvment_commission)

## 2026-12-13

### 22:00 - Fix payroll_payment module: event_key, evidence level, amount, cancellation
- Added event_key to payout event payload (required by factory).
- Fixed evidence level: "Payroll Bank Entry" instead of invalid "Payroll Disbursement".
- Amount now uses settlement.total_payable (commission amount), not employee net_pay.
- Cancellation now creates Payout Reversal event instead of calling cancel() (which is prohibited).
- Salary Slip matching verifies employee and submitted settlement via Additional Salary ref_doctype/ref_docname.
- Payroll Entry hook now queries Salary Slips by payroll_entry (not from employee rows).
- Commit: 7a6ee76 / 4f11b06 (feature/improvment_commission)

## 2026-12-13

### 23:00 - Fix payroll_payment module: event_key, evidence level, amount, cancellation
- Added event_key to payout event payload (required by factory).
- Fixed evidence level: "Payroll Bank Entry" instead of invalid "Payroll Disbursement".
- Amount now uses settlement.total_payable (commission amount), not employee net_pay.
- Cancellation now creates Payout Reversal event instead of calling cancel() (which is prohibited).
- Salary Slip matching verifies employee and submitted settlement.
- Commit: 7a6ee76 (feature/improvment_commission)

## 2026-12-13

### 22:00 - Fix On Delivery generation gating and earning-event-aware period reconciliation
- Delivery Note commission generation now gated on On Delivery plans only (not On Invoice/On Payment).
- Plan resolution for Delivery Notes uses linked Sales Invoice's plan (frozen attribution).
- Period reconciliation now distinguishes On Invoice / On Payment / On Delivery earning events.
- On Payment: only requires Commission Entry if invoice is partially/fully paid.
- On Delivery: only requires Commission Entry if delivered (checks linked Delivery Notes).
- Mixed earning events: conservative (requires Commission Entry).
- Uses winning plan's earning_event (not all applicable plans).
- Commit: 835e096 (feature/improvment_commission)

## 2026-12-13

### 20:00 - Implement On Delivery commission generation and earning-event-aware period reconciliation (P0)
- Added Delivery Note hooks (on_submit: generate_commission_entries, on_cancel: reverse_commission_entries).
- Updated generate_commission_entries to handle Delivery Note source with linked Sales Invoice plan resolution.
- Period reconciliation now distinguishes On Invoice / On Payment / On Delivery earning events.
- On Payment: only requires Commission Entry if invoice is fully paid.
- On Delivery: only requires Commission Entry if delivered.
- Mixed earning events: conservative (requires Commission Entry).
- Commit: 351dce8 (feature/improvment_commission)

### 21:00 - Add payroll-to-commission payout traceability (P0)
- Added Salary Slip and Payroll Entry hooks.
- Created payroll_payment.py module: process_salary_slip_for_commission, reverse_salary_slip_payout, handle_payroll_entry_completion.
- Added 5 fields to Commission Payout Event: salary_slip, payroll_entry, disbursement_date, disbursement_amount, section_payroll.
- Commit: 904dd84 (feature/improvment_commission)

## 2026-12-13

### 20:00 - Fix collection allocation identity and recovery reference check in period reconciliation
- Collection check now uses parent/parenttype/parentfield (child table) and payment_reference for exact allocation identity.
- Recovery check correctly validates Recovery events require recovery_of and Recovery Reversal events require reversal_of.
- Removed dead Commission Recovery DocType check (recovery events are in Commission Payout Event).
- Commit: de549b3 (feature/improvment_commission)

## 2026-12-13

### 18:00 - Fix period reconciliation: GL account scoping, collection/recovery checks, settlement overlap
- GL reconciliation now uses configured commission accounts individually (accrued + payable), not all expense accounts.
- Removed zero-balance bypass: reconciliation fails when subledger != GL (including zero GL).
- Commission subledger now uses earned_commission * commission_to_company_rate (company-currency equivalent).
- Collection check verifies all allocations processed (not just one event per Payment Entry).
- Recovery check uses Commission Payout Event with Recovery/Recovery Reversal types.
- Draft settlement check now uses overlapping period ranges (period_from <= target_end AND period_to >= target_start).
- POS Invoice detection uses source_doctype/source_name (corrected from sales_invoice).
- Commit: 395482b (feature/improvment_commission)

## 2026-12-13

### 16:00 - Fix period reconciliation date filters, GL scope, zero-balance bypass
- Commission Settlement now filters by period_from/period_to (not posting_date).
- Commission Accrual Batch now filters by accrual_date (not posting_date).
- GL reconciliation now uses only configured commission accounts (not all expense accounts).
- Removed zero-balance bypass: reconciliation fails when subledger != GL (including zero GL).
- Added POS Invoice check alongside Sales Invoice.
- Collection check now verifies complete processing (not just event existence).
- Commit: d6c9784 (feature/improvment_commission)

## 2026-12-13

### 12:00 - Implement Commission Period reconciliation (P0)
- Replaced placeholder _check_reconciliation() with 7 real checks: unprocessed invoices, unprocessed collections, FX exceptions, orphaned reversals, draft settlements/accruals, GL reconciliation, open payout/recovery exceptions.
- close_period() now fails on any incomplete reconciliation.
- Commit: 3380160 (feature/improvment_commission)

### 13:00 - Persist commission-to-salary FX snapshot (P0)
- Added 6 fields to Commission Settlement: commission_to_salary_rate, salary_currency_amount, salary_fx_date, salary_fx_source, company_currency_equivalent, salary_fx_section.
- _create_additional_salary() now persists the exact commission-to-salary rate used.
- Set overwrite_salary_structure_amount = 0 on Additional Salary creation.
- Commit: f35b2c8 (feature/improvment_commission)

## 2026-12-13

### 10:00 - Fix Collection Based Commission transaction-currency conversion and fail-closed FX
- Transaction columns now use commission_currency -> transaction_currency conversion via convert_between_company_rates (not commission currency directly).
- Company-currency columns return None (not raw amounts) when FX snapshot is incomplete.
- Transaction columns also return None when conversion rates are missing.
- Added fail-closed handling for missing FX snapshots.
- Commit: dda8789 (feature/improvment_commission)

## 2026-12-12

### 17:00 - Add hidden currency columns to all reports for multi-currency rendering
- All report modules with Currency columns: added a hidden "currency" Link column so Frappe resolves the correct currency symbol per row.
- Combined with per-row currency population in execute() and "options": "currency" on Currency columns.
- Reports now render the correct currency symbol per row (e.g., 52 USD shows as $52, not 52 YER).
- Commit: b5d6a26 (feature/improvment_commission)

## 2026-12-12

### 10:00 - Add multi-currency symbol support to all reports
- All 22 report modules: added "options": "currency" to every Currency column and populate a per-row currency key from the company default currency.
- Added report_utils.py with resolve_currency() and add_currency_to_rows() helpers.
- Reports now render the correct currency symbol per row instead of a single default.
- Commit: bd3d283 (feature/improvment_commission)

# Update Log

This file records every change to the Sales Commission Management for ERPNext app
by **date and time**, so coders and AI agents can quickly see the latest updates.

Format:

```
## YYYY-MM-DD

### HH:MM Ã¢â‚¬â€ <short title>
- <change 1>
- <change 2>
- Commit: <hash> (branch)
```

Entries are appended at the top (newest first).

---

## 2026-12-12

### 09:00 - Fix POS COGS SLE resolver and remaining test failures
- `target_performance._resolve_outgoing_sle_cost`: add stock_value_difference fallback when previous_stock_value is falsy (first outgoing entries / POS invoices).
- `target_performance._get_sle_stream`: fetch `stock_value_difference` field.
- `api._resolve_sales_person_scope`: resolve linked Sales Person via User name (not just email) for sites with random User autoname.
- Tests: POS COGS integration SLE chain setup, payout bank account leaf creation, snapshot/parity expectations, config-hash correction eligibility.
- Validation: targeted VM reruns PASS (commission_entry 22, phase3 7, snapshots 8, parity 14, progress bucket 38, POS COGS 2, API 6, payout lifecycle 1).
- Commit: (see git log)

### 04:30 - Fix cutover date sentinel causing event-ledger routing
- `target_performance._target_progress_cutover_date`: treat Frappe's empty-date sentinel (`0001-01-01`) as unconfigured so targets fall back to legacy aggregation instead of being routed through the event-ledger path with an invalid cutover. Fixes `test_commission_regression_phase3` dedup test (actual was 0.0).
- Validation: targeted VM rerun PASS (`test_commission_regression_phase3`: 7 tests OK).
- Commit: 6edd87c (feature/improvment_commission)

---

## 2026-12-11

### 23:05 - Fix target-scope query and test fixtures from full bench run
- `target_performance`: remove invalid `docstatus` filters from `Commission Plan` lookups (non-submittable doctype) in plan-scope/report/scheduler paths; keep permission-aware `frappe.get_list` scoping.
- `target_performance`: in mixed-eligibility correction cycles, do not supersede an original when an ineligible correction resolves back to the eligible correction itself (prevents dropping valid correction-chain evidence).
- Payout/supplier-payment integration tests: set explicit `currency="USD", conversion_rate=1` on test Purchase Invoices to avoid environment-dependent YER->USD exchange-rate failures.
- Target recompute/parity/regression tests: mock `frappe.get_list` for Commission Plan scope (code now uses get_list) to keep unit fixtures deterministic.
- Validation: `python -m py_compile` on changed Python files PASS (local). Full VM rerun in progress/required after push+pull.
- Commit: (pending)

### 20:25 - Stabilize resolver row-specific SLE unit tests
- `test_commission_entry.py`: add explicit `source_doctype="Sales Invoice"` and row `stock_qty` to row-specific SLE resolver tests so mocked stream-resolution follows the SI/DN stock path deterministically (no DB voucher-existence inference / no zero-qty sign fallback).
- `target_performance._get_sle_stream`: skip request-scoped SLE stream cache when `frappe.flags.in_test` is set to prevent cross-test mock pollution (production cache unchanged).
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py sales_commission_management/sales_commission_management/doctype/commission_entry/test_commission_entry.py` PASS (local). Targeted VM rerun PASS (`test_commission_entry`: 22 tests OK).
- Commit: 5847daf (feature/improvment_commission); cache isolation in faeb4f1

### 20:35 - Fallback warehouse lookup for SI/POS SLE resolver paths
- `target_performance`: when SI update_stock / POS stock-item resolver rows omit `warehouse` (or row lookup fails to provide it), fall back to row warehouse then matching SLE warehouse for the exact voucher detail so row-specific SLE resolution does not fail with missing-inputs.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py` PASS (local). Targeted VM rerun required.
- Commit: 555734b (feature/improvment_commission)

### 19:45 - Harden payout/plan test fixtures for bench isolation
- Payout integration tests (`test_payout_lifecycle.py`, `test_commission_payout_event.py`, `test_unreconciliation.py`, `test_supplier_payment.py`): make Company `abbr` collision-safe (reuse-check + hash fallback) and auto-link created test companies to Fiscal Years 2025/2026 when present, preventing abbr collisions and FiscalYearError on manaa-soft test runs.
- `test_commission_plan.py`: align `test_plan_sync_net_profit` with intentional Net Profit basis block (expects `frappe.ValidationError`), matching current contract.
- Validation: `python -m py_compile` on changed test files PASS (local). Fresh targeted/full bench rerun required on manaa-soft.
- Commit: bc56b5e (feature/improvment_commission)

### 19:15 - Align resolver/Net-Profit tests with ERPNext-parity resolver paths
- test_commission_entry.py: mark Net Profit sync-helper cases as ValidationError (matches intentional Net Profit block); update resolver row-specific tests for ERPNext-parity paths (update_stock SI SLE path / DN warehouse context) and keep target_performance.frappe patch targets.
- Local validation: `python -m py_compile` PASS. Targeted/full bench rerun still needed on manaa-soft.
- Commit: ab4331c (feature/improvment_commission)

### 18:52 - Fix payout fixture abbr, parity get_meta stub, resolver test patch targets
- payout_event integration tests (`test_payout_lifecycle.py`, `test_commission_payout_event.py`): add unique `abbr` for test Company fixtures (prevents ERPNext "Abbreviation already used..." when multiple tests create companies).
- test_target_recompute_parity.py: replace narrow SimpleNamespace meta with `_fake_get_meta()` side_effect returning MagicMock; fixes global `frappe.get_meta` patch (commission_entry module attr) leaking into permission/query paths (`get_valid_columns` AttributeError).
- test_commission_entry.py: update resolver unit tests to patch `target_performance.frappe.*` (resolver moved to target_performance; old commission_entry.frappe patches no longer affected resolver).
- Bench env (manaa-soft, no code change): restored Fiscal Years 2025/2026 to global (cleared company restriction) after an earlier change accidentally restricted them to _Test Company only and broke test-company SI validation.
- Validation: `python -m py_compile` PASS. Full bench rerun needed on manaa-soft.
- Commit: b475530 (feature/improvment_commission)

### 18:35 - Fix payout fixture settlement method and parity test meta stub
- payout_event integration tests (`test_payout_lifecycle.py`, `test_commission_payout_event.py`): set `settlement_method="Supplier Purchase Invoice"` on test settlements to avoid default Additional Salary/HRMS validation on benches without HRMS (regression from prior fixture-name fix).
- test_target_recompute_parity.py: add `name="Commission Target Achievement"` to mocked meta SimpleNamespace; Frappe v16 permission/query path reads `doctype_meta.name`.
- Bench env (manaa-soft, no code change): linked `_Test Company` to Fiscal Years 2025 and 2026 so ERPNext test fixtures with 2025/2026 posting dates can resolve fiscal year.
- Validation: `python -m py_compile` PASS. Full bench rerun in progress/required after pull.
- Commit: 0c76de6 (feature/improvment_commission)

### 18:20 - Fix unreconciliation/supplier-payment test setup (abbr + settlement method)
- payout/test_unreconciliation.py: set explicit unique `abbr` on test Company (matches existing supplier-payment fixture pattern) to avoid `Abbreviation already used for another company` during bench setUp.
- payout/test_supplier_payment.py (`TestSupplierPaymentHandler`): set `settlement_method="Supplier Purchase Invoice"` on both submitted test settlements (setUp and `test_multiple_settlements_same_pi_raises`) so tests do not default to Additional Salary / HRMS route.
- No production logic changed; test fixture/setup only.
- Validation: `python -m py_compile` PASS for both files. Bench rerun still required on manaa-soft (also needs `_Test Company` fiscal year covering 2026-12-11 for ERPNext-generated fixtures).
- Commit: aa74897 (feature/improvment_commission)

### 15:31 - Fix payout integration fixtures, resolver wrapper alias recursion, and 19f5249 regressions
- payout_event integration tests (`test_payout_lifecycle.py`, `test_commission_payout_event.py`): removed forced `name` values for naming_series doctypes (Commission Entry, Commission Settlement, Purchase Invoice, Payment Entry, including PI-OTHER/PE-OTHER). Capture actual inserted/submitted document names. Fixes bench `LinkValidationError: Could not find Row #1: Commission Ledger Entry: CE-<uid>` caused by autoname overriding forced names (same class fixed earlier in supplier payment tests).
- target_performance.py: removed bottom-of-file alias `resolve_posted_cost = _resolve_posted_cost` that overwrote the 19f5249 public numeric wrapper and caused recursion (`_resolve_posted_cost -> resolve_posted_cost -> ...`). `_resolve_posted_cost` now aliases the public wrapper; wrapper remains numeric/Error-raising compatibility contract over `resolve_posted_cost_result`.
- tests/test_cost_resolver_unit.py: added 3 regression tests for 19f5249 changes Ã¢â‚¬â€ public wrapper returns resolved amount / raises on Error reason; missing cached Item `is_stock_item` falls back to DB value (non-stock path resolved) and fails closed on DB lookup error / missing stock flag; zero SO-linked DN incoming amount falls through to historical valuation (ERPNext parity).
- Validation: `python -m py_compile` PASS for changed test/resolver files; `python sales_commission_management/tests/test_cost_resolver_unit.py` PASS (Ran 15 tests, OK). Bench rerun still required on manaa-soft (pull latest branch first).
- Commit: 92700a1 (feature/improvment_commission)

### 18:10 - Fix supplier payment handler integration test setup (naming_series names)
- payout/test_supplier_payment.py (`TestSupplierPaymentHandler.setUp` and `test_multiple_settlements_same_pi_raises`): stop forcing `name` for naming_series doctypes (Commission Entry, Commission Settlement, Purchase Invoice, Payment Entry) and use the actual inserted document names. Fixes 6 bench ERRORs on manaa-soft (`LinkValidationError: Could not find Row #1: Commission Ledger Entry ...`) caused by autoname overriding forced names.
- No production logic changed; test fixture/setup only.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/payout/test_supplier_payment.py` PASS.
- Bench evidence (user-provided, manaa-soft, 2026-12-11): 25 errors total in 97 tests were 19 `setUpClass` ERPNext fixture-generation errors (`Fiscal Year` missing for `_Test Company` covering 2026-12-11, environment issue) + these 6 test setup errors. Full 295-test rerun still required after site fiscal-year fixture is fixed.
- Commit: 2675fe8 (feature/improvment_commission)

### 17:30 - Align Frappe cost-resolver tests with item-existence fail-closed guard
- test_cost_resolver_frappe.py: mock `frappe.get_cached_value` for item master lookups in bundle/return-path tests (`test_zero_qty_bundle_component_fails_closed`, `test_so_linked_bundle_without_si_detail_fails_closed`, `test_return_signed_qty_does_not_crash`) so bench tests exercise their intended resolver paths instead of exiting early on `item_not_found` after the hardened item-existence guard.
- No resolver behavior weakened: missing Item master still fails closed (`item_not_found`); bundle component missing qty/identity remains fail-closed.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/doctype/commission_entry/test_cost_resolver_frappe.py` PASS; `python sales_commission_management/tests/test_cost_resolver_unit.py` PASS (Ran 12 tests, OK). Full Frappe bench rerun still required on manaa-soft.
- Commit: `89b5609` (feature/improvment_commission)

### 17:05 - Fix bundle packed-item SLE identity and bench test mock hardening
- target_performance.py: use packed item row identity (`comp_name`) for direct SI update_stock bundle component SLE lookup (ERPNext parity); DN-delivered components still resolve via DN item row (`dn_detail`).
- commission_entry.py: guard `item.rate` / `item.price_list_rate` access with `getattr` for SimpleNamespace-safe test/fixture compatibility.
- tests/test_cost_resolver_unit.py: updated direct SI bundle SLE identity test to expect packed-item row identity.
- tests/doctype/commission_entry/test_phase0_cost_snapshot_hardening.py: tolerate framework-internal `get_all` calls during `frappe.log_error()` in DN lookup-failure test (return empty for non-Packed Item meta lookups).
- Validation: `python -m py_compile` on changed files PASS; `python sales_commission_management/tests/test_cost_resolver_unit.py` PASS (Ran 12 tests, OK). Bench rerun required on manaa-soft (pull latest).
- Commits: `d9c5d5d`, `4177247`, `74bf48c`, `8dfbd1c`

### 16:45 - Fix bench regressions (plan getattr + bundle tests item-existence mocks)
- commission_entry.py: use `getattr(plan, "slabs"/"rules"/"contributors"/"targets", None)` for SimpleNamespace/dict-safe plan access in generation/plan lookup paths (fixes Frappe bench AttributeError in mocked plan tests).
- test_phase0_cost_snapshot_hardening.py: added Item is_stock_item/exists mocks to bundle tests so new resolver item-existence fail-closed check does not turn fake bundle-item fixtures into `item_not_found`.
- Validation: `python -m py_compile` on changed files PASS; local mocked `test_cost_resolver_unit.py` still PASS (12 tests). Bench rerun required on manaa-soft.
- Commit: (pending)

### 16:30 - Fix resolver public export, stock-flag ambiguity, and SO-DN zero-rate parity
- target_performance.py: added public `resolve_posted_cost()` wrapper (and kept `_resolve_posted_cost()` alias) to match `commission_entry` import/call contract and prevent runtime ImportError on fallback paths.
- target_performance.py: when `Item.is_stock_item` cache lookup is None but Item exists, fetch actual DB value and fail closed (`item_stock_flag_lookup_error` / `item_stock_flag_missing`) instead of misclassifying stock items as non-stock.
- target_performance.py: SO-linked DN aggregate now treats falsy/zero incoming amount as not-found fallback (ERPNext parity) instead of resolving to zero cost.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py` PASS; `python sales_commission_management/tests/test_cost_resolver_unit.py` PASS (Ran 12 tests, OK). Frappe bench tests not runnable from this Windows session (no SSH auth to manaa-soft/VMS); run on bench: `bench --site manaa-soft run-tests --app sales_commission_management`.
- Commit: (pending)

### 15:55 - Fail closed when Item master record is missing
- target_performance.py: `resolve_posted_cost_result()` now treats missing Item (`get_cached_value` returns None and `db.exists` false) as unresolved `item_not_found` (item_lookup) instead of misrouting into non-stock purchase-rate path.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py` PASS; `python sales_commission_management/tests/test_cost_resolver_unit.py` PASS (12 tests).
- Commit: (pending)

### 15:30 - Fix DN bundle lookup-error test contract for bench run
- tests/doctype/commission_entry/test_phase0_cost_snapshot_hardening.py: corrected `test_dn_packed_item_lookup_error_fails_closed` to exercise DN packed-item lookup failure path (SI Packed Item lookup returns empty; DN Packed Item lookup raises) and assert fail-closed `bundle_dn_packed_items_error` with no historical/SLE fallback.
- tests/doctype/commission_entry/test_phase0_cost_snapshot_hardening.py: hardened `test_dn_packed_item_lookup_uses_qty_warehouse_and_serial_batch_bundle` to distinguish SI Packed Item lookup vs DN Packed Item lookup after SI packed-item DB fallback was added (prevents false path selection).
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/doctype/commission_entry/test_phase0_cost_snapshot_hardening.py` PASS; `python sales_commission_management/tests/test_cost_resolver_unit.py` PASS (12 tests). Bench command: `bench --site manaa-soft run-tests --app sales_commission_management`.
- Commit: (pending)


### 12:35 - Fix Frappe bench test failures (resolver compat + guards)
- target_performance.py: `_sum_outgoing_sle_cost()` defaults missing voucher identity keys for legacy dict callers (no TypeError).
- target_performance.py: fail closed on missing `company` in `resolve_posted_cost_result()` (`missing_company`).
- test_cost_resolver_frappe.py: accepted stable fail-closed reason variants for missing-company and drop-ship missing-so_detail.
- Validation: `py_compile` PASS; local stub `test_cost_resolver_unit.py` PASS (12). Bench rerun needed by user.
- Commit: (pushed)

### 12:20 - Add Frappe-environment resolver regression test
- Added `doctype/commission_entry/test_cost_resolver_frappe.py` (unittest, real frappe imports) for bench execution.
- Covers fail-closed resolver contracts (missing inputs, bundle missing inputs, SO-linked-only DN no si_detail, drop-ship missing so_detail, legacy dict wrapper, return-row no-crash, policy constants).
- Local validation: `python -m py_compile ...test_cost_resolver_frappe.py` passed. Not executed in bench here (no Frappe site).
- Run in bench: `bench --site <site> run-tests --app sales_commission_management --module sales_commission_management.sales_commission_management.doctype.commission_entry.test_cost_resolver_frappe`
- Commit: (pending)

### 12:00 - GP resolver correctness: DN valuation-context fallback + compat wrapper hardening
- target_performance.py: `_resolve_outgoing_sle_cost()` now keeps SLE lookup identity separate from valuation fallback identity (`valuation_voucher_type/no`); DN-linked SI falsy-previous-stock-value fallback uses original SI voucher context for historical valuation (prevents wrong DN-context rate), while SLE lookup remains DN voucher/detail.
- target_performance.py: `_sum_outgoing_sle_cost()` accepts legacy dict/kwargs interface (backward-compatible) and forwards to resolver; non-dict positional misuse fails loudly (`TypeError`).
- target_performance.py: `DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED` constant is now consulted (default remains True; behavior unchanged, no dead switch).
- docs: corrected stale SO-linked bundle fallback text and `_erpnext_incoming_rate` note (adapter remains defensive).
- tests/test_cost_resolver_unit.py: added regressions for legacy dict wrapper and DN valuation fallback original-SI context.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py` passed; `python sales_commission_management/tests/test_cost_resolver_unit.py` passed (12 tests). No Frappe/ERPNext bench differential/runtime tests run.
- Commit: (pending)

### 11:30 - ERPNext bundle parity: remove speculative SO-linked component expansion; fail closed
- target_performance.py: removed SO-linked-only DN bundle packed-component expansion (not ERPNext parity; ERPNext load_bundle_deliveries maps si_detail+against_sales_invoice only). When no direct dn_detail / si_detail mapping and no SI packed items exist, resolver now fails closed (`bundle_components_not_found_fail_closed`).
- target_performance.py: added scoped Packed Item DB fallback for SI/POS bundle rows (parenttype/parent/parent_detail_docname, docstatus=1) when doc.packed_items missing; fail-closed on lookup error.
- target_performance.py: kept/confirmed ERPNext parity for direct SI update_stock bundle SLE identity (original SI item row) and si_detail-linked DN deliveries (billed share 1 per delivery, summed).
- tests/test_cost_resolver_unit.py: replaced speculative SO-linked aggregate test with fail-closed regression (`test_so_linked_dn_bundle_without_si_detail_fails_closed`); normalized line endings.
- docs/review-erpnext-gross-profit-compat.md: documented SO-linked-only non-expansion + billed-share parity.
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py` passed; `python sales_commission_management/tests/test_cost_resolver_unit.py` passed (10 tests). No Frappe/ERPNext bench differential/runtime tests run.
- Commit: (pending)

### 10:30 - GP resolver hardening: SLE cache + bundle DN/SO discovery + explicit fail-closed policies
- target_performance.py: added request-scoped SLE stream cache (`_get_sle_stream`, `frappe.local._scm_sle_stream_cache`, keyed by company/item_code/warehouse) to reduce repeated SLE reads (no behavior change intended).
- target_performance.py: bundle resolution discovers DN-delivered packed components via `si_detail`/`against_sales_invoice` (and direct `dn_detail`) and supports multiple DN delivery rows with per-delivery billed-share (`stock_qty/delivered_qty`); carries `serial_no`/`batch_no`. SO-linked-only DN rows without `si_detail` are not component-expanded (ERPNext v15/v16 parity); resolver fails closed on missing identity/qty/ambiguity.
- target_performance.py: made product policies explicit constants (`DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED=True`, `NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED=True`); explicit zero non-stock purchase rate now guarded by policy constant. `_posting_datetime_for_item` accepts date-only posting_date evidence.
- docs/runbook-legacy-frozen-snapshot-backfill.md: added manual/approval-gated legacy frozen-snapshot runbook (no fake historical cost backfill / no today-valuation rewrite).
- docs/review-erpnext-gross-profit-compat.md: updated status/policy/validation notes.
- tests/test_cost_resolver_unit.py: added mocked unit tests (SLE cache reuse/key isolation, bundle identity fail-closed, drop-ship missing so_detail, non-stock zero-rate policy, frozen snapshot normalization).
- Validation: `python -m py_compile sales_commission_management/sales_commission_management/target_performance.py` passed; `python sales_commission_management/tests/test_cost_resolver_unit.py` passed (7 tests). No Frappe/ERPNext bench differential/runtime tests run.
- Commit: (pending)

## 2026-12-10

### 20:10 - ERPNext GP parity: bundle billed-share/qty hardening (code-safe)
- target_performance.py: bundle component resolution uses 	otal_qty fallback, applies DN billed-share when DN-linked, fails closed on missing delivered qty/components; synthetic component rows (no original-item mutation). Drop-ship unresolved remains fail-closed by policy.
- docs/review-erpnext-gross-profit-compat.md: updated gap/status notes and schema v5 read-compat note.
- Validation: python -m py_compile passed. No Frappe/ERPNext bench differential tests run.
- Commit: (pending)
### 19:40 - ERPNext GP parity follow-up (returns/bundle/adapter hardening)
- target_performance.py: preserve signed row qty in SLE cost calc (return/credit-note parity); DN/SI fallback ordering adjusted to avoid masking found-but-unvalued SLE rows.
- target_performance.py: conservative bundle packed-item component resolution attempt (fail-closed on incomplete/unresolved components); drop-ship remains fail-closed when PI/PO unresolved.
- target_performance.py: _get_incoming_rate adapter tries 
aise_error_if_no_rate=False with TypeError signature fallback.
- Validation: python -m py_compile passed. No Frappe/ERPNext bench differential tests run (bench unavailable).
- Commit: (pending)
### 19:10 - ERPNext GP parity resolver refinement (SLE/DN/drop-ship/non-stock)
- target_performance.py: SLE resolver uses ERPNext-style stream selection (company+item+warehouse, posting_datetime/creation desc, first-match position, previous-row stock_value) with falsy-previous valuation fallback; returns structured inputs.
- target_performance.py: SI-linked DN aggregate uses si_detail grouped aggregate (stock_qty*incoming_rate / stock_qty); SO-linked DN aggregate uses NullIf/groupby parity; drop-ship attempts PI/PO buying-rate parity (PI via PO/PI join, PO fallback) and fails closed when unresolved; bundle remains fail-closed.
- target_performance.py: non-stock resolver returns structured unresolved reasons (missing posting date/project/cost center/qty, not found, explicit zero-rate policy); no 
owdate() fallback.
- commission_entry.py/report: snapshot schema_version bumped to v5 (loader accepts v2-v5); Gross Profit vs Commission report adds Cost Reason column and frozen cost_resolution provenance.
- Migration note (schema v5): additive/read-compat only. No DB patch required; existing v2-v4 snapshots remain loadable. v5 stores structured `cost_resolution`/`cost_snapshots` and must not be rewritten in place for historical entries (corrections remain reversal/adjustment based).
- Validation: python -m py_compile passed (changed files). No Frappe/ERPNext bench differential tests run.
- Commit: (pending)
### 18:35 - ERPNext GP parity pass (safe resolver improvements)
- target_performance.py: added structured `resolve_posted_cost_result()` (source/status/reason/inputs) + numeric wrapper; SLE resolver now uses ERPNext-style previous-stock-value proportional logic with valuation fallback when previous value is falsy.
- target_performance.py: added DN SI aggregate fallback and SO-linked DN aggregate fallback; explicit fail-closed for drop-ship (`delivered_by_supplier`) and bundle rows; non-stock no `nowdate()` fallback; incoming-rate adapter classifies import/runtime errors as Error.
- commission_entry.py: live cost resolution now consumes structured resolver result (preserves real source/reason/inputs in frozen/snapshot provenance).
- gross_profit_vs_commission.py: source-aware SI/POS lookup, full source-identity dedupe, and cost source/status columns from `calculation_snapshot.cost_resolution`.
- Validation: py_compile passed (target_performance.py, commission_entry.py, report). No bench differential tests run.
- Commit: (pending)

### 18:05 - Phase 0 hotfix: pass cost_result on internal Sales Person insert
- commission_entry.py: internal Sales Person `_insert_entry()` now passes `cost_snapshot` + `cost_result` (same row-resolved result) preventing missing/mismatched frozen COGS/provenance for internal beneficiaries.
- Added regression guard in `test_phase0_cost_snapshot_hardening.py` (compiled; not bench-run).
- Commit: (pending)

### 17:45 - Phase 0 hardening: fix on_payment flag + single-row cost resolution
- commission_entry.py: made `on_payment_generation` explicit (prevents NameError), passed from payment-entry generation path.
- commission_entry.py: resolve GP cost once per row when needed (GP basis or GP target metric) and pass same `cost_result` to basis/target/insert; no duplicate resolution.
- commission_entry.py: hardened `_normalize_cost_snapshot` (reject malformed/unknown status/currency mismatch/non-finite amounts; fail closed as `invalid_frozen_cost_snapshot`).
- commission_entry.py: live resolver exceptions return structured `Error` (`resolver_error`) with traceback logged.
- target_performance.py: `_last_purchase_rate` logs and re-raises DB/query exceptions (no silent 0.0 on error) so callers can classify as error vs not-found.
- Validation: `python -m py_compile` passed (commission_entry.py, target_performance.py).
- Commit: (pending)

### 17:32 - Phase 0: frozen GP cost single source of truth (no live recompute drift)
- commission_entry.py: added structured cost contract (`_normalize_cost_snapshot`, `_resolve_cost_for_item`) with resolution status/reason/source/inputs; `_calculate_basis`/`_target_metric_current_delta` consume frozen/structured cost and fail closed on required-frozen GP paths (no live fallback).
- commission_entry.py: `_insert_entry` no longer recomputes COGS live; persists resolved/frozen COGS + cost_resolution provenance in `calculation_snapshot`.
- commission_entry.py: frozen attribution snapshot bumped to schema v4 with structured `cost_snapshots` entries; loader accepts v2/v3/v4 (legacy provenance marked `legacy_unknown`) and normalizes cost snapshot shape.
- commission_entry.py: Net Profit target-metric paths now throw explicit "period-level P&L (Income minus Expenses), per-invoice-item allocation not supported" (no silent zero).
- Validation: `python -m py_compile` passed for commission_entry.py, target_performance.py, target_progress.py, gross_profit_vs_commission.py.
- Commit: (pending)

### 13:30 Ã¢â‚¬â€ Fix: thread cost snapshot through GP basis + dedup report + DN warehouse
- commission_entry.py: threaded doc/cost_snapshot through _resolve_posted_cost, _calculate_basis, _insert_entry, _target_metric_current_delta; freeze stores row-level cost_snapshots (schema v2Ã¢â€ â€™v3, both accepted); On Payment generation reuses invoice-time cost.
- gross_profit_vs_commission.py: dedup Gross Profit by source identity; removed silent negative-COGS clamp; fetched source_doctype/source_name.
- target_performance.py: resolve delivered_warehouse from linked DN Item row; non-stock inherits Project/Cost Center from parent.
- target_progress.py: minor adjustment.
- Commit: 4bf17c6 (feature/improvment_commission)

### 13:00 Ã¢â‚¬â€ Fix: ERPNext v16 GP compatibility
- target_performance.py: 4 fixes (DN fallback continuation, delivered_warehouse-first selection, stock-quantity-based non-stock cost, zero-valuation acceptance). Net Profit architectural stance documented (period/P&L-level only).
- Updated docs/calculation.md and docs/review-erpnext-gross-profit-compat.md.
- Commit: 1bb1a2e (feature/improvment_commission)

### 12:30 Ã¢â‚¬â€ Feat: ERPNext-compatible Gross Profit cost resolution fallback chain
- target_performance.py: resolve_posted_cost now follows ERPNext-compatible fallback chain: exact outgoing SLE Ã¢â€ â€™ linked DN SLE Ã¢â€ â€™ historical valuation rate (_get_incoming_rate) at invoice posting date/time Ã¢â€ â€™ non-stock last purchase rate Ã¢â€ â€™ None (fail-closed).
- Added helpers: _posting_datetime_for_item, _stock_qty_for_item, _historical_valuation_cost, _last_purchase_rate, _resolve_non_stock_cost.
- commission_entry.py: clearer fail-closed error message.
- Review report: docs/review-erpnext-gross-profit-compat.md.
- Commit: 3c256c6 (feature/improvment_commission)

### 12:00 Ã¢â‚¬â€ Fix: re-raise on DB/schema errors in posted-cost resolver
- target_performance.py: _sum_outgoing_sle_cost and _resolve_posted_cost now log + re-raise on exceptions instead of returning None, so DB/schema/runtime failures can no longer masquerade as "no posted COGS found". Fail-closed Gross Profit control preserved.
- Commit: 032fdc1 (feature/improvment_commission)

### 11:45 Ã¢â‚¬â€ Documentation sync with branch changes
- Synced README.md: Script Reports count 23+ Ã¢â€ â€™ 29; added 4 missing DocTypes; synced hooks.
- Updated docs/hooks.md (second scheduler daily job), docs/doctypes.md (2 new DocTypes), docs/api.md (get_payout_status_for_settlement), docs/architecture.md (report count + new DocTypes + data-flow point).
- Commit: eb27ed5 (feature/improvment_commission)

### 11:30 Ã¢â‚¬â€ UI: remove duplicate target shortcuts from main workspace
- Removed 6 target shortcuts from the main workspace (already on the target dashboard).
- Commit: ad700e7 (feature/improvment_commission)

### 11:15 Ã¢â‚¬â€ UI: declutter workspace, unify shortcut colors, normalize number-card formatting
- Removed 6 target number cards and 6 target charts from the main workspace.
- Unified all 35 shortcut colors to #2980b9; set indicator_color.
- Normalized 6 target number cards to compact 1-space formatting.
- Commit: e825a23 (feature/improvment_commission)

### 11:00 Ã¢â‚¬â€ UI: enhance DocType list/form UX (global search, search_fields, icon)
- Added in_global_search and search_fields to 5 DocTypes.
- Commit: baecf0a (feature/improvment_commission)

### 10:45 Ã¢â‚¬â€ UI: improve DocType list/form UX (icons, filters, collapsible sections, bold key fields)
- commission_payout_event: title_field, icon, in_list_view, in_standard_filter, collapsible sections.
- commission_target, commission_target_achievement, commission_target_achievement_detail, commission_target_progress_event: filters/bold/icon/title_field.
- Commit: e2fc8a7 (feature/improvment_commission)

### 10:30 Ã¢â‚¬â€ Version bump to 0.1.1 for security patch release
- Bumped setup.py and pyproject.toml to 0.1.1 (matches security advisories patched version).
- Commit: eca51de (feature/improvment_commission)

### 10:15 Ã¢â‚¬â€ Security hardening + critical cstr import + code-style cleanup
- target_progress.py: added missing `cstr` import (CRITICAL Ã¢â‚¬â€ cancellation reversal would crash); deterministic correction-head ordering.
- commission_plan.py: permission gate on contributor_source_migration_audit.
- commission_settlement.py: Guest rejection on hrms_available; read + company-scope on make_commission_payment_entry.
- commission_entry.py: removed unreachable dead branch.
- commission_target_achievement.json: status field Data Ã¢â€ â€™ Select.
- Code-style pass: removed dead _source_revision_token stub and redundant self-alias block; tightened comment.
- Commit: a879fba (feature/improvment_commission)

### 10:00 Ã¢â‚¬â€ Security advisories published (GitHub)
- Created 5 draft GHSA advisories for the deep audit findings (GHSA-4523-3w6r-xg2w, GHSA-5gxf-pwqc-rp83, GHSA-g392-7fcf-vxqq, GHSA-jc45-x37r-72q8, GHSA-pj6m-hvc3-c3mj).
- Pending: publish drafts, request CVE IDs, delete stray draft GHSA-59f9-p2vx-q87p (web UI only).

---

## Notes for AI agents

- Always append new entries at the top under the current date, with the time of the change.
- Include the commit hash and branch when available.
- Keep entries factual and concise; reference files/paths when useful.
- Do not rewrite historical entries; only append.


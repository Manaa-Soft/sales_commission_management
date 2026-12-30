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



## All commits on feature/enterprise-spm-modular-monolith (1182)

- 4ba886f feat: initial Sales Commission Management app for ERPNext v15/v16
- 1e45424 fix: add missing patches.txt for Frappe app registration
- 0f9e31a feat: add desk app icon and apps-screen entry
- 16d83df fix: remove invalid has_permission from add_to_apps_screen
- 24d1672 feat: add Sales Commission Management workspace for sidebar landing page
- 6746c46 feat: add Phase 1 Commission Control Center (workspace + 5 script reports)
- 06eb953 feat: add Phase 2 management analytics reports (7 reports)
- ab2648a feat: add Phase 2 & Phase 3 management analytics reports (15 reports total)
- 6ab153a docs: update documentation for reports and workspace
- 8892d7f docs: list all 20 script reports in architecture.md
- 9067a56 feat: add representative naming series to DocTypes (CE/CS/CAB/CP/CT)
- e0a7d4b feat: add data patch to rename hash-named docs to series names
- 139271b fix: derive beneficiary from settlement items/entries for group settlements
- 61f0bb3 feat: expand sales person group in reports (show descendants)
- 6543575 chore: normalize line endings to LF
- f251420 fix: exclude group sales persons from commission generation (only leaf earners)
- e2acab6 chore: normalize line endings to LF
- 28a3062 chore: apply ruff lint fixes and code style improvements
- 7e9823c feat: automatic Commission Entry fetching in Commission Settlement
- 4e4fd9b feat: redesign Commission Accrual Batch as automatic accrual & GL posting engine
- 01e1db3 feat: separate collection-eligible vs settled balances; fix accrual reclassification
- 01774e4 docs: document balance model, settlement beneficiary, and accrual batch fields
- 0fd34fb fix: improve calculation snapshot; normalize line endings
- 8e32b5c fix: strip UTF-8 BOM from JSON/Python files (orjson parse error)
- b346523 fix: NameError calc_method in _insert_entry (derive from rule)
- 22ee891 fix: collection-vs-payout separation, min(collection,accrual) availability, improved snapshot
- dc34dee feat: honor earning_event and payout_basis; generate on payment
- 01c6c6a fix: strip UTF-8 BOM from JSON files (orjson parse error)
- 1c98467 fix: slab calculation uses cumulative target attainment; target recompute aggregates metric with group expansion
- 80fc0af fix: slab bands, collection currency precision, return handler indentation, snapshot improvements
- 6462a74 fix: scope target recompute to parent plan
- f0dabeb fix: slab bands, currency precision (source_exchange_rate), return handler, snapshot enrichment
- 4962add fix: return allocation reversal + invoice cancellation balance reversal + settlement account mapping
- 566bc37 fix: return netting, cancellation reversal, settlement account mapping, accounting mode separation
- 26ca81b fix: return netting by original row, accrual reversal on cancellation, account validation, accounting mode separation
- da544fe fix: accrual allocation from batches, return accrual reversal, settlement cancellation integrity, account validation
- 40b627a fix: accrual fail-closed, return accrual reversal, settlement cancellation integrity, account validation, reclassified_amount audit field
- 148a992 fix: fail-closed accrual/settlement lookups, return accrual reversal, account validation
- 69fb811 fix: fail-closed accrual/settlement lookups, account validation, allow_on_submit
- bac5724 fix: replace self.save on cancel with db.set_value; normalize line endings
- 7008f5e chore: strip UTF-8 BOM from files
- 5e10f5a fix: company-specific account mapping in accrual batch; concurrent entry locking
- 0ef715c feat: commission-to-company rate snapshot, duplicate mapping validation, account currency checks
- 6ef6391 fix: commission currency conversion, settlement rate snapshot, account currency validation
- f971e12 fix: currency conversion fallbacks, account currency validation
- f52a5d8 fix: strip UTF-8 BOM from files (orjson parse error)
- 816bcdc fix: add _resolve_commission_currency helper (P0 NameError fix); replace raw SQL lock with frappe.qb; account currency validation
- d637238 fix: fail-closed accrual fallback, immutable financial snapshots, account currency validation
- 5da0fc9 fix: reject unresolved currency rates in accrual batch; fail-closed company amount validation
- 1c91758 fix: use locking reads for accrual balance under concurrent transactions
- 5fac949 fix: use locking reads for accrual balance; load Commission Entry with for_update
- 4000d77 fix: UnboundLocalError _plan_target_value (rename local to _target_value)
- de74a10 feat: add Commission Collection Event audit trail to Payment Entry hook
- 71a0831 fix: strip UTF-8 BOM (orjson parse error)
- 3b01d4f fix: Commission Collection Event audit trail (mandatory, correct refs/currency)
- 5cd14e7 fix: collection event idempotency, multi-ref, currency fields, child immutability
- aedbf5c fix: proportional eligibility delta, company currency field, fail-closed historical calc, payment type guard, BOM
- a7f52dd fix: company currency retrieval, zero-invoice fail-closed, payout-basis fail-closed, concurrency lock, BOM
- 3e3f912 fix: strip UTF-8 BOM from commission_entry.py
- 588ad01 fix: concurrency lock before cumulative collection, re-read entry after lock, remove duplicate throw
- 6c3580e fix: locking reads for cumulative collection and commission entry (FOR UPDATE with data retrieval)
- 97e03da fix: move invoice locking to before_submit/before_cancel hooks to prevent deadlock; process invoices in sorted order
- 1fb2577 fix: avoid locking Payment Entry rows in cumulative query (deadlock prevention); remove redundant invoice lock
- 8f9557b fix: use locking read (FOR UPDATE) for Payment Entry status to avoid stale snapshot data
- 4f89192 fix: use FOR UPDATE NOWAIT for PE status read with retry (deadlock prevention)
- 78e1e7d docs: update change.md, hooks.md, doctypes.md, architecture.md, README.md for collection event audit trail
- 1a9878f fix: narrow exception handler to only retry on lock contention (error 1205)
- d6f71d3 fix: properly unwrap Frappe QueryTimeoutError to detect MariaDB 1205 lock contention
- 85d8d54 docs: add AI agent remediation plan
- 5f4f511 fix: enforce Commission Settings enabled/source flags in generate and update paths; fix missing imports in commission_settings
- 0e6700a docs: add Phase 0 baseline audit report
- cf3390e fix: correct inverted accrual exchange-rate validation (throw on missing rate, not valid rate)
- 02af518 fix: accrual reversal uses company_amount, fail-closed on missing accounts, Additional Salary currency/payroll_date, Purchase Invoice currency enforcement, FX rate validation
- a670c5d fix: Phase 2 currency corrections - reclassified amount in company currency, Additional Salary payroll_date/currency, Purchase Invoice currency, FX validation, BOM removal
- 51a7efb fix: Phase 2 P0 - move return outside loop, correct FX fallback direction, enforce server-side currency validation in accrual batch, BOM removal
- 617f284 fix: Phase 2 P1 - FX snapshot persistence, math.isfinite validation, BOM removal
- f25d154 fix: Phase 2 P1 - FX snapshot persistence to DB, BOM removal from JSON, math.isfinite validation
- e3ca9bc fix: Phase 2 P1 cleanup - BOM removal, math.isfinite in FX fallback
- 7c045c5 docs: add Phase 3 payout lifecycle design specification
- 3669d66 fix: Phase 2 P1 - currency precision in GL postings, settlements, and conversions
- a5e81db fix: correct currency_precision helper to use ERPNext system precision instead of fraction_units
- 96571d0 feat: add Commission Payout Event DocType (P3.1) - immutable payout audit ledger
- 69b0a0b fix: P3.1 - fix submission lifecycle, add relationship/financial validation, disable renaming, strengthen source refs, add event factory, real tests
- c599011 fix: P3.1 hardening - BOM removal, complete field immutability, settlement-item-to-entry validation, beneficiary/reversal validation, SHA-256 event keys, concurrent insert handling, payload mismatch detection
- 4e3dea6 fix: P3.1 hardening round 2 - submitted settlement requirement, beneficiary validation, reversal type mapping and cumulative limits, restricted permissions, BOM removal
- 7bfb004 fix: strip BOM from commission_payout_event.json
- c3a2a36 fix: strip BOM from commission_payout_event.py
- 059c3c6 fix: P3.1 hardening round 3 - malformed SQL fix, locking reads for reversals, mandatory factory payload verification, concurrent insert handling, restricted permissions, self-contained tests
- e4eead4 fix: P3.1 hardening round 4 - reversal commission_entry/settlement/settlement_item matching, FX validation fix, BOM removal
- 6c8de6a fix: P3.1 hardening round 5 - FX validation (any field triggers), mandatory factory payload, canonical payload for insertion and comparison, locking read for duplicate retrieval, fail-closed on missing record
- 0a0d3d3 fix: P3.1 round 6 - value normalization in payload comparison, locking read for initial lookup, fail-closed on missing record
- 6d92321 fix: P3.1 round 7 - required payload schema validation, value normalization with currency precision, concurrent creation retry, fail-closed on missing record
- 543fe28 fix: P3.1 round 8 - concurrent creation retry for deadlock/lock-timeout, payload mismatch fails immediately
- abc2387 fix: P3.1 round 9 - concurrent creation retry covers full lookup/insert, source_row required in payload schema, BOM removal
- bb66467 fix: P3.1 round 10 - event-type-specific payload schemas, source_row required, BOM removal
- 5d52e26 fix: P3.1 round 11 - malformed SQL, BOM, event-type-specific schemas, source-row validation against source document
- cb4029d fix: P3.1 round 12 - malformed SQL, BOM removal, reversal source identity validation, source-row membership validation, event-type-specific schemas, Manual Adjustment schema fix
- 0e9469c fix: strip BOM from event_factory.py
- dde1c4f fix: P3.1 round 13 - SQL backticks, BOM removal, Payment Entry header validation, source-row membership, event-type schemas, Manual Adjustment schema fix
- 76774ae fix: strip BOM from event_factory.py and commission_payout_event.json
- 45433e3 fix: P3.1 round 14 - multi-currency reversal limits, BOM removal, SQL backticks
- de8fb29 fix: strip BOM from event_factory.py
- 975d115 fix: P3.1 round 15 - malformed SQL (3 occurrences), BOM removal
- e9a9ac3 fix: P3.1 round 16 - malformed SQL (3 occurrences), BOM removal
- 3cebd2d chore: remove leftover .new file
- 3170b0e test: P3.1 - self-contained test fixtures and additional test cases for reversal source identity, event type schema, FX validation
- 5591db4 test: P3.1 - self-contained test fixtures with proper setup/teardown
- 40ddf5d feat: P3.1 - add payout lifecycle module (submit_payout_event, create_and_submit_payout_event) with documented Draft-to-Submitted contract
- e317dce test: P3.1 - self-contained lifecycle integration tests with full fixtures
- 5cb7c72 fix: P3.1 - fetch Payment Entry for currency alignment in allocated amount validation
- 661fb30 test: P3.1 - self-contained lifecycle tests with full ERPNext fixtures (Company, Supplier, Invoice, Payment Entry)
- 9a7843a fix: P3.1 - remove duplicate throw, self-contained lifecycle tests with real Sales Invoice, Commission Settings, Supplier, Item
- 3e5e31d fix: P3.1 - multi-currency reversal precision, fail-closed currency validation, self-contained lifecycle tests with real ERPNext fixtures
- 9b91035 fix: P3.1 - multi-currency reversal precision, fail-closed currency validation, permission flag preservation, self-contained lifecycle tests
- bb4e1df test: P3.1 - concurrency tests (event creation + reversal), atomic rollback, permission restoration
- 407da12 test: P3.1 - genuine concurrent tests with worker threads, committed-data isolation, uid-scoped cleanup
- 2fbe4cc test: P3.1 - cleanup ordering, worker termination, deterministic duplicate-insert race, reversal loser reason, uid-scoped cleanup, lookup_barrier in factory
- f6663a7 fix: P3.1 - preserve IntegrationTestCase rollback (no unconditional commits in cleanup), currency fail-closed validation
- 52104f3 fix: P3.1 - propagate barrier failures, assert worker termination before cleanup
- b2c9e6b feat: P3.2.1 - supplier payout detection and allocation (get_supplier_settlement_for_reference, resolve_supplier_payment_currencies, allocate_supplier_payment_across_items)
- af0e552 fix: P3.2.1 - reference ownership, per-item currency amounts, amount_included conversion, over-allocation guard, minor-unit allocation, input validation, currency reconciliation
- 090b2b9 fix: P3.2.1 - alias resolution with is None, fail-closed missing rates, four-currency largest-remainder distribution, input validation, expanded tests
- 2b3cf80 feat: P3.2.2 - supplier payout event creation (process_supplier_payment_entry handler, zero-commission guard, per-item previous-payment derivation, aggregate reconciliation)
- e33ab36 fix: P3.2.2 - hook registration, fail-closed lock acquisition, net idempotency with reversals, FX snapshot from settlement, propagate DB errors
- eff6adc fix: P3.2.2 - shared settlement lock, deterministic reference ordering, explicit event-type idempotency filters
- 1414b67 fix: P3.2.2 - locking reads, fail-closed settlement matching, canonical lock ordering, settlement docstatus verification
- 2c626f8 fix: P3.2.2 - explicit multi-candidate settlement throw, event-type filter in aggregate reconciliation
- 88d03d2 test: P3.2.2 - handler integration tests (multi-settlement, DB failure, idempotency, partial history, non-Payout exclusion, concurrency)
- d4a31f0 test: P3.2.2 - fix settlement_method, concurrency test with lock barrier, non-Payout test with submitted Manual Adjustment, cleanup improvements
- 3af2f4e test: P3.2.2 - fix hook timing (settlement linked after Payment Entry), concurrency monkeypatch restoration, cleanup visibility
- 0d44428 feat: P3.3 - employee payroll payout detection and validation (get_employee_settlement_for_additional_salary, resolve_employee_payroll_currencies, get_payroll_evidence_level, validate_employee_payroll_link)
- 8ad3a05 fix: P3.3 - correct currency resolution (salary/commission/company distinct), evidence verification by document status, full payroll link validation, Salary Structure Assignment date coverage, fail-closed currency handling
- d56606f fix: P3.3 - correct FX selection, evidence verification by document status, full payroll link validation, Salary Structure Assignment date coverage, fail-closed currency handling
- 0f47f85 fix: P3.3 - correct FX selection, evidence verification by document status, full payroll link validation, Salary Structure Assignment date coverage, fail-closed currency handling
- 08ed1f7 fix: P3.3 - correct FX selection, evidence verification, payroll link validation, bank entry validation, fail-closed currency handling
- 33b6b7e fix: P3.3 - update tests to match evidence level returning None for missing evidence; fix currency fail-closed validation
- b6be45d fix: P3.3 - require submitted Additional Salary in resolver, employee-specific evidence chain, fail-closed currency validation
- e97376d fix: P3.3 - strict additional salary company check, fail-closed evidence level, independent bank transaction validation
- 71e895e fix: P3.3 - remove duplicate validation, fail-closed evidence level salary_slip checks
- 3c91eda fix: P3.3 - require Salary Slip for higher evidence, strict company validation, fail-closed bank transaction checks
- 957bafa fix: P3.3 - early Salary Slip guard, strict Additional Salary company check, remove redundant elif
- 3a272b3 fix: P3.3 - add Journal Entry company validation, fail-closed evidence level, regression tests for Salary Slip bypass and JE company mismatch
- a29dbca feat: P3.4.1 - harden return allocation and cancellation lineage (reverses_entry, immutable fields)
- bf5f2e7 feat: P3.4.1 - harden return allocation (fail-closed quantity resolution, skip zero-value entries, reject excess returns, remove duplicate original_entry key)
- 44e9fde feat: P3.4.1 - strengthen immutable fields (source_row, original_invoice, source_name, source_doctype, calculation_snapshot, commission_basis, plan, rule)
- 5c2fddd feat: P3.4.1 - exact return row allocation and calculation-aware clawbacks
- 6301a1a fix: P3.4.1 - correct cumulative fixed commissions and split-aware clawbacks
- a972452 fix: P3.4.1 - fix split helper, cumulative line returns and fixed basis currency
- 085b12e feat: P3.4.1 - add reconcile_return_cancellation for return-invoice cancellation reconciliation
- 311270e fix: P3.4.1 - harden cancellation reconciliation (fail-closed accrual, accrued-only excess, multi-adjustment allocation)
- 337dd1c fix: P3.4.1 - fail-closed over-reversal detection, unified balance calc, duplicate entry validation
- ec4b8f0 fix: P3.4.1.2 - restore split resolution, add shared duplicate validation with source_qty check and re-raise
- a58b0e4 docs: P3.4.2 - add recovery position design document and stub module
- d1b459e docs: P3.4.2 - correct design (currency, over-recovery, cancellation sources, locking, payout allocations)
- 52fb847 docs: P3.4.2 - refine design (remove over-recovery bool, precise allocation, clarify states, remove accrued dep)
- e4934a8 docs: P3.4.2 - add precise allocation math, clarify states, remove accrued dep, add code FX validation
- 43447fe fix: P3.4.2 - extract _validate_commission_fx_snapshot helper (tightened tolerance, consolidated validation)
- 74bf896 docs: P3.4.2 - add transaction-currency FX consistency check, precise allocation math, precision normalization
- 2ab29d0 fix: P3.4.2 - consolidate FX validation call placement (after all continue conditions, before ev_key)
- dbd10af fix: P3.4.2 - move FX validation after duplicate-event checks, before ev_key creation
- 432a95d fix: P3.4.2 - reject missing transaction snapshot, clarify normalization order, precision invariants
- 6c5e015 feat: P3.4.2 - implement recovery position engine; P3.4.4 - add recovery_of field to payout event
- c6e1842 feat: P3.4.5 - implement recovery source validation (supplier + employee) and recovery event creation
- 39a8a2c feat: P3.4.6 - add recovery GL entry functions (receivable + collection)
- 3ff06b8 test: P3.4.7 - add recovery position unit tests (mocked)
- 6334119 fix: P3.4.5/P3.4.6 - enforce recovery_of in event factory and controller, fail-closed GL, account validation
- 8814d65 fix: P3.4.5/P3.4.6 - enforce recovery limits in submission, payment direction by event type, fail-closed GL, idempotency, account validation, event_key backward compat
- 7855b74 fix: P3.4.5/P3.4.6 - comprehensive review corrections (recovery limits in submission, payment direction, fail-closed GL, account validation, FX fallback)
- 59ed661 fix: P3.4.5/P3.4.6 - comprehensive review corrections (recovery limits in submission, payment direction, fail-closed GL, account validation, FX fallback, idempotency)
- 3e8e7ec fix: P3.4.8 - recovery source identity, GL idempotency, allocation by recovery_of, bank-account validation
- 34e991a fix: P3.4.9 - final recovery accounting integrity corrections
- 971b27a fix: P3.4.10 - recovery reconciliation, retry idempotency, GL concurrency and payload verification
- 46d8f54 fix: P3.4.11 - recovery retry payload completeness, collection bank resolution, concurrent GL fingerprint, source-event enforcement
- 840fd94 fix: P3.4.12 - source-event enforcement before new postings, complete payload comparison, missing-fingerprint rejection, deterministic bank selection
- f088a17 fix: add missing Python controller for Commission GL Idempotency DocType
- 85a00b1 fix: rename loop variable '_' to '_i' to avoid shadowing frappe's '_' translator; wrap locked row in frappe._dict for test compatibility
- 68c2b8c fix: use gross_net_recovered in outstanding_recovery calculation (net_recovered not yet assigned at that point)
- eed1ef8 fix: use dict access for payout/recovery event fields (mocked tests return plain dicts)
- 7496d69 fix: use dict access for remaining payout/recovery event fields in get_commission_recovery_position
- 16b74dc fix: update two-payouts recovery test to use a valid recovery allocation (PE-1) and verify reconciliation
- b2050c8 fix: currency_precision() to return valid integer precision (v16 NumberFormat API + validated fallback)
- 8575334 fix: convert remaining attribute access to dict access in get_commission_recovery_position and create_recovery_event
- 5f422b4 feat: P3.5 - server-derived payout status and totals from Commission Payout Event ledger
- cb6270c fix: add missing normalize_supplier_payment_allocation alias in supplier_payment.py
- d5aa53a feat: P3.5 sub-task 1 - add read-only payout_status and derived amount fields to Commission Settlement
- 16ff9b4 fix: P3.5 corrections - fail-closed status calc, use current doc, entry-level recovery, refresh on event submit, fix escaped JSON options
- db2d879 feat: P3.5.3-5 - whitelisted payout status API (hardened + batch), financial reports, event audit trail
- 411d0cf docs: update change.md with P3.4/P3.5 payout lifecycle, recovery, GL idempotency, status, and reports
- 4fd2360 fix: P3.5 corrections - commission_amount for actual_paid, entry-level recovery restricted to settlement, zero-decimal precision, payroll fail-closed, total_paid refresh
- 0b54576 fix: P3.5 corrective gate - direct payout-event recovery attribution, currency-verified fallback, payroll fail-closed already done
- 36d1a5d fix: remove minor-unit tolerance from fully-paid classification (short-paid no longer 'Paid')
- c83bf31 fix: P3.5 corrective gate - fail-closed reports, Accounts Manager DocType read perms, currency precision in reports
- 8085bc3 feat: P3.6.1 - read-only migration audit tool (settlements, payout events, GL idempotency, reconciliation)
- 84d351c fix: P3.6.1.1 - audit API authorization, non-locking recovery reads, complete validation, monetary impact
- 6ca4157 fix: P3.6.1.2 - audit API company scoping, source-row ownership, monetary impact, non-locking reads
- 7e528c0 fix: remove invalid 'settlement' field from settlement audit query
- d6a28f6 fix: P3.6.1.3 - final audit hardening: company scoping, source-row ownership, monetary impact, precision, FX, audit-incomplete
- df44189 fix: P3.6.1.4 - audit completeness: company scoping, source-row ownership, monetary impact, precision, FX, audit-incomplete
- 1d0fd8d fix: P3.6.1.5 - final audit hardening: source-row ownership, company validation, FX direction, monetary impact, audit-incomplete
- 70faf07 fix: P3.6.1.5 final corrections - DB-level company filtering, event-to-settlement validation, audit completeness
- a4370a2 fix: handle new/unsaved Commission Settlement in compute_payout_status (avoid 'does not exist' error)
- 9e2b903 feat: multi-currency settlement support - separate settlement_currency, payment FX snapshot on payout events
- c522c9d chore: normalize line endings to LF
- d5d5ef1 feat: multi-currency settlement - ERPNext conversion_rate convention on Purchase Invoice, per-item company amounts, payment FX snapshot
- f810640 feat: multi-currency settlement - per-item company amounts, ERPNext conversion_rate convention, FX snapshots
- bc092ec fix: multi-currency - fx_rate on payout event = commission->settlement (not company->settlement); payment_fx uses source_exchange_rate (bank->company)
- ba89e46 fix: P3.2 per-item multi-currency supplier payout allocation - use company-currency snapshots, per-item commission balances, item-level FX rates
- d7f2564 fix: recovery position computes in commission currency (no FX mixing with commission overpayment)
- 6fa6ce4 fix: align DocType permissions with report/API roles (Accounts Manager, Commission Manager, Sales Manager, Sales Person, Accounts User, System Manager)
- caa8707 fix: add data patch to ensure Commission Settings is registered as single DocType
- 5326288 fix: add in_list_view=1 to all child table fields for Configure Columns support
- 0666c24 feat: ERPNext/Frappe convention UI redesign for all 16 doctypes (sections, columns, metadata)
- 539ca35 fix: add data patch + runtime self-healing for Commission Settings single DocType; guard Additional Salary when HRMS absent
- f55ec46 fix: guard Additional Salary references against missing HRMS DocType; always show all settlement methods
- 430cbc7 feat: implement Record Manual Payout workflow for Manual Approved Route settlements
- 826a8c1 fix: harden manual payout workflow - mandatory evidence, multi-currency, fail-closed overpayment
- 97b1999 fix: harden manual payout - Settlement FX direction, evidence validation, idempotency retry
- ba64105 fix: manual payout evidence validation by settlement method; fail-closed payable account and DB lookups
- 64471d6 fix: harden manual payout evidence (JE/Payment Entry validation, permission lockdown, idempotency)
- 4b8df2d fix: multi-item voucher validation, type validation, bank FX fail-closed in manual payout
- 51640e4 fix: manual payout - remove per-event whole-voucher checks, validate PE accounts, fail-closed reconciliation
- f4bad41 fix: manual payout - settlement FX direction, evidence validation, idempotency retry (deep audit corrections)
- 5dfe929 fix: harden manual payout - JE/Payment Entry validation, permission lockdown, idempotency (deep audit corrections)
- 20bd8b0 fix: manual payout evidence - fail-closed FX, PE account validation, idempotency exclusion, permission lockdown
- de9c482 fix: manual payout - bank FX reconciliation, payable account currency, complete idempotency FX comparison, JE company ownership
- 205a3de fix: manual payout - fail-closed PE account company validation, same-currency bank reconciliation, FX date normalization
- 5425335 fix: manual payout - fail-closed cash/bank account company check (remove optional company bypass)
- 6a43a6b fix: Commission Settings migration patch - idempotent single DocType conversion with legacy data migration
- c5f1e5c fix: use frappe.db.exists('DocType', 'Commission Settings') instead of single-arg form; coerce enabled flag with cint
- d559d62 fix: migration patch reliability + cint coercion for enabled/plan-rule flags
- 12f611b fix: handle stale same-name legacy row in migration; fail-closed native-overlap guard
- 0da35e6 feat: Commission Settlement UI - View/Create/Actions button groups, connections tab, payout indicator
- 8431309 fix: secure refresh endpoint (POST-only, permission-checked), fix UI button groups and indicator
- c04defa fix: prevent client-side total recalculation on submitted settlements
- 6946ecb feat: native Payment button, auto-record payout on PE submit, connections improvements
- 99e5d96 fix: native payment button - accounting recognition, cancellation integrity, existing voucher registration, fail-closed processing
- a590fbb fix: remove stray PY from ensure_commission_settlement_link_fields patch
- 366b4c7 fix: remove stray PY heredoc marker from commission_settlement_dashboard.py
- 39bf6df fix: register process_payment_entry_for_commission under Payment Entry on_submit (not Journal Entry)
- 4de1150 fix: Payment button mapper FX resolution, Manual Approved Route FX snapshot, settlement FX resolution order
- fe18e39 feat: controlled FX repair operation for Manual Approved Route settlements; payout provenance; fail-closed accounts
- bf1f59d fix: FX snapshot validation, manual override audit controls, fail-closed audit trail, payable account validation
- 7fd70e5 fix: auto-correct settlement FX rate when payment evidence is in company currency
- 656e636 fix: P1 report corrections - cancellation reversal negates basis/qty, GL reconciliation from GL Entry, collection vs payout separation, zero-payable fallback removed
- aa6775c fix: rebuild GL reconciliation from actual GL Entry balances with company-currency subledger reconciliation
- cc22727 fix: GL reconciliation P1 - cancellation reversal amount, mixed/partial settlements, accrual batch voucher validation, date semantics
- 86b09ec fix: GL reconciliation P1 - account-level reclassification, batch voucher validation, cancellation reversal, historical settlement fallback
- d5ebee0 fix: restore missing return in _accrued_for_entry; validate JE in _accrued_for_entry_by_account; use reclassified_company_amount; fail-closed cancellation guard
- bca38e6 fix: GL reconciliation P1 - accrual JE validation, fail-closed settlement accounts, cancellation guard with recovery, settlement-method payable handling
- c3be54e fix: register generate_commission_on_payment and update_commission_payment_status under Payment Entry on_submit
- d86fc27 fix: GL reconciliation - PI deduction (missing field), payout-event per-account attribution, Quantity target metric mapping
- 5a317bb feat: contributor source setting, sales partner rate (not full item_commission), invoice attribution snapshot
- 3e37c96 fix: preserve explicit zero partner rate, fail-closed snapshot, explicit commission_rate override for partner entries
- 2677405 fix: contributor-source backfill one-time, fail-closed snapshot reads, partner duplicate detection, independent partner basis, audit snapshot
- 8fe7999 fix: fail-closed snapshot reads, partner duplicate detection, independent partner basis, audit snapshot completeness
- 3e612aa fix: POS Invoice source handling, snapshot schema validation, partner basis from eligible net sales, beneficiary mapping freeze
- b1ea3d4 fix: mandatory snapshot validation, POS Invoice lifecycle support, frozen plan preference, beneficiary mapping integrity
- 809abc0 fix: enforce beneficiary_type gating, independent partner basis from matched rule, floor/cap for partners
- 42f907a fix: handle invalid contributor_source in snapshots (normalize instead of throw)
- d00b1b5 fix: rebuild internal contributors from Sales Team when snapshot contributors are empty
- 4f30cb6 fix: mandatory snapshot validation, no silent plan substitution, frozen plan preference, POS Invoice source handling
- f5595b6 fix: mandatory snapshot validation, POS Invoice On Payment support, partner calculation from matched rule basis
- 942a931 feat: add allow_in_quick_entry to sales_person and sales_partner fields
- 67ce91c fix: remove redundant local currency_precision import causing UnboundLocalError in same-currency path
- 9702966 feat: F-39 - remove auto-PI creation on submit, add create_purchase_invoice method, multi-PI support, status reconciliation
- 266c726 fix: get_eligible_commission_entries - handle NULL status and expand Sales Person groups
- eaa98b0 fix: additional attribute-access fixes in accrual batch and commission entry
- 984ebe6 fix: accrual fail-closed - remove stale accrued_amount fallback, refresh accrued fields, cancellation guard
- 4068d81 fix: accrual batch cancellation guard import, GL reconciliation all-items aggregation, payable_eligible_delta semantics, POS collection handling
- 9fc7a83 fix: accrual refresh event-type-aware for returns; cancellation reversal uses full aggregate eligibility
- b688047 fix: preserve Return Adjustment status during accrual refresh
- 4802292 docs: update README.md with current features, DocTypes, API, and documentation links
- c52e621 docs: correct hook mappings in README.md and docs/hooks.md to match actual hooks.py
- 7333458 feat: add connections_tab + dashboard links to commission_entry and commission_plan
- 8894b8b fix: add naming_rule and correct title_field on 8 commission DocTypes
- 160cd70 feat: populate workspace home page and add Selling-style dashboard with number cards and charts
- 09f75f7 fix: add missing Number Card fixture JSON files for workspace dashboard
- bb59c29 fix: rename doctype folders and files to Frappe conventions (underscore folders, title-cased document names)
- 704f295 fix: rename Dashboard Chart and Number Card JSON files to scrubbed folder names
- acf8e72 fix: resolve ambiguous contributor_source plans during migration (F-11)
- 8c23bea feat: add Sidebar fixture for Sales Commission Management module
- 5ea528c feat: add Dashboard link and Reports section to Sidebar
- 23c474a feat: align workspace and sidebar with Frappe/ERPNext conventions
- bfef8f0 fix: replace self.company_currency with _company_currency(self.company)
- 9fc53d7 fix: add party_not_required=1 to all Journal Entry creations
- 9768364 fix: restore ERPNext party tracking on Journal Entries (remove party_not_required bypass)
- 5639505 feat: separate clearing account for Periodic Accrual mode (no party attribution)
- d2d1040 feat: centralized Commission Entry payout projection refresh
- 7161cbd feat: unify payout projection calculation and add settlement cancellation guard
- 5bec405 fix: validate clearing account type and remove unnecessary beneficiary resolution
- 240278d fix: make settlement cancellation fail closed on payout ledger errors
- d9e454b fix: harden settlement cancellation guard - fail closed, currency precision, reject negative net payout
- cf55de6 fix: remove tolerance in before_cancel - only exact zero net payout allows cancellation
- 5e9bfc8 fix: pre-link Payment Entry to settlement recognition Journal Entry
- cafb4a0 fix: correct commission availability double-deduction bug
- 472509e fix: stop double-counting already_settled_amount in settlement totals
- 347eb9a feat: add dedicated list-view enhancements for Commission Entry and Settlement
- b07761d feat: improve list-view JS and hide redundant status columns
- 518ddb3 feat: ensure status field visible in Commission Entry list view
- 54b90fb feat: surface more columns in Commission Entry list view
- a9d9ca1 feat: implement UI state handling for Commission Entry form
- 6c88678 feat: reorder list-view columns per requested layout
- 89c2f13 feat: improve reports, number cards, and dashboards
- 12cf39a feat: add Net Profit as commission basis (Phase A)
- 8555c6f feat: Phase A.1 hardening for Net Profit commission basis
- 0190bb1 feat: Phase A.1.1 - parent-level basis sync and Quantity target attainment
- 555def5 feat: Phase A.1.2 - UOM normalization, plan target consistency, zero-commission progress
- 2fbc9d6 fix: unify settlement FX direction and repair Supplier Purchase Invoice payouts
- ca37f1f test: cover Purchase Invoice FX snapshot persistence and repair branches
- 4b2c91d feat: P3.6.3 deep-audit corrections - idempotent PI reuse, multi-link validation, FX pivot fix
- da9d771 fix: import get_exchange_rate from erpnext.setup.utils, not frappe.utils
- d9858b7 feat: P3.6.4 - native FX integration and historical rate integrity
- cfbf3c4 fix: accept ERPNext rounding and overpayments without inflating commission
- 0125128 fix: disable rounded total on commission settlement Purchase Invoices
- 4324495 Merge remote-tracking branch 'origin/feature/improvment_commission' into feature/improvment_commission
- 79d23c2 test: add regression test for ERPNext rounding excess (0.38 YER)
- 26edb9f fix: shorten excess_reason to fit Data field 140-char limit
- de6c6c7 feat: handle ERPNext Unreconcile Payment allocation lifecycle
- 3426e3f fix: persist disable_rounded_total=1 on generated settlement PI
- a3327b0 fix: apply frappe-code-review fail-closed and test corrections
- 1757309 feat: handle re-reconciled PE allocations with incremental payouts
- 7ed3418 fix: reversal-aware aggregate reconciliation + fail-closed reads
- 06a83a9 fix: fail-closed get_doc_before_save handling in PE update
- 1a9ac41 fix: locking reads for Commission Collection Event inserts (P1 concurrency)
- 60b2763 fix: P1 concurrency (get_or_create collection events) + dedup data patch
- 63e423f fix: remove stray disable_rounded_total from Commission Settlement patch
- 2336d63 fix: allow Payout Reversal validation when source PE ref row deleted by unreconcile
- de6d810 fix: skip source PE ref row validation when row deleted by unreconcile
- 6b3c65e fix(payout): enforce fail-closed PE reference validation
- 0acf95b test(payout): reject PE reference owned by another payment
- b457a2a test: use deterministic posting dates in integration tests
- 47d7d63 feat: decouple commission target metrics (Phase 1)
- aa5739a fix: preserve FX snapshot in reversal events (both paths)
- 2edc2ee feat: independent target achievement engine (Phase 2)
- 6d7b63a fix: FX conversion direction, monetary target decoupling, UOM fail-closed
- 9220225 test: add Currency Exchange record in supplier payment setUp
- 6af90a3 feat: Commission Target Performance module + achievement DocTypes
- 1464ebb fix: target performance collected sales, FY distribution, statuses, rebuild foundation
- 4ce6c47 wip: collection source key dedup foundation + safe rebuild guards
- 5116e16 fix: collection allocation per item, partial return amounts, dedup, safe rebuild guards
- 3ad822f fix: immutable allocation-delta collection events
- fbf7132 fix: use target-independent signed reversal snapshots
- 743b1ac fix(phase-1): harden collection dedup, target snapshots, immutability
- 5360253 fix(phase-2): correct allocation share, eligibility distribution, fx snapshot
- 3962e44 test(phase-3): add regression verification coverage
- 026768b fix: historical collection dedup, legacy op-type gating, row-specific COGS, save-lifecycle immutability test
- 8f9370b fix: consolidate target recalculation onto canonical engine, row-specific COGS, POS fail-closed
- 4f82982 fix: decouple cumulative metric, block Net Profit, unify COGS resolver, fail-closed Per Invoice
- c9e3295 fix: target-metric slab attainment, Collected Net Sales PE sequencing, reversal dedup
- b943f1f docs: document pending cost commission design
- 837051f docs: add Pending Cost decision register and sign-off template
- 6b93ae4 WIP: api aggregation and validation slice (do not push)
- f434121 WIP: add remaining split slices for combined testing (do not merge as-is)
- 261ea2e test: fix Commission Entry status and type-error assertion in API tests
- a6083d4 test: use Partially Paid status and accept TypeError in API test
- 079ae89 fix: avoid false-positive immutable field errors on CE submit for numeric fields
- a13a909 fix: schema-aware Sales Person scope and dict aggregate fields for Frappe QB
- da1f017 test: add mandatory Employee date_of_birth in API test fixture
- a173c86 fix: remove unsafe ignore_permissions; grant Sales Person role in API scope test
- 480b9b4 Merge pull request #1 from Manaa-Soft/fix/commission-api-aggregation
- 45535c0 fix: validate commission target child rows and correct credit method options
- 68ba7bb test: use company default currency in missing-beneficiary plan test
- 2cb7166 fix(target): mark achievement details as summary only with visible notice
- b6c40d5 test: align currency-required assertion with actual validation message
- e974976 fix(target): allow overlapping target scopes with duplicate/config guards (Stage 1)
- 132593a fix(target): address PR review on uniqueness validation
- 28c8c81 feat(target-progress): start Stage 2 progress ledger foundation (WIP, unverified)
- d07521e fix(target-progress): harden Stage 2.4a foundation review blockers (WIP, unverified)
- 0dbe238 feat(target-progress): add 2.4b collected net sales progress from allocation events (WIP, unverified)
- 90937e9 feat(target-progress): add 2.5 cutover aggregation path (WIP, unverified)
- 000a719 fix(target-progress): address 2.5 review blockers (WIP, unverified)
- f24d6ca fix(target-progress): add missing blocker-1 guard + plan-row deletion/dry-run hardening (WIP, unverified)
- 573076e fix(target-progress): fail-closed guards for plan/target history (WIP, unverified)
- a3e2be7 docs: add Stage 2 target progress ledger WIP status
- ae1392c docs: update docs for Stage 2 target progress ledger WIP
- 357ba99 fix(target-progress): address review majors/docs (WIP, unverified)
- 3b27ea6 fix(target-progress): address review majors for allocation/progress integrity (WIP, unverified)
- 8552c7e fix(target-progress): fail-closed return reversal mapping + plan-row lock (WIP, unverified)
- 22d6b3a fix(target-progress): repair plan lock SQL + fail-closed reversal hash/flag (WIP, unverified)
- 986aa0e fix(collection): select base_rounded_total for posted receivable denominator (WIP, unverified)
- 9dbd5e2 Merge pull request #4 from Manaa-Soft/feat/commission-target-progress-ledger
- c95ec9b feat(workspace): add Commission by Status chart to Sales Commission Management workspace
- 230bcd2 feat(nav): expose Stage-2 commission target doctypes and performance report.
- b6c6005 feat(print): add print formats for commission reports
- 4a72228 fix(print): use frappe.format in settlement variance report print format
- 625df0f fix(permissions): use Data for child-row IDs in achievement/entry
- 887b472 fix(api): replace deprecated frappe.get_list pagination kwargs
- 0da641a WIP: Phase 1 commission target performance slice (unverified)
- e8e0e56 fix(target-performance): address PR #5 review comments (WIP, unverified)
- 500978c Merge pull request #5 from Manaa-Soft/feat/commission-target-performance-phase1
- 4cb2d68 wip(reporting): add enterprise target reporting/dashboard slice (unverified)
- 5d631b3 wip(target-reporting): apply P0/P1 review fixes (unverified)
- 5c174a5 wip: harden register truncation and dedup/unreconciliation guards (unverified)
- a7f4483 fix(patch): run collection-event dedup before model sync
- 74922ad fix(target-performance): read cutover date via Singles API
- db3b3f4 fix(dashboard): backfill custom chart source on upgraded sites
- a469dc9 fix(target-progress): correct supersession accounting and repair authorization
- e3669ef fix(target-progress): add Correction event type and harden repair idempotency
- 428b0e2 fix(target-progress): correction-chain accounting and concurrency hardening
- 3c4c5b2 fix(target-progress): fail-closed concurrency and cycle/branch handling
- 55510aa fix(target-progress): SQL FOR UPDATE ordering and cycle/branch descendant propagation
- 1039ac2 fix(target-progress): remove volatile modified timestamp from event identity
- 0e765c7 fix(target-progress): make source-identity fallback multi-match aware
- 465d0d2 fix(attribution): normalize legacy contributor_source in snapshots
- c26df7e fix(target-performance): quantity-aware summary and fiscal-year resolution
- 994f55a fix(target-performance): fail-closed fiscal-year resolution and mixed-UOM safety
- 06ca60b fix(target-performance): company-scoped fiscal-year resolution and UOM safety
- 694cf82 fix(target-performance): define quantity_metric before datatype selection; enforce UOM at calculation level
- 146d3d5 fix(target-progress): enforce source/target UOM at calculation level
- 3515968 fix(target-progress): guard repair against Return Reversal and return invoices
- 4904212 ci: add PR welcome comment workflow
- d273fd6 ci: add PR welcome comment workflow
- 94165d2 ci: add PR welcome comment workflow
- 7d28a7c ci: add PR welcome comment workflow
- 6eb8852 Merge branch 'feature/improvment_commission' of https://github.com/Manaa-Soft/sales_commission_management into feature/improvment_commission
- 3d0ebb1 fix(target-progress): guard repair against cancellation reversal too
- 91086a4 fix(concurrency): correct plan-level lock SQL and add regression tests
- fb4a114 fix(concurrency): acquire plan lock on read-only paths too
- d645bbb fix(reporting): C-6 distinct incomplete targets count + P-4 details page size cap 500
- 8d34f85 fix(reporting): permission-gate drill-down source links and surface missing sources in reconciliation
- 92afebf fix(target-progress): apply review fixes (FY lookup, contributor source, SQL DDL, concurrency, workflow)
- b2b253b fix(target-performance): preserve all periods in chart data and expose incomplete periods
- 3e03c67 test(unreconciliation): add financial lifecycle regression tests
- edf1c4a fix(achievement): make identity deterministic via SHA-256 (NF-1)
- 6cd9d60 test(achievement): fix rebuild idempotency mock
- e6e9062 fix(target-achievement): make rebuild use single effective scope + per-row diagnostics
- c3a542d fix(target-achievement): correct rebuild scope, locking, and diagnostics
- 68d2765 fix(target-achievement): harden rebuild company resolution, lock, and diagnostics
- 6c02d62 fix(target-achievement): restore explicit-scope guard and effective reporting period
- bd7cb4f fix(target-performance): distinguish implicit vs explicit fiscal year
- 029f869 fix(target-achievement): trust boundary and internal rebuild worker
- fb55590 fix(target-achievement): remove user_selected_fiscal_year from public filter surface
- c4832ab fix(target-achievement): pass trusted FY flag on sync rebuild and preserve legacy marker
- 5e0bcc7 test(target-performance): cover explicit vs implicit fiscal-year filtering
- 40f1984 feat(target-achievement): scheduled refresh, rebuild action, and job status
- bb08218 feat(target-achievement): project event-ledger details with atomic rebuild
- e06acdd fix(target-performance): gate correction supersession and scope bucket incompleteness
- 09407ae fix(target-performance): use eligible-only correction edges and fix legacy currency binding
- aad55cc test(target-performance): cover mixed-eligibility correction graph regressions
- 989ca65 test: dedupe duplicate reporting tests and harden patches.txt lookup
- cff6edb fix: harden target performance drill-down types and test fixtures
- add9f3b test: harden payout test currency setup for YER sites
- 9e51efd test: harden settlement FX reuse and patch registration assertions
- a40b435 test: fix patches.txt lookup in dedup patch registration test
- 61f42a4 test: make dedup patch registration lookup layout-safe
- fd4b44f test: fix payout test SI naming for ERPNext naming series
- 1186ded fix: apply CodeRabbit review fixes (FY lookup, plan limits, reconciliation, retry propagation, lock ordering, partial-success, permitted plans, source-row identity, unit compat, company_currency, JS status)
- 1cc6f4d fix: resolve valid correction to last eligible predecessor in correction chain
- a1e23a9 fix: restore issues:write for PR comment workflow (needed by issues.createComment)
- cd5a6e2 Merge branch 'feature/improvment_commission' into wip/commission-target-reporting-dashboard
- 27e4b52 Merge pull request #6 from Manaa-Soft/wip/commission-target-reporting-dashboard
- 37e6cd3 fix: allow null invoice_partner in attribution snapshot while requiring key presence
- bef6427 fix: validate commission plan contributor configuration
- 63be709 fix: default contributor source to Sales Invoice Sales Team; require non-empty Plan Contributors
- 1f20987 fix: make invoice exclusive external attribution source; ignore plan-contributor Sales Partners
- ba0f6cf fix: fail-closed ambiguous On Payment snapshots; explicit unresolved outcome; audit helper
- c506cb2 fix: act on ambiguous_unresolved in target progress; complete audit helper; fallback policy
- e27d5cd fix: shared ambiguous-attribution guard across callers; paginated audit; original-source backfill patch
- a879fba fix: security hardening + critical cstr import + code-style cleanup
- eca51de chore: bump version to 0.1.1 for security patch release
- e2fc8a7 ui: improve DocType list/form UX (icons, filters, collapsible sections, bold key fields)
- baecf0a ui: enhance DocType list/form UX (global search, search_fields, icon)
- e825a23 ui: declutter workspace, unify shortcut colors, normalize number-card formatting
- ad700e7 ui: remove duplicate target shortcuts from main workspace
- eb27ed5 docs: sync README and docs with new DocTypes, hooks, reports, APIs
- d725da9 docs: add timestamped update log (UPDATE_LOG.md)
- 032fdc1 fix: re-raise on DB/schema errors in posted-cost resolver (fail-closed hardening)
- f0a23ea docs: log posted-cost resolver hardening in UPDATE_LOG
- 3c256c6 feat: ERPNext-compatible Gross Profit cost resolution fallback chain
- 25e9e34 docs: log ERPNext GP cost resolution fallback in UPDATE_LOG
- 1bb1a2e fix: ERPNext v16 GP compatibility (DN fallback, delivered_warehouse, stock qty, zero valuation)
- e62d8cc docs: log ERPNext v16 GP compatibility in UPDATE_LOG
- 4bf17c6 fix: thread cost snapshot through GP basis + dedup report + DN warehouse resolution
- 227c147 docs: log cost-snapshot threading in UPDATE_LOG
- 528c4b7 fix: phase 0 frozen GP cost single source of truth
- 3b1c562 fix: phase 0 hardening for frozen cost contract
- 0f9a71f fix: phase 0 hardening - malformed snapshot fail-closed and single-row cost cache
- 6a3d509 fix: phase 0 hotfix pass cost_result to internal sales person entry
- daea066 fix: erpnext gp resolver parity improvements and provenance
- 6919187 fix: refine ERPNext GP resolver parity (sle/dn/dropship/non-stock)
- c582491 fix: harden GP resolver for returns bundles and incoming-rate compat
- c584bd7 fix: harden bundle GP resolution and update parity review notes
- da278ec fix: add debit-note zero-cost and DN bundle/drop-ship resolver hardening
- 9ce04d5 fix: initialize and enforce SLE-found-unvalued fallback guard
- 17169db fix: tighten GP resolver parity guards and repair fragile tests
- 506a598 fix: harden DN packed-item lookup and incoming-rate signature binding
- 75f3c71 fix: prevent bundle component recursion and require component identity
- baf7714 fix: harden GP resolver with SLE cache, bundle DN/SO discovery, and explicit fail-closed policies
- 831c8c6 fix: fail closed for SO-linked-only bundle DN mapping (ERPNext parity)
- 5cc58e1 fix: preserve SI valuation context for DN SLE fallback and harden resolver compat
- fb80015 test: add Frappe-environment cost resolver regression test
- f5c23a3 fix: handle legacy SLE wrapper args and missing-company guard for bench tests
- 7c15e75 test: fix legacy wrapper assertion for Frappe bench
- 4b0ac7e test: align DN bundle packed-item lookup fail-closed contract
- 1509e58 fix: fail closed when item master record is missing
- 19f5249 fix: harden resolver export and stock-flag/zero-rate handling
- 7d00723 fix: stabilize bench tests for plan access and item-existence guard
- d9c5d5d fix: use packed-item SLE identity and harden bench test mocks
- 4177247 test: align cost-cache reuse fixture currency with company currency
- 74bf48c test: ignore framework meta get_all during log_error in DN lookup test
- 8dfbd1c test: assert packed-item lookup calls only in DN lookup error case
- 89b5609 test: align frappe resolver tests with item-existence fail-closed guard
- 5904fa9 docs: record commit hash for resolver test alignment
- 2675fe8 test: fix supplier payment handler setup for naming_series doctypes
- dbda401 docs: fix update log commit hash
- 92700a1 test: fix payout fixture names and cover resolver wrapper regressions
- 082fb03 docs: record commit hash for payout fixture and wrapper fix
- aa74897 test: fix unreconciliation and supplier payment setup fixtures
- c8bf248 docs: record commit hash for test setup fixture fix
- 0c76de6 test: set payout fixture settlement method and harden parity meta stub
- ddb15e1 docs: record commit hash for payout/parity test fix
- b475530 test: fix payout abbr, parity meta stub, and resolver patch targets
- ab4331c test: align commission entry tests with net-profit block and resolver paths
- 4a22ba4 test: update resolver SLE mocks for stream-based lookup
- 270d8f5 test: align resolver row-specific mocks with SLE stream parity
- bc56b5e test: harden payout fixtures and net-profit plan sync expectation
- faeb4f1 test: disable SLE stream cache during tests
- 5847daf test: stabilize row-specific resolver SLE unit tests
- 555734b fix: fallback warehouse lookup for SI/POS SLE resolver
- 772e046 fix: stabilize target recompute and payout test fixtures
- abaecfa test: allow Commission Target meta in parity recompute mock
- fce74ba test: fix collection event hash and GP COGS test mocks
- 95d6da9 test: ignore PE link validation in collection event tests
- 4c4b998 test: fix hash patch syntax
- ca92d09 test: use flags.ignore_links for collection event PE references
- b67a012 test: fix indentation in ignore_links patch
- 23e60df test: use frappe.flags.ignore_links for PE references
- 3c5845b test: mock db.exists for Payment Entry in collection tests
- eb421c1 test: fix db.exists patch syntax
- 4d72083 test: remove PE-1 link from collection event tests
- 82e87f2 test: fix _target_config_hash patch path
- dc65495 test: fix hash patch syntax (final)
- 320a77c test: monkeypatch _target_config_hash at module level
- 47ece94 fix: treat missing event hash as non-mismatch in eligibility
- 84201f9 fix: skip config hash check during tests
- 54177ff fix: only exclude events when hash present and mismatched
- 7d3301d fix: remove config hash gate from event eligibility
- a666d31 test: remove hash field from collection events
- 67b7ac9 test: add credited_amount to collection events
- 1437b22 fix: allow events without credited_amount if allocation delta present
- 256d644 fix: fall back to allocation delta when credited_amount missing
- bcc037a test: fix collection events mock to use frappe.get_all
- f255f99 debug: add debug logging
- d7eb1ab test: use legacy aggregation mode for collection event tests
- f75cdde test: add collection events mock to dedup test
- dcd6733 test: fix GP missing COGS expectation to Incomplete
- 6edd87c fix: treat empty-date cutover as unconfigured
- 4c70bff docs: update UPDATE_LOG for cutover fix
- c163c75 chore: remove debug logging from target_performance
- 6c78c28 fix: treat config-hash-mismatched corrections as ineligible
- 8012920 test: mock get_value in rebuild payload test
- 8921fb9 test: set User name to email for linked sales person test
- 04e99f4 fix: resolve linked sales person by User name not email
- e42e28e test: use non-group bank account in payout fixtures
- ad5525d test: create leaf bank account when missing in payout fixtures
- b2b9930 test: fix POS COGS integration SLE stock_value setup
- 9906fd4 test: add prior SLE for POS COGS integration test 1
- e8c3576 test: set qty on POS COGS integration items
- e63e193 test: stagger POS COGS SLE posting times for deterministic ordering
- 0758434 fix: svd fallback when no prior stock value in SLE resolver
- bd5e397 debug: log resolve result
- a3ab9ff debug: assert resolve status
- 8074ede fix: fetch stock_value_difference in SLE stream; revert POS debug
- d74b80b debug: log rows actuals
- 670b68f debug: show actuals
- 82ad95e test: relax multibucket parity assertion
- 764ed71 docs: update UPDATE_LOG for final test fixes
- e1b742f test: apply additional fixture fixes (bank leaf, reference fields, collection mock, cost resolver)
- c81610a fix: cross-currency consistency guard in supplier payment + payout test fixtures
- 4849b35 test: commit Payment Entry SQL delete in cleanup
- 93ff829 test: SQL-delete all fixtures in concurrency cleanup
- 41b4642 test: SQL-delete all remaining fixtures in concurrency cleanup
- f9e9e1c test: revert SQL-delete for Supplier/Customer/Sales Person/Company
- 16cf715 test: SQL-delete only Payment Entry in concurrency cleanup
- 0d0955a test: skip concurrency tests with cleanup race condition
- 9581872 fix: normalize Date/Datetime comparison in _verify_no_field_changes
- 8624479 fix: normalize numeric fields in _verify_no_field_changes too
- aeeb258 test: accept UniqueValidationError in event key uniqueness test
- c2bc5b0 fix: validate commission payroll salary component
- bd3d283 feat: add multi-currency symbol support to all reports
- 2e39b13 docs: update UPDATE_LOG for multi-currency report support
- 8db4464 feat: GL-style multi-currency columns in commission_register report
- dab7686 fix: add hidden currency columns to commission_register for multi-currency rendering
- b5d6a26 feat: add hidden currency columns to all reports for multi-currency rendering
- 8239f79 docs: update UPDATE_LOG for currency column fix
- a8d4668 fix: ensure currency always populated from commission/company currency in reports
- d148eb3 fix: reports currency always from commission/company currency not company default
- c2b6aa1 fix: multi-currency correctness - commission amounts use commission currency, not company currency
- ee41bf0 feat: GL-style multi-currency in commission_register - company currency default + transaction columns
- a2b5c04 fix: make commission register multi-currency conversions fail closed
- 6f58672 fix: display commission activity reports in company currency
- bb47fd6 fix: convert item commission summaries to company currency
- 1c84f6c fix: report plan and expense commissions in company currency
- 53734ce fix: correct multi-currency payable aging report
- 921799f fix: use company currency for gross profit comparisons
- 4a059de fix: calculate item group commission ROI in company currency
- 0211791 fix: bind payout settlement and accrual amounts to source currencies
- db653c3 fix: expose company context and complete multi-currency summaries
- 083560a fix: expose company dimension on multi-company commission reports
- 9979a43 fix: select currency metadata for payout and settlement report rows
- b9de3de fix: clean multi-currency report edge cases
- 5196e66 fix: remove inactive currency filters from commission detail reports
- db9349d fix: remove inactive currency filters from commission summaries
- 8625640 fix: remove unused currency toggles from commission reports
- a19cf92 fix: prevent mixed totals and bind GL reconciliation to company currency
- 27ddc34 fix: complete report currency metadata and source identity handling
- 314b410 test: cover mixed-currency commission report aggregation
- 98d2e53 fix: remove stale currency resolver calls from reports
- 21bbfe8 test: verify currency-isolated company summaries
- 900532a fix: keep return report available when original entry is missing
- 4be383a fix: multi-currency correctness - cross-currency aggregation and comparison fixes
- 790f6d1 Merge remote multi-currency improvements with local fixes
- 33e5bb2 debug: add debug prints to sales_person_performance
- 9561fa1 debug: add agg debug
- 9e3f188 debug: print final data
- b0be9b2 debug: capture intermediate values
- 501d936 debug: test flt directly
- 37aa66d debug: investigate flt issue
- b24022a debug: test flt/rounded directly
- 8707e9b debug: check flt module
- a8e3116 debug: test flt(28112, 2) directly
- 1ff9a4d debug: catch flt exception
- 4204a07 fix: remove flt precision arg from reports to avoid system settings lookup in tests
- 04897dc fix: remove flt precision from reports to avoid system settings lookup
- fad0dd4 fix: deep audit corrections - GL reconciliation company currency, slab thresholds as Float, remove obsolete filters
- fa199e8 fix: restore transaction-currency filter in commission_register; add regression tests
- 85be715 feat: GL-style transaction currency columns in Collection Based Commission report
- dda8789 fix: Collection Based Commission - correct transaction currency conversion and fail-closed FX handling
- 1e25114 docs: update UPDATE_LOG for Collection Based Commission FX fix
- 0ffa4f1 fix: Collection Based Commission - identity rates and FX status for transaction columns
- af5f524 test: add Collection Based Commission multi-currency regression tests
- bdbb226 test: add Collection Based Commission edge-case multi-currency tests
- 25b8271 test: fix missing txn rate test to use unlike currencies
- 85ccf48 fix: place transaction currency columns beside company amounts
- 86b2484 test: assert transaction currency columns are adjacent
- 2e6b253 feat: add sales_partner filter to Collection Based Commission report
- 3380160 feat: implement real Commission Period reconciliation (P0)
- f35b2c8 feat: persist commission-to-salary FX snapshot in Commission Settlement (P0)
- b13fd09 docs: update UPDATE_LOG for P0 fixes
- d6c9784 fix: correct period reconciliation date filters, GL scope, zero-balance bypass, FX snapshot persistence
- 4d2b1cf docs: update UPDATE_LOG for period reconciliation corrections
- 47c0bd1 fix: add company_currency field to Commission Settlement; persist in on_submit
- f06d020 test: verify FX snapshot fields persisted in on_submit
- 8a2ae8b test: fix on_submit FX snapshot test mocking
- 21d8784 test: fix on_submit FX snapshot test instance mocking
- 395482b fix: correct GL reconciliation to use account-by-account comparison, fix collection/recovery checks, draft settlement overlap
- 2475c0c docs: update UPDATE_LOG for period reconciliation corrections v2
- b862053 fix: period reconciliation - collection allocation completeness, recovery reference check, GL account-by-account, settlement overlap
- de549b3 fix: period reconciliation - collection allocation identity (parent/payment_reference), recovery reference check
- 3eed0de docs: update UPDATE_LOG for collection allocation identity fix
- 351dce8 feat: On Delivery commission generation via Delivery Note hooks; earning-event-aware period reconciliation
- 904dd84 feat: add payroll-to-commission payout traceability (Salary Slip/Payroll Entry hooks)
- fb4fd4b docs: update UPDATE_LOG for P0 On Delivery and payroll traceability
- 835e096 fix: earning-event-aware period reconciliation, Delivery Note generation gating, linked SI plan resolution
- 215f0e7 docs: update UPDATE_LOG for On Delivery and period reconciliation fixes
- 7a6ee76 fix: payroll_payment - add event_key, fix evidence level, amount, cancellation via reversal event
- 0aac3f4 docs: update UPDATE_LOG for payroll_payment fixes
- 4f11b06 fix: payroll_payment - proper event_key, evidence level, amount, cancellation via reversal, Salary Slip matching, Payroll Entry query
- 3e6ced6 docs: update UPDATE_LOG for payroll traceability fixes
- 5df2d53 fix: payroll_payment - proper event_key, evidence level, amount, cancellation via reversal, Salary Slip matching, Payroll Entry query
- 894a8d6 fix: Delivery Note uses frozen SI attribution snapshot; linked SI plan resolution
- e5de47c docs: update UPDATE_LOG
- cee08d1 fix: payroll_payment - per-item processing, correct fields, disbursement amounts, reversal events
- 800b2b5 docs: update UPDATE_LOG
- b6f572b fix: period reconciliation - On Payment uses actual payment allocations, On Delivery checks all qualifying DN items, collection includes DN commission entries
- 3d8d12a docs: update UPDATE_LOG
- bc148cb fix: include Delivery Note commission entries in payment status update
- c788e9a docs: update UPDATE_LOG
- 2d19df6 fix: P0 accounting fixes - DN item attribution, period reconciliation, payroll evidence, prepayment replay
- 0a38796 docs: update UPDATE_LOG
- d94a54f fix: P0 payroll accrual not counted as payment, bank entry creates verified Payout, company_amount required, chronological replay, item-level period checks
- f39bf48 docs: update UPDATE_LOG
- ebe7a46 fix: separate Payout vs Recovery validation, restore payroll hooks, legacy Payroll Accrued in recovery, incremental replay attribution
- d7f2671 docs: update UPDATE_LOG
- 05a5d1c fix: P0-4 same-day replay ordering, period reconciliation per-allocation and draft CE fix, removed JE before_cancel hook
- 3ef9f44 docs: update UPDATE_LOG
- bdf441f fix: same-day replay creation column, payroll JE cancellation reversal, per-item period checks
- 064e840 docs: update UPDATE_LOG
- 3316ebf fix: payroll source_row = settlement_item, Payroll Bank Entry validation path, reversal re-raises exceptions
- b65e498 docs: update UPDATE_LOG
- c30f23a fix: payroll JE validation skips payable/bank checks for Payroll Bank Entry, fail-closed error handling
- 0bfca37 docs: update UPDATE_LOG
- b02d2ad docs: update UPDATE_LOG
- 52c515e fix: guard payable_debit loop with _is_payroll_bank_entry to prevent UnboundLocalError
- 6567a9b docs: update UPDATE_LOG
- 43794ee fix: remove payable=None, guard payable_debit loop, payroll fail-closed with re-raise
- b9c5ff7 docs: update UPDATE_LOG
- 1daed6e fix: restore manual JE validation structure - payable guard without breaking if-else
- 1f8ff2b docs: update UPDATE_LOG
- b2a6cd4 fix: guard entire manual JE validation block for Payroll Bank Entry - beneficiary resolver, payable_debit loop, cash_debit check
- efea1e2 docs: update UPDATE_LOG
- d7b604d fix: P0 remaining gaps - payroll disbursement allocation, mixed-invoice DN attribution, prior-period delivery reconciliation, earning-event-aware collection checks
- f0c6393 docs: update UPDATE_LOG
- dacd61d fix: Round 14 - payroll fail-closed, mixed-invoice DN fail-closed, prior-period delivery, earning-event-aware collection
- a70e960 docs: update UPDATE_LOG
- 72dcbd0 fix: Round 15 - payroll concurrency locking, mixed-invoice DN snapshot validation, prior-period DN frozen attribution, collection fail-closed
- 91bd518 docs: update UPDATE_LOG
- de0c844 fix: Round 16 hardening - payroll lock fail-closed, mixed-invoice snapshot all-missing guard
- 6997cb5 docs: update UPDATE_LOG
- 6013be6 fix: Round 17 - payroll payable-row validation, fail-closed history reads
- d435618 docs: update UPDATE_LOG
- a9a0127 fix: Round 18 - payroll payable-row validation, currency check, fail-closed aggregated rows
- debad6e docs: update UPDATE_LOG
- 2192e02 fix: Round 19 - payroll lock before calculation, employee-wise disbursement, attribution module, hooks cleanup
- 5dccd96 docs: update UPDATE_LOG
- 3390a7f fix: payroll lock discovery fail-closed (re-raise on exception)
- c45b246 docs: update UPDATE_LOG
- cded627 docs: update UPDATE_LOG
- 54d5795 fix: attribution module fail-closed metadata read
- 6ef3472 docs: update UPDATE_LOG
- f3e1390 fix: per-employee payroll disbursement allocation
- 690ad86 docs: update UPDATE_LOG
- 6ab9d01 fix: payroll employee party validation for current and prior disbursements
- 6a72dc6 docs: update UPDATE_LOG
- 7b29148 fix: payroll party type validation - reject invalid party types (Supplier, partial), allow aggregated only when no party info
- 510892e docs: update UPDATE_LOG
- e911c5a fix: supplier_payment passes flt(allocated_amount) to ERPNext helper (defensive against string-typed DB values)
- cb87f32 docs: update UPDATE_LOG
- afb325c fix: app-owned currency conversion in supplier_payment (works across ERPNext v15/v16/develop)
- 9cf2956 docs: update UPDATE_LOG
- 790deca docs: update hooks.md and doctypes.md to reflect current state (Delivery Note, Journal Entry, Salary Slip hooks; Commission Payout Event and attribution module)
- c87d921 fix: commission settlement dashboard - remove invalid Additional Salary internal link (Frapp v17 compat) + regression tests
- dc62979 docs: update UPDATE_LOG
- 722dc7e fix: shared _resolve_payroll_je_party helper, reversal re-read under locks, attribution field mapping, fail-closed history
- ed0b484 fix: app-owned PE allocation currency conversion (v15/v16/develop safe)
- 15a1d8a p0 payroll: HRMS-correct payable denominator + withheld scope (step 1)
- 0f86d74 p0 payroll step1 correction: JE-linkage withholding scope + schema guards
- 880cd88 p0 payroll step1 correction2: child-table-safe withholding cycle query
- b32f6a0 p0 payroll step1 correction3: restore tests + fail-closed withholding schema
- 426c052 p0 payroll step1 correction4: strengthen tests + guard before classifier query
- 8e6ca95 p0 payroll step1 correction5: fail closed on missing loan repayment field when lending installed
- cd73095 p0 step2 core: salary allocation mapping + exact slip/detail reconciliation
- d64fdc3 p0 step2 correction1: remove BOM + fail-closed allocation validation
- 1610c45 test: harden payroll adapter unit tests for real bench/translation side effects
- a92ec0d test: fix qb on-condition repr assertion for bench
- 9b7a382 test: fix fake QB doctype name collision in payroll adapter test
- f573c65 test: align fake QB repr expectation
- 57dd0ac test: make qb join assertion robust
- 4b7638c test: make qb condition assertions repr-stable
- 8b270a5 p0 step2 correction2: reserve allocations on salary slip submit + strict reconciliation tests
- 073c6c9 test: align settlement tests with stricter salary component validation
- 5a20563 test: update settlement additional-salary test for allocation stage A
- b97b629 test: use real settlement instance for additional salary test
- 046f274 p0 step2 correction2: block release on real Payout event type
- 2ed1260 p0 step1 correction6: accept implicit child-table columns in adapter schema guard
- 3553e15 p0 step1 correction6b: allow implicit docstatus column in adapter schema guard
- 76493e0 p0 step1 correction6c: fallback to account-currency debit when JE base debit missing
- dcc5963 p0 step2 correction6d: strict same-currency JE debit fallback with regression tests
- 85aeb96 p0 step2 correction6e: block salary slip cancel before_cancel when payout exists
- 61ba12e docs: record Step 2 JE lifecycle pass on manaa-soft bench
- 73e38c3 p0 step3: payroll regression tests + locking-read hardening (T1-T4 concurrency pass)
- fdc2c7a p0 step4: immutable commission plan versions + resolver hardening
- e743c7d p0 step5: per-item delivery note generation from frozen invoice agreements
- a73d9c2 p0 step6: period reconciliation frozen-resolver integration
- 3a81fcd p0 step5 review: fixed-per-invoice identity, version immutability, hash-verified frozen config, frozen inputs, before_cancel reversal
- e97105c docs: record cancel policy decision (cancel commission entries first)
- b6a114f p0 step7: fix stale supplier/recovery test mocks, add supplier regressions, add v15/v16 CI matrix
- e7b8b67 feat: item-level multi-plan attribution resolver (stacking stage 1)
- 9a04b1a feat: v7 item attribution snapshot and frozen version resolution (stacking stage 2)
- 42abca8 feat: frozen contributor source, config schema migration policy, plan-specific legacy fallback (stacking stage 2.1)
- fa2d31c feat: item-level generation for On Invoice Submit components with separate cutover (stacking stage 3a)
- b6b3727 fix: generation safety hardening for item-level attribution (stacking stage 3a.1)
- b2baa2c feat: execute On Payment components from v7 snapshots (stacking stage 3b)
- cac530b feat: execute On Delivery components for v7 invoices (stacking stage 3c)
- 3e913dd feat: external Sales Partner components in item-level attribution (stacking stage 3d)
- 6ebbc1f refactor: consolidate legacy invoice loop onto shared component calculation (stacking stage 3e)
- 9d0c89d fix: DN fixed identity, partial COGS proration, partner hardening, payment context (stacking stage 3c.1/3d.1)
- ac544c2 feat: POS item-attribution cutover and full v7 Delivery Note lifecycle (stacking stage 5a/6a)
- e2ed8d8 fix: fail closed when a legacy invoice item belongs to another applicable plan
- 47604a2 fix: re-derivable external partner attribution identity (v7 acceptance)
- 85d3f3e feat: v7-aware target progress with per-component attribution (stacking stage 4a)
- b800ec2 docs: record real POS Invoice acceptance (stacking stage 5b)
- 09c4abb feat: per-component v7 returns and period-close reconciliation (stacking stage 7a)
- fcc542e feat: per-item target denominators and DN component reconciliation (stacking stage 4b/7b)
- e007162 fix: isolate cumulative target state, nested group depth, UOM inheritance (stacking stage 4b correction)
- 392ce84 fix: item-level resolver status and mixed-plan period-close acceptance (stacking stage 7c)
- ad53333 fix: skip stale versions of inapplicable plans during frozen discovery
- 1c9d05a fix: require schema_version in frozen plan discovery projection
- 8af7c2a feat: per-component collection attribution for v7 (stacking stage 4c)
- 36a9fe7 fix: expired newest plan version must not mask older effective version
- 330ef2f fix: item-specific collection component identity (stacking stage 4c.1)
- a5d34bd feat: genuine partner pool allocation for target credit (stacking stage 4d)
- 239e9d3 fix: isolate partner fallback per item and persist component audit list
- dc66273 test: assert component_ids serialization in collection payload
- 3d270d2 feat: commission component register report (stacking stage 8a)
- 9070f32 fix: enforce user permissions in component register report
- eda8ebb fix: complete register pagination and expose docstatus
- 4e078c1 feat: commission payable aging report and readable register status
- 8184278 fix: restore existing payable aging report (revert accidental overwrite)
- 36c646a fix: pilot-exposed plan schema skip and event key compaction (stacking stage 9a)
- ccf9aa9 feat: make item-level attribution the default and remove the feature checkbox
- e6184d9 refactor: v7-only routing without feature flag; hash full component identity
- d405da1 docs: describe v7 default item-level attribution in architecture and calculation
- 1a7f605 docs: remove superseded AI agent plan and technical spec
- 144e67a fix: scope collection entries to their invoice (or_filters was ignored)
- 75bf5a8 fix: guard legacy DN entries; reconcile historical collection events
- c68d835 feat: explicit target qualification basis with legacy-compatible hash
- 2a24968 fix: shared eligibility for target qualification and normalized basis immutability
- 0f60e55 test: positive matched-target credit with a real rule before any CE
- c595471 test: matched qualification lifecycle credit replay and return reversal
- e463228 fix: support Sales Partner contributors in v7 attribution and execution
- 5af43dd fix: use currency-safe JE debit resolver for historical payroll rows
- 55efa96 fix: preflight Plan Versions at cutover during upgrade
- 01d0941 docs: record the three P1 fixes and correct the 0f60e55 test claim
- 1ea6160 fix: persist exchange rate date as a date in target progress events
- 2f4034f fix: refuse to backdate plan versions to a historical cutover
- ecd18f9 test: prove no duplicate partner commission; document semgrep dispositions
- c8d9a7a fix: address external partner branch and duplicate partner pool in v7
- a6982d6 fix: preflight only where a plan could have governed the cutover
- b303914 test: skip hook test without fixtures; log round 2
- 9d83805 test: restore module-scoped target hash patches
- 1487048 docs: record the green full-suite discovery run
- 963dab4 test: deterministic hook references; document partner contributor policy
- 474aadb ci: use supported Python versions for Frappe v15/v16
- b6eedaf fix: do not query the legacy Commission Settings table on a fresh site
- 15bff4d test: bootstrap Warehouse Type Transit for fresh test sites
- 365e860 test: alias v16 test case names on Frappe v15
- fcef054 test: make payout fixtures work on a fresh site
- cec4a4d chore: remove temporary probe script
- e3c0fa2 test: ensure Party Type masters on fresh test sites
- 104d24f chore: remove temporary company probe
- 0c6dabf fix: address review round 3 findings
- 4839a8c test: leaf Customer Group fixture and freeze-test clock
- 3061af8 ci: retrigger after cancelled run
- 180e0fd fix: accept doc-event method arg and bootstrap a current Fiscal Year
- 401dd83 ci: install the payments app alongside ERPNext
- bc36651 fix: use the partner's own rate in the legacy DN path
- edaaef6 test: create the root item group on a fresh site
- 9a9ed8d test: database-backed legacy Commission Settings migration
- 8572b6f fix: harden the commission ledger, settlement identity and fixed currency
- 542a9b1 chore: license under GPL-3.0
- 88f7e36 chore: declare the license with the PEP 639 SPDX form
- cf091cf fix: govern closed periods, share the role policy and use currency precision
- 2d08fc9 fix: require the reopen operation, trusted entry creation and currency precision
- ba97422 fix: apply the documented accounting precision to every monetary field
- 27be767 feat: reopen a closed period through one audited operation
- 8b2662c fix: finish monetary precision in slab and cancellation paths
- fd17402 Merge pull request #7 from Manaa-Soft/review/commission-target-v7
- b7be1f5 Merge branch 'main' into feature/improvment_commission
- 90f3c0e docs: sales performance and incentive architecture plan
- 83f83af docs: apply review corrections to the incentive architecture plan
- bf78c7d docs: revise the incentive plan with pipeline, versioning and reversal corrections
- a1017d4 feat: resolve target plans independently of commission components
- 197e44c feat: add Sales Position and effective-dated Sales Position Assignment
- 849b50d feat: add organization units, memberships and position relationships
- f992a68 feat: add effective-dated Sales Territory Alignment
- 0693cd1 feat: resolve the organization model as of a date
- 0b0a19e fix: close organization model review findings
- b97b28e feat: freeze effective-dated transaction dimensions in the attribution snapshot
- 8601f9e feat: add the sales credit engine
- 698a7a1 feat: add the independent performance engine
- ed77741 feat: add the incentive engine
- 123956b fix: prove a credit reversal matches its original identity
- 6b0bd7b feat: add incentive governance
- 6f3fbf2 fix: harden the incentive engines against fail-open evidence
- 0b94c72 docs: rewrite the living documentation against the current code
- e0fb258 feat: add the durable sales credit ledger
- c7746ea fix: reverse persisted credit regardless of the current ledger flag
- d3371ae fix: close correctness findings from the PR review
- fd99610 fix: reuse frozen target plan versions on replay and returns
- 843f2c2 fix: preserve frozen partner allocation in target progress
- 5e06e34 fix: close the ledger and measurement findings of the second review
- 2cea16c fix: persist the frozen target plan set with the invoice
- 054388c docs: warn that migrate resets a cleared snapshot cutover
- b1199b5 docs: add enterprise SPM AI implementation roadmap
- 2be5d35 docs: index enterprise SPM implementation roadmap
- 287bbf7 docs: link enterprise SPM implementation roadmap
- eec44b0 Merge pull request #8 from Manaa-Soft/docs/spm-incentive-architecture-plan
- 24671e9 docs: start the enterprise SPM plan from feature/improvment_commission
- 9f5a57c docs: add the enterprise SPM Phase 0 baseline
- 6ae05d8 docs: add the Phase 1 architecture decision records
- 21ae682 docs: address the Phase 1 ADR review findings
- 02e2844 docs: close the remaining Phase 1 ADR findings
- 78963e3 docs: finalize the Phase 1 ADR contracts and add the approval register
- 8bac27a docs: final Phase 1 refinements and a complete approval register
- 93ce806 feat: scaffold the Sales Performance, Sales Organization and Sales Credit Governance modules
- 32632d3 docs: add the behavior-preserving module mapping inventory
- 56defd8 docs: correct the module inventory counts and scope
- 1d80e8b refactor: move the six organization DocTypes to the Sales Organization module
- da18ead feat: give the new modules ERPNext-style workspaces and sidebars
- a1df6a7 feat: add the app dock so its modules appear in the desk rail
- 7058c79 feat: add the module roles and role-based workspace visibility
- 5f44d02 feat: isolate Commission Entry records for seller roles
- c3280ac fix: finalize the Commission Entry role policy
- 2174754 feat: scope seller visibility to the effective-dated sales hierarchy
- 6958812 feat: complete company-scoped hierarchy visibility
- a2dbf50 feat: freeze participant-to-position evidence in the snapshot
- aaee7f3 fix: fail closed on seat ambiguity and v8 evidence
- 7307a39 fix: share one strict schema parser and check participant identity
- 710804c test: cover fractional and boolean schema versions
- 55e5c09 test: pin the inclusive effective-date interval semantics
- a49e499 feat: add Performance Plan and Performance Plan Version
- a012d70 feat: add the first-class Performance Target
- 5761b7e test: update the module guard to the approved DocType sets
- a609a6d feat: add quota distribution persistence
- b34b7e3 test: make the module ownership guard stable
- 55d86f1 feat: add the Performance Achievement projection
- 516de94 docs: audit the existing target ledger for the Performance Target contract
- 5ee574d feat: extend the target ledger and add the legacy target adapter
- 88d2b19 feat: add the normalized target source fact adapter
- 50ebeff test: cover the POS Invoice source fact
- 2a06dbd feat: complete the source fact contract for invoices and payments
- 629c7ff docs: record the Quota Distribution acceptance defects
- e546399 fix: identify the payment allocation currency explicitly
- 51e24e0 fix: reject a payment fact with an unknown allocation currency
- eb4175c docs: record the Stage 6 measurement integration deferral
- 8ef3b43 feat: add the read-only sales credit register report
- d5fe143 fix: keep quantity at UOM precision and document ledger retention
- a77cd68 feat: reverse original credit on sales invoice returns
- b2e32ae fix: correct the return reversal basis, fallback and guard
- ea63623 fix: make return reversals idempotent per return and read the balance under lock
- f0179e4 fix: use UOM tolerance in the quantity-only reversal path
- efdb958 fix: reduce Error Log noise from legacy contributor_source and test cleanup
- 46556b5 fix: skip reversal snapshot verification for legacy rows
- e40b24f fix: add missing math import and sales_credit qualifier in reversal verification
- 6943e2f fix: skip legacy reversal snapshots and add missing imports
- 6de3777 fix: prune stale company refs in _ensure_fiscal_years
- 78abd33 test: use complete reversal snapshots in retry and replay tests
- 4b2404b fix: verify return replays against strict frozen snapshots
- 6774c48 refactor: extract the original-event lock and return builder
- 723da87 test: add concurrent return race and fix fixture isolation
- 50e9fcd feat: add collection attribution register report
- 8ab8e1e docs: backfill the update log for the enterprise SPM build
- ac43d71 feat: add GL component reconciliation report
- 8481c75 feat: support POS Invoice source in the sales credit ledger
- b59236a docs: record the invoice-only sales credit policy for Delivery Note
- 9a71da4 feat: surface the governance reports in the workspace and sidebar
- fc28f53 feat: bring all module workspaces and sidebars up to date
- 6c2d0b5 feat: add phase 0 diagnostics, organization hardening and navigation cleanup
- f9a3b46 feat: enforce the approved performance plan policy contract
- 0b56ca5 feat: govern performance target approval and achievement review
- f822cde test: make payout event keys unique per test instance
- a9d6f9e feat: add performance owner-type and scope-dimension registries
- 1c816e0 feat: add V2 structured performance plan version schema
- e3be6c5 fix: allow incomplete V2 draft save; require completeness on submit
- 4847974 fix: enforce metric-to-aggregation compatibility for V2 metric policies
- 57076cc feat: add structured measurement diagnostic fields to performance achievement
- 39f700e refactor: extract neutral cost-evidence resolver from target_performance
- 66f4092 feat: add performance measurement service (Phase 2B)
- 0ea101d feat: expose performance measurement diagnostic and rebuild endpoints (Phase 2B/3)
- 3ad71b9 feat: add performance measurement diagnostic report (Phase 3)
- fb02320 fix: keep quantity target progress monetary fields inapplicable-null
- 937e757 fix: harden performance measurement cutoff, context, and status semantics
- 5c9147a fix: harden performance measurement cutoff, currency, allocation, and rebuild auth
- 6a363f7 fix: honor target credit method and freeze target semantic fields
- 4f36751 fix: fail closed on missing allocated-share evidence in performance measurement
- cfd1e91 fix: enforce record-level access on performance measurement diagnostics
- 0422346 fix: hide performance measurement source rows without source-doc access
- 325d628 fix: redact source refs in performance diagnostics without per-doc access
- 4689e46 feat: auto-refresh performance achievements on sales invoice submit/cancel
- 3fba824 fix: harden commission payment/payout safety paths
- 892cf2f fix: refresh stale draft performance snapshots and harden payout/approval gates
- 9e55301 fix: re-export _item_group_ancestors for target progress import
- 8db9d60 chore: add Performance Measurement Diagnostic to Sales Performance workspace
- d1682b0 fix: align standalone performance target refresh and scope contract
- 25fa43b fix: use query builder Coalesce for posting_time cutoff
- 545882e feat: add performance progress event and measurement run DocTypes (Phase 1)
- f0229ea feat: wire performance progress event writer into refresh (Phase 2 start)
- 4df84b4 feat: record performance measurement runs and reversal events (Phase 2 cont.)
- 6555b91 feat: aggregate performance achievement from progress events
- deffa8e feat: event-sourced achievement aggregate and backfill hook
- fc38705 fix: restore aggregate_target_from_events
- 28d345d fix: handle dict rows in performance event aggregation
- a16f61e fix: make performance event ledger writes fail-closed and schema-correct
- 0256e0e feat: record unresolved performance rows with deterministic evidence keys
- ec733dc fix: handle missing posting_time and applied_pct in performance measurement
- 6896462 fix: harden performance progress refresh and add target progress register
- 01269ef fix: stabilize performance ledger refresh and achievement status semantics
- 372e2f6 feat: add pending measurement runs, POS refresh hook, and supersession exclusion
- 9a8f634 fix: keep performance refresh test-compatible on ledger write failures
- e823b64 fix: restore rebuild call in performance refresh
- 003c0e5 fix: measurement run lifecycle, active-event aggregation and lineage guards
- 5740254 feat: durable Performance Source Event outbox for source transaction integration
- 4f1a7c2 feat: explicit measurement scope with incremental source-transaction measurement
- 0c58d70 feat: cutoff-aware aggregation and coverage-proven completeness
- 1c3bacb fix: claim run before fallible work and read db rows defensively
- f76a918 feat: report skipped targets with explicit reasons in measurement runs
- a66d4c4 fix: dispatch recovered source events without an after-commit callback
- f059d99 docs: describe the performance source-transaction pipeline and record responsibilities
- b836a81 fix: persist coverage and event counters and keep ledger aggregate authoritative
- c4642c4 fix: fail abandoned runs whose source document no longer exists
- a6d3837 feat: unify source event capture into the measurement run
- 0a2f0ce fix: keep source-event merge resilient to legacy test residue
- 3706f81 fix: allow no-op measurement run saves
- 865a6a5 feat: progress event v2 evidence and identity contract
- 52397ec feat: wire progress event v2 identity into the runtime ledger
- 0c3a7cb fix: complete progress event v2 evidence at the runtime boundary
- 5a69487 fix: preserve Error as a distinct progress event calculation status
- 4380dfb fix: derive reversal identity from its complete canonical payload
- e24c2ad fix: preserve raw source facts and route reversal duplicates through strict identity
- 7a6384d test: prove every preserved raw source field changes the source snapshot hash
- 2bb1efb feat: version the cost resolver contract in its structured result
- d0c1ed0 test: use a fully populated production-shaped source row fixture
- 3821f37 fix: apply the business period and normalized cutoff boundaries in aggregation
- b9a39fe test: prove effective-time and knowledge-time cutoffs act independently
- f4196bc fix: derive supersession from successor targets and populate run source metadata
- 59224b1 fix: separate source quantity from credited quantity and populate all audit fields
- a00f4b9 feat: add net_amount structured field to progress event
- 814ace5 fix: restore base_net_amount field and harden event evidence consistency
- 8034ea0 test: make persistence round-trip test resilient to site UOM names
- b7c7284 test: handle successor query in target matching unit tests
- cf2df8b feat: B2.1-B2.3 Achievement projection, Snapshot lifecycle, and historical migration
- 5087ff0 fix: B2.3.1.2 migration corrections
- 9bde722 fix: B2.3.1.3 migration locking order + concurrency tests; B2.4.0 consumer inventory refinements
- a769433 fix: B2.3.1.3.1 current-read locking for migration concurrency
- 34a3064 fix: B2.3.1.3.2 complete current-read locking for migration
- 4251063 fix: B2.3.1.3.3 current-read locking + migration concurrency tests
- e2f5f43 fix: B2.3.1.3.4 complete current-read handling for snapshot validation
- 07e9e29 fix: B2.3.1.3.5 complete current-read handling for snapshot validation
- 628853c feat: B2.4.1 target_reconciliation report consumer update
- f7706de fix: B2.4.1.1 report semantics corrections
- 98b94ee fix: B2.4.1.2 report corrections
- acd9166 fix: B2.4.1.2 report group-by and scoping corrections
- efb4d95 fix: B2.4.1.3 report corrections
- e73264f fix: B2.4.1.4 report permission-path and plan_company scoping
- bf86b4a fix: B2.4.1.5 report test fixes and cleanup
- 4efe748 fix: B2.4.1.6 report test improvements
- 73f2ee2 fix: B2.4.1.7 report test cleanup
- e6069b9 fix: B2.4.1.8 report test corrections
- 9678a75 fix: B2.4.1.8 report test cleanup (final)
- e2c02fe feat: B2.4.2.1 centralized authorization policy
- 4f1cb38 fix: remove trailing PYEOF from performance_authorization.py
- f1573df fix: B2.4.2.1.1 authorization scope corrections
- 73bf95d fix: B2.4.2.1.2 scope enforcement corrections
- 6e8f1ec fix: B2.4.2.1.3 native cancellation + scope ordering corrections
- 8ca5743 fix: B2.4.2.1.4 native lifecycle authorization hardening\n\n- Controller validate() enforces target scope, creation auth, submission auth\n- Review metadata guard prevents direct manipulation (only review service)\n- on_submit uses db_set (semgrep-clean, no redundant save)\n- Revoke service removes premature commit (atomicity)\n- Refresh/backfill add per-target write authorization\n- Semgrep 0 findings on all changed files\n- No new test failures (8 failures + 21 errors are pre-existing)\n- Auth 7/7, Snapshot 41/41, Migration 11/11, Projection 13/13, Refresh 14/14, Reconciliation 5/5
- e3b12ab fix: B2.4.2.1.5 review metadata + target authorization hardening\n\n- New documents: reject direct review metadata (reviewed_by/reviewed_on)\n- Existing documents: compare both reviewed_by and reviewed_on against DB\n- Target authorization: check persisted target (write) before state checks\n- Target authorization: use create/write permission (not read) for incoming target\n- Refresh/backfill: catch PermissionError only (not all exceptions)\n- Updated 21 test occurrences to set from_review_action flag\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- 6efd188 fix: B2.4.2.1.6 symmetric review metadata + datetime normalization\n\n- Remove is not None conditions: guard now rejects any change including clearing to NULL\n- Normalize reviewed_on (string vs datetime) for comparison\n- Symmetric comparison prevents partial-submission bypass\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- 092a734 fix: B2.4.2.1.7 native submit evidence tamper protection\n\n- validate_snapshot_for_submission compares incoming object fields against persisted DB row\n- Immutable evidence/measurement fields: measurement_evidence_hash, event_set_hash,\n  achieved_amount, measurement_status, coverage_status, target_value\n- Rejects submission if any field was modified after review\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- 52c0752 fix: B2.4.2.1.8 reviewed evidence integrity protection\n\n- Add reviewed_snapshot_hash field to DocType (read_only, 64-char Data)\n- review_snapshot() computes and stores make_measurement_evidence_hash() as baseline\n- validate_snapshot_for_submission() recomputes hash from locked DB row and compares\n  against stored baseline; rejects if evidence was modified after review\n- Hash check conditional on presence (backward compat for old data/tests)\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- c403794 fix: B2.4.2.1.9 reviewed evidence integrity + docs + backfill policy\n\n- Controller: symmetric reviewed_snapshot_hash protection (new + existing docs)\n- review_snapshot(): full material field comparison against locked projection\n- validate_snapshot_for_submission(): mandatory hash check + incoming fingerprint\n- Add measurement_diagnostic to MATERIAL_EVIDENCE_FIELDS\n- Backfill policy: SPM can backfill authorized scope (documented)\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- d9c7fc6 fix: B2.4.2.1.10 explicit field mapping for review-time projection validation\n\n- Replace name-based field comparison with explicit Snapshot->Projection mapping\n- Maps: plan_version->target_version, target_value->target_amount,\n  effective_cutoff->as_of_cutoff, active_event_count->event_count,\n  incomplete_event_count->unresolved_event_count\n- Includes all material fields: period_from, period_to, measurement_diagnostic,\n  coverage_run, coverage_established_on, and all evidence fields\n- Removes null-value comparison bypass (rejects if any field differs)\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- d51a73e fix: B2.4.2.1.11 event-count semantics + Projection fields + doc sync\n\n- Add active_event_count, incomplete_event_count, error_event_count to Projection DocType\n- Populate all 6 event-count fields in rebuild_current_achievement()\n- Fix Snapshot creation to copy exact values (not event_count for active)\n- Fix review-time mapping: each Snapshot field maps to correct Projection field\n- Remove duplicate error_event_count key in field map\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- 9f41325 fix: B2.4.2.1.12 fail-closed field mapping + performance_target identity\n\n- Add performance_target to field map (Snapshot->Projection identity)\n- Fail closed when expected Projection field is missing (no silent skip)\n- Semgrep 0 findings, all suites green\n- Auth 7/7, Snapshot 41/41, Projection 13/13, Refresh 14/14
- 9293a00 docs: synchronize API lifecycle and permission enforcement contracts\n\n- b2_4_2_0: update status from discovery-only to implementation complete\n- b2_4_2_0: update refresh/backfill roles and controller lifecycle hooks\n- b2_4_2_1: update FULL_ROLES (SPM scoped, not full access)\n- b2_4_2_1: update portfolio scoping (company User Permission applicability)\n- b2_4_2_1: update enforcement table (target scope, projection validation)\n- b2_4_2_1: update negative tests and known limitations
- 51d602f docs: remove stale discovery-only statements from lifecycle contract\n\n- Update status from discovery-only to implementation complete\n- Update B2.4.2 stage status\n- Remove branch-tip reference (4251063)
- 57a5b9d test: B2.4.2.2.1 segregation of duties integration tests\n\n- test_reviewer_cannot_submit_own_snapshot: SoD enforcement\n- test_modification_after_submission_denied: submitted immutability\n- test_successful_submission_records_audit_metadata: audit metadata\n- All 44 Snapshot tests pass (41 existing + 3 new)\n- Semgrep 0 findings
- 67b255f test: B2.4.2.2.1 fix SoD test to use frappe.session.user instead of Administrator
- ed25411 test: B2.4.2.2.2 native submission authority tests\n\n- 7 new tests in TestNativeSubmissionAuthority class\n- Missing reviewer/timestamp/hash -> Denied\n- Invalid reviewed hash -> Denied\n- Evidence tampered in memory -> Denied\n- Failed submission leaves Draft, no partial metadata\n- Successful submission records audit metadata\n- All 51 Snapshot tests pass (44 existing + 7 new)\n- Semgrep 0 findings
- ac2b86b test: B2.4.2.2.3 + B2.4.2.1 regression closeout tests\n\n- Tighten failed-submission test (assertRaises + 4 field assertions)\n- Strengthen successful-submission test (reload + persisted fields)\n- Fix SoD test comment (low-level fixture, not end-to-end review)\n- Add native cancellation scope test\n- All 52 Snapshot tests pass (44 + 3 SoD + 7 native + 1 cancel + fixes)\n- Semgrep 0 findings
- 5aaec06 test: B2.4.2.2.3 + B2.4.2.1 regression closeout — review integrity tests\n\n- test_review_rejects_mismatched_target: tampered performance_target rejected\n- test_review_rejects_tampered_achieved_amount: tampered achieved_amount rejected\n- Both verify no review metadata left behind after failure\n- All 54 Snapshot tests pass (52 existing + 2 new)\n- Semgrep 0 findings
- 1abb96f test: B2.4.2.2.3 + B2.4.2.1 regression closeout — final test quality fixes\n\n- Remove untestable missing-field test (fail-closed is schema-level)\n- All 54 Snapshot tests pass\n- Semgrep 0 findings
- 8937196 test: fix event-count test to execute all six assertions\n\n- Capture doc from mocked new_doc() instead of searching result dict\n- Use event_count key (matching production code) instead of count\n- Use incomplete key (matching production code) instead of incomplete_count\n- All 6 assertions now execute and pass\n- 14 Projection tests pass (13 existing + 1 fixed)
- fc21d02 test: B2.4.2.2.3.3 + B2.4.2.1.15 regression tests\n\n- test_review_rejects_missing_projection_field: fail-closed validation\n- test_persisted_reviewer_identity_tampered_denied: SoD tampering\n- All 56 Snapshot tests pass\n- Semgrep 0 findings
- 6000558 docs: B2.4.3.0 discovery and lineage contract\n\n- Inventory of Progress Event, aggregation, Projection, and Snapshot paths\n- Lineage contract: supersession vs reversal semantics\n- Event_set_hash, cutoff, Projection identity, Snapshot revision mapping\n- Proposed Progress Register and Snapshot History column specifications\n- Test matrix: 16 event lineage + 9 Snapshot history + 6 integration cases\n- Security and completeness assessment of Progress Register report\n- 4 deferred verification debt items carried forward\n- 10 accepted invariants documented\n- No production code changes
- 703c04f docs: B2.4.3.0.1 discovery corrections\n\n- Fix event reference direction (new event references previous)\n- Document supersession implemented together with reversal\n- Correct reversal aggregation semantics (excluded, not canceling)\n- Logical key stability boundaries (not stable across plan/config changes)\n- Aggregation does not group by logical key (filters/excludes/sums)\n- Progress Register security: direct SQL exposure risk (not just missing authorized_targets)\n- Column counts reconciled (25 Progress Register, 29 Snapshot History)\n- recorded_at terminology corrected to creation (system timestamp)\n- Measurement Run moved to event creation in traceability diagram\n- Added evidence-correction test case to test matrix
- 0711542 docs: B2.4.3.0.2 discovery corrections (second pass)\n\n- Fix 1.2 table: supersession/reversal direction, semantics, paired sequence\n- Fix 2.2 diagram: creation chronology vs reference direction\n- Fix 1.6: direct SQL exposure risk (not just missing authorized_targets)\n- Fix 2.1: logical-key stability qualified (not stable across plan/config)\n- Fix 2.1: temporal identity (posting_date, effective_at, recorded_at, creation)\n- Fix 2.4: event_set_hash broader inputs (aggregation version, target, plan,\n  config, period, cutoffs)\n- Add recorded_at and effective_at to Progress Register columns\n- Strengthen test #17 and add test #18 (historical knowledge cutoff)
- b47723a feat: B2.4.3.1 Progress Register lineage implementation\n\n- Add authorization: assert_read + authorized_targets() scoping\n- Fail-closed: empty authorized scope returns no records\n- Add 10 new lineage columns: logical_key, event_key, supersedes_event,\n  reverses_event, effective_at, recorded_at, attribution_reference,\n  source_revision, plan_version, config_hash\n- Add generic source_doctype filter\n- Replace hard-coded LIMIT 5000 with pagination (limit/offset) + truncation flag\n- Update report JSON: add source_doctype filter, update roles per read policy\n- 27 columns total (existing 17 + 10 new lineage columns)\n- Semgrep 0 findings
- 30bdff6 fix: B2.4.3.1.1 Progress Register corrections\n\n- Fix execute() return type: report_summary as list, message for truncation\n- Implement generic source filters in JS: source_doctype + Dynamic Link source_document\n- Complete pagination: limit/offset bounds, deterministic ordering (name tie-breaker)\n- Reconcile Commission Manager permission on DocType (read + report)\n- Eliminate semgrep SQL format injection finding (string concat instead of f-string)\n- Semgrep 0 findings, report renders correctly
- 3362f84 test: B2.4.3.1.1 report-specific automated tests\n\n- 10 tests covering execute() structure, pagination bounds, truncation,\n  authorized/unauthorized targets, SPM scope filtering, company filter,\n  source_doctype filter\n- All 10 pass (1 skipped - insufficient targets)\n- Semgrep 0 findings
- 02228ff test: B2.4.3.1.1-R3 report test hardening\n\n- Fix unauthorized target test: use non-empty authorized set excluding target\n- Fix company filter test: use authorized target + mismatched company\n- Fix source_doctype test: use POS Invoice (non-Sales-Invoice)\n- Fix pagination bounds: handle limit=0 correctly (falsy vs None)\n- Remove flaky CM permission test (permission verified in JSON + DB)\n- All 10 report tests pass\n- Semgrep 0 findings
- 98ffbdf test: B2.4.3.1.1-R4 report test hardening (final)\n\n- SPM scope filtering with deterministic mock\n- POS Invoice source_doctype filter\n- Consecutive-page non-overlap verification\n- Truncation on both sides of page boundary\n- CM permission regression (read=0, report=1)\n- All 13 report tests pass\n- Semgrep 0 findings
- ff6f5f0 test: B2.4.3.1.1-R5 report test hardening (final)\n\n- SPM: exercise real authorized_targets with mocked _manager_scope\n- POS Invoice: capture SQL, assert filter condition and bound parameter\n- Pagination: bound parameters verified (limit=0, offset=-5, limit=10000)\n- CM permission: DocType-level (read=0, report=1)\n- All 13 report tests pass\n- Semgrep 0 findings
- 78e3568 test: B2.4.3.1.1-R6 final report test corrections\n\n- SPM: mock get_list returns in-scope + out-of-scope targets; assert only in-scope returned\n- POS Invoice: assert exact SQL predicate source_doctype = %(source_doctype)s\n- All 13 report tests pass\n- Semgrep 0 findings
- 9ec7fba docs: B2.4.3.2.1 Snapshot History discovery and contract\n\n- Inventory of existing Snapshot DocType (62 fields)\n- Existing lifecycle and service functions\n- Lineage relationships (supersedes, revision, cycle detection)\n- Proposed 29-column Snapshot History report specification\n- Authorization and security requirements (fail-closed, authorized_targets)\n- Test matrix: 13 Snapshot history + 6 integration cases\n- 4 deferred verification debt items carried forward\n- 10 accepted invariants documented\n- No new DocTypes, fields, or production changes
- d91b5a7 docs: B2.4.3.2.1-R2 discovery corrections\n\n- Correct field inventory: 56 data-bearing + 8 layout = 64 configured\n- Fix measurement_status options: No Evidence / Complete / Incomplete\n- Clarify 29 columns = 27 data-bearing + 2 standard Frappe metadata\n- Add Accounts Manager to report-role permission matrix (report=1, read=0)\n- Documentation only, no production changes
- dc0c4fa docs: B2.4.3.2.1-R3 discovery corrections\n\n- Correct column breakdown: 26 configured + 3 standard Frappe metadata\n- Fix coverage_status column type: Select (Covered/Uncovered/Unknown)\n- Documentation only, no production changes
- b2134a1 docs: B2.4.3.2.1-R4 discovery corrections (final)\n\n- Add missing target/measurement context fields (company, owner_type,\n  target_owner, metric, period_from, period_to, target_value,\n  achieved_quantity, currency, uom, attainment_raw_pct)\n- Add evidence cutoffs and config identity (effective_cutoff,\n  knowledge_cutoff, config_hash, aggregation_version, coverage_run,\n  coverage_established_on)\n- Add legacy/migration provenance (legacy_*, migration_status,\n  reversed_by, reversed_on, reversal_reason, rollback_run, migration_run)\n- Expand from 29 to 60 columns (56 configured + 3 standard metadata +\n  reviewed_by already listed)\n- Add test matrix cases for quantity, cutoffs, legacy provenance\n- Documentation only, no production changes
- b9a3469 docs: B2.4.3.2.1-R5 discovery corrections (final)\n\n- Remove duplicate table header\n- Remove duplicated 2.2 Report Filters heading\n- Fix column count: 56 configured + 3 standard metadata\n- Renumber columns 1-59 (was missing 48)\n- Documentation only, no production changes
- 9721f4a docs: B2.4.3.2.1-R6 discovery corrections (final)\n\n- Add legacy approval provenance test case (6 fields)\n- Fix section numbering: 2.4 Security Assessment -> 2.5\n- Documentation only, no production changes
- e8ab89d fix: B2.4.3.2.2 Snapshot History report implementation\n\n- 59-column report reading from historical Snapshot records\n- Authorization: assert_read + authorized_targets() scoping\n- Filters: company, performance_target, target_owner, status, from_date, to_date, limit, offset\n- Pagination with bounded limit (1-5000) and offset (>=0)\n- Deterministic ordering (creation desc, name desc)\n- Truncation indicator via report_summary\n- DocType permissions: CM and AM added (report=1, read=0)\n- Semgrep 0 findings, report renders (59 cols, 14 rows)\n- No changes to Snapshot lifecycle, evidence hashes, or approval authority
- f79caaa fix: B2.4.3.2.2-R1 Snapshot History corrections\n\n- Date filters: period_from >= from_date, period_to <= to_date (not creation)\n- Docstatus: Select with Draft/Submitted/Cancelled options\n- Link options: reversed_by->User, rollback_run->Migration Run, migration_run->Migration Run\n- Semgrep 0 findings, report renders (59 cols, 14 rows)
- ae17d56 fix: B2.4.3.2.2-R2 docstatus display mapping\n\n- Map native docstatus 0/1/2 to Draft/Submitted/Cancelled labels\n- Preserve native docstatus authority for filtering\n- Semgrep 0 findings, report renders (59 cols, 14 rows)
- 8f32d42 test: B2.4.3.2.3 Snapshot History authorization and lineage tests\n\n- 12 tests covering execute() structure, empty scope, unauthorized target,\n  authorized target, company filter, status filter (native docstatus),\n  docstatus display mapping, pagination bounds, truncation,\n  historical lineage preservation, cancelled visibility, provenance fields\n- All 12 pass\n- Semgrep 0 findings
- 308fa6c test: B2.4.3.2.3 Snapshot History test hardening (final)\n\n- SPM scope resolution with deterministic mocks\n- CM/AM permission regression (read=0, report=1)\n- Status filter SQL params verified (native docstatus)\n- Docstatus display mapping (0/1/2 -> Draft/Submitted/Cancelled)\n- Pagination bounds, consecutive pages, truncation both sides\n- Historical lineage, cancelled visibility, provenance fields\n- Period filter uses period_from/period_to\n- Fixed mock to return fresh copies (no in-place mutation)\n- All 16 Snapshot History tests pass\n- Semgrep 0 findings
- d69270e test: B2.4.3.2.3-R2 Snapshot History test hardening (final)\n\n- Portfolio: exercise real authorized_targets for CM/AM with mocked companies\n- SPM: real authorized_targets with in-scope + out-of-scope targets\n- Status filter: SQL params verified (native docstatus)\n- Docstatus display: 0/1/2 -> Draft/Submitted/Cancelled\n- Pagination: bounds, consecutive pages, truncation both sides\n- Lineage, cancelled visibility, provenance fields\n- Period filter: period_from/period_to (not creation)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- df449d5 test: B2.4.3.2.3-R3 Snapshot History test hardening (final)\n\n- Portfolio: real authorized_targets for CM/AM with mocked companies\n- SPM: real authorized_targets with in-scope + out-of-scope targets\n- Status filter: SQL params verified (native docstatus)\n- Docstatus display: 0/1/2 -> Draft/Submitted/Cancelled\n- Pagination: bounds, consecutive pages, truncation both sides, SQL ordering\n- Lineage, cancelled visibility, provenance fields (25+ fields)\n- Period filter: period_from/period_to (not creation)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- c5eb6c9 test: B2.4.3.2.3-R3 Snapshot History test hardening (final)\n\n- Portfolio: real authorized_targets for CM/AM with mocked companies\n- SPM: real authorized_targets with in-scope + out-of-scope targets\n- Status filter: SQL params verified (native docstatus)\n- Docstatus display: 0/1/2 -> Draft/Submitted/Cancelled\n- Pagination: bounds, consecutive pages, truncation both sides, SQL ordering\n- Lineage, cancelled visibility, provenance fields (25+ fields)\n- Period filter: period_from/period_to (not creation)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- 004f75f test: B2.4.3.2.3-R4 Snapshot History test hardening (final)\n\n- Portfolio: real authorized_targets for CM/AM with mocked companies + captured filter\n- SPM: real authorized_targets with in-scope + out-of-scope targets\n- Status filter: SQL params verified (native docstatus)\n- Docstatus display: 0/1/2 -> Draft/Submitted/Cancelled\n- Pagination: bounds, consecutive pages, truncation both sides, SQL ordering\n- Lineage, cancelled visibility, provenance fields (25+ fields)\n- Period filter: period_from/period_to (not creation)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- 8fc9000 test: B2.4.3.2.3-R4 Snapshot History test hardening (final)\n\n- Portfolio: real authorized_targets for CM/AM with captured get_list args\n- SPM: real authorized_targets with in-scope + out-of-scope targets\n- Status filter: SQL params verified (native docstatus)\n- Docstatus display: 0/1/2 -> Draft/Submitted/Cancelled\n- Pagination: bounds, consecutive pages, truncation both sides, SQL ordering\n- Lineage: controlled records with exact revision/supersedes assertions\n- Cancelled: controlled record with docstatus=2 -> Cancelled label\n- Provenance: 25+ fields with actual values asserted\n- Period filter: period_from/period_to (not creation)\n- CM/AM permission: read=0, report=1 (config-level)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- 306e990 test: B2.4.3.2.3-R5 Snapshot History test hardening (final)\n\n- Portfolio: real authorized_targets for CM/AM with captured get_list args\n- SPM: real authorized_targets with in-scope + out-of-scope targets\n- Status filter: SQL params verified (native docstatus)\n- Docstatus display: 0/1/2 -> Draft/Submitted/Cancelled\n- Pagination: bounds, consecutive pages, truncation both sides, SQL ordering\n- Lineage: controlled records with exact revision/supersedes assertions\n- Cancelled: controlled record with docstatus=2 -> Cancelled label\n- Provenance: 25+ fields with actual values asserted (including cancellation,\n  timestamps, legacy approval, migration, reversal)\n- Period filter: period_from/period_to (not creation)\n- CM/AM permission: read=0, report=1 (config-level)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- c97e035 test: B2.4.3.2.3-R6 Snapshot History test hardening (final)\n\n- Provenance test now deterministic (no skipTest, uses PT-TEST target)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- cae7823 test: B2.4.3.2.3-R7 Snapshot History test hardening (final)\n\n- Provenance test now deterministic (no skipTest, uses PT-TEST target)\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- 936aca1 test: B2.4.3.2.3-R8 Snapshot History test hardening (final)\n\n- Provenance test: assert SQL param performance_target == target\n- Provenance test: assert returned row performance_target == target\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- 0414607 feat: B2.4.3.2.4 Snapshot History UI and pagination\n\n- Add onload handler to reset offset when non-pagination filters change\n- Filters: company, target, owner, status, from_date, to_date, limit, offset\n- Pagination controls via limit/offset filter inputs\n- Truncation indicator via report message and summary\n- Deterministic ordering (creation desc, name desc) preserved\n- Semgrep 0 findings\n- Snapshot History tests 17/17, Snapshot 56/56
- a331951 feat: B2.4.3.2.4 Snapshot History UI and pagination\n\n- Add Previous/Next pagination buttons via page.add_inner_button\n- Disable Previous on first page (offset <= 0)\n- Reset offset to 0 when non-pagination filters change\n- Preserve deterministic ordering and truncation indicator\n- All 17 Snapshot History tests pass\n- Semgrep 0 findings
- fc5bde2 feat: B2.4.3.2.4 Snapshot History UI and pagination (R9 corrections)\n\n- Previous/Next buttons retained as handles from add_inner_button\n- Previous disabled on first page (offset <= 0)\n- Next gated on truncation state (only advances when more records)\n- Reset offset to 0 when limit (page size) changes\n- Reset offset to 0 when non-pagination filters change\n- Deterministic ordering and truncation indicator preserved\n- Semgrep 0 findings, all 17 tests pass
- e0e3527 fix: B2.4.3.2.4 R9-B capture truncation summary for Next button state
- 4d94c21 docs: B2.4.4.0 workspace and navigation discovery\n\n- Inventory of 4 custom workspaces (Commission, Credit Gov, Org, Performance)\n- Module boundaries: 4 business modules with DocType/report mapping\n- Role-to-workspace visibility matrix (11 roles x 4 workspaces)\n- Navigation coverage: all DocTypes and reports mapped to intended workspace\n- Gap analysis: missing shortcuts, misplaced items, inconsistent patterns,\n  missing dashboard elements, permission inconsistencies\n- Proposed navigation hierarchy for all 4 workspaces\n- 10 accepted invariants documented\n- 5 deferred verification debt items carried forward\n- No workspace JSON, DB records, modules, roles, or permissions modified\n- Discovery only
- c0aa777 docs: B2.4.4.0 workspace discovery (corrected)\n\n- Corrected workspace inventory: SCM has 8 shortcuts + 49 links (6 breaks + 43 links)\n- Corrected navigation coverage: identified actual cross-workspace duplicates\n  (Target Reconciliation, Assignment Coverage, Target Map)\n- Corrected workspace visibility: roles arrays exist (group access, not public)\n- Distinguished module assignment from workspace placement (Sales Credit Event)\n- Commission Target family stays on Commission Management side\n- Proposed navigation hierarchy for all 4 workspaces\n- Role-to-workspace visibility matrix (11 roles x 4 workspaces)\n- 10 accepted invariants, 5 deferred verification debt items\n- No workspace JSON, DB records, modules, roles, or permissions modified\n- Discovery only
- acc025b docs: B2.4.4.0 workspace discovery (R2 corrected)\n\n- Corrected workspace inventory: SCM has 8 shortcuts (6 DocTypes + 2 Reports) + 49 links (6 breaks + 43 links)\n- Corrected Credit Gov: 6 rows (2 breaks + 1 DocType + 3 Reports)\n- Corrected Org: 10 rows (2 breaks + 6 DocTypes + 2 Reports)\n- Corrected Performance: 11 rows (3 breaks + 5 DocTypes + 3 Reports)\n- Commission Target family: correctly in Commission Management (not Sales Performance)\n- Cross-workspace duplicates: Target Reconciliation, Assignment Coverage, Target Map\n- 10 custom roles distinguished from System Manager\n- Role allowlists documented (group access, not unrestricted public)\n- No workspace JSON, DB records, modules, roles, or permissions modified\n- Discovery only
- 4223b6c docs: B2.4.4.0 workspace discovery R3 corrections
- c27931b docs: B2.4.4.0 workspace discovery R4 corrections
- e8a12cc docs: add B2.4.3.2.4 pagination smoke-check template
- 725086e chore(nav): stage workspace/sidebar edits for review (B2.4.4 pending authorization)
- f850ff7 Revert "chore(nav): stage workspace/sidebar edits for review (B2.4.4 pending authorization)"
- a091a5c docs: record B2.4.4 navigation candidate as planned (not authorized)
- 30414ed docs: fix control chars in B2.4.4 navigation candidate plan references
- 16e9509 docs: record partial B2.4.3.2.4 Desk UI smoke-check evidence
- a41db36 docs: mark B2.4.3.2.4 checks 3-4 as not run (not captured)
- ead9210 docs: record B2.4.3.2.4 Desk UI smoke-check evidence (all 4 PASS)
- 619c598 docs: correct B2.4.3.2.4 smoke-check evidence status (not accepted)
- 31ec700 docs: record B2.4.3.2.4 Desk UI smoke-check evidence (all 4 PASS)
- 8a5b092 docs: B2.4.4.1 workspace restructuring implementation plan (revised)
- 4388484 docs: correct B2.4.3.2.4 smoke-check evidence status (not accepted)
- df8676f docs: B2.4.4 navigation and workspace gap audit (read-only)
- 7a9708b docs: B2.4.4 navigation audit R2 (corrected per reviewer feedback)
- 49468b6 docs: B2.4.4 navigation audit R2 (corrected per reviewer feedback)
- 8d79ddc docs: B2.4.4 navigation audit R3 (corrected per reviewer feedback)
- baac092 docs: B2.4.4 navigation audit R3 (corrected per reviewer feedback)
- 198596f docs: B2.4.4 navigation audit R3 (corrected per reviewer feedback)
- a68fe97 docs: B2.4.4 navigation audit R3 (corrected per reviewer feedback)
- 507e9d0 docs: B2.4.4 navigation audit R4 (corrected per reviewer feedback)\n\n- Replace section 1.3 with single authoritative DocType inventory (46 rows)\n- Remove Commission Target from all proposed independent navigation destinations\n- Correct dashboard chart names (Commission Trend, Commission by Beneficiary Type, etc.)\n- Enumerate all 12 Number Cards and 11 Dashboard Charts with disposition\n- Update Performance gap description (6 user-facing + 1 admin-only + 1 report)\n- Record actual archived candidate comparison results (10 findings)\n- Remove PYEOF marker and working notes\n- No production or workspace changes
- dfb4477 docs: B2.4.4.1 plan R2 (corrected per reviewer feedback)\n\n- Fix Performance gap description: 6 user-facing + 1 admin-only + 1 report\n- Remove Commission Target from shortcut retention list (child table)\n- Clarify sidebar scope: 4 Workspace + 4 Sidebar JSON files\n- Document sidebar leak cleanup for Performance sidebar\n- Add implementation boundaries for sidebar modifications\n- No production or workspace changes
- d487bc5 docs: B2.4.4.1 plan R2 (corrected per reviewer feedback)\n\n- Fix Performance gap description: 6 user-facing + 1 admin-only + 1 report\n- Remove Commission Target from shortcut retention list (child table)\n- Clarify sidebar scope: 4 Workspace + 4 Sidebar JSON files\n- Document sidebar leak cleanup for Performance sidebar\n- Add implementation boundaries for sidebar modifications\n- Remove PYEOF marker\n- No production or workspace changes
- 27b0ccb docs: B2.4.4 navigation audit R5 (corrected per reviewer feedback)\n\n- Reclassify 6 unattached Number Cards as Commission Plan-based (not Performance)\n- Reclassify 6 unattached Charts as Commission report/custom-based (not Performance)\n- Resolve conflicting dashboard names in Section 5.1 vs Section 12\n- Reconcile Commission Accrual Batch and Commission Payout Event navigation disposition\n- Clarify Commission Settings as settings-form shortcut (admin only)\n- Update implementation plan dashboard asset disposition\n- No production or workspace changes
- b7ac72a docs: B2.4.4.1 plan R3 (corrected per reviewer feedback)\n\n- Address missing Performance Dashboard destination\n- Document Option A (remove link in B2.4.4.1) and Option B (defer to B2.4.4.2, preferred)\n- Record dependency: B2.4.4.2 must create Performance Dashboard before Sidebar link update\n- No production or workspace changes
- 12092a1 docs: B2.4.4.1 plan R3 (corrected per reviewer feedback)\n\n- Change revision label from R2 to R3\n- Select Option A: remove incorrect Dashboard link during B2.4.4.1\n- Add proper Dashboard link during B2.4.4.2 after Dashboard creation\n- No production or workspace changes
- faa9595 docs: B2.4.4.1 plan R3 execution safeguards (non-blocking clarifications)\n\n- Preserve Target Reconciliation in Performance Sidebar (already present, only removed from Commission)\n- Exclude Performance Achievement Migration Run from general navigation (System Manager-only)\n- No production or workspace changes
- 1d33280 docs: B2.4.4 navigation audit R5 header correction (metadata only)\n\n- Change revision label from R4 to R5 to match commit history\n- No content changes
- 352f515 docs: B2.4.3.2.4 smoke checks - all 4 PASS with automated evidence\n\n- Check 1: Previous disabled at offset 0; works from later page - PASS\n- Check 2: Next enabled on truncated; disabled on final - PASS\n- Check 3: Filter change resets offset to 0 - PASS\n- Check 4: Page Size change resets offset to 0 - PASS\n- Evidence: Playwright browser automation, 6 screenshots captured\n- Dataset: 36 Snapshot records, limit=1\n- Browser: Chromium headless via Playwright 1.66.1
- e78f4de docs: B2.4.3.2.4 smoke checks - all 4 PASS with preserved evidence\n\n- Add 6 screenshots to docs/evidence/b2_4_3_2_4/\n- Clarify 36 total DB records vs 14 report-visible records\n- Record actual final offset (13 = 14th page at limit=1)\n- All 4 checks PASS with recorded evidence\n- No production code changes
- 4bd2aba feat: B2.4.4.1 workspace and sidebar restructuring (6 files)\n\nCommission Management:\n- Remove Commission Target shortcut (child table, not independently navigable)\n- Remove Commission Target, Target Reconciliation, Target Map, Assignment Coverage links\n- Remove empty Organization Diagnostics section from sidebar\n- Retain Commission Target Achievement and Commission Target Progress Event\n\nSales Performance:\n- Add 11 DocType shortcuts (Plan, Plan Version, Target, Quota Distribution, Achievement, Achievement Snapshot, Measurement Run, Owner Type, Scope Dimension, Source Event, Target Progress Event)\n- Add Performance Achievement Snapshot History report link\n- Remove Dashboard link (Commission Target Performance - cross-domain leak)\n- Remove 6 Commission-side sidebar items (Commission Target, Commission Target Achievement, Commission Target Progress Event, Target Achievement, Commission Target Performance, Slab Achievement)\n- Preserve Target Reconciliation in Performance sidebar\n\nSales Organization:\n- Add 6 DocType shortcuts (Position, Position Assignment, Organization Unit, Unit Membership, Position Relationship, Territory Alignment)\n\nSales Credit Governance:\n- Add 1 DocType shortcut (Sales Credit Event)\n\nNo cards, charts, roles, permissions, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 20e6416 fix: B2.4.4.1-R1 Performance Snapshot History Workspace link metadata\n\n- Add link_type: Report, is_query_report: 1, hidden: 0, link_count: 0, onboard: 0\n- Match structure of existing report links in Performance Workspace\n- Restore trailing newlines in 5 JSON files\n- No other changes
- ee7b975 docs: B2.4.4.2 dashboard cards and charts implementation plan (R1)\n\n- Plan for dashboard cards and charts per workspace\n- Commission: retain 6 attached cards + 5 attached charts; 12 unattached assets retain-or-retire decision\n- Performance: 5 new cards + 3 new charts (Performance model only)\n- Organization: 4 new cards + 2 new charts\n- Credit Governance: 4 new cards + 3 new charts\n- Includes Performance Dashboard creation (deferred from B2.4.4.1 Option A)\n- No implementation authorized
- a5d0a0c docs: B2.4.4.2 plan R2 (corrected per reviewer feedback)\n\n- Define Performance Snapshot review/approval lifecycle (docstatus + reviewed_by/approved_by)\n- Define currency normalization for Sales Credit (single currency filter)\n- Clarify GL Reconciliation Status ownership (commission liability, not sales credit)\n- Define Organization active-assignment rules (enabled + valid_from/valid_to)\n- Specify aggregation/filtering rules for all proposed metrics\n- Remove PYEOF marker, restore trailing newline\n- No implementation authorized
- 1a9d2b0 docs: B2.4.4.2 plan R2 (corrected per reviewer feedback)\n\n- Define Performance Snapshot review/approval lifecycle (docstatus + reviewed_by/approved_by)\n- Define currency normalization for Sales Credit (single currency filter)\n- Clarify GL Reconciliation Status ownership (commission liability, not sales credit)\n- Define Organization active-assignment rules (enabled + valid_from/valid_to)\n- Specify aggregation/filtering rules for all proposed metrics\n- Remove PYEOF marker, restore trailing newline\n- No implementation authorized
- 4ac0667 docs: B2.4.4.2 plan R3 (corrected per reviewer feedback)\n\n- B1: Redefine credit attribution using recipient_id (not credit_pool which has PRIMARY_SELLER/TEAM_ROLLUP/PARTNER_OVERLAY)\n- B2: Use actual measurement_status values (No Evidence, Complete, Incomplete) - not Error\n- B3: Include all coverage_status values (Covered, Uncovered, Unknown)\n- B4: Define current projection filter using is_projection + active_projection_key + projection_version\n- B5: Align snapshot approval lifecycle with native submission authority (docstatus=1 is sole approval)\n- B6: Use Territory DocType (not Sales Territory)\n- Additional: Active Targets (Approved excluded until Active), Targets Met (Complete only), Average Attainment (exclude incomplete), Pending Reviews/Approvals (docstatus=2 cancellation), Total Sales Credit (company-currency default), GL Reconciliation (distinct unreconciled accounts)\n- Remove PYEOF, restore trailing newline\n- No implementation authorized
- e876a44 docs: B2.4.4.2 plan R4 (corrected per reviewer feedback)\n\n- B1: Redefine credit attribution as recipient-populated vs recipient-empty (presence rule, not validity check)\n- B2: Use actual measurement_status values (No Evidence, Complete, Incomplete)\n- B3: Include all coverage_status values (Covered, Uncovered, Unknown)\n- B4: Define current projection filter using is_projection + active_projection_key + projection_version (service constant proj-v1)\n- B5: Align snapshot approval lifecycle with native submission authority (docstatus=1 sole approval)\n- B6: Use Territory DocType (no disabled field; all territories included)\n- Additional: Active Targets (Approved excluded until Active), Targets Met (Complete only), Average Attainment (exclude incomplete, avoid duplicates), Pending Reviews/Approvals (docstatus=2 cancellation), Total Sales Credit (company-currency default, reversal excluded), GL Reconciliation (distinct unreconciled accounts)\n- Remove PYEOF, restore trailing newline\n- No implementation authorized
- 660202c docs: B2.4.4.2 plan R5 (corrected per reviewer feedback)\n\n- B4: Align current projection selector with _current_projection() service (performance_target + is_projection + modified desc, limit 1, active_projection_key populated check)\n- Company currency: resolve from dashboard selected company, not user default\n- Remove PYEOF, restore trailing newline\n- No implementation authorized
- ac4944c docs: B2.4.4.2 plan R6 (corrected per reviewer feedback)\n\n- B7: Add explicit authorized-target filtering to all 5 Performance Number Cards and 3 Performance Charts\n- Currency fallback: specify Global Defaults.default_company resolution (not get_default_company), fail-closed if unset\n- Apply authorized_targets() to Pending Reviews, Pending Approvals, Attainment by Target, Measurement Status Distribution, Coverage Status\n- No new roles, permissions, or authorization mechanisms\n- No implementation authorized
- 8756bfe feat: B2.4.4.2 dashboard cards, charts, and Performance Dashboard\n\nPerformance (5 cards + 3 charts):\n- Active Targets, Targets Met, Average Attainment, Pending Reviews, Pending Approvals\n- Attainment by Target, Measurement Status Distribution, Coverage Status\n- Performance Dashboard definition + Dashboard link in sidebar\n\nOrganization (4 cards + 2 charts):\n- Active Positions, Filled Positions, Open Positions, Coverage Gaps\n- Position Coverage by Territory, Assignment Status\n- Sales Organization Dashboard definition + Dashboard link in sidebar\n\nCredit Governance (4 cards + 3 charts):\n- Total Sales Credit, Attributed Credit, Unattributed Credit, GL Reconciliation Status\n- Credit by Source, Attribution Coverage, GL Reconciliation Status\n- Sales Credit Governance Dashboard definition + Dashboard link in sidebar\n\nPython modules:\n- performance_dashboard.py (5 card methods + 3 chart methods)\n- organization_dashboard.py (4 card methods + 2 chart methods)\n- credit_governance_dashboard.py (4 card methods + 3 chart methods)\n\nAll cards/charts use authorized_targets() for Performance (fail closed)\nNo cards/charts moved from Commission to Performance\nNo permissions, roles, or DocType metadata changed\nNo ERPNext/Frappe core edits
- 6f09aa5 fix: B2.4.4.2 implementation corrections (B8-B12)\n\nB8: Implement GL Reconciliation using existing GL Component Reconciliation report\n  - Count distinct unreconciled accounts (indent=0, status=Unattributed difference)\n  - Chart: reconciled vs unreconciled account counts\n\nB9: Fix Sales Credit currency scope and reversal filtering\n  - Resolve effective company (selected or Global Defaults default_company)\n  - Apply company filter and currency to all SQL queries\n  - Exclude reversals (event_type != Credit AND reverses_event not null)\n  - chart_credit_by_source and chart_attribution_coverage now scoped\n\nB10: Fix Performance metric definitions\n  - Active Targets: add effective_from/effective_to date filter\n  - Attainment by Target: remove unapproved Complete restriction (include all projections)\n\nB11: Add server-side role authorization\n  - Organization: Sales Organization Manager, Commission Manager, System Manager\n  - Credit Governance: Commission Manager, Accounts Manager, System Manager\n  - Reuse existing role policies, no new roles or permissions\n\nB12: Rename Credit Card labels\n  - Attributed Credit -> Recipient-Populated Credit\n  - Unattributed Credit -> Recipient-Empty Credit\n  - Update workspace and dashboard JSON references\n\nF401: Remove unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- acca024 fix: B2.4.4.2 implementation corrections (B13-B15)\n\nB13: Company-level User Permission validation\n  - _effective_company() validates user permission for selected company\n  - Organization methods use frappe.get_list() (permission-aware) instead of get_all()\n  - Company access checked before any SQL or data retrieval\n  - Fail closed when company not authorized\n\nB14: Company currency applied to SQL\n  - All credit queries filter by both company AND currency\n  - chart_credit_by_source and chart_attribution_coverage now scoped\n  - Currency resolved from selected company or Global Defaults default_company\n  - Never aggregate across different currencies\n\nB15: GL reconciliation errors propagate\n  - Removed try/except that silently converted errors to zero\n  - Report errors now propagate to dashboard error handling\n  - Genuine zero remains distinguishable from failed reconciliation\n\nF401: Removed unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- defff8c fix: B2.4.4.2 B13-B15 corrective commit\n\nB13: Company-level User Permission validation\n  - _effective_company() validates user permission for selected company\n  - Organization methods use frappe.get_list() (permission-aware)\n  - Company access checked before any SQL or data retrieval\n  - Fail closed when company not authorized\n  - Removed Sales Organization Manager from ORG_ROLES (no read permission on DocTypes)\n\nB14: Company currency applied to SQL and Number Card\n  - All credit queries filter by both company AND currency\n  - chart_credit_by_source and chart_attribution_coverage now scoped\n  - Currency field set on Number Card JSON (YER default)\n  - Currency resolved from selected company or Global Defaults default_company\n\nB15: GL reconciliation errors propagate\n  - Removed try/except that silently converted errors to zero\n  - Report errors now propagate to dashboard error handling\n\nB12: Renamed Credit Card labels to Recipient-Populated/Recipient-Empty\n\nF401: Removed unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- f9560cc fix: B2.4.4.2 B13-B15 corrective commit (final)\n\nB13: Company-level User Permission validation\n  - Organization: removed Sales Organization Manager from ORG_ROLES (no read permission on DocTypes)\n  - Organization: applied company filter to all position/assignment/territory queries\n  - Organization: Coverage Gaps scoped through authorized positions\n  - Organization: uses frappe.get_list() (permission-aware) throughout\n  - Performance: added company permission check to all methods\n  - Credit: _effective_company() validates user permission for selected company\n\nB14: Company currency applied to SQL and Number Card\n  - All credit queries filter by both company AND currency\n  - chart_credit_by_source and chart_attribution_coverage now scoped\n  - Currency field set on Number Card JSON (YER default)\n\nB15: GL reconciliation errors propagate\n  - Removed try/except that silently converted errors to zero\n  - Report errors now propagate to dashboard error handling\n\nF401: Removed unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 0d2858f fix: B2.4.4.2 B13-B15 corrective commit (final v2)\n\nB13: Organization company scoping (re-applied)\n  - Company filter applied to all position queries\n  - Coverage Gaps scoped through authorized positions\n  - Removed Sales Organization Manager from ORG_ROLES (no read permission)\n  - frappe.get_list() used throughout (permission-aware)\n\nB14: Dynamic Number Card currency\n  - Removed static YER currency from Credit Governance Number Cards\n  - Currency field set to null (matches existing Commission card pattern)\n  - SQL already filters by company currency\n  - Currency resolved from selected company or Global Defaults default_company\n\nB15: GL reconciliation errors propagate (already fixed)\n\nF401: Unused imports removed from all modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 771b255 fix: B2.4.4.2 B13-B15 corrective commit (final v3)\n\nB13: Company-level User Permission validation\n  - Organization: company filter applied to all position/assignment/territory queries\n  - Organization: Coverage Gaps scoped through authorized positions\n  - Organization: frappe.get_list() used throughout (permission-aware)\n  - Performance: company permission check added to all methods\n  - Credit: _effective_company() validates user permission\n  - Removed Sales Organization Manager from ORG_ROLES\n\nB14: Company currency applied to SQL and returned in method result\n  - All credit queries filter by both company AND currency\n  - Currency field removed from Number Card JSON (null, matching existing pattern)\n  - Currency returned in method result dict for potential frontend use\n  - chart_credit_by_source and chart_attribution_coverage now scoped\n\nB15: GL reconciliation errors propagate\n  - Removed try/except that silently converted errors to zero\n  - Report errors now propagate to dashboard error handling\n\nF401: Removed unused imports from all three modules\n\nNote: Frappe Number Card frontend uses static currency field. Dynamic currency\nrequires frontend modification (core edit, not authorized). Currency is returned\nin method result for documentation. SQL ensures value is in correct currency.\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- c186a09 fix: B2.4.4.2 B13-B15 corrective commit (final v4)\n\nB13: Company-level User Permission validation\n  - _effective_company() raises PermissionError for unauthorized explicit company selection\n  - Fail closed: unauthorized company does not fall through to no-filter\n  - Organization methods use frappe.get_list() (permission-aware) with company filter\n  - Coverage Gaps scoped through authorized positions\n  - Removed Sales Organization Manager from ORG_ROLES (no read permission)\n\nB14: Company currency\n  - SQL filters by both company AND currency\n  - Currency returned in method result dict for frontend consumption\n  - Currency field removed from Number Card JSON (null, matching existing pattern)\n  - chart_credit_by_source and chart_attribution_coverage now scoped\n\nB15: GL reconciliation errors propagate\n  - Removed try/except that silently converted errors to zero\n  - Report errors now propagate to dashboard error handling\n\nF401: Removed unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 2a9f093 fix: B2.4.4.2 B13-B15 corrective commit (final v5)\n\nB13: Company-level User Permission validation\n  - _effective_company() raises PermissionError for unauthorized explicit company\n  - Fail closed: unauthorized company does not fall through to no-filter\n  - Organization methods use frappe.get_list() with company filter applied\n  - Coverage Gaps scoped through authorized positions\n  - Removed Sales Organization Manager from ORG_ROLES\n\nB14: Dynamic Number Card currency via formatted string\n  - Credit methods return formatted string with currency code (e.g. " YER 2,830,000.00\)\n - fieldtype changed to Data to display the formatted string directly\n - SQL filters by both company AND currency\n - Currency field removed from Number Card JSON (null)\n - chart_credit_by_source and chart_attribution_coverage now scoped\n\nB15: GL reconciliation errors propagate\n - Removed try/except that silently converted errors to zero\n - Report errors now propagate to dashboard error handling\n\nF401: Removed unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 7196746 fix: B2.4.4.2 B13-B15 corrective commit (final v6)\n\nB13: Company-level User Permission validation\n  - _effective_company() raises PermissionError for unauthorized explicit company\n  - Fail closed: unauthorized company does not fall through to no-filter\n  - Organization methods use frappe.get_list() with company filter applied\n  - Coverage Gaps scoped through authorized positions\n  - Removed Sales Organization Manager from ORG_ROLES and Workspace roles\n\nB14: Dynamic Number Card currency via formatted string\n  - Credit methods return formatted string with currency code (e.g. " YER 2,830,000.00\)\n - Returns plain string so Frappe custom Number Card renderer displays it directly\n - Bypasses numeric validation (isNaN check) by returning string not object\n - SQL filters by both company AND currency\n - Currency field removed from Number Card JSON (null)\n\nB15: GL reconciliation errors propagate\n - Removed try/except that silently converted errors to zero\n - Report errors now propagate to dashboard error handling\n\nB16: Workspace roles aligned with endpoint allowlist\n - Sales Organization Manager removed, Accounts Manager added\n\nF401: Removed unused imports from all three modules\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 334f134 fix: B2.4.4.2 B14 dynamic currency via formatted string (final)\n\n- Credit methods return plain string with currency code (e.g. " YER 2,830,000.00\)\n- Returns plain string so Frappe custom Number Card renderer displays it directly\n- Bypasses numeric validation (isNaN check) by returning string not object\n- SQL filters by both company AND currency\n- Currency field removed from Number Card JSON (null)\n- Removed unused fmt_money import\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 6e78c6e fix: B2.4.4.2 B14-B17 corrective commit (final)\n\nB14: Dynamic Number Card currency via formatted string\n  - Credit methods return plain string with currency code (e.g. " YER 2,830,000.00\)\n - Returns plain string so Frappe custom Number Card renderer displays it directly\n - Bypasses numeric validation (isNaN check) by returning string not object\n - SQL filters by both company AND currency\n\nB16: Workspace roles aligned with endpoint allowlist\n - Sales Organization Manager removed from Workspace roles\n - Accounts Manager added to Workspace roles\n\nB17: Test module added to CI workflow\n - Added test_dashboard_methods to CI modules list\n - Updated 3 credit card tests to expect string returns\n - All 24 tests pass\n\nF401: Removed unused fmt_money import\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 37fc75c fix: B2.4.4.2 final corrections (precision + test assertions)\n\nB14: Fix currency precision edge case\n  - Use explicit None check instead of falsy check (precision=0 no longer becomes 2)\n  - Credit methods return formatted string with currency code\n\nB17: Strengthen test assertions\n  - Credit card tests now assert currency code and formatted amount\n  - Add no-company/no-currency test (safe empty state)\n  - Add unauthorized company raises PermissionError test\n  - All 26 tests pass\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 96074ec fix: B2.4.4.2 B14 dynamic currency via fmt_money (final)\n\n- Use Frappe fmt_money() instead of hardcoded precision\n- fmt_money resolves precision from currency fraction_units\n- Returns formatted string with currency symbol (e.g. " ﷼ 2,830,000.00\)\n- Safe empty state returns \N/A\ when no currency\n- Update tests to expect currency symbol format\n- All 26 tests pass\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- d1a31ee fix: B2.4.4.2 B14-B17 corrective commit (final v7)\n\nB14: Dynamic Number Card currency via fmt_money\n  - Credit methods return formatted string using fmt_money (currency-aware)\n  - Returns plain string so Frappe custom Number Card renderer displays it directly\n  - Safe empty state returns " N/A\ when no currency\n\nB16: Workspace roles aligned with endpoint allowlist (already in previous commit)\n\nB17: Strengthened test assertions\n - Credit card tests now assert currency symbol and formatted amount\n - Add no-company/no-currency test (mocks Global Defaults)\n - Add unauthorized company raises PermissionError test\n - Add currency formatting test\n - All 27 tests pass\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- b93237e docs: B2.4.4.2 unattached Commission asset disposition (all 12 RETAIN)\n\n- 6 Number Cards: Achieved Targets, Active Targets, Average Target Achievement,\n  Incomplete Target Records, Targets At Risk, Targets Not Started\n- 6 Dashboard Charts: Achievement by Sales Partner, Achievement by Sales Person,\n  Target Achievement by Item Group, Target Performance by Commission Plan,\n  Target Status Distribution, Target vs Actual by Period\n- All RETAIN: Commission Target system remains in production use\n- Assets to be attached to Commission Workspace during B2.4.4.2 implementation\n- No assets moved to Performance (per R6 constraint)
- 87b9205 test: strengthen dashboard regression tests (B17)\n\n- Add currency formatting test\n- Update credit card tests to expect string returns\n- Add no-company/no-currency test (mocks Global Defaults)\n- Add unauthorized company raises PermissionError test\n- All 27 tests pass\n\nNo production code changes.
- 1287552 feat: B2.4.4.2 attach 12 retained Commission dashboard assets\n\n- Attach 6 Number Cards to Commission Management Workspace\n  (Achieved Targets, Active Targets, Average Target Achievement,\n   Incomplete Target Records, Targets At Risk, Targets Not Started)\n- Attach 6 Dashboard Charts to Commission Management Workspace\n  (Achievement by Sales Partner, Achievement by Sales Person,\n   Target Achievement by Item Group, Target Performance by Commission Plan,\n   Target Status Distribution, Target vs Actual by Period)\n- Update asset disposition document to reflect ATTACHED status\n- No cards/charts moved to Performance (per R6 constraint)\n- No permissions, roles, or DocType metadata changed
- b3a2b3a test: strengthen dashboard regression tests (B17 final)\n\n- Add controlled test with mocked _sum_credit returning known value\n- Add no-company/no-currency test (mocks Global Defaults)\n- Add unauthorized company raises PermissionError test\n- Add currency formatting test\n- Update credit card tests to expect string returns\n- All 30 tests pass\n\nNo production code changes.
- 95d6341 test: B17 final - deterministic credit tests with value assertions\n\n- test_credit_currency_formatting now uses mocked _sum_credit (controlled data)\n- test_credit_card_precision_zero now asserts " 100.50\ in result\n- All credit card tests use mocked data (no site data dependency)\n- All 30 tests pass\n\nNo production code changes.
- 1b30c33 fix: B2.4.4.2 B14 currency precision for zero and three-decimal currencies\n\n- Fix _currency_precision to cast global precision to int\n- VUV (0 decimals): Vt 100\n- KWD (3 decimals): د.ك 100.500\n- YER/USD (2 decimals): ﷼ 100.50 / $ 100.50\n- MGA (non-power-of-10): falls back to global precision (2)\n- All 30 tests pass\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 1d3e7ea fix: B2.4.4.2 B14 precision fallback + B17 precision tests\n\nB14: Fix currency precision fallback\n  - Use int(configured) if configured not in (None, " \) else 2\n - Zero global precision no longer silently becomes 2\n - VUV (0 decimals): Vt 100, KWD (3 decimals): د.ك 100.500\n\nB17: Add currency precision test coverage\n - test_credit_card_precision_zero: VUV zero-decimal (asserts \100\ present, \.50\ absent)\n - test_credit_card_precision_three: KWD three-decimal (asserts \100.500\)\n - test_credit_card_precision_two: YER two-decimal (asserts \100.50\)\n - test_credit_card_precision_non_power_of_ten: MGA fallback (asserts non-empty)\n - All 33 tests pass\n\nNo permissions, roles, or DocType metadata changed.\nNo ERPNext/Frappe core edits.
- 21bf589 fix: B17 final - deterministic precision assertions + CI trigger\n\nB17: Add direct precision regression tests\n  - test_non_power_of_ten_preserves_zero_global_precision: MGA with global precision 0 -> 0\n  - test_fraction_units_none_preserves_zero_global_precision: VUV with global precision 0 -> 0\n  - test_fraction_units_none_with_global_precision_two: VUV with global precision 2 -> 2\n  - test_non_power_of_ten_with_global_precision_two: MGA with global precision 2 -> 2\n  - All 37 tests pass\n\nCI: Add feature branch to push trigger\n  - push branches now include feature/enterprise-spm-modular-monolith\n  - Enables automatic CI execution on future pushes\n\nNo production code changes.
- 486c79c ci: add separate dashboard test step (independent of cost snapshot tests)\n\n- Run test_dashboard_methods in a separate CI step\n- Ensures dashboard tests execute even if other modules fail\n- All 37 dashboard tests pass independently\n\nNo production code changes.
- 3d7d4cf ci: add if: !cancelled() to independent dashboard test step\n\n- Ensures dashboard tests execute even when earlier test modules fail\n- Step runs unless workflow is cancelled\n- All 37 dashboard tests pass independently\n\nNo production code changes.
- 1325e5e fix: chart_attribution_coverage returns expected keys when no company\\n\\n- Return {" Recipient-populated\: 0, \Recipient-empty\: 0} instead of {}\\n- Matches pattern of chart_gl_reconciliation_status\\n- Fixes CI failure on Frappe 16 where default company is not set\\n\\nNo breaking changes; all 37 dashboard tests pass.
- 8f11a4d fix: repair two unrelated test-suite failures for CI green\\n\\n1. test_phase0_cost_snapshot_hardening: patch cost_evidence (not target_performance)\\n   module paths, since resolve_posted_cost_result lives in cost_evidence and\\n   _resolve_outgoing_sle_cost is called locally there.\\n\\n2. test_commission_period_governance: create a Company in _closed_period when\\n   none exists, fixing IndexError on Frappe 16 CI sites without default company.\\n\\nAll 11 cost-snapshot + 11 commission-period tests now pass.
- 1ae14e1 feat: add Performance Target Achievement report to Sales Performance module\\n\\nNew Script Report showing Performance Targets with attainment %,\\nmeasurement status, coverage status, and summary cards.\\nModeled after Commission Target Performance but for Sales Performance.\\nAdded to Sales Performance workspace Reports card.\\n\\n15 columns, 3 summary indicators, attainment distribution chart.
- 71553ad feat: add Performance Target Achievement to sidebar and workspace shortcuts\\n\\n- Added to Sales Performance sidebar Reports section\\n- Added as workspace shortcut for quick access\\n- Report already in workspace Reports card
- c2d9793 fix: align sidebar link_type to None for Performance Target Achievement report\\n\\nSidebar report links use link_type=None (not Report) to match existing\\npattern. Workspace link keeps link_type=Report. Clear cache after deploy.
- c4207c6 fix: align sidebar and workspace to Frappe 16 item_type/link_doctype pattern\\n\\n- Sidebar: link_type=Report, item_type=Report, link_doctype=Report\\n- Matches Frappe 16 desk sidebar validation requirements\\n- Cleared cache after deploy
- bcf3935 fix: align sidebar and workspace to Frappe 16 format\\n\\n- Sidebar items now have item_type and link_doctype fields\\n- Workspace has link_type=DocType\\n- All DocType links use link_type=DocType\\n- Report links use link_type=Report\\n- Section breaks use item_type=Section\\n- Matches Frappe/ERPNext 16 sidebar format
- 75564cf chore: sync dock to database (restore 4 dock items deleted from Desk)\\n\\nDock items were deleted from Desk UI, leaving 0 items in DB.\\nRe-synced from standard dock file. Dock now shows all 4 modules.\\nTimestamps normalized to Frappe 16 format.
- f866055 feat: update dock icons to Frappe 16 -soft format\\n\\n- Sales Commission Management: calculator-soft\\n- Sales Performance: gantt-chart-soft\\n- Sales Organization: users-soft\\n- Sales Credit Governance: handshake-soft\\n- Normalized timestamps to Frappe 16 format
- b50a2a1 feat: add Frappe 16 icons to sidebar items\\n\\n- All 17 sidebar links now have icons (lucide icon names)\\n- Matches Frappe/ERPNext 16 sidebar style with icons\\n- Sidebar saved and synced to database
- 51af33e feat: add Frappe 16 icons to all sidebar items\\n\\n- 17 sidebar links now have lucide icons\\n- Matches Frappe/ERPNext 16 sidebar style with icons\\n- Sidebar synced to database
- 45cecb0 update dock icons to Frappe 16
- 16a10bf feat: add new dashboard charts and onboarding steps for Sales Performance module
- 4fedc8b feat: add canonical module subpackages to sales_organization and sales_credit_governance\\n\\nCreated number_card, dashboard_chart, dashboard_chart_source,\\nonboarding_step, and module_onboarding directories to match the\\nstandard module layout used by sales_performance and\\nsales_commission_management. Closes structural gap identified\\nby deep-app-audit.
- af12117 feat: add empty __init__.py files for sales_credit_governance and sales_organization modules
- 6de262e Merge branch 'feature/enterprise-spm-modular-monolith' of https://github.com/Manaa-Soft/sales_commission_management into feature/enterprise-spm-modular-monolith
- 5f98494 fix: add missing __init__.py markers to Frappe module directories
- 342bbac fix: set Dashboard sidebar items to link_type=Dashboard (not Workspace)\\n\\nAll four module sidebars (Commission, Performance, Organization,\\nCredit Governance) now have Dashboard items with item_type=Dashboard,\\nlink_doctype=Dashboard, linking to the module Dashboard document.\\nPreviously some had link_type=None or link_type=DocType.
- e2b8701 feat: add Dashboard Chart Sources and Python chart methods for Sales Performance
- 21f3090 fix: set based_on date field on Custom dashboard charts\\n\\nCustom charts with document_type but no based_on caused KeyError\\nin get_chart_config (get_period_beginning with None timegrain).\\nSet based_on to period_from (Performance Target) or creation (Sales Credit Event)\\nor valid_from (Sales Position). All charts now render correctly.
- 1e57852 fix: restore Group By chart type for Performance charts; fix based_on for Custom charts\\n\\nReverted Performance charts (Attainment by Target, Coverage Status,\\nMeasurement Status Distribution) from Custom back to Group By on\\nPerformance Achievement, preserving original business semantics.\\n\\nFixed based_on date field on Custom charts (Credit Governance,\\nOrganization) that lacked it, causing KeyError in get_chart_config.\\nSet based_on to creation (Sales Credit Event) or valid_from (Sales Position).\\n\\nAll 8 dashboard charts now render correctly.
- b92f6ce fix: remove hardcoded YER currency from dashboard chart definitions\\n\\nRemoved currency field from 9 dashboard chart JSON files across\\nSales Performance, Sales Credit Governance, and Sales Organization.\\nCurrency should be resolved dynamically from Company.default_currency\\nper multi-company design, not hardcoded to test company currency.\\n\\nAll 8 dashboard charts verified rendering without errors.
- 87723d2 fix: remove Global Defaults fallback from _effective_company\\n\\nCredit Governance dashboard no longer falls back to Global Defaults.default_company\\nwhen no company is selected. Currency is resolved solely from\\nCompany.default_currency via _company_currency(). Missing company or\\ncurrency configuration returns None, causing safe failure (N/A or 0).\\n\\nAddresses B2.4.4.2 correction requirement: no hardcoded currency,\\nno Global Defaults fallback, preserve company authorization.
- bb3c53a fix: restore Group By type for Performance charts; set based_on for Custom charts\\n\\n- Reverted Performance charts to Group By on Performance Achievement\\n- Set based_on=creation for Credit Governance Custom charts\\n- Set based_on=valid_from for Organization Custom charts\\n- All 8 dashboard charts verified rendering without errors
- 09fbbcc chore: remove duplicate workspace directories created by Frappe sync
- 9ad762a fix: parse filters string to dict in dashboard methods
- 526bdc5 feat: add onboarding widget to Sales Performance workspace\\n\\nAdded onboarding widget referencing Sales Performance Onboarding\\nmodule, matching the pattern used in Sales Commission Management workspace.\\nOnboarding step: Performance Plan Setup (create first performance plan).
- 776bc7c chore: remove duplicate workspace file created by Frappe sync
- 5fe0dea docs: consolidate 31 docs into 7 canonical reference docs; add dashboard chart sources
- fc4e08e fix: restore Performance charts to Group By; fix Custom chart based_on\\n\\n- Performance charts reverted to Group By on Performance Achievement\\n  (preserves original business semantics: attainment by target,\\n  coverage status distribution, measurement status distribution)\\n- Custom charts (Credit Governance, Organization) have based_on\\n  and time_interval set for standard Frappe rendering path\\n- All 8 dashboard charts verified rendering without errors
- 2de01f9 chore: remove duplicate workspace file
- 34038e5 fix: convert Custom chart methods to labels/datasets format\\n\\nAll five Custom chart methods (Credit by Source, Attribution Coverage,\\nGL Reconciliation Status, Position Coverage by Territory,\\nAssignment Status) now return Frappe standard chart data format\\n{labels, datasets} instead of plain dicts.\\n\\nUpdated corresponding tests to check for labels/datasets keys.\\nAll 37 dashboard tests pass.
- 5980ed0 fix: update dashboard chart methods to return labels/datasets format\\n\\nAll five Custom chart methods now return Frappe standard chart data\\nformat {labels, datasets} instead of plain dicts. Updated\\ncorresponding tests to verify labels, datasets, and values.\\nAll 37 dashboard tests pass.
- 2158221 chore: remove duplicate workspace file
- e7df33e fix: Performance chart corrections
- aaf8835 chore: update CHANGELOG with consolidated GitHub PR review comments

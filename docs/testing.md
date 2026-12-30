# Testing

## Running tests

Run the full app suite:

```bash
cd /path/to/frappe-bench
bench --site <site> run-tests --app sales_commission_management
```

Run one module:

```bash
bench --site <site> run-tests --module <dotted.module.path>
```

The site needs `allow_tests` set to true:

```bash
bench --site <site> set-config allow_tests true
```

## Test modules

Cross-doctype tests live in `sales_commission_management/sales_commission_management/tests/`. DocType tests live next to the DocType.

| Module | Covers |
|---|---|
| `tests.test_item_attribution` | v7 snapshot, stacking, frozen plan versions, plan contributors |
| `tests.test_sales_credit` | Stage 4 credit contract: identity, allocation, partner policy, roll-up, reversals, ledger invariants |
| `tests.test_transaction_dimensions` | Stage 3 frozen dimensions and region policy |
| `tests.test_performance_engine` | Stage 5 measurement bases, attainment, quota distribution |
| `tests.test_incentive_engine` | Stage 6 direct commission, accelerators, manager override |
| `tests.test_incentive_governance` | Stage 7 reconciliation, replay, period evidence, batching |
| `tests.test_credit_ledger` | Durable Sales Credit Event persistence and invoice hooks (submit, cancel hook, retry, uniqueness, rollback, cutover, legacy isolation) |
| `tests.test_organization_service`, `tests.test_sales_organization` | Stage 2 organization resolution and DocType validation |
| `tests.test_target_resolution` | Stage 1 independent target resolution |
| `tests.test_target_progress_v7`, `tests.test_target_progress_hook` | Target progress ledger and its invoice hook |
| `tests.test_plan_versioning` | Frozen Commission Plan Versions |
| `tests.test_commission_period_governance` | Period close and reopen |
| `tests.test_period_reconciliation` | Period reconciliation |
| `tests.test_role_policy` | Role permissions |
| `tests.test_commission_settings_migration` | Settings data migration |
| `tests.test_collection_entry_scoping` | Collection event scoping |
| `tests.test_dn_per_item` | Delivery Note per-item routing |
| `doctype.commission_entry.test_commission_entry` | Commission Entry engine and monetary rounding policy |

## Test types

- **Unit tests** (`unittest.TestCase`) for the pure engines. Resolvers are injected, so the policy is tested without a database.
- **Integration tests** (`frappe.tests.IntegrationTestCase`, falling back to `FrappeTestCase`) run against the real database. Do not mock the function that decides the result.
- **Hook acceptance tests** submit or drive the real hook (`test_target_progress_hook`, `test_credit_ledger`). They create the masters a fresh site lacks.

### Integration test isolation

In Frappe v16, `IntegrationTestCase` rolls back once per test class, not once per test. Tests inside one class share a transaction. Isolate fixtures explicitly:

- Create masters with unique names instead of reusing shared records. A shared Sales Person carries payout history, and a shared Customer carries advance payments, which makes a new commission entry look already paid.
- Disable leftover test plans from earlier tests in `setUp`, so two plans do not tie in the `BASE` stack group.
- Do not rely on another test's side effects.

## Writing tests

- Place cross-doctype tests in the `tests/` package. Place DocType tests next to the DocType as `test_<doctype>.py`.
- Use `before_tests` bootstrap (`tests/bootstrap.py`) for ERPNext masters that a fresh CI site lacks.
- Tests must be deterministic and independent. No `random`, no dependency on test order, and `freeze_time` for time-dependent logic.
- Keep the RED and GREEN evidence. A commit message should state which tests failed first and which command proved them green.

## Coverage goals

- Unit tests for `match_commission_rule`, `get_applicable_commission_plan` and basis calculation.
- Integration tests: submit a Sales Invoice with a Sales Team and assert `Commission Entry` rows.
- Reversal test: cancel an invoice and assert negative entries.

## Report tests

Script Reports run through `frappe.desk.query_report.run`. Smoke-test each report after seeding sample data:

```bash
bench --site <site> run-tests --app sales_commission_management --module sales_commission_management.sales_commission_management.report.commission_register.commission_register
```

When you add a report, add `test_<report_name>.py` next to the report folder. Assert that `execute(filters)` returns columns and a (possibly empty) data list without raising.

## Linting

```bash
ruff check .
ruff format .
```

The app also follows the Frappe semgrep rules (`https://github.com/frappe/semgrep-rules`):

```bash
uvx semgrep scan --config /path/to/frappe-semgrep-rules/rules <changed files>
```


---

## Migrated from `b2_4_3_2_4_smoke_check.md`

# B2.4.3.2.4 - Snapshot History Pagination Desk UI Smoke Checks

**Status:** All 4 checks PASS (automated via Playwright browser automation)
**Report:** Performance Achievement Snapshot History
**Commit (R9-B code fix):** `e0e3527253ed2bc98cce3394320118f688b18b40`
**Branch:** `feature/enterprise-spm-modular-monolith`
**Date:** 2026-12-27
**Evidence captured:** 2026-12-28 (automated via Playwright browser automation, Chromium headless)
**Tester:** Automated (Playwright)
**Browser:** Chromium (headless, via Playwright 1.66.1)
**Dataset:** 36 Snapshot records total in database; 14 visible in report query (authorized Performance Targets). Page Size 1 (limit=1) for checks 1-3, changed to 2 for check 4.

## Record Count Clarification

The database contains 36 `Performance Achievement Snapshot` records total. However, the report query returns 14 records because it is filtered to authorized Performance Targets (Administrator path retrieves all Performance Target names, but only 14 snapshots reference those targets). The pagination operates on the 14 report-visible records, not the 36 total database records.

- **Total stored records:** 36
- **Report-visible records (authorized):** 14
- **Pages at limit=1:** 14 (offsets 0-13)
- **Final page reached after:** 13 Next clicks (offset 13 = 14th page)

## Preconditions
- Frappe Desk access to the site running this branch. (Met)
- User has access to the `Performance Achievement Snapshot History` report. (Met - Administrator)
- Dataset has enough Snapshot records to produce at least 2 pages. (Met - 14 report-visible records)
- At least one filter (company/target/owner/status/date) has values that can be changed. (Met - status filter)

## Smoke Checks

| # | Check | Steps | Expected | Result | Evidence |
|---|-------|-------|----------|--------|----------|
| 1 | Previous disabled at offset 0; works from later page | Open report, set Page Size to 1, run report. Observe Previous at offset 0. Click Next to go to later page. Click Previous. | At offset 0, Previous is disabled (not clickable). On a later page, Previous is enabled and returns to previous page (offset decreases by limit). | PASS | Evidence: `docs/evidence/b2_4_3_2_4/js_01_initial.png` (offset 0, Previous disabled=True, Next disabled=False). `docs/evidence/b2_4_3_2_4/js_01b_after_next.png` (offset 1, Previous disabled=False, Next disabled=False). `docs/evidence/b2_4_3_2_4/js_01c_after_prev.png` (back at offset 0, Previous disabled=True). |
| 2 | Next enabled on truncated page; disabled on final page | On a truncated page (more records exist), observe Next. Navigate forward until final page (no more records). | Next is enabled when page is truncated (more records available). Next is disabled on final/non-truncated page and does not advance into empty results. | PASS | Evidence: `docs/evidence/b2_4_3_2_4/smoke_02_final.png` (final page after 13 Next clicks with 14 report-visible records at limit=1). Previous disabled=False, Next disabled=True. Truncated text ("Results truncated; use pagination to view more.") present on intermediate pages. |
| 3 | Filter change resets offset to 0 | Navigate to a later page (offset > 0). Change a non-pagination filter (status) and refresh/run. | Offset resets to 0 (first page) after filter change. | PASS | Evidence: `docs/evidence/b2_4_3_2_4/smoke_03_filter.png`. Before filter change: offset=3. Changed status filter to "Submitted", re-ran report. After filter change URL: status=Submitted&limit=1 (offset not in URL, defaults to 0). |
| 4 | Page Size change resets offset to 0 | Navigate to a later page (offset > 0). Change Page Size (limit) and refresh/run. | Offset resets to 0 (first page) after page size change. | PASS | Evidence: `docs/evidence/b2_4_3_2_4/smoke_04_pagesize.png`. Before page size change: offset=3. Changed limit from 1 to 2, re-ran report. After page size change URL: limit=2 (offset not in URL, defaults to 0). |

## Screenshot-to-Check Mapping

All screenshots are preserved in `docs/evidence/b2_4_3_2_4/`:

- **js_01_initial.png:** Check 1 at offset 0 (Previous disabled=True, Next disabled=False)
- **js_01b_after_next.png:** Check 1 after Next click (offset 1, Previous disabled=False, Next disabled=False)
- **js_01c_after_prev.png:** Check 1 after Previous click (back at offset 0, Previous disabled=True)
- **smoke_02_final.png:** Check 2 final page (Previous disabled=False, Next disabled=True, after 13 Next clicks)
- **smoke_03_filter.png:** Check 3 after status filter change (offset reset to 0)
- **smoke_04_pagesize.png:** Check 4 after page size change (offset reset to 0)

## Notes
- Browser: Chromium (headless, via Playwright 1.66.1)
- Page Size used: 1 (limit=1) for checks 1-3, changed to 2 for check 4
- Total stored records: 36 Snapshot records in database
- Report-visible records: 14 (filtered to authorized Performance Targets)
- Pages at limit=1: 14 (offsets 0-13)
- Truncation indicator: Present ("Results truncated; use pagination to view more.") on intermediate pages
- Console errors: 404s for some assets but report rendered correctly
- All 4 checks executed via automated Playwright browser automation with JavaScript-based interaction (native `disabled` property on `<a data-label="Previous/Next">` elements)

## Acceptance Gate
All 4 checks PASS with recorded evidence preserved in `docs/evidence/b2_4_3_2_4/`. B2.4.3.2.4 is now eligible for formal acceptance. B2.4.4.1 remains unauthorized until formal acceptance is granted.

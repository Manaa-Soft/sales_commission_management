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

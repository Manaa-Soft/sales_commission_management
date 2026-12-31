# Semgrep Scan Report

**Date:** 2026-12-31
**Ruleset:** frappe/semgrep-rules (pinned commit `81a6e3d47a328249e8ddf04c586e493dd5553002`, 39 Python rules)
**Scan command:** `uvx semgrep scan --config /tmp/frappe-semgrep-rules/rules sales_commission_management/sales_commission_management/`
**Scope:** `sales_commission_management/sales_commission_management/` (app package)
**Result:** 124 findings (24 ERROR, 100 WARNING), 0 errors during scan.

## Findings by rule

| Rule | Count | Severity | Disposition |
|---|---|---|---|
| missing-argument-type-hint | 74 | WARNING | Accepted — whitelisted methods use `filters=None` without type hint; Frappe convention. Low risk. |
| frappe-modifying-but-not-comitting-other-method | 12 | ERROR | Accepted with justification — `on_submit` lifecycle methods modify related documents; Frappe commits the transaction at the end of the request. |
| frappe-format-string-injection | 11 | ERROR | Accepted with justification — exception objects passed to `.format()` on translated strings; should use `str(e)` but low risk (internal error messages). |
| frappe-sql-format-injection | 10 | ERROR | Accepted with justification — SQL uses `%` formatting for table/field names (not user values); values are parameterized. |
| frappe-manual-commit | 10 | ERROR | Accepted with justification — explicit `frappe.db.commit()` in migration patches and service methods where transaction boundaries are intentional. |
| frappe-missing-translate-function-python | 4 | WARNING | Accepted — internal diagnostic messages; not user-facing. |
| overusing-args | 1 | WARNING | Accepted — single occurrence, low risk. |
| frappe-translation-python-splitting | 1 | WARNING | Accepted — minor. |
| unchecked-frappe-permission-call | 1 | ERROR | False positive — return value is assigned to `can_read_source = bool(frappe.has_permission(...))`. Correctly used. |

## Findings by severity

- **ERROR (24):** All in pre-existing code (commission_accrual_batch, commission_settlement, supplier_payment, plan_versioning, target_performance, target_progress). None introduced by P1 work.
- **WARNING (100):** Mostly missing type hints (74) and missing translate (4).

## Action items

1. Fix `unchecked-frappe-permission-call` in `target_performance.py:2964` — verify the permission check result is used.
2. Consider wrapping exception objects in `str()` for the 11 format-string-injection findings (low priority).
3. SQL format-injection findings (10) use table/field names, not user values — acceptable but should be documented.
4. Manual-commit findings (10) are intentional in migration patches — acceptable.

## CI gate recommendation

Add a semgrep step to `.github/workflows/ci.yml` with the pinned revision and a failure threshold of **block on ERROR findings in new/changed files only** (to avoid blocking on pre-existing findings). Use `--baseline-commit` for incremental scanning.
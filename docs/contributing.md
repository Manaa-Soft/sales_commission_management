# Contributing

## Workflow

1. Fork the repo and create a feature branch.
2. Make changes following existing conventions (PEP 8, Frappe style).
3. Add/update tests.
4. Run lint + tests locally.
5. Open a PR with a clear description.

## Code conventions

- Python: PEP 8, 4-space indent, type hints where helpful.
- Frappe: use `frappe.get_doc`, `frappe.db`, `frappe.get_all`; avoid raw SQL.
- Keep hook functions thin; move logic into module-level helpers.
- Do not mutate core ERPNext code – use `doc_events` / scheduler hooks.
- No hardcoded secrets; use site config / environment variables.

## Commit messages

Conventional commits: `feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`.

## Pull requests

- One logical change per PR.
- Include test evidence.
- Update docs when behavior changes.

## Reporting issues

Open an issue with reproduction steps, expected vs actual behavior, and Frappe/ERPNext versions.
" filepath="C:\Users\lenovo\Downloads\Sales Commission Management for ERPNext\sales_commission_management\docs\contributing.md"

## Guardrails for the incentive architecture

- Keep each stage independent. A later stage reads the frozen output of the earlier one, never live configuration.
- Do not let a roll-up become primary credit, and do not reuse one percentage field for another.
- Do not create Commission Entries, accruals or settlements from target progress or credit events.
- No Frappe/ERPNext core edits. Fail closed on missing FX, attribution or organization evidence.
- Do not enable a cutover in production without v15/v16 bench validation and Finance/Product sign-off.

## Semgrep scan (WP-H)

Pinned rules revision: `81a6e3d47a328249e8ddf04c586e493dd5553002` (39 Python rules).

Scan command:
```
uvx semgrep scan --config /path/to/frappe-semgrep-rules/rules sales_commission_management/sales_commission_management/
```

Rules repository: `https://github.com/frappe/semgrep-rules.git`

Findings: 124 (24 ERROR, 100 WARNING). Full disposition in `docs/semgrep-scan-report.md`.

CI gate: block on ERROR findings in new/changed files; warn on WARNING.


---

## Migrated from `semgrep-dispositions.md`

# Semgrep findings disposition

Scan: Frappe semgrep rules (`github.com/frappe/semgrep-rules`) over the files changed on
`feature/improvment_commission` since `0f60e55`, on the manaa-soft bench (v17 develop).

Result: **no new findings on changed lines**. Five pre-existing findings remain in the
security baseline. They are recorded here with their disposition; none is treated as
automatically safe because the scan reported "no new findings".

## 1-2. `frappe-sql-format-injection` - commission_entry.py

### `lock_referenced_invoices` (line ~6276)

```python
table = "tabSales Invoice" if rdt == "Sales Invoice" else "tabPOS Invoice"
frappe.db.sql("SELECT name FROM `{0}` WHERE name = %s FOR UPDATE".format(table), (invoice,))
```

**Disposition: false positive (safe by construction).** `rdt` is filtered two lines above to
`("Sales Invoice", "POS Invoice")`, and `table` is one of two string literals. No caller input
reaches the interpolated identifier; `invoice` is parameterized.

### `generate_item_attribution_entries` lock (line ~3209)

```python
frappe.db.sql("SELECT name FROM `tab{0}` WHERE name = %s FOR UPDATE".format(doc.doctype), (doc.name,))
```

**Disposition: accepted, trusted identifier.** `doc.doctype` is the DocType of the document
instance the framework is processing, not request input; `doc.name` is parameterized. It
cannot carry SQL syntax beyond a registered DocType name. Optional hardening (not required
for safety): assert the doctype is in an allowlist before interpolating.

## 3. `frappe-format-string-injection` - plan_versioning.py

At lines ~264, ~284 and ~491 an exception object is passed to `.format()` in a translated
message:

```python
_("Could not read Commission Plan Version {0}: {1}").format(plan_version_name, ex)
```

**Disposition: accepted with a follow-up.** `str(ex)` is rendered anyway; the real question is
exception-detail exposure. The messages surface through `frappe.throw` to users processing
commissions. Our own validation messages and JSON parse errors are controlled text, but this is
**not a general sanitization guarantee**: a database read failure is wrapped in
`PlanVersionValidationError` together with the raw driver exception (plan_versioning.py), so it
can carry table or SQL fragments whenever a handler surfaces it to a user. Severity is low on an
ERP site where these users already see framework errors, but the clean fix is to log
`frappe.get_traceback()` and show a generic message with the version name. Kept in the baseline
until that follow-up lands.

## Rule for future scans

A finding is closed only with a disposition like the ones above (trusted-by-construction
proof, allowlist, or a linked fix). "No new findings" alone does not close anything.

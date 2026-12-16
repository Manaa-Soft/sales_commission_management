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

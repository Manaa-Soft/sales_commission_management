# Frappe v16 Customer Group Fixture Compatibility

**Date:** 2026-12-31
**Status:** Known issue — ERPNext v16 test bootstrap
**Scope:** Test infrastructure only; no application code changes.

## Problem

Frappe/ERPNext v16 `BootStrapTestData()` creates a "Test Customer Group" that is not
configured as a group node (`is_group = 0`). ERPNext v16 validation then rejects it:

```
Customer Group Test Customer Group must be a group node
```

This occurs during `TestCommissionPlan.setUpClass`, before any app test code runs.

## Classification

- **Root cause:** ERPNext v16 test bootstrap / `make_test_records` creates the Customer Group
  without setting `is_group = 1`.
- **Scope:** Frappe/ERPNext core test infrastructure, not this app's code.
- **Impact:** `TestCommissionPlan` tests do not execute on Frappe v16 CI.

## App-level mitigation attempted

`before_tests` in `sales_commission_management/tests/bootstrap.py` includes:

```python
if frappe.db.exists("Customer Group", "Test Customer Group"):
    frappe.db.set_value("Customer Group", "Test Customer Group", "is_group", 1)
```

However, this runs **before** ERPNext's `BootStrapTestData()`, so the Customer Group does not yet exist at that point. The fix cannot take effect.

## Recommended resolution

1. **Preferred:** Fix in ERPNext v16 core (set `is_group = 1` when creating "Test Customer Group" in bootstrap test data). This is an ERPNext issue, not an app issue.
2. **Alternative:** Add an app-owned `global_test_dependencies` entry that creates "Test Customer Group" as a group node before ERPNext's bootstrap. This may not prevent ERPNext from creating its own non-group version.
3. **Fallback:** Document the incompatibility and exclude `TestCommissionPlan` from the v16 matrix until ERPNext is updated. The v15 matrix remains green.

## Decision

No app code change is recommended at this time. The issue is tracked as a known Frappe v16 compatibility item. The `before_tests` bootstrap code remains as a best-effort mitigation for sites where the group already exists.
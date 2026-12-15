"""Test-environment bootstrap for fresh sites.

A fresh bench site has only the masters that Frappe/ERPNext installation
creates. Creating a Company triggers ERPNext's default warehouse creation,
which links Warehouse Type "Transit"; when that master is absent the fixture
fails with a LinkValidationError before any commission code runs. Ensure it
once per test run (the hook is idempotent).
"""

import frappe


def before_tests():
    for name in ("Transit",):
        if not frappe.db.exists("Warehouse Type", name):
            frappe.get_doc({"doctype": "Warehouse Type", "name": name}).insert(
                ignore_permissions=True
            )

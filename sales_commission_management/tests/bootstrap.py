"""Test-environment bootstrap for fresh test sites.

Two version gaps are closed here, once per test run:

- A fresh bench site has only the masters that Frappe/ERPNext installation
  creates. Creating a Company triggers ERPNext's default warehouse creation,
  which links Warehouse Type "Transit"; when that master is absent the fixture
  fails with a LinkValidationError before any commission code runs.
- Frappe v15 has no ``frappe.tests.IntegrationTestCase``/``UnitTestCase``
  (they are v16+ names). The aliases are injected before test modules import
  them, so modules stay version-agnostic.
"""

import frappe


def before_tests():
    from frappe.utils import getdate, nowdate

    for name in ("Transit",):
        if not frappe.db.exists("Warehouse Type", name):
            frappe.get_doc({"doctype": "Warehouse Type", "name": name}).insert(
                ignore_permissions=True
            )
    # Frappe v16 ERPNext bootstrap requires "Test Customer Group" to be a
    # group node; ensure it is one if it already exists (compatibility fix).
    if frappe.db.exists("Customer Group", "Test Customer Group"):
        frappe.db.set_value("Customer Group", "Test Customer Group", "is_group", 1)
    # ERPNext's own test bootstrap creates stock documents dated today; a
    # fresh site has no Fiscal Year covering it.
    today = getdate(nowdate())
    covering = frappe.get_all(
        "Fiscal Year",
        filters={"year_start_date": ["<=", today], "year_end_date": [">=", today]},
        limit=1,
    )
    if not covering:
        fy = frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": str(today.year),
                "year_start_date": "{0}-01-01".format(today.year),
                "year_end_date": "{0}-12-31".format(today.year),
            }
        )
        # Link to all existing companies so ERPNext's FiscalYearError is avoided.
        for comp in frappe.get_all("Company", pluck="name"):
            fy.append("companies", {"company": comp})
        fy.insert(ignore_permissions=True)
    # A fresh site may have no Party Type masters; GL entries then reject a
    # perfectly valid Customer/Supplier party.
    if frappe.db.exists("DocType", "Party Type"):
        for party_type, account_type in (
            ("Customer", "Receivable"),
            ("Supplier", "Payable"),
            ("Employee", "Payable"),
        ):
            if not frappe.db.exists("Party Type", party_type):
                frappe.get_doc(
                    {
                        "doctype": "Party Type",
                        "party_type": party_type,
                        "account_type": account_type,
                    }
                ).insert(ignore_permissions=True)
    _install_test_case_aliases()


def _install_test_case_aliases():
    """Map v16+ test case names onto the v15 implementation.

    Frappe v15 exposes ``FrappeTestCase`` from ``frappe.tests.utils``; many test
    modules (here and in other apps) import ``IntegrationTestCase`` or
    ``UnitTestCase`` from ``frappe.tests``. Injecting the aliases before module
    import keeps those modules version-agnostic without editing each import.
    """
    import frappe.tests

    try:
        from frappe.tests.utils import FrappeTestCase
    except ImportError:
        return
    for name in ("IntegrationTestCase", "UnitTestCase"):
        if not hasattr(frappe.tests, name):
            setattr(frappe.tests, name, FrappeTestCase)

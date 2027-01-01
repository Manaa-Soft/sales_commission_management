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


def ensure_fiscal_years():
    """Ensure active Fiscal Years cover both system and site-local dates.

    ERPNext's test bootstrap creates ``Wind Power LLC`` with a Fiscal Year built
    from ``now_datetime().year`` while HRMS's ``before_tests`` asks
    ``get_fiscal_year(nowdate())``. Around a calendar-year boundary these two
    dates can belong to different years when the site timezone differs from the
    runner timezone, causing ``FiscalYearError`` before this app's own
    ``before_tests`` hook runs. Creating both years idempotently closes that gap.
    """
    from frappe.utils import getdate, now_datetime, nowdate

    if not frappe.db.table_exists("Fiscal Year"):
        return
    today = getdate(nowdate())
    # Cover the adjacent years as well: when the runner clock and the site
    # timezone straddle New Year's Eve, ``nowdate()`` and ``now_datetime()``
    # can disagree by one day/year (ERPNext creates a FY from one, HRMS asks
    # the other in ``before_tests``).
    years = {today.year - 1, today.year, today.year + 1, now_datetime().year}
    for year in sorted(years):
        start = "{0}-01-01".format(year)
        end = "{0}-12-31".format(year)
        overlapping = frappe.get_all(
            "Fiscal Year",
            filters={
                "year_start_date": ["<=", end],
                "year_end_date": [">=", start],
            },
            limit=1,
        )
        if overlapping:
            continue
        frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": str(year),
                "year_start_date": start,
                "year_end_date": end,
            }
        ).insert(ignore_permissions=True)


def prepare_test_fiscal_years():
    """CI pre-step: run ERPNext's before_tests hook (v15 only), then ensure FYs.

    Frappe v15's ``erpnext.setup.utils.before_tests`` creates the default test
    company with a Fiscal Year derived from ``now_datetime().year``; v16 has no
    such hook. Calling it through ``get_hooks`` keeps this version-agnostic.
    """
    for hook in frappe.get_hooks("before_tests", app_name="erpnext") or []:
        frappe.get_attr(hook)()
    ensure_fiscal_years()
    frappe.db.commit()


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
    ensure_fiscal_years()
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

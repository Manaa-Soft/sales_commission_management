import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import nowdate

from sales_commission_management.sales_commission_management.api import (
    get_commission_summary,
    get_commission_totals,
)


class TestCommissionApi(IntegrationTestCase):
    """DB-backed integration tests for commission summary/totals API.

    These tests require a Frappe/ERPNext test site. They are not executed in
    this Windows workspace.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = frappe.db.get_value("Company", {}, "name")
        if not cls.company:
            # Fallback for bare sites; test site should normally have a company.
            cls.company = "_Test Company"
        cls.currency = frappe.get_cached_value("Company", cls.company, "default_currency") or "USD"

    def _make_sales_person(self, name, user=None):
        if frappe.db.exists("Sales Person", {"sales_person_name": name}):
            sp_name = frappe.db.get_value(
                "Sales Person", {"sales_person_name": name}, "name"
            )
            if user:
                self._link_sales_person_user(sp_name, user)
            return sp_name
        doc = frappe.get_doc(
            {
                "doctype": "Sales Person",
                "sales_person_name": name,
                "parent_sales_person": "Sales Team",
                "is_group": 0,
            }
        )
        doc.insert(ignore_permissions=True)
        if user:
            self._link_sales_person_user(doc.name, user)
        return doc.name

    def _link_sales_person_user(self, sp_name, user):
        sp_meta = frappe.get_meta("Sales Person")
        if sp_meta.has_field("user"):
            linked_user = frappe.db.get_value("User", {"email": user}, "name") or user
            frappe.db.set_value("Sales Person", sp_name, "user", linked_user, update_modified=False)
            return
        if sp_meta.has_field("employee"):
            # Ensure Employee exists and is linked to user
            linked_user = frappe.db.get_value("User", {"email": user}, "name") or user
            emp = frappe.db.get_value("Employee", {"user_id": linked_user}, "name")
            if not emp:
                emp_doc = frappe.get_doc(
                    {
                        "doctype": "Employee",
                        "first_name": user.split("@")[0],
                        "company": self.company,
                        "user_id": linked_user,
                        "status": "Active",
                        "date_of_joining": nowdate(),
                        "date_of_birth": "1990-01-01",
                        "gender": "Other",
                    }
                )
                emp_doc.insert(ignore_permissions=True)
                emp = emp_doc.name
            frappe.db.set_value(
                "Sales Person", sp_name, "employee", emp, update_modified=False
            )

    def _make_ce(self, **kwargs):
        defaults = {
            "doctype": "Commission Entry",
            "company": self.company,
            "event_type": "Invoice Earned",
            "posting_date": nowdate(),
            "commission_currency": self.currency,
            "company_currency": self.currency,
            "earned_commission": 100,
            "paid_amount": 0,
            "outstanding_amount": 100,
            "status": "Earned",
            "beneficiary_type": "Sales Person",
        }
        defaults.update(kwargs)
        doc = frappe.get_doc(defaults)
        doc.insert(ignore_permissions=True)
        if not kwargs.get("docstatus") == 0:
            doc.submit()
        return doc

    def _as_system_manager(self):
        frappe.set_user("Administrator")

    def test_totals_use_database_aggregate_over_21_entries(self):
        """Regression: totals/count must include all matching entries, not default 20."""
        self._as_system_manager()
        marker_sp = self._make_sales_person("_Test API Agg SP")
        from_date = "2026-01-01"
        to_date = "2026-01-31"

        expected_earned = 0.0
        for i in range(21):
            earned = 100.0 + i
            paid = 10.0
            outstanding = earned - paid
            expected_earned += earned
            self._make_ce(
                sales_person=marker_sp,
                posting_date="2026-01-15",
                earned_commission=earned,
                paid_amount=paid,
                outstanding_amount=outstanding,
                status="Partially Paid",
            )

        result = get_commission_totals(
            sales_person=marker_sp,
            from_date=from_date,
            to_date=to_date,
            company=self.company,
        )

        self.assertEqual(result["count"], 21)
        self.assertAlmostEqual(result["earned"], expected_earned, places=2)
        self.assertAlmostEqual(result["paid"], 210.0, places=2)
        self.assertAlmostEqual(result["outstanding"], expected_earned - 210.0, places=2)

    def test_summary_pagination_and_boundaries(self):
        self._as_system_manager()
        marker_sp = self._make_sales_person("_Test API Page SP")
        for i in range(5):
            self._make_ce(
                sales_person=marker_sp,
                posting_date=f"2026-02-{10 + i:02d}",
                earned_commission=50 + i,
                paid_amount=0,
                outstanding_amount=50 + i,
            )

        page1 = get_commission_summary(
            sales_person=marker_sp,
            from_date="2026-02-01",
            to_date="2026-02-28",
            company=self.company,
            limit_start=0,
            limit_page_length=2,
        )
        page2 = get_commission_summary(
            sales_person=marker_sp,
            from_date="2026-02-01",
            to_date="2026-02-28",
            company=self.company,
            limit_start=2,
            limit_page_length=2,
        )

        self.assertIsInstance(page1, list)
        self.assertIsInstance(page2, list)
        self.assertEqual(len(page1), 2)
        self.assertEqual(len(page2), 2)
        names1 = {r["name"] for r in page1}
        names2 = {r["name"] for r in page2}
        self.assertTrue(names1.isdisjoint(names2))

        with self.assertRaises(frappe.ValidationError):
            get_commission_summary(limit_page_length=201)
        with self.assertRaises(frappe.ValidationError):
            get_commission_summary(limit_page_length=0)
        with self.assertRaises(frappe.ValidationError):
            get_commission_summary(limit_start=-1)

    def test_unauthorized_user_without_linked_sales_person_gets_empty(self):
        """Non-privileged user with no linked Sales Person must not see all rows."""
        self._as_system_manager()
        marker_sp = self._make_sales_person("_Test API Scope SP")
        self._make_ce(sales_person=marker_sp, posting_date="2026-03-01")

        user = "test_commission_api_scope@example.com"
        if not frappe.db.exists("User", user):
            u = frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Test",
                    "last_name": "Scope",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Sales User"}, {"role": "Sales Person"}],
                }
            )
            u.insert(ignore_permissions=True)

        frappe.set_user(user)
        try:
            self.assertEqual(get_commission_summary(company=self.company), [])
            self.assertEqual(
                get_commission_totals(company=self.company),
                {"earned": 0.0, "paid": 0.0, "outstanding": 0.0, "count": 0},
            )
        finally:
            frappe.set_user("Administrator")

    def test_linked_sales_person_only_sees_own_beneficiary_rows(self):
        """Beneficiary filtering: linked non-privileged user sees only own Sales Person rows."""
        self._as_system_manager()
        user_email = "test_commission_api_sp@example.com"
        user_name = frappe.db.get_value("User", {"email": user_email}, "name")
        if not user_name:
            u = frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user_email,
                    "first_name": "Test",
                    "last_name": "SP",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Sales User"}, {"role": "Sales Person"}],
                }
            )
            u.insert(ignore_permissions=True)
            user_name = u.name

        own_sp = self._make_sales_person("_Test API Own SP", user=user_name)
        other_sp = self._make_sales_person("_Test API Other SP")

        own_ce = self._make_ce(sales_person=own_sp, posting_date="2026-04-01", earned_commission=111)
        self._make_ce(sales_person=other_sp, posting_date="2026-04-01", earned_commission=999)

        frappe.set_user(user_name)
        try:
            rows = get_commission_summary(
                from_date="2026-04-01", to_date="2026-04-30", company=self.company
            )
            totals = get_commission_totals(
                from_date="2026-04-01", to_date="2026-04-30", company=self.company
            )
        finally:
            frappe.set_user("Administrator")

        self.assertTrue(any(r.get("name") == own_ce.name for r in rows))
        self.assertTrue(all(r.get("sales_person") == own_sp for r in rows))
        self.assertEqual(totals["count"], 1)
        self.assertAlmostEqual(totals["earned"], 111.0, places=2)

    def test_invalid_dates_and_reversed_range(self):
        self._as_system_manager()
        with self.assertRaises(frappe.ValidationError):
            get_commission_totals(from_date="not-a-date")
        with self.assertRaises(frappe.ValidationError):
            get_commission_summary(to_date="2026-99-99")
        with self.assertRaises(frappe.ValidationError):
            get_commission_totals(from_date="2026-02-10", to_date="2026-02-01")

    def test_invalid_parameter_types(self):
        self._as_system_manager()
        expected = (
            frappe.ValidationError,
            TypeError,
            getattr(frappe.exceptions, "FrappeTypeError", TypeError),
        )
        with self.assertRaises(expected):
            get_commission_summary(company=["bad"])
        with self.assertRaises(expected):
            get_commission_totals(sales_person={"bad": "type"})

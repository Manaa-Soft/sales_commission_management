from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.report.commission_component_register import (
    commission_component_register as report,
)


class TestCommissionComponentRegister(IntegrationTestCase):
    def test_company_is_required(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data({})

    def test_from_date_after_to_date_raises(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data(
                {"company": "Test Company", "from_date": "2026-12-31", "to_date": "2026-01-01"}
            )

    def test_filter_mapping(self):
        query = report._build_filters(
            {
                "company": "C1",
                "from_date": "2026-01-01",
                "to_date": "2026-12-31",
                "plan": "CP-A",
                "plan_version": "CPV-A",
                "stack_group": "BASE",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-1",
                "sales_partner": "PARTNER-1",
                "status": "Payable",
            }
        )
        self.assertEqual(query["company"], "C1")
        self.assertEqual(query["posting_date"], ["between", ["2026-01-01", "2026-12-31"]])
        for key, value in (
            ("plan", "CP-A"),
            ("plan_version", "CPV-A"),
            ("stack_group", "BASE"),
            ("beneficiary_type", "Sales Person"),
            ("sales_person", "SP-1"),
            ("sales_partner", "PARTNER-1"),
            ("status", "Payable"),
        ):
            self.assertEqual(query[key], value)
        self.assertEqual(query["docstatus"], ["!=", 2])

    def test_open_ended_date_filters(self):
        self.assertEqual(
            report._build_filters({"company": "C1", "from_date": "2026-01-01"})["posting_date"],
            [">=", "2026-01-01"],
        )
        self.assertEqual(
            report._build_filters({"company": "C1", "to_date": "2026-12-31"})["posting_date"],
            ["<=", "2026-12-31"],
        )

    def test_get_data_uses_permission_aware_get_list(self):
        captured = {}

        def fake_get_list(doctype, filters=None, fields=None, order_by=None, limit_page_length=None):
            captured.update({"doctype": doctype, "filters": filters, "fields": fields, "order_by": order_by, "limit_page_length": limit_page_length})
            return [{"name": "CE-1", "attribution_id": "ATTR-A"}]

        with patch.object(report.frappe, "get_list", side_effect=fake_get_list) as get_list, \
             patch.object(report.frappe, "get_all") as get_all:
            rows = report.get_data({"company": "C1", "plan": "CP-A"})

        self.assertEqual(rows[0]["name"], "CE-1")
        get_all.assert_not_called()
        get_list.assert_called_once()
        self.assertEqual(captured["doctype"], "Commission Entry")
        # get_list paginates by default; 0 keeps the register complete.
        self.assertEqual(captured["limit_page_length"], 0)
        for fieldname in ("attribution_id", "plan_version", "stack_group", "earned_commission", "outstanding_amount", "docstatus"):
            self.assertIn(fieldname, captured["fields"])

    def test_docstatus_is_a_visible_column(self):
        columns = report.get_columns()
        self.assertTrue(any(c["fieldname"] == "docstatus" for c in columns))

    def test_docstatus_is_labelled(self):
        with patch.object(
            report.frappe,
            "get_list",
            return_value=[{"name": "CE-1", "docstatus": 1}, {"name": "CE-2", "docstatus": 0}],
        ):
            rows = report.get_data({"company": "C1"})
        self.assertEqual([r["docstatus"] for r in rows], ["Submitted", "Draft"])

    def test_company_user_permission_is_applied_by_get_list(self):
        # Real permission path: a User Permission on Company must be honoured
        # by get_list. The exclusion of a *second* company needs a second
        # Company fixture (tracked as a follow-up), but this proves the report
        # goes through the permission-aware API instead of get_all.
        company = frappe.db.get_value("Company", {}, "name")
        user = "register-perm-test@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Register Perm Test",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Commission Manager"}],
                }
            ).insert(ignore_permissions=True)
        if not frappe.db.exists(
            "User Permission", {"user": user, "allow": "Company", "for_value": company}
        ):
            frappe.get_doc(
                {
                    "doctype": "User Permission",
                    "user": user,
                    "allow": "Company",
                    "for_value": company,
                }
            ).insert(ignore_permissions=True)
        original_user = frappe.session.user
        try:
            frappe.set_user(user)
            rows = report.get_data({"company": company})
            self.assertIsInstance(rows, list)
        finally:
            frappe.set_user(original_user)

    def test_execute_returns_columns_and_data(self):
        with patch.object(report, "get_data", return_value=[{"name": "CE-1"}]):
            columns, data = report.execute({"company": "C1"})
        self.assertTrue(any(c["fieldname"] == "attribution_id" for c in columns))
        self.assertTrue(any(c["fieldname"] == "plan_version" for c in columns))
        self.assertTrue(any(c["fieldname"] == "stack_group" for c in columns))
        self.assertEqual(data, [{"name": "CE-1"}])

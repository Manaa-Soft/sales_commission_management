import frappe
from frappe.tests import UnitTestCase

from sales_commission_management.sales_commission_management.doctype.commission_settlement import (
    commission_settlement_dashboard,
)


class TestCommissionSettlementDashboard(UnitTestCase):
    def test_internal_link_shapes(self):
        """Every internal link mapping must be a two-element child-table mapping."""
        data = commission_settlement_dashboard.get_data()
        for doctype, link in data["internal_links"].items():
            if isinstance(link, list):
                self.assertEqual(
                    len(link),
                    2,
                    f"Invalid internal link mapping for {doctype}: {link}",
                )

    def test_additional_salary_is_not_internal_link(self):
        data = commission_settlement_dashboard.get_data()
        self.assertNotIn("Additional Salary", data["internal_links"])

    def test_additional_salary_remains_in_accounting_group(self):
        data = commission_settlement_dashboard.get_data()
        accounting_items = []
        for group in data["transactions"]:
            if group.get("label") == "Accounting & Settlement":
                accounting_items = group.get("items", [])
        self.assertIn("Additional Salary", accounting_items)

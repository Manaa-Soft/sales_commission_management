from frappe.tests import IntegrationTestCase
import frappe
import json
import os


class TestCommissionRegister(IntegrationTestCase):
    def test_transaction_currency_option_available(self):
        """Verify the Add Columns in Transaction Currency filter exists."""
        report_path = os.path.join(
            frappe.get_app_path("sales_commission_management"),
            "sales_commission_management",
            "report",
            "commission_register",
            "commission_register.json",
        )
        with open(report_path) as f:
            report = json.load(f)
        fieldnames = [fl.get("fieldname") for fl in report.get("filters", [])]
        self.assertIn(
            "add_values_in_transaction_currency",
            fieldnames,
            "Transaction currency filter must be present in commission_register.json",
        )

    def test_transaction_currency_columns_generated(self):
        """Verify transaction currency columns are added when filter is enabled."""
        from sales_commission_management.sales_commission_management.report.commission_register.commission_register import get_columns

        cols_default = get_columns({})
        fieldnames_default = [c.get("fieldname") for c in cols_default]
        self.assertNotIn("transaction_basis_amount", fieldnames_default)
        self.assertNotIn("earned_commission_transaction", fieldnames_default)

        cols_txn = get_columns({"add_values_in_transaction_currency": 1})
        fieldnames_txn = [c.get("fieldname") for c in cols_txn]
        self.assertIn("transaction_basis_amount", fieldnames_txn)
        self.assertIn("earned_commission_transaction", fieldnames_txn)

"""Stage 7: the Sales Credit Register report is read-only and role-gated."""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import (
    credit_ledger as cl,
    sales_credit as sc,
)
from sales_commission_management.sales_credit_governance.report.sales_credit_register.sales_credit_register import (
    execute,
)


class TestSalesCreditRegister(_BaseTestCase):
    def _event(self, source_document="SI-REG-1"):
        return sc.build_primary_credit_events(
            {
                "source_doctype": "Sales Invoice",
                "source_document": source_document,
                "source_row": "ROW-1",
            },
            {
                "metric": "Net Sales",
                "amount": 1000.0,
                "quantity": 1.0,
                "currency": "YER",
                "uom": None,
            },
            [
                {
                    "sales_person": "SP-REG-1",
                    "allocated_percentage": 100,
                    "contributor_type": "Sales Person",
                }
            ],
            credit_rule="R-1",
            credit_rule_version="CPV-1",
            credit_stream_key="STREAM-REG-1",
            dimensions={
                "company": frappe.get_all("Company", pluck="name", limit=1)[0],
                "region": "T-1",
                "item_code": "I-1",
                "item_group": "G-1",
                "customer": "CUST-1",
            },
            recipient_resolver=lambda p, d: None,
            on_date="2026-12-19",
            precision=2,
        )[0]

    def test_columns_are_returned(self):
        columns, data = execute({})
        self.assertEqual(len(columns), 14)
        self.assertIsInstance(data, list)

    def test_rows_come_from_the_ledger(self):
        cl.persist_credit_event(self._event())
        _columns, data = execute({"source_document": "SI-REG-1"})
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["recipient_id"], "SP-REG-1")
        self.assertEqual(data[0]["credited_amount"], 1000.0)
        self.assertEqual(data[0]["event_type"], "Credit")

    def test_seller_cannot_run_the_register(self):
        user = "register-seller@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Seller",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Sales Person"}],
                }
            ).insert(ignore_permissions=True)
        frappe.set_user(user)
        try:
            with self.assertRaises(frappe.PermissionError):
                execute({})
        finally:
            frappe.set_user("Administrator")

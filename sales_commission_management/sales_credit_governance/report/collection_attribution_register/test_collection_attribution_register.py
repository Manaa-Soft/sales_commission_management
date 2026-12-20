"""Stage 8: the Collection Attribution Register is read-only and permission-aware.

The register reads the immutable Commission Collection Allocation Event ledger
through ``frappe.get_list`` (document and User Permission checks apply) and is
gated to finance/governance roles.
"""

from unittest.mock import patch

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_credit_governance.report.collection_attribution_register import (
    collection_attribution_register as report,
)

_COLUMNS = (
    "name",
    "posting_date",
    "company",
    "reference_doctype",
    "reference_name",
    "payment_entry",
    "payment_reference",
    "operation_type",
    "party_account_currency",
    "allocation_delta",
    "company_currency_allocation_delta",
    "previous_collection_ratio",
    "new_collection_ratio",
    "collection_ratio_delta",
    "is_reversal",
    "reverses_event",
)


class TestCollectionAttributionRegister(_BaseTestCase):
    def test_company_is_required(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data({})

    def test_from_date_after_to_date_raises(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data(
                {"company": "C1", "from_date": "2026-12-31", "to_date": "2026-01-01"}
            )

    def test_filter_mapping(self):
        query = report._build_filters(
            {
                "company": "C1",
                "from_date": "2026-01-01",
                "to_date": "2026-12-31",
                "payment_entry": "PE-1",
                "reference_name": "SI-1",
                "operation_type": "Submit",
            }
        )
        self.assertEqual(query["company"], "C1")
        self.assertEqual(
            query["posting_date"], ["between", ["2026-01-01", "2026-12-31"]]
        )
        self.assertEqual(query["payment_entry"], "PE-1")
        self.assertEqual(query["reference_name"], "SI-1")
        self.assertEqual(query["operation_type"], "Submit")

    def test_open_ended_date_filters(self):
        self.assertEqual(
            report._build_filters({"company": "C1", "from_date": "2026-01-01"})[
                "posting_date"
            ],
            [">=", "2026-01-01"],
        )
        self.assertEqual(
            report._build_filters({"company": "C1", "to_date": "2026-12-31"})[
                "posting_date"
            ],
            ["<=", "2026-12-31"],
        )

    def test_get_data_uses_permission_aware_get_list(self):
        captured = {}

        def fake_get_list(
            doctype, filters=None, fields=None, order_by=None, limit_page_length=None
        ):
            captured.update(
                {
                    "doctype": doctype,
                    "filters": filters,
                    "fields": fields,
                    "order_by": order_by,
                    "limit_page_length": limit_page_length,
                }
            )
            return []

        with patch.object(report.frappe, "get_list", side_effect=fake_get_list) as get_list, \
                patch.object(report.frappe, "get_all") as get_all:
            report.get_data({"company": "C1"})

        get_all.assert_not_called()
        get_list.assert_called_once()
        self.assertEqual(captured["doctype"], "Commission Collection Allocation Event")
        # get_list paginates by default; 0 keeps the register complete.
        self.assertEqual(captured["limit_page_length"], 0)
        for fieldname in _COLUMNS:
            self.assertIn(fieldname, captured["fields"])

    def test_amounts_and_ratios_are_normalized(self):
        with patch.object(
            report.frappe,
            "get_list",
            return_value=[
                {
                    "name": "E1",
                    "allocation_delta": None,
                    "company_currency_allocation_delta": "12.5",
                    "previous_collection_ratio": 0.1,
                    "new_collection_ratio": "0.6",
                    "collection_ratio_delta": 0.5,
                }
            ],
        ):
            rows = report.get_data({"company": "C1"})
        self.assertEqual(rows[0]["allocation_delta"], 0.0)
        self.assertEqual(rows[0]["company_currency_allocation_delta"], 12.5)
        self.assertEqual(rows[0]["previous_collection_ratio"], 0.1)
        self.assertEqual(rows[0]["new_collection_ratio"], 0.6)
        self.assertEqual(rows[0]["collection_ratio_delta"], 0.5)

    def test_execute_returns_columns_and_data(self):
        with patch.object(report, "get_data", return_value=[{"name": "E1"}]):
            columns, data = report.execute({"company": "C1"})
        self.assertEqual(
            [column["fieldname"] for column in columns], list(_COLUMNS)
        )
        self.assertEqual(data, [{"name": "E1"}])

    def test_seller_cannot_run_the_register(self):
        user = "collection-register-seller@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "Collection Register Seller",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Sales Person"}],
                }
            ).insert(ignore_permissions=True)
        frappe.set_user(user)  # nosemgrep - test impersonates a restricted user
        try:
            with self.assertRaises(frappe.PermissionError):
                report.execute({})
        finally:
            frappe.set_user("Administrator")  # nosemgrep - restore the test user

    def test_real_event_row_is_listed(self):
        company = frappe.db.get_value("Company", {}, "name")
        suffix = frappe.generate_hash(length=8)
        event_key = f"CAR-TEST-{suffix}"
        reference = f"SI-CAR-{suffix}"
        # The ledger row is inserted directly: reconstructing a full payment
        # flow is not this report's subject, and the register only reads.
        frappe.get_doc(
            {
                "doctype": "Commission Collection Allocation Event",
                "event_key": event_key,
                "allocation_operation_id": f"OP-{suffix}",
                "operation_type": "Submit",
                "posting_date": "2026-12-19",
                "company": company,
                "reference_doctype": "Sales Invoice",
                "reference_name": reference,
                "payment_entry": f"PE-CAR-{suffix}",
                "payment_reference": f"PE-ROW-{suffix}",
                "party_account_currency": "USD",
                "company_currency": "USD",
                "invoice_currency": "USD",
                "invoice_total_snapshot": 1000,
                "previous_allocated_amount": 0,
                "new_allocated_amount": 100,
                "allocation_delta": 100,
                "invoice_currency_allocation_delta": 100,
                "company_currency_allocation_delta": 100,
                "source_exchange_rate": 1,
                "previous_collection_ratio": 0,
                "new_collection_ratio": 0.6,
                "collection_ratio_delta": 0.6,
                "is_reversal": 0,
            }
        ).insert(ignore_links=True)

        data = report.get_data({"company": company, "reference_name": reference})
        self.assertEqual([row["name"] for row in data], [event_key])
        self.assertEqual(data[0]["new_collection_ratio"], 0.6)

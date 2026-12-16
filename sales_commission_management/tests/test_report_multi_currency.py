import unittest
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.report_utils import (
    convert_between_company_rates,
    convert_to_company_currency,
    resolve_currency,
)
from sales_commission_management.sales_commission_management.report.commission_register.commission_register import (
    get_data as get_commission_register_data,
)
from sales_commission_management.sales_commission_management.report.commission_by_item.commission_by_item import (
    get_data as get_commission_by_item_data,
)
from sales_commission_management.sales_commission_management.report.sales_person_performance.sales_person_performance import (
    get_data as get_sales_person_performance_data,
)
from sales_commission_management.sales_commission_management.report.collection_based_commission.collection_based_commission import (
    get_data as get_collection_based_commission_data,
)


class TestReportMultiCurrency(unittest.TestCase):
    def test_resolve_currency_ignores_report_currency_override(self):
        with patch(
            "sales_commission_management.sales_commission_management.report_utils.frappe.get_cached_value",
            return_value="YER",
        ):
            self.assertEqual(
                resolve_currency({"currency": "USD"}, company="Manaa Soft"),
                "YER",
            )

    def test_convert_commission_to_company_currency_from_saved_rate(self):
        self.assertEqual(
            convert_to_company_currency(52, 531, "USD", "YER"),
            27612,
        )

    def test_same_currency_conversion_does_not_need_fx_snapshot(self):
        self.assertEqual(
            convert_to_company_currency(52, None, "USD", "USD"),
            52,
        )

    def test_missing_fx_snapshot_fails_closed(self):
        self.assertIsNone(
            convert_to_company_currency(52, None, "USD", "YER")
        )

    def test_convert_between_currencies_from_company_rate_snapshots(self):
        self.assertEqual(
            convert_between_company_rates(27612, 1, 531, "YER", "USD"),
            52,
        )

    def test_register_shows_company_and_transaction_currency_values(self):
        entry = frappe._dict(
            {
                "posting_date": "2026-12-12",
                "event_type": "Accrual",
                "sales_invoice": "SINV-TEST",
                "original_entry": None,
                "beneficiary_type": "Sales Person",
                "sales_person": "Sales Person A",
                "sales_partner": None,
                "item_code": "ITEM-1",
                "item_group": "Products",
                "commission_basis": "Net Total",
                "commission_rate": 10,
                "transaction_basis_amount": 520,
                "company_basis_amount": 276120,
                "earned_commission": 52,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": 531,
                "conversion_rate_snapshot": 531,
                "status": "Earned",
                "company": "Manaa Soft",
            }
        )
        with patch("frappe.get_list", return_value=[entry]):
            rows = get_commission_register_data(
                {"add_values_in_transaction_currency": 1}
            )

        self.assertEqual(rows[0]["earned_commission_company"], 27612)
        self.assertEqual(rows[0]["earned_commission_transaction"], 52)
        self.assertEqual(rows[0]["fx_status"], "Complete")

    def test_register_transaction_commission_uses_commission_currency_rate_when_invoice_is_usd(self):
        entry = frappe._dict(
            {
                "posting_date": "2026-12-12",
                "event_type": "Accrual",
                "sales_invoice": "SINV-TEST",
                "original_entry": None,
                "beneficiary_type": "Sales Person",
                "sales_person": "Sales Person A",
                "sales_partner": None,
                "item_code": "ITEM-1",
                "item_group": "Products",
                "commission_basis": "Net Total",
                "commission_rate": 10,
                "transaction_basis_amount": 520,
                "company_basis_amount": 276120,
                "earned_commission": 27612,
                "commission_currency": "YER",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": 1,
                "conversion_rate_snapshot": 531,
                "status": "Earned",
                "company": "Manaa Soft",
            }
        )
        with patch("frappe.get_list", return_value=[entry]):
            rows = get_commission_register_data(
                {"add_values_in_transaction_currency": 1}
            )

        self.assertEqual(rows[0]["earned_commission_company"], 27612)
        self.assertEqual(rows[0]["earned_commission_transaction"], 52)
        self.assertEqual(rows[0]["transaction_currency"], "USD")
        self.assertEqual(rows[0]["fx_status"], "Complete")

    def test_item_summary_converts_mixed_commission_currencies_before_aggregation(self):
        rows_in = [
            frappe._dict(
                {
                    "item_code": "ITEM-1",
                    "item_group": "Seeds",
                    "source_name": "SINV-USD",
                    "source_row": "SINV-USD-ROW",
                    "event_type": "Invoice Earned",
                    "source_qty": 1,
                    "commission_basis": "Net Total",
                    "commission_rate": 10,
                    "commission_currency": "USD",
                    "company": "Manaa Soft",
                    "company_currency": "YER",
                    "commission_to_company_rate": 531,
                    "company_basis_amount": 276120,
                    "earned_commission": 52,
                }
            ),
            frappe._dict(
                {
                    "item_code": "ITEM-1",
                    "item_group": "Seeds",
                    "source_name": "SINV-YER",
                    "source_row": "SINV-YER-ROW",
                    "event_type": "Invoice Earned",
                    "source_qty": 1,
                    "commission_basis": "Net Total",
                    "commission_rate": 10,
                    "commission_currency": "YER",
                    "company": "Manaa Soft",
                    "company_currency": "YER",
                    "commission_to_company_rate": 1,
                    "company_basis_amount": 531000,
                    "earned_commission": 500,
                }
            ),
        ]
        with patch("frappe.get_list", return_value=rows_in):
            rows = get_commission_by_item_data({})

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["company_currency"], "YER")
        self.assertEqual(rows[0]["total_commission"], 28112)
        self.assertEqual(rows[0]["fx_status"], "Complete")

    def test_item_summary_keeps_different_company_currencies_separate(self):
        entries = [
            frappe._dict(
                {
                    "item_code": "ITEM-1",
                    "item_group": "Seeds",
                    "source_name": "SINV-YER",
                    "source_row": "YER-ROW",
                    "event_type": "Invoice Earned",
                    "source_qty": 1,
                    "commission_basis": "Net Total",
                    "commission_rate": 10,
                    "commission_currency": "YER",
                    "company": "Company YER",
                    "company_currency": "YER",
                    "commission_to_company_rate": 1,
                    "company_basis_amount": 1000,
                    "earned_commission": 100,
                }
            ),
            frappe._dict(
                {
                    "item_code": "ITEM-1",
                    "item_group": "Seeds",
                    "source_name": "SINV-SAR",
                    "source_row": "SAR-ROW",
                    "event_type": "Invoice Earned",
                    "source_qty": 1,
                    "commission_basis": "Net Total",
                    "commission_rate": 10,
                    "commission_currency": "SAR",
                    "company": "Company SAR",
                    "company_currency": "SAR",
                    "commission_to_company_rate": 1,
                    "company_basis_amount": 20,
                    "earned_commission": 7,
                }
            ),
        ]
        with patch("frappe.get_list", return_value=entries):
            rows = get_commission_by_item_data({})

        self.assertEqual(len(rows), 2)
        totals = {
            row["company"]: (row["company_currency"], row["total_commission"])
            for row in rows
        }
        self.assertEqual(totals["Company YER"], ("YER", 100))
        self.assertEqual(totals["Company SAR"], ("SAR", 7))

    def test_salesperson_summary_does_not_add_usd_and_yer_nominal_values(self):
        entries = [
            frappe._dict(
                {
                    "sales_person": "Sales Person A",
                    "company": "Manaa Soft",
                    "company_currency": "YER",
                    "commission_currency": "USD",
                    "commission_to_company_rate": 531,
                    "earned_commission": 52,
                    "commission_basis": "Gross Profit",
                    "company_basis_amount": 100000,
                    "source_name": "SINV-USD",
                    "source_row": "USD-ROW",
                    "event_type": "Invoice Earned",
                }
            ),
            frappe._dict(
                {
                    "sales_person": "Sales Person A",
                    "company": "Manaa Soft",
                    "company_currency": "YER",
                    "commission_currency": "YER",
                    "commission_to_company_rate": 1,
                    "earned_commission": 500,
                    "commission_basis": "Gross Profit",
                    "company_basis_amount": 50000,
                    "source_name": "SINV-YER",
                    "source_row": "YER-ROW",
                    "event_type": "Invoice Earned",
                }
            ),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            if doctype == "Commission Target":
                return []
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_sales_person_performance_data({})

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["total_commission"], 28112)
        self.assertEqual(rows[0]["company_currency"], "YER")
        self.assertAlmostEqual(rows[0]["commission_pct_gp"], 28112 / 150000 * 100, places=2)
        self.assertEqual(rows[0]["fx_status"], "Complete")

    def test_incomplete_fx_makes_mixed_currency_summary_unavailable(self):
        entry = frappe._dict(
            {
                "item_code": "ITEM-1",
                "item_group": "Seeds",
                "source_name": "SINV-USD",
                "source_row": "SINV-USD-ROW",
                "event_type": "Invoice Earned",
                "source_qty": 1,
                "commission_basis": "Net Total",
                "commission_rate": 10,
                "commission_currency": "USD",
                "company": "Manaa Soft",
                "company_currency": "YER",
                "commission_to_company_rate": None,
                "company_basis_amount": 276120,
                "earned_commission": 52,
            }
        )
        with patch("frappe.get_list", return_value=[entry]):
            rows = get_commission_by_item_data({})

        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]["total_commission"])
        self.assertEqual(rows[0]["fx_status"], "Missing FX snapshot")

    def test_register_flags_missing_company_fx_snapshot(self):
        entry = frappe._dict(
            {
                "posting_date": "2026-12-12",
                "event_type": "Accrual",
                "sales_invoice": "SINV-TEST",
                "original_entry": None,
                "beneficiary_type": "Sales Person",
                "sales_person": "Sales Person A",
                "sales_partner": None,
                "item_code": "ITEM-1",
                "item_group": "Products",
                "commission_basis": "Net Total",
                "commission_rate": 10,
                "transaction_basis_amount": 520,
                "company_basis_amount": 276120,
                "earned_commission": 52,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": None,
                "conversion_rate_snapshot": None,
                "status": "Earned",
                "company": "Manaa Soft",
            }
        )
        with patch("frappe.get_list", return_value=[entry]):
            rows = get_commission_register_data(
                {"add_values_in_transaction_currency": 1}
            )

        self.assertIsNone(rows[0]["earned_commission_company"])
        self.assertEqual(rows[0]["earned_commission_transaction"], 52)
        self.assertEqual(rows[0]["fx_status"], "Missing FX snapshot")

    def test_collection_based_commission_usd_commission_yer_company(self):
        """USD commission / YER company: company columns show converted YER, transaction shows USD."""
        entries = [
            frappe._dict({
                "sales_invoice": "SINV-001",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-1",
                "sales_partner": None,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": 531,
                "conversion_rate_snapshot": 531,
                "earned_commission": 52,
                "collection_eligible_amount": 52,
                "payable_amount": 52,
                "paid_amount": 0,
                "outstanding_amount": 52,
                "status": "Payable",
            }),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_collection_based_commission_data({})

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["earned_commission"], 52 * 531)
        self.assertEqual(row["earned_commission_transaction"], 52)
        self.assertEqual(row["fx_status"], "Complete")

    def test_collection_based_commission_missing_company_rate(self):
        """Missing commission-to-company rate: company columns None, FX incomplete."""
        entries = [
            frappe._dict({
                "sales_invoice": "SINV-002",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-2",
                "sales_partner": None,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": 0,
                "conversion_rate_snapshot": 531,
                "earned_commission": 52,
                "collection_eligible_amount": 52,
                "payable_amount": 52,
                "paid_amount": 0,
                "outstanding_amount": 52,
                "status": "Payable",
            }),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_collection_based_commission_data({})

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertIsNone(row["earned_commission"])
        self.assertEqual(row["earned_commission_transaction"], 52)
        self.assertEqual(row["fx_status"], "Missing FX snapshot")

    def test_collection_based_commission_transaction_columns_disabled(self):
        """Transaction columns are optional and adjacent to their company amounts."""
        from sales_commission_management.sales_commission_management.report.collection_based_commission.collection_based_commission import get_columns

        cols_default = get_columns({})
        fieldnames_default = [c.get("fieldname") for c in cols_default]
        transaction_fields = {
            "earned_commission_transaction",
            "collection_eligible_transaction",
            "payable_transaction",
            "paid_transaction",
            "outstanding_transaction",
        }
        self.assertTrue(transaction_fields.isdisjoint(fieldnames_default))

        cols_txn = get_columns({"add_values_in_transaction_currency": 1})
        fieldnames_txn = [c.get("fieldname") for c in cols_txn]
        adjacent_pairs = [
            ("earned_commission", "earned_commission_transaction"),
            ("collection_eligible_amount", "collection_eligible_transaction"),
            ("payable_amount", "payable_transaction"),
            ("paid_amount", "paid_transaction"),
            ("outstanding_amount", "outstanding_transaction"),
        ]
        for company_field, transaction_field in adjacent_pairs:
            self.assertEqual(
                fieldnames_txn.index(transaction_field),
                fieldnames_txn.index(company_field) + 1,
                f"{transaction_field} must appear immediately after {company_field}",
            )

    def test_collection_based_commission_yer_commission_usd_transaction(self):
        """YER commission / YER company / USD transaction: USD 52 transaction value."""
        entries = [
            frappe._dict({
                "sales_invoice": "SINV-003",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-3",
                "sales_partner": None,
                "commission_currency": "YER",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": 1,
                "conversion_rate_snapshot": 531,
                "earned_commission": 27612,
                "collection_eligible_amount": 27612,
                "payable_amount": 27612,
                "paid_amount": 0,
                "outstanding_amount": 27612,
                "status": "Payable",
            }),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_collection_based_commission_data({})

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["earned_commission"], 27612)
        self.assertEqual(row["earned_commission_transaction"], 52)
        self.assertEqual(row["fx_status"], "Complete")

    def test_collection_based_commission_usd_commission_yer_transaction(self):
        """USD commission / YER company / YER transaction: YER 27,612 transaction value."""
        entries = [
            frappe._dict({
                "sales_invoice": "SINV-004",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-4",
                "sales_partner": None,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "YER",
                "commission_to_company_rate": 531,
                "conversion_rate_snapshot": 1,
                "earned_commission": 52,
                "collection_eligible_amount": 52,
                "payable_amount": 52,
                "paid_amount": 0,
                "outstanding_amount": 52,
                "status": "Payable",
            }),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_collection_based_commission_data({})

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["earned_commission"], 27612)
        self.assertEqual(row["earned_commission_transaction"], 27612)
        self.assertEqual(row["fx_status"], "Complete")

    def test_collection_based_commission_missing_txn_rate(self):
        """Company conversion succeeds, transaction FX missing, checkbox enabled -> FX incomplete."""
        entries = [
            frappe._dict({
                "sales_invoice": "SINV-005",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-5",
                "sales_partner": None,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "EUR",
                "commission_to_company_rate": 531,
                "conversion_rate_snapshot": 0,
                "earned_commission": 52,
                "collection_eligible_amount": 52,
                "payable_amount": 52,
                "paid_amount": 0,
                "outstanding_amount": 52,
                "status": "Payable",
            }),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_collection_based_commission_data({"add_values_in_transaction_currency": 1})

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["earned_commission"], 27612)
        self.assertIsNone(row["earned_commission_transaction"])
        self.assertEqual(row["fx_status"], "Missing FX snapshot")

    def test_collection_based_commission_txn_columns_enabled_valid(self):
        """Checkbox enabled with valid rates -> FX Status = Complete."""
        entries = [
            frappe._dict({
                "sales_invoice": "SINV-006",
                "beneficiary_type": "Sales Person",
                "sales_person": "SP-6",
                "sales_partner": None,
                "commission_currency": "USD",
                "company_currency": "YER",
                "transaction_currency": "USD",
                "commission_to_company_rate": 531,
                "conversion_rate_snapshot": 531,
                "earned_commission": 52,
                "collection_eligible_amount": 52,
                "payable_amount": 52,
                "paid_amount": 0,
                "outstanding_amount": 52,
                "status": "Payable",
            }),
        ]

        def fake_get_list(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                return entries
            raise AssertionError(f"Unexpected doctype: {doctype}")

        with patch("frappe.get_list", side_effect=fake_get_list):
            rows = get_collection_based_commission_data({"add_values_in_transaction_currency": 1})

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["earned_commission"], 27612)
        self.assertEqual(row["earned_commission_transaction"], 52)
        self.assertEqual(row["fx_status"], "Complete")


if __name__ == "__main__":
    unittest.main()

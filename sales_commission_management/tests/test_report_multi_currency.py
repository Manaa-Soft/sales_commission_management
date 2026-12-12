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


if __name__ == "__main__":
    unittest.main()

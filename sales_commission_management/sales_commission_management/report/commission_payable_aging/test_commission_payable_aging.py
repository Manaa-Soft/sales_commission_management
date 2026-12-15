from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.report.commission_payable_aging import (
    commission_payable_aging as report,
)


class TestCommissionPayableAging(IntegrationTestCase):
    def test_company_is_required(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data({})

    def test_invalid_as_on_date_raises(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data({"company": "C1", "as_on_date": "not-a-date"})

    def test_bucket_boundaries(self):
        self.assertEqual(report._aging_bucket(-5), "current")
        self.assertEqual(report._aging_bucket(0), "current")
        self.assertEqual(report._aging_bucket(1), "days_1_30")
        self.assertEqual(report._aging_bucket(30), "days_1_30")
        self.assertEqual(report._aging_bucket(31), "days_31_60")
        self.assertEqual(report._aging_bucket(60), "days_31_60")
        self.assertEqual(report._aging_bucket(61), "days_61_90")
        self.assertEqual(report._aging_bucket(90), "days_61_90")
        self.assertEqual(report._aging_bucket(91), "over_90")

    def test_aggregate_groups_and_buckets(self):
        rows = [
            {"name": "CE-1", "posting_date": "2026-12-10", "plan": "CP-A", "beneficiary_type": "Sales Person", "sales_person": "SP-1", "commission_currency": "YER", "outstanding_amount": 100},
            {"name": "CE-2", "posting_date": "2026-10-01", "plan": "CP-A", "beneficiary_type": "Sales Person", "sales_person": "SP-1", "commission_currency": "YER", "outstanding_amount": 50},
            {"name": "CE-3", "posting_date": "2026-06-01", "plan": "CP-A", "beneficiary_type": "Sales Person", "sales_person": "SP-1", "commission_currency": "YER", "outstanding_amount": 25},
            {"name": "CE-4", "posting_date": "2026-12-12", "plan": "CP-B", "beneficiary_type": "Sales Partner", "sales_partner": "PARTNER-1", "commission_currency": "YER", "outstanding_amount": 70},
            {"name": "CE-5", "posting_date": "2026-12-12", "plan": "CP-B", "beneficiary_type": "Sales Partner", "sales_partner": "PARTNER-1", "commission_currency": "YER", "outstanding_amount": 0},
        ]
        result = report.aggregate_aging(rows, "2026-12-14")
        by_key = {(r["beneficiary"], r["plan"]): r for r in result}
        sp = by_key[("SP-1", "CP-A")]
        self.assertEqual(sp["days_1_30"], 100.0)    # 4 days
        self.assertEqual(sp["days_61_90"], 50.0)    # 74 days
        self.assertEqual(sp["over_90"], 25.0)       # 196 days
        self.assertEqual(sp["total_outstanding"], 175.0)
        self.assertEqual(sp["entries"], 3)
        partner = by_key[("PARTNER-1", "CP-B")]
        self.assertEqual(partner["total_outstanding"], 70.0)
        self.assertEqual(partner["entries"], 1)

    def test_missing_posting_date_fails_closed(self):
        with self.assertRaises(frappe.ValidationError):
            report.aggregate_aging(
                [{"name": "CE-1", "posting_date": None, "outstanding_amount": 10}],
                "2026-12-14",
            )

    def test_get_data_uses_permission_aware_unlimited_query(self):
        captured = {}

        def fake_get_list(doctype, filters=None, fields=None, order_by=None, limit_page_length=None):
            captured.update({"doctype": doctype, "filters": filters, "fields": fields, "limit": limit_page_length})
            return []

        with patch.object(report.frappe, "get_list", side_effect=fake_get_list) as get_list, \
             patch.object(report.frappe, "get_all") as get_all:
            report.get_data({"company": "C1", "as_on_date": "2026-12-14"})
        get_all.assert_not_called()
        get_list.assert_called_once()
        self.assertEqual(captured["limit"], 0)
        self.assertEqual(captured["filters"]["docstatus"], 1)
        self.assertEqual(captured["filters"]["outstanding_amount"], [">", 0])

    def test_execute_returns_columns_and_data(self):
        with patch.object(report, "get_data", return_value=[{"beneficiary": "SP-1"}]):
            columns, data = report.execute({"company": "C1"})
        names = {c["fieldname"] for c in columns}
        for expected in ("current", "days_1_30", "days_31_60", "days_61_90", "over_90", "total_outstanding"):
            self.assertIn(expected, names)
        self.assertEqual(data, [{"beneficiary": "SP-1"}])

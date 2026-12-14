import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.payout import hrms_payroll_adapter


class TestHRMSPayrollAdapter(unittest.TestCase):
    def test_scope_mixed_withheld_and_normal_fails_closed(self):
        doc = SimpleNamespace(name="JE-1")
        pe = SimpleNamespace(name="PE-1")
        slips = [{"name": "SS-1", "status": "Withheld"}, {"name": "SS-2", "status": "Submitted"}]
        with self.assertRaises(frappe.ValidationError):
            hrms_payroll_adapter.classify_bank_entry_payroll_scope(doc, pe, slips)

    def test_scope_all_withheld(self):
        doc = SimpleNamespace(name="JE-1")
        pe = SimpleNamespace(name="PE-1")
        slips = [{"name": "SS-1", "status": "Withheld"}]
        res = hrms_payroll_adapter.classify_bank_entry_payroll_scope(doc, pe, slips)
        self.assertEqual(res["scope"], "withheld")

    def test_scope_normal(self):
        doc = SimpleNamespace(name="JE-1")
        pe = SimpleNamespace(name="PE-1")
        slips = [{"name": "SS-1", "status": "Submitted"}]
        res = hrms_payroll_adapter.classify_bank_entry_payroll_scope(doc, pe, slips)
        self.assertEqual(res["scope"], "normal")

    def test_scope_missing_status_fails_closed(self):
        doc = SimpleNamespace(name="JE-1")
        pe = SimpleNamespace(name="PE-1")
        slips = [{"name": "SS-1", "status": ""}]
        with self.assertRaises(frappe.ValidationError):
            hrms_payroll_adapter.classify_bank_entry_payroll_scope(doc, pe, slips)

    def test_get_hrms_payable_by_employee_uses_inclusion_rules_and_loan_once(self):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "total_loan_repayment", "salary_structure"},
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
            }
            return fieldname in cols.get(doctype, set())

        slips = [{"name": "SS-1", "employee": "EMP-1", "currency": "YER", "status": "Submitted", "salary_structure": "SS", "total_loan_repayment": 50}]
        details = [
            # included earning
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "Basic", "amount": 1000, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
            # included deduction
            {"parent": "SS-1", "parentfield": "deductions", "salary_component": "Tax", "amount": 200, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
            # excluded (not in total and not in accounts)
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "Benefit", "amount": 999, "do_not_include_in_total": 1, "do_not_include_in_accounts": 1},
            # included in accounts even if not in total
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "AcctOnly", "amount": 10, "do_not_include_in_total": 1, "do_not_include_in_accounts": 0},
            # statistical component excluded
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "STAT", "amount": 500, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
        ]

        def fake_get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Salary Component" and fieldname == "statistical_component":
                return 1 if name == "STAT" else 0
            if doctype == "Company":
                return "YER"
            return None

        def fake_get_all(doctype, filters=None, fields=None):
            if doctype == "Salary Slip":
                return slips
            if doctype == "Salary Detail":
                return details
            return []

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe.db, "get_value", side_effect=fake_get_value), \
             patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"):
            res = hrms_payroll_adapter.get_hrms_payable_by_employee(pe, for_withheld_salaries=False)

        self.assertEqual(res["currency"], "YER")
        self.assertIn("EMP-1", res["by_employee"])
        # 1000 (basic) - 200 (tax) + 10 (acctOnly) - 50 (loan once) = 760
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["expected_payable"], 760.0, places=6)
        self.assertAlmostEqual(res["total"], 760.0, places=6)

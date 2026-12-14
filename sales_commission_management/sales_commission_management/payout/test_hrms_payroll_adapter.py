import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.payout import hrms_payroll_adapter


class TestHRMSPayrollAdapter(unittest.TestCase):
    def test_scope_mixed_pe_normal_and_withheld_bank_entries_classified_by_je_linkage(self):
        # Mixed PE: SS-1 normal, SS-2 withheld (has withholding cycle).
        pe = SimpleNamespace(name="PE-1")
        normal_je = SimpleNamespace(name="JE-NORMAL")
        withheld_je = SimpleNamespace(name="JE-WITHHELD")

        pe_slips = [
            {"name": "SS-1", "salary_withholding_cycle": None},
            {"name": "SS-2", "salary_withholding_cycle": "SWC-1"},
        ]

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip" and filters and filters.get("payroll_entry") == "PE-1" and not filters.get("salary_withholding_cycle"):
                if pluck == "name":
                    return [r["name"] for r in pe_slips]
                return pe_slips
            if doctype == "Salary Withholding Cycle":
                if filters.get("journal_entry") == "JE-WITHHELD":
                    return ["SWC-1"] if pluck == "name" else [{"name": "SWC-1"}]
                return []
            if doctype == "Salary Slip" and filters and filters.get("salary_withholding_cycle"):
                # slips linked to withheld cycles for this JE
                return ["SS-2"] if pluck == "name" else [{"name": "SS-2"}]
            return []

        def fake_exists(doctype, name=None):
            if doctype == "DocType" and name == "Salary Withholding Cycle":
                return True
            return False

        def fake_has_column(doctype, fieldname):
            return (doctype, fieldname) in {
                ("Salary Withholding Cycle", "journal_entry"),
                ("Salary Slip", "salary_withholding_cycle"),
            }

        with patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column):
            normal = hrms_payroll_adapter.classify_bank_entry_payroll_scope(normal_je, pe, [])
            withheld = hrms_payroll_adapter.classify_bank_entry_payroll_scope(withheld_je, pe, [])

        self.assertEqual(normal["scope"], "normal")
        self.assertEqual(normal["salary_slip_names"], ["SS-1"])
        self.assertEqual(withheld["scope"], "withheld")
        self.assertEqual(withheld["salary_slip_names"], ["SS-2"])

    def test_scope_historical_withheld_je_remains_withheld_even_if_slip_status_changed(self):
        # Historical JE is linked by withholding cycle journal_entry; slip status is no longer used.
        pe = SimpleNamespace(name="PE-1")
        withheld_je = SimpleNamespace(name="JE-WITHHELD-OLD")
        pe_slips = [{"name": "SS-2", "salary_withholding_cycle": "SWC-1"}]

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip" and filters and filters.get("payroll_entry") == "PE-1" and not filters.get("salary_withholding_cycle"):
                if pluck == "name":
                    return ["SS-2"]
                return pe_slips
            if doctype == "Salary Withholding Cycle":
                if filters.get("journal_entry") == "JE-WITHHELD-OLD":
                    return ["SWC-1"] if pluck == "name" else [{"name": "SWC-1"}]
                return []
            if doctype == "Salary Slip" and filters and filters.get("salary_withholding_cycle"):
                return ["SS-2"] if pluck == "name" else [{"name": "SS-2"}]
            return []

        def fake_exists(doctype, name=None):
            if doctype == "DocType" and name == "Salary Withholding Cycle":
                return True
            return False

        def fake_has_column(doctype, fieldname):
            return (doctype, fieldname) in {
                ("Salary Withholding Cycle", "journal_entry"),
                ("Salary Slip", "salary_withholding_cycle"),
            }

        with patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column):
            res = hrms_payroll_adapter.classify_bank_entry_payroll_scope(withheld_je, pe, [])

        self.assertEqual(res["scope"], "withheld")
        self.assertEqual(res["salary_slip_names"], ["SS-2"])

    def test_scope_normal_je_excludes_slips_linked_to_other_withholding_je(self):
        pe = SimpleNamespace(name="PE-1")
        normal_je = SimpleNamespace(name="JE-NORMAL")
        pe_slips = [
            {"name": "SS-1", "salary_withholding_cycle": None},
            {"name": "SS-2", "salary_withholding_cycle": "SWC-1"},
        ]

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip" and filters and filters.get("payroll_entry") == "PE-1" and not filters.get("salary_withholding_cycle"):
                return pe_slips
            if doctype == "Salary Withholding Cycle":
                # normal JE is not a withholding release JE
                return []
            if doctype == "Salary Slip" and filters and filters.get("salary_withholding_cycle"):
                return []
            return []

        def fake_exists(doctype, name=None):
            if doctype == "DocType" and name == "Salary Withholding Cycle":
                return True
            return False

        def fake_has_column(doctype, fieldname):
            return (doctype, fieldname) in {
                ("Salary Withholding Cycle", "journal_entry"),
                ("Salary Slip", "salary_withholding_cycle"),
            }

        with patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column):
            res = hrms_payroll_adapter.classify_bank_entry_payroll_scope(normal_je, pe, [])

        self.assertEqual(res["scope"], "normal")
        self.assertEqual(res["salary_slip_names"], ["SS-1"])

    def test_get_hrms_payable_by_employee_uses_inclusion_rules_and_loan_once(self):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "total_loan_repayment", "salary_structure", "salary_withholding_cycle"},
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
                "Salary Component": {"statistical_component"},
            }
            return fieldname in cols.get(doctype, set())

        slips = [{"name": "SS-1", "employee": "EMP-1", "currency": "YER", "status": "Submitted", "salary_structure": "SS", "total_loan_repayment": 50, "salary_withholding_cycle": None}]
        details = [
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "Basic", "amount": 1000, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
            {"parent": "SS-1", "parentfield": "deductions", "salary_component": "Tax", "amount": 200, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "Benefit", "amount": 999, "do_not_include_in_total": 1, "do_not_include_in_accounts": 1},
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "AcctOnly", "amount": 10, "do_not_include_in_total": 1, "do_not_include_in_accounts": 0},
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "STAT", "amount": 500, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
        ]

        def fake_get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Salary Component" and fieldname == "statistical_component":
                return 1 if name == "STAT" else 0
            if doctype == "Company":
                return "YER"
            return None

        def fake_exists(doctype, name=None):
            if doctype == "Salary Component":
                return name in {"Basic", "Tax", "Benefit", "AcctOnly", "STAT"}
            return False

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip":
                return slips
            if doctype == "Salary Detail":
                return details
            if doctype == "Salary Withholding Cycle":
                return []
            return []

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe.db, "get_value", side_effect=fake_get_value), \
             patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"), \
             patch.object(hrms_payroll_adapter.frappe, "get_installed_apps", return_value=["lending", "hrms"]):
            res = hrms_payroll_adapter.get_hrms_payable_by_employee(pe, for_withheld_salaries=False, salary_slip_names=["SS-1"])

        self.assertEqual(res["currency"], "YER")
        self.assertIn("EMP-1", res["by_employee"])
        # 1000 (basic) - 200 (tax) + 10 (acctOnly) - 50 (loan once) = 760
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["expected_payable"], 760.0, places=6)
        self.assertAlmostEqual(res["total"], 760.0, places=6)

    def test_get_hrms_payable_requires_currency(self):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "salary_structure", "salary_withholding_cycle"},
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
                "Salary Component": {"statistical_component"},
            }
            return fieldname in cols.get(doctype, set())

        slips = [{"name": "SS-1", "employee": "EMP-1", "currency": None, "status": "Submitted", "salary_structure": "SS", "salary_withholding_cycle": None}]

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe, "get_all", return_value=slips), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"):
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter.get_hrms_payable_by_employee(pe, for_withheld_salaries=False, salary_slip_names=["SS-1"])

import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.payout import payroll_payment


class TestSalaryAllocationMapping(unittest.TestCase):
    def test_allocation_json_has_no_bom_and_has_sequence(self):
        candidates = [
            os.path.join(os.path.dirname(__file__), "..", "doctype", "commission_salary_allocation", "commission_salary_allocation.json"),
            "sales_commission_management/sales_commission_management/doctype/commission_salary_allocation/commission_salary_allocation.json",
        ]
        data = None
        for c in candidates:
            if os.path.exists(c):
                data = open(c, "rb").read()
                break
        self.assertIsNotNone(data, "allocation JSON not found")
        self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
        obj = json.loads(data.decode("utf-8"))
        fields = {f.get("fieldname") for f in obj.get("fields", [])}
        for required in ["commission_settlement", "settlement_item", "allocation_sequence", "additional_salary", "commission_amount", "salary_amount", "salary_slip", "salary_detail"]:
            self.assertIn(required, fields)

    def test_builder_deterministic_remainder(self):
        from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import CommissionSettlement

        s = CommissionSettlement.__new__(CommissionSettlement)
        s.name = "CS-1"
        s.employee = "EMP-1"
        s.company = "C1"
        s.commission_currency = "USD"
        s.total_payable = 0.13
        s.entries = [
            SimpleNamespace(name="ROW-1", amount_included=0.01, commission_ledger_entry="CE-1"),
            SimpleNamespace(name="ROW-2", amount_included=0.01, commission_ledger_entry="CE-2"),
            SimpleNamespace(name="ROW-3", amount_included=0.01, commission_ledger_entry="CE-3"),
            SimpleNamespace(name="ROW-4", amount_included=0.01, commission_ledger_entry="CE-4"),
            SimpleNamespace(name="ROW-5", amount_included=0.01, commission_ledger_entry="CE-5"),
            SimpleNamespace(name="ROW-6", amount_included=0.01, commission_ledger_entry="CE-6"),
            SimpleNamespace(name="ROW-7", amount_included=0.01, commission_ledger_entry="CE-7"),
            SimpleNamespace(name="ROW-8", amount_included=0.01, commission_ledger_entry="CE-8"),
            SimpleNamespace(name="ROW-9", amount_included=0.01, commission_ledger_entry="CE-9"),
            SimpleNamespace(name="ROW-10", amount_included=0.04, commission_ledger_entry="CE-10"),
        ]
        rows = s._build_salary_allocations(salary_amount_total=0.13, salary_currency="USD", commission_to_salary_rate=1.0)
        self.assertEqual(len(rows), 10)
        self.assertAlmostEqual(sum(r["salary_amount"] for r in rows), 0.13, places=2)
        self.assertEqual(rows[-1]["salary_amount"], 0.04)
        self.assertEqual([r["allocation_sequence"] for r in rows], list(range(1, 11)))

    def test_builder_fx_rounding_remainder_last_row(self):
        from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import CommissionSettlement

        s = CommissionSettlement.__new__(CommissionSettlement)
        s.name = "CS-2"
        s.employee = "EMP-1"
        s.company = "C1"
        s.commission_currency = "USD"
        s.total_payable = 0.10
        s.entries = [SimpleNamespace(name=f"ROW-{i}", amount_included=0.01, commission_ledger_entry=f"CE-{i}") for i in range(1, 11)]
        rows = s._build_salary_allocations(salary_amount_total=0.13, salary_currency="USD", commission_to_salary_rate=1.3)
        self.assertAlmostEqual(sum(r["salary_amount"] for r in rows), 0.13, places=2)
        self.assertEqual(rows[-1]["salary_amount"], 0.04)
        self.assertTrue(all(r["salary_amount"] >= 0 for r in rows))

    def _base_context(self):
        slip = SimpleNamespace(name="SS-1", employee="EMP-1", company="C1", currency="USD", earnings=[SimpleNamespace(additional_salary="AS-1", amount=100, salary_component="Comm", name="SD-1")])
        as_doc = {"name": "AS-1", "ref_doctype": "Commission Settlement", "ref_docname": "CS-1", "amount": 100, "salary_component": "Comm", "currency": "USD", "employee": "EMP-1", "company": "C1", "docstatus": 1}
        settlement = SimpleNamespace(name="CS-1", employee="EMP-1", company="C1", docstatus=1, commission_currency="USD", company_currency="USD", settlement_currency="USD", entries=[SimpleNamespace(name="ROW-1", commission_ledger_entry="CE-1", amount_included=100, commission_to_company_rate=1)])
        alloc = {"name": "CSA-1", "commission_settlement": "CS-1", "settlement_item": "ROW-1", "allocation_sequence": 1, "commission_ledger_entry": "CE-1", "additional_salary": "AS-1", "employee": "EMP-1", "company": "C1", "commission_amount": 100, "commission_currency": "USD", "salary_amount": 100, "salary_currency": "USD", "commission_to_salary_rate": 1.0, "salary_slip": None, "salary_detail": None, "salary_component": "Comm", "status": "Allocated"}
        return slip, as_doc, settlement, alloc

    def test_reserve_binds_allocation_and_sets_status(self):
        slip, as_doc, settlement, alloc = self._base_context()
        with patch.object(payroll_payment.frappe.db, "get_value", side_effect=lambda *a, **k: as_doc if a[0] == "Additional Salary" else None), \
             patch.object(payroll_payment.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt in ("Commission Settlement", "Commission Entry", "DocType") else None), \
             patch.object(payroll_payment.frappe, "get_doc", return_value=settlement), \
             patch.object(payroll_payment.frappe, "get_all", return_value=["CSA-1"]), \
             patch.object(payroll_payment.frappe.db, "sql", return_value=[alloc.copy()]), \
             patch.object(payroll_payment.frappe.db, "set_value") as set_value:
            payroll_payment.reserve_salary_slip_commission_allocations(slip)
        set_value.assert_called_once()
        self.assertEqual(set_value.call_args.args[1], "CSA-1")
        self.assertEqual(set_value.call_args.args[2]["salary_slip"], "SS-1")
        self.assertEqual(set_value.call_args.args[2]["salary_detail"], "SD-1")
        self.assertEqual(set_value.call_args.args[2]["status"], "Resolved")

    def test_cross_slip_double_consumption_fails_closed(self):
        slip, as_doc, settlement, alloc = self._base_context()
        alloc["salary_slip"] = "SS-OTHER"
        alloc["salary_detail"] = "SD-OTHER"
        with patch.object(payroll_payment.frappe.db, "get_value", side_effect=lambda *a, **k: as_doc if a[0] == "Additional Salary" else None), \
             patch.object(payroll_payment.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt in ("Commission Settlement", "Commission Entry", "DocType") else None), \
             patch.object(payroll_payment.frappe, "get_doc", return_value=settlement), \
             patch.object(payroll_payment.frappe, "get_all", return_value=["CSA-1"]), \
             patch.object(payroll_payment.frappe.db, "sql", return_value=[alloc]):
            with self.assertRaises(frappe.ValidationError):
                payroll_payment.reserve_salary_slip_commission_allocations(slip)

    def test_currency_mismatch_fails_closed(self):
        slip, as_doc, settlement, alloc = self._base_context()
        slip.currency = "YER"
        with patch.object(payroll_payment.frappe.db, "get_value", side_effect=lambda *a, **k: as_doc if a[0] == "Additional Salary" else None), \
             patch.object(payroll_payment.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt in ("Commission Settlement", "Commission Entry", "DocType") else None), \
             patch.object(payroll_payment.frappe, "get_doc", return_value=settlement), \
             patch.object(payroll_payment.frappe, "get_all", return_value=["CSA-1"]), \
             patch.object(payroll_payment.frappe.db, "sql", return_value=[alloc]):
            with self.assertRaises(frappe.ValidationError):
                payroll_payment.reserve_salary_slip_commission_allocations(slip)

    def test_missing_allocation_row_fails_closed(self):
        slip, as_doc, settlement, alloc = self._base_context()
        with patch.object(payroll_payment.frappe.db, "get_value", side_effect=lambda *a, **k: as_doc if a[0] == "Additional Salary" else None), \
             patch.object(payroll_payment.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt in ("Commission Settlement", "DocType") else None), \
             patch.object(payroll_payment.frappe, "get_doc", return_value=settlement), \
             patch.object(payroll_payment.frappe, "get_all", return_value=[]):
            with self.assertRaises(frappe.ValidationError):
                payroll_payment.reserve_salary_slip_commission_allocations(slip)

    def test_release_blocked_when_paid_payout_event_exists(self):
        slip = SimpleNamespace(name="SS-1")
        allocs = [{"name": "CSA-1", "commission_settlement": "CS-1", "settlement_item": "ROW-1", "additional_salary": "AS-1", "salary_slip": "SS-1", "salary_detail": "SD-1"}]
        def fake_exists(doctype, filters=None):
            if doctype == "Commission Payout Event":
                assert filters["event_type"] == "Payout"
                assert filters["settlement"] == "CS-1"
                assert filters["settlement_item"] == "ROW-1"
                return True
            return False
        with patch.object(payroll_payment.frappe, "get_all", return_value=["CSA-1"]), \
             patch.object(payroll_payment.frappe.db, "sql", return_value=allocs), \
             patch.object(payroll_payment.frappe.db, "exists", side_effect=fake_exists):
            with self.assertRaises(frappe.ValidationError):
                payroll_payment.release_salary_slip_commission_allocations(slip)

    def test_release_clears_when_no_paid_payout_event(self):
        slip = SimpleNamespace(name="SS-1")
        allocs = [{"name": "CSA-1", "commission_settlement": "CS-1", "settlement_item": "ROW-1", "additional_salary": "AS-1", "salary_slip": "SS-1", "salary_detail": "SD-1"}]
        with patch.object(payroll_payment.frappe, "get_all", return_value=["CSA-1"]), \
             patch.object(payroll_payment.frappe.db, "sql", return_value=allocs), \
             patch.object(payroll_payment.frappe.db, "exists", return_value=False), \
             patch.object(payroll_payment.frappe.db, "set_value") as set_value:
            payroll_payment.release_salary_slip_commission_allocations(slip)
        self.assertEqual(set_value.call_args.args[2]["status"], "Allocated")

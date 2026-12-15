import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.payout import payroll_payment


class TestResolveJEPayableDebit(unittest.TestCase):
    def _row(self, **kwargs):
        return SimpleNamespace(**kwargs)

    def test_same_currency_fallback_uses_account_currency_amount_when_base_debit_missing(self):
        row = self._row(account="2120 - Payroll Payable - MS", debit=0, debit_in_account_currency=150)

        def fake_get_cached_value(doctype, name, fieldname):
            if doctype == "Account" and name == "2120 - Payroll Payable - MS" and fieldname == "account_currency":
                return "YER"
            if doctype == "Company" and fieldname == "default_currency":
                return "YER"
            return None

        with patch.object(payroll_payment.frappe, "get_cached_value", side_effect=fake_get_cached_value):
            amt = payroll_payment._resolve_je_payable_debit(row, company="Manaa-soft", company_currency="YER")
        self.assertEqual(amt, 150.0)

    def test_foreign_currency_fallback_does_not_use_account_currency_amount(self):
        row = self._row(account="2111 - USD-Creditors - MS", debit=0, debit_in_account_currency=150)

        def fake_get_cached_value(doctype, name, fieldname):
            if doctype == "Account" and name == "2111 - USD-Creditors - MS" and fieldname == "account_currency":
                return "USD"
            return "YER"

        with patch.object(payroll_payment.frappe, "get_cached_value", side_effect=fake_get_cached_value):
            amt = payroll_payment._resolve_je_payable_debit(row, company="Manaa-soft", company_currency="YER")
        self.assertEqual(amt, 0.0)

    def test_missing_exchange_rate_does_not_make_foreign_currency_fallback_permissive(self):
        # Even with exchange_rate missing/1, currencies differ => no fallback.
        row = self._row(account="2111 - USD-Creditors - MS", debit=0, debit_in_account_currency=150, exchange_rate=1)

        def fake_get_cached_value(doctype, name, fieldname):
            if doctype == "Account" and fieldname == "account_currency":
                return "USD"
            if doctype == "Company" and fieldname == "default_currency":
                return "YER"
            return None

        with patch.object(payroll_payment.frappe, "get_cached_value", side_effect=fake_get_cached_value):
            amt = payroll_payment._resolve_je_payable_debit(row, company="Manaa-soft", company_currency="YER")
        self.assertEqual(amt, 0.0)

    def test_base_debit_is_preferred(self):
        row = self._row(account="2120 - Payroll Payable - MS", debit=150, debit_in_account_currency=999)
        with patch.object(payroll_payment.frappe, "get_cached_value") as gv:
            amt = payroll_payment._resolve_je_payable_debit(row, company="Manaa-soft", company_currency="YER")
        self.assertEqual(amt, 150.0)
        gv.assert_not_called()


class TestSummarizePayrollJEDisbursement(unittest.TestCase):
    """P1: historical JE rows must use the same currency-safe resolver as current rows."""

    def _row(self, **kwargs):
        return SimpleNamespace(**kwargs)

    def _sum(self, rows):
        return payroll_payment._summarize_payroll_je_disbursement(
            rows,
            pe_name="PE-1",
            salary_slips=[SimpleNamespace(name="SS-1", employee="EMP-1", currency="YER")],
            distinct_employees={"EMP-1"},
            payable_account="2120 - Payroll Payable - MS",
            company="Manaa-soft",
            company_currency="YER",
        )

    def test_base_debit_counts_for_total_and_employee(self):
        rows = [self._row(account="2120 - Payroll Payable - MS", debit=150, debit_in_account_currency=999, party_type="Employee", party="EMP-1")]
        self.assertEqual(self._sum(rows), (150.0, {"EMP-1": 150.0}))

    def test_same_currency_fallback_counts_for_total_and_employee(self):
        rows = [self._row(account="2120 - Payroll Payable - MS", debit=0, debit_in_account_currency=150, party_type="Employee", party="EMP-1")]

        def fake_get_cached_value(doctype, name, fieldname):
            if doctype == "Account":
                return "YER"
            if doctype == "Company":
                return "YER"
            return None

        with patch.object(payroll_payment.frappe, "get_cached_value", side_effect=fake_get_cached_value):
            self.assertEqual(self._sum(rows), (150.0, {"EMP-1": 150.0}))

    def test_foreign_currency_fallback_is_rejected(self):
        rows = [self._row(account="2120 - Payroll Payable - MS", debit=0, debit_in_account_currency=150, party_type="Employee", party="EMP-1")]

        def fake_get_cached_value(doctype, name, fieldname):
            if doctype == "Account":
                return "USD"
            if doctype == "Company":
                return "YER"
            return None

        with patch.object(payroll_payment.frappe, "get_cached_value", side_effect=fake_get_cached_value):
            self.assertEqual(self._sum(rows), (0.0, {}))

    def test_rows_on_other_accounts_are_excluded(self):
        rows = [self._row(account="OTHER - Account", debit=150, party_type="Employee", party="EMP-1")]
        self.assertEqual(self._sum(rows), (0.0, {}))


class TestIncrementalFractionsByEmployee(unittest.TestCase):
    """Step 3: per-employee incremental disbursement fraction F_e."""

    def _frac(self, expected, prior, current):
        return payroll_payment._compute_incremental_fractions_by_employee(
            expected, prior, current, payroll_entry_name="PE-1"
        )

    def test_partial_then_partial_increment_is_quarter(self):
        out = self._frac({"EMP-1": 1000}, {"EMP-1": 250}, {"EMP-1": 250})
        self.assertAlmostEqual(out["EMP-1"], 0.25, places=9)

    def test_full_disbursement_fraction_is_one(self):
        out = self._frac({"EMP-1": 1000}, {}, {"EMP-1": 1000})
        self.assertAlmostEqual(out["EMP-1"], 1.0, places=9)

    def test_increment_is_capped_at_remaining_to_full(self):
        out = self._frac({"EMP-1": 1000}, {"EMP-1": 900}, {"EMP-1": 900})
        self.assertAlmostEqual(out["EMP-1"], 0.1, places=9)

    def test_prior_fully_disbursed_gives_zero_increment(self):
        out = self._frac({"EMP-1": 1000}, {"EMP-1": 1000}, {"EMP-1": 100})
        self.assertAlmostEqual(out["EMP-1"], 0.0, places=9)

    def test_no_disbursement_gives_zero_fraction(self):
        out = self._frac({"EMP-1": 1000}, {}, {})
        self.assertAlmostEqual(out["EMP-1"], 0.0, places=9)

    def test_zero_payable_with_current_disbursement_fails_closed(self):
        with self.assertRaises(frappe.ValidationError):
            self._frac({"EMP-1": 0}, {}, {"EMP-1": 10})

    def test_zero_payable_with_prior_disbursement_fails_closed(self):
        with self.assertRaises(frappe.ValidationError):
            self._frac({"EMP-1": 0}, {"EMP-1": 10}, {})

    def test_negative_payable_with_disbursement_fails_closed(self):
        with self.assertRaises(frappe.ValidationError):
            self._frac({"EMP-1": -50}, {}, {"EMP-1": 10})

    def test_zero_payable_unrelated_employee_is_skipped(self):
        out = self._frac({"EMP-1": 0, "EMP-2": 1000}, {}, {"EMP-2": 500})
        self.assertNotIn("EMP-1", out)
        self.assertAlmostEqual(out["EMP-2"], 0.5, places=9)

    def test_employees_are_independent(self):
        out = self._frac(
            {"EMP-1": 1000, "EMP-2": 2000},
            {"EMP-1": 1000},
            {"EMP-1": 500, "EMP-2": 500},
        )
        self.assertAlmostEqual(out["EMP-1"], 0.0, places=9)
        self.assertAlmostEqual(out["EMP-2"], 0.25, places=9)


class TestResolvePayrollJEPartyStep3(unittest.TestCase):
    def _slips(self):
        return [
            {"name": "SS-1", "employee": "EMP-1"},
            {"name": "SS-2", "employee": "EMP-2"},
        ]

    def test_employee_party_resolved(self):
        row = SimpleNamespace(party_type="Employee", party="EMP-2")
        emp = payroll_payment._resolve_payroll_je_party("PE-1", row, self._slips(), {"EMP-1", "EMP-2"})
        self.assertEqual(emp, "EMP-2")

    def test_employee_party_outside_payroll_entry_throws(self):
        row = SimpleNamespace(party_type="Employee", party="EMP-OTHER")
        with self.assertRaises(frappe.ValidationError):
            payroll_payment._resolve_payroll_je_party("PE-1", row, self._slips(), {"EMP-1", "EMP-2"})

    def test_aggregated_row_with_multiple_employees_throws(self):
        row = SimpleNamespace(party_type=None, party=None)
        with self.assertRaises(frappe.ValidationError):
            payroll_payment._resolve_payroll_je_party("PE-1", row, self._slips(), {"EMP-1", "EMP-2"})

    def test_aggregated_row_single_employee_resolved(self):
        row = SimpleNamespace(party_type=None, party=None)
        emp = payroll_payment._resolve_payroll_je_party("PE-1", row, self._slips()[:1], {"EMP-1"})
        self.assertEqual(emp, "EMP-1")

    def test_supplier_party_throws(self):
        row = SimpleNamespace(party_type="Supplier", party="SUP-1")
        with self.assertRaises(frappe.ValidationError):
            payroll_payment._resolve_payroll_je_party("PE-1", row, self._slips(), {"EMP-1", "EMP-2"})

    def test_partial_party_attribution_throws(self):
        row = SimpleNamespace(party_type="Employee", party=None)
        with self.assertRaises(frappe.ValidationError):
            payroll_payment._resolve_payroll_je_party("PE-1", row, self._slips(), {"EMP-1", "EMP-2"})

    def test_aggregated_row_with_no_slips_throws(self):
        row = SimpleNamespace(party_type=None, party=None)
        with self.assertRaises(frappe.ValidationError):
            payroll_payment._resolve_payroll_je_party("PE-1", row, [], set())


class TestNetPaidLockingRead(unittest.TestCase):
    def test_net_paid_uses_locking_read_and_subtracts_reversals(self):
        captured = {}

        def fake_sql(query, params=None, **kwargs):
            captured["query"] = query
            captured["params"] = params
            return [
                {"event_type": "Payout", "commission_amount": 100},
                {"event_type": "Payout", "commission_amount": 50},
                {"event_type": "Payout Reversal", "commission_amount": 30},
            ]

        with patch.object(payroll_payment.frappe.db, "sql", side_effect=fake_sql):
            paid = payroll_payment._get_net_paid_commission_amount("CS-1", "ROW-1")
        self.assertEqual(paid, 120.0)
        self.assertIn("tabCommission Payout Event", captured["query"])
        self.assertIn("FOR UPDATE", captured["query"])
        self.assertIn("CS-1", captured["params"])
        self.assertIn("ROW-1", captured["params"])

    def test_net_paid_clamps_negative_to_zero(self):
        with patch.object(
            payroll_payment.frappe.db,
            "sql",
            return_value=[{"event_type": "Payout Reversal", "commission_amount": 10}],
        ):
            paid = payroll_payment._get_net_paid_commission_amount("CS-1", "ROW-1")
        self.assertEqual(paid, 0.0)

    def test_net_paid_empty_is_zero(self):
        with patch.object(payroll_payment.frappe.db, "sql", return_value=[]):
            paid = payroll_payment._get_net_paid_commission_amount("CS-1", "ROW-1")
        self.assertEqual(paid, 0.0)


class TestReverseRequeryLockingRead(unittest.TestCase):
    def test_reverse_requery_after_lock_uses_locking_read(self):
        with patch.object(payroll_payment.frappe, "get_all", return_value=[]), patch.object(
            payroll_payment.frappe.db, "sql", return_value=[]
        ) as sql_mock:
            payroll_payment.reverse_payroll_bank_entry_for_commission(SimpleNamespace(name="JE-1"))
        self.assertTrue(sql_mock.called)
        query = sql_mock.call_args.args[0]
        self.assertIn("tabCommission Payout Event", query)
        self.assertIn("FOR UPDATE", query)

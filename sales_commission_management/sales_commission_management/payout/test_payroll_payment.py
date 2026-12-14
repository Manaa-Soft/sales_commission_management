import unittest
from types import SimpleNamespace
from unittest.mock import patch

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

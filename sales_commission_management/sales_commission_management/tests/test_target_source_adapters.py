"""Stage 6: the normalized immutable source fact contract.

An adapter returns plain data and writes nothing. The single target-progress
service is the only writer.
"""

import unittest
from types import SimpleNamespace

import frappe

from sales_commission_management.sales_commission_management import (
    target_source_adapters as adapters,
)


def _invoice(**overrides):
    values = {
        "doctype": "Sales Invoice",
        "name": "SI-ADAPT-1",
        "posting_date": "2026-12-14",
        "company": "C1",
        "currency": "YER",
        "is_return": 0,
        "return_against": None,
        "items": [
            SimpleNamespace(
                name="ROW-1",
                item_code="01111",
                item_group="Products",
                qty=2,
                uom="Nos",
                stock_uom="Nos",
                net_amount=1000,
                base_net_amount=1000,
            )
        ],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TestInvoiceSourceAdapter(unittest.TestCase):
    def test_returns_the_normalized_fact(self):
        fact = adapters.normalize_invoice_fact(_invoice())
        self.assertEqual(fact["source_doctype"], "Sales Invoice")
        self.assertEqual(fact["source_document"], "SI-ADAPT-1")
        self.assertEqual(fact["posting_date"], "2026-12-14")
        self.assertEqual(fact["company"], "C1")
        self.assertEqual(fact["currency"], "YER")
        self.assertFalse(fact["is_return"])
        self.assertEqual(len(fact["items"]), 1)
        item = fact["items"][0]
        self.assertEqual(item["source_row"], "ROW-1")
        self.assertEqual(item["qty"], 2.0)
        self.assertEqual(item["net_amount"], 1000.0)

    def test_plain_data_is_not_a_document_reference(self):
        # Later mutation of the source never changes the adapted fact.
        doc = _invoice()
        fact = adapters.normalize_invoice_fact(doc)
        doc.items[0].net_amount = 9999
        doc.name = "MUTATED"
        self.assertEqual(fact["items"][0]["net_amount"], 1000.0)
        self.assertEqual(fact["source_document"], "SI-ADAPT-1")

    def test_return_flags_are_carried(self):
        fact = adapters.normalize_invoice_fact(
            _invoice(is_return=1, return_against="SI-ORIGINAL")
        )
        self.assertTrue(fact["is_return"])
        self.assertEqual(fact["return_against"], "SI-ORIGINAL")

    def test_pos_invoice_uses_the_same_contract(self):
        fact = adapters.normalize_invoice_fact(
            _invoice(doctype="POS Invoice", name="POS-1")
        )
        self.assertEqual(fact["source_doctype"], "POS Invoice")
        self.assertEqual(fact["source_document"], "POS-1")
        self.assertEqual(len(fact["items"]), 1)

    def test_unsupported_source_raises(self):
        with self.assertRaises(ValueError):
            adapters.normalize_invoice_fact(_invoice(doctype="Purchase Invoice"))

    def test_is_deterministic(self):
        self.assertEqual(
            adapters.normalize_invoice_fact(_invoice()),
            adapters.normalize_invoice_fact(_invoice()),
        )

    def test_writes_nothing(self):
        before = frappe.db.count("Commission Target Progress Event")
        adapters.normalize_invoice_fact(_invoice())
        self.assertEqual(
            frappe.db.count("Commission Target Progress Event"), before
        )


def _payment(**overrides):
    values = {
        "doctype": "Payment Entry",
        "name": "PE-ADAPT-1",
        "payment_type": "Receive",
        "posting_date": "2026-12-15",
        "company": "C1",
        "party": "CUST-1",
        # The receivable (party account) is USD, the deposit bank is YER.
        "party_account_currency": "USD",
        "paid_from_account_currency": "USD",
        "paid_to_account_currency": "YER",
        "currency": "YER",
        "references": [
            SimpleNamespace(
                name="REF-2",
                reference_doctype="Sales Invoice",
                reference_name="SI-2",
                allocated_amount=200,
                outstanding_amount=0,
                exchange_rate=1,
            ),
            SimpleNamespace(
                name="REF-1",
                reference_doctype="Sales Invoice",
                reference_name="SI-1",
                allocated_amount=100,
                outstanding_amount=50,
                exchange_rate=1,
            ),
            SimpleNamespace(
                name="REF-3",
                reference_doctype="Journal Entry",
                reference_name="JE-1",
                allocated_amount=5,
                outstanding_amount=0,
                exchange_rate=1,
            ),
        ],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TestPaymentSourceAdapter(unittest.TestCase):
    def test_keeps_only_sales_invoice_allocations_sorted(self):
        fact = adapters.normalize_payment_fact(_payment())
        self.assertEqual(fact["source_document"], "PE-ADAPT-1")
        self.assertEqual(fact["party"], "CUST-1")
        self.assertEqual(
            [(row["invoice"], row["allocated_amount"]) for row in fact["references"]],
            [("SI-1", 100.0), ("SI-2", 200.0)],
        )

    def test_allocation_currency_is_the_party_account_not_the_deposit(self):
        fact = adapters.normalize_payment_fact(_payment())
        self.assertEqual(fact["allocated_amount_currency"], "USD")
        self.assertEqual(fact["deposit_account_currency"], "YER")

    def test_allocation_currency_falls_back_to_paid_from(self):
        fact = adapters.normalize_payment_fact(
            _payment(party_account_currency=None, paid_from_account_currency="EUR")
        )
        self.assertEqual(fact["allocated_amount_currency"], "EUR")

    def test_missing_allocation_currency_rejected(self):
        with self.assertRaises(ValueError):
            adapters.normalize_payment_fact(
                _payment(party_account_currency=None, paid_from_account_currency=None)
            )

    def test_non_payment_entry_source_rejected(self):
        with self.assertRaises(ValueError):
            adapters.normalize_payment_fact(_payment(doctype="Journal Entry"))

    def test_non_receive_payment_rejected(self):
        for payment_type in ("Pay", "Internal Transfer"):
            with self.assertRaises(ValueError):
                adapters.normalize_payment_fact(_payment(payment_type=payment_type))

    def test_company_currency_is_frozen_with_the_amount(self):
        fact = adapters.normalize_invoice_fact(
            _invoice(), company_currency_resolver=lambda company: "YER"
        )
        self.assertEqual(fact["company_currency"], "YER")
        explicit = adapters.normalize_invoice_fact(
            _invoice(company_currency="USD"),
            company_currency_resolver=lambda company: "YER",
        )
        self.assertEqual(explicit["company_currency"], "USD")

    def test_is_deterministic_and_plain(self):
        first = adapters.normalize_payment_fact(_payment())
        second = adapters.normalize_payment_fact(_payment())
        self.assertEqual(first, second)
        self.assertIsInstance(first["references"], tuple)

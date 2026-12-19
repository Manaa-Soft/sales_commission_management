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

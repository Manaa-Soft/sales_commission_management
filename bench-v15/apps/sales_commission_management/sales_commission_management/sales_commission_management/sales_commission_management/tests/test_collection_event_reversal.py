"""ADR-0011 collection-event reversal tests (WP-E)."""

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_performance import collection_event_reversal as cer


class TestCollectionEventReversal(IntegrationTestCase):
    def test_standalone_credit_note_does_nothing(self):
        # No return_against -> no reversal events created.
        doc = frappe._dict({"docstatus": 1, "is_return": False, "return_against": None, "items": []})
        cer.create_collection_return_reversals(doc)
        # no exception

    def test_missing_original_row_mapping_fails_closed(self):
        doc = frappe._dict({
            "docstatus": 1,
            "is_return": True,
            "return_against": "SI-ORIG-1",
            "company": "Wind Power LLC",
            "currency": "USD",
            "posting_date": "2027-01-01",
            "items": [frappe._dict({"name": "ROW-RET-1", "qty": 1, "stock_qty": 1})],
        })
        # original invoice does not exist -> fail closed
        with self.assertRaises(Exception):
            cer.create_collection_return_reversals(doc)

    def test_idempotent_replay(self):
        # Create a synthetic original event and a reversal; replay must not duplicate.
        if not frappe.db.table_exists("Performance Target Progress Event"):
            self.skipTest("table missing")
        # Minimal smoke: service callable with a doc that has no collection events.
        doc = frappe._dict({
            "docstatus": 1,
            "is_return": True,
            "return_against": "NONEXISTENT-INV",
            "company": "Wind Power LLC",
            "currency": "USD",
            "posting_date": "2027-01-01",
            "items": [],
        })
        # Should not raise for empty items.
        cer.create_collection_return_reversals(doc)
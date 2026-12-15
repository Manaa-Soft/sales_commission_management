import unittest
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.doctype.commission_entry import (
    commission_entry as ce,
)


class TestCollectionEntryScoping(unittest.TestCase):
    def test_scopes_to_invoice_without_or_filters(self):
        calls = []

        def fake_get_all(doctype, filters=None, fields=None, **kwargs):
            calls.append({"filters": dict(filters or {}), "kwargs": dict(kwargs)})
            if (filters or {}).get("sales_invoice") == "SI-TARGET":
                return [frappe._dict(name="CE-A")]
            if (filters or {}).get("source_name") == "SI-TARGET":
                return [frappe._dict(name="CE-A"), frappe._dict(name="CE-B")]
            # Any wider query would surface unrelated invoices' entries.
            return [frappe._dict(name="CE-OTHER-INVOICE")]

        with patch.object(ce.frappe, "get_all", side_effect=fake_get_all):
            rows = ce._get_commission_entries_for_invoice(
                "Sales Invoice", "SI-TARGET", ["name"]
            )

        self.assertEqual({r.name for r in rows}, {"CE-A", "CE-B"})
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertNotIn("or_filters", call["kwargs"])
            self.assertEqual(call["filters"].get("docstatus"), 1)
            self.assertTrue(
                call["filters"].get("sales_invoice") == "SI-TARGET"
                or call["filters"].get("source_name") == "SI-TARGET"
            )

    def test_dn_entry_without_source_row_on_multi_invoice_dn_is_excluded(self):
        legacy = frappe._dict(name="CE-DN-LEGACY")
        # Unresolved attribution on a DN shared by two invoices: unsafe.
        self.assertFalse(ce._dn_entry_belongs_to_invoice(legacy, {"DNROW-1"}, 2))
        # Single-invoice DN: the entry can only belong to that invoice.
        self.assertTrue(ce._dn_entry_belongs_to_invoice(legacy, {"DNROW-1"}, 1))

    def test_dn_entry_with_source_row_must_match_item(self):
        row_entry = frappe._dict(name="CE-DN", source_row="DNROW-1")
        self.assertTrue(ce._dn_entry_belongs_to_invoice(row_entry, {"DNROW-1"}, 2))
        self.assertFalse(ce._dn_entry_belongs_to_invoice(row_entry, {"DNROW-9"}, 2))

    def test_dn_entry_without_item_names_is_included(self):
        legacy = frappe._dict(name="CE-DN-LEGACY")
        self.assertTrue(ce._dn_entry_belongs_to_invoice(legacy, set(), 3))

    def test_pos_uses_source_fields_only(self):
        calls = []

        def fake_get_all(doctype, filters=None, fields=None, **kwargs):
            calls.append(dict(filters or {}))
            return [frappe._dict(name="CE-POS")]

        with patch.object(ce.frappe, "get_all", side_effect=fake_get_all):
            rows = ce._get_commission_entries_for_invoice("POS Invoice", "POS-1", ["name"])

        self.assertEqual([r.name for r in rows], ["CE-POS"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].get("source_doctype"), "POS Invoice")
        self.assertEqual(calls[0].get("source_name"), "POS-1")
        self.assertNotIn("sales_invoice", calls[0])

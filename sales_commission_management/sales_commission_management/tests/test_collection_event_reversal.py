"""ADR-0011 collection-event reversal tests (WP-E)."""

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_performance import collection_event_reversal as cer


def _make_collection_event(company, amount=1000.0, currency="USD", source_row="ROW-1"):
    pt_name = frappe.get_all("Performance Target", pluck="name", limit=1)[0]
    pt = frappe.get_doc("Performance Target", pt_name)
    ev = frappe.get_doc(
        {
            "doctype": "Performance Target Progress Event",
            "event_key": "COLL-EVENT-" + frappe.generate_hash(length=8),
            "logical_key": "COLL-LOGICAL-" + frappe.generate_hash(length=8),
            "event_type": "Credit",
            "calculation_status": "Complete",
            "company": company,
            "performance_target": pt.name,
            "plan_version": pt.plan_version,
            "config_hash": "CH-1",
            "owner_type": pt.owner_type,
            "target_owner": pt.target_owner,
            "metric": "Collected Net Sales",
            "measurement_basis": "Collected Sales",
            "currency": currency,
            "metric_amount": amount,
            "credited_amount": amount,
            "credited_quantity": 10.0,
            "period_from": pt.period_from,
            "period_to": pt.period_to,
            "source_doctype": "Company",
            "source_document": company,
            "source_row": source_row,
            "posting_date": "2027-01-01",
        }
    )
    ev.insert(ignore_permissions=True, ignore_mandatory=True)
    return ev


class TestCollectionEventReversal(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]

    def test_standalone_credit_note_does_nothing(self):
        doc = frappe._dict({"docstatus": 1, "is_return": False, "return_against": None})
        cer.create_collection_return_reversals(doc)

    def test_missing_original_fails_closed(self):
        doc = frappe._dict({
            "docstatus": 1,
            "is_return": True,
            "return_against": "NONEXISTENT-INV",
            "company": self.company,
            "currency": "USD",
            "posting_date": "2027-01-01",
            "doctype": "Sales Invoice",
            "items": [frappe._dict({"name": "ROW-RET-1", "sales_invoice_item": "ROW-ORIG-1", "qty": 1, "stock_qty": 1, "base_net_amount": 100.0})],
        })
        with self.assertRaises(Exception):
            cer.create_collection_return_reversals(doc)

    def test_reversal_created_and_idempotent(self):
        ev = _make_collection_event(self.company, amount=1000.0)
        doc = frappe._dict({
            "docstatus": 1,
            "is_return": True,
            "return_against": "SI-ORIG-1",
            "company": self.company,
            "currency": "USD",
            "posting_date": "2027-01-01",
            "doctype": "Company",
            "items": [],
        })
        # Directly call _reverse_one_collection_event with ratio=0.2.
        cer._reverse_one_collection_event(ev, doc, 0.2)
        reversals = frappe.get_all(
            "Performance Target Progress Event",
            filters={"reverses_event": ev.event_key, "event_type": "Reversal"},
            fields=["name"],
        )
        self.assertEqual(len(reversals), 1)
        # Replay must not create a duplicate.
        cer._reverse_one_collection_event(ev, doc, 0.2)
        reversals2 = frappe.get_all(
            "Performance Target Progress Event",
            filters={"reverses_event": ev.event_key, "event_type": "Reversal"},
            fields=["name"],
        )
        self.assertEqual(len(reversals2), 1)

    def test_currency_mismatch_fails_closed(self):
        ev = _make_collection_event(self.company, amount=1000.0, currency="USD")
        doc = frappe._dict({"currency": "EUR"})
        with self.assertRaises(Exception):
            cer._reverse_one_collection_event(ev, doc, 0.2)

    def test_cancellation_guard_blocks(self):
        ev = _make_collection_event(self.company, amount=1000.0)
        rev = frappe.get_doc(
            {
                "doctype": "Performance Target Progress Event",
                "event_key": "REV-" + frappe.generate_hash(length=8),
                "logical_key": ev.logical_key,
                "event_type": "Reversal",
                "calculation_status": "Complete",
                "company": self.company,
                "performance_target": ev.performance_target,
                "plan_version": ev.plan_version,
                "config_hash": ev.config_hash,
                "owner_type": ev.owner_type,
                "target_owner": ev.target_owner,
                "metric": "Collected Net Sales",
                "measurement_basis": "Collected Sales",
                "currency": "USD",
                "metric_amount": -200.0,
                "credited_amount": -200.0,
                "credited_quantity": -2.0,
                "period_from": ev.period_from,
                "period_to": ev.period_to,
                "source_doctype": "Company",
                "source_document": self.company,
                "source_row": "ROW-1",
                "reverses_event": ev.event_key,
                "adjustment_reference": "Collection Return SI-RET-1",
                "posting_date": "2027-01-01",
            }
        )
        rev.insert(ignore_permissions=True, ignore_mandatory=True)
        doc = frappe._dict({"docstatus": 1, "doctype": "Sales Invoice", "name": "SI-RET-1"})
        with self.assertRaises(Exception):
            cer._ensure_collection_return_cancel_allowed(doc)
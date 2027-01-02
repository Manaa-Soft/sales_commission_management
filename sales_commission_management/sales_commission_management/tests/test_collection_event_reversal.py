"""ADR-0011 collection-event reversal tests (WP-E)."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from sales_commission_management.sales_performance import collection_event_reversal as cer


def _ensure_collection_fixture(company):
    """Create a deterministic Performance Target for collection measurement."""
    plan = frappe.get_doc(
        {"doctype": "Performance Plan", "plan_name": "_Test Coll Plan " + frappe.generate_hash(length=6), "company": company}
    ).insert(ignore_permissions=True)
    version = frappe.get_doc(
        {
            "doctype": "Performance Plan Version",
            "plan": plan.name,
            "effective_from": "2020-01-01",
            # Use a supported (metric, basis) combination for the fixture target.
            # "Collected Net Sales" / "Collected Sales" is NOT supported yet
            # (Payment Entry adapter not implemented). The synthetic progress
            # event below uses the collected values to exercise the reversal
            # service independently of the forward measurement adapter.
            "metrics_policy": '[{"metric": "Net Sales", "basis": "Direct Sales Credit"}]',
            "owner_types": '["Sales Person"]',
            "scope_policy": "{}",
        }
    ).insert(ignore_permissions=True)
    version.submit()
    sp_name = frappe.get_all("Sales Person", pluck="name", limit=1)
    if not sp_name:
        sp_name = [frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Coll SP"}).insert(ignore_permissions=True).name]
    target = frappe.get_doc(
        {
            "doctype": "Performance Target",
            "performance_plan": plan.name,
            "plan_version": version.name,
            "owner_type": "Sales Person",
            "target_owner": sp_name[0],
            "metric": "Net Sales",
            "measurement_basis": "Direct Sales Credit",
            "target_value": 1000,
            "currency": "USD",
            "period_from": "2020-01-01",
            "period_to": "2030-12-31",
            "company": company,
        }
    ).insert(ignore_permissions=True)
    target.submit()
    return target


def _make_collection_event(company, amount=1000.0, currency="USD", source_row="ROW-1"):
    target = _ensure_collection_fixture(company)
    ev = frappe.get_doc(
        {
            "doctype": "Performance Target Progress Event",
            "event_key": "COLL-EVENT-" + frappe.generate_hash(length=8),
            "logical_key": "COLL-LOGICAL-" + frappe.generate_hash(length=8),
            "event_type": "Credit",
            "calculation_status": "Complete",
            "company": company,
            "performance_target": target.name,
            "plan_version": target.plan_version,
            "config_hash": "CH-1",
            "owner_type": target.owner_type,
            "target_owner": target.target_owner,
            "metric": "Collected Net Sales",
            "measurement_basis": "Collected Sales",
            "currency": currency,
            "metric_amount": amount,
            "credited_amount": amount,
            "credited_quantity": 10.0,
            "period_from": target.period_from,
            "period_to": target.period_to,
            "source_doctype": "Company",
            "source_document": company,
            "source_row": source_row,
            "posting_date": "2027-01-01",
        }
    )
    ev.insert(ignore_permissions=True, ignore_mandatory=True)
    return ev, target


class TestCollectionEventReversal(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]

    def test_standalone_credit_note_does_nothing(self):
        doc = frappe._dict({"docstatus": 1, "is_return": False, "return_against": None, "items": []})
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
        ev, target = _make_collection_event(self.company, amount=1000.0)
        doc = frappe._dict({
            "docstatus": 1,
            "is_return": True,
            "return_against": "SI-ORIG-1",
            "company": self.company,
            "currency": "USD",
            "posting_date": "2027-01-01",
            "doctype": "Sales Invoice",
            "items": [],
        })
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

    def test_two_partial_returns_create_two_reversals(self):
        ev, target = _make_collection_event(self.company, amount=1000.0)
        doc1 = frappe._dict({"docstatus": 1, "currency": "USD", "posting_date": "2027-01-01", "name": "RET-1"})
        doc2 = frappe._dict({"docstatus": 1, "currency": "USD", "posting_date": "2027-01-01", "name": "RET-2"})
        cer._reverse_one_collection_event(ev, doc1, 0.3)
        cer._reverse_one_collection_event(ev, doc2, 0.4)
        reversals = frappe.get_all(
            "Performance Target Progress Event",
            filters={"reverses_event": ev.event_key, "event_type": "Reversal"},
            fields=["name", "metric_amount"],
        )
        self.assertEqual(len(reversals), 2)
        total = sum(abs(flt(r["metric_amount"])) for r in reversals)
        self.assertLessEqual(total, 1000.0 + 0.01)

    def test_currency_mismatch_fails_closed(self):
        ev, target = _make_collection_event(self.company, amount=1000.0, currency="USD")
        doc = frappe._dict({"currency": "EUR", "posting_date": "2027-01-01", "name": "RET-X"})
        with self.assertRaises(Exception):
            cer._reverse_one_collection_event(ev, doc, 0.2)

    def test_cancellation_guard_blocks(self):
        ev, target = _make_collection_event(self.company, amount=1000.0)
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
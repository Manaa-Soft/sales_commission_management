"""Hook-level acceptance: create_invoice_target_progress_events really inserts.

The unit lifecycle tests mock insert_progress_event, so they prove the payload
identity but not that the hook persists an event before any Commission Entry
exists. This integration test keeps the real DB insert, the real plan/target
loading and the real credit calculation; only the invoice-side boundaries are
mocked. It runs in a rolled-back transaction.
"""

from types import SimpleNamespace
from unittest.mock import patch

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import target_progress as tp


class TestInvoiceHookInsertsProgressEvent(_BaseTestCase):
    def _first(self, doctype, **filters):
        # Deterministic choice, not a dedicated fixture: the test only needs a
        # valid reference for links, and a stable order keeps runs reproducible
        # on a populated site. A site without the records skips explicitly.
        names = frappe.get_all(
            doctype,
            filters=filters or None,
            limit=1,
            pluck="name",
            order_by="name asc",
        )
        if not names:
            self.skipTest(
                "No {0} available on this site for the hook test.".format(doctype)
            )
        return names[0]

    def setUp(self):
        super().setUp()
        self.company = self._first("Company")
        self.currency = frappe.get_cached_value(
            "Company", self.company, "default_currency"
        )
        self.sales_person = self._first("Sales Person")
        self.item = self._first("Item")
        self.invoice = self._first("Sales Invoice", docstatus=1)
        self.plan = frappe.get_doc(
            {
                "doctype": "Commission Plan",
                "plan_name": "_Test Hook Plan " + frappe.generate_hash(length=6),
                "company": self.company,
                "enabled": 1,
                "applies_to": "All",
                "earning_event": "On Payment",
                "targets": [
                    {
                        "beneficiary_type": "Sales Person",
                        "sales_person": self.sales_person,
                        "target_metric": "Net Sales",
                        "target_value": 1000,
                        "target_currency": self.currency,
                        "period_type": "Monthly",
                        "target_credit_method": "Full Value",
                        "target_qualification_basis": "Matched Commission Component",
                    }
                ],
            }
        ).insert(ignore_permissions=True)

    def _doc(self):
        return frappe._dict(
            doctype="Sales Invoice",
            name=self.invoice,
            docstatus=1,
            company=self.company,
            currency=self.currency,
            posting_date=frappe.utils.nowdate(),
            items=[
                SimpleNamespace(
                    name="ROW-HOOK", item_code=self.item, item_group=None,
                    grant_commission=1, qty=1, rate=100, net_amount=100, uom="Nos",
                )
            ],
        )

    def _run_hook(self, capture=None):
        real_insert = tp.insert_progress_event

        def _insert(payload):
            if capture is not None:
                capture.append(
                    tp._immutable_payload_for_compare(frappe._dict(payload))
                )
                return frappe._dict(payload)
            return real_insert(payload)

        with patch.object(tp, "_load_v7_item_snapshot", return_value=None), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name=self.plan.name)]), \
             patch.object(tp, "_resolve_source_attribution", return_value={"sales_person_allocations": {self.sales_person: 100}, "partner_info": None}), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch.object(tp, "insert_progress_event", side_effect=_insert), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_eligible_commission_rule", return_value=SimpleNamespace(name="R-HOOK")):
            tp.create_invoice_target_progress_events(self._doc())

    def test_hook_inserts_event_once_before_any_commission_entry(self):
        filters = {"source_document": self.invoice, "commission_plan": self.plan.name}
        entries_before = frappe.db.count("Commission Entry", {"source_name": self.invoice})
        self._run_hook()
        event_name = frappe.get_all(
            "Commission Target Progress Event", filters=filters, pluck="name"
        )[0]
        stored = tp._immutable_payload_for_compare(
            frappe.get_doc("Commission Target Progress Event", event_name)
        )
        replay = []
        self._run_hook(capture=replay)
        # A replay must rebuild the exact same immutable payload.
        diffs = {
            key: {"stored": stored.get(key), "replay": replay[0].get(key)}
            for key in replay[0]
            if key in stored and stored.get(key) != replay[0].get(key)
        }
        self.assertEqual(diffs, {})
        # Replaying the hook is idempotent, not a duplicate credit.
        self._run_hook()
        self.assertEqual(frappe.db.count("Commission Target Progress Event", filters), 1)
        # On Payment: the target event exists although no Commission Entry was created.
        self.assertEqual(
            frappe.db.count("Commission Entry", {"source_name": self.invoice}),
            entries_before,
        )

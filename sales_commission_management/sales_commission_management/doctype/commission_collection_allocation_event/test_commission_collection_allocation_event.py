# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestCommissionCollectionAllocationEvent(_BaseTestCase):
    def _payload(self, **overrides):
        payload = {
            "doctype": "Commission Collection Allocation Event",
            "event_key": overrides.pop("event_key", "alloc-" + frappe.generate_hash(length=12)),
            "allocation_operation_id": "op-" + frappe.generate_hash(length=12),
            "operation_type": "Submit",
            "posting_date": "2026-01-01",
            "company": "_Test Company",
            "reference_doctype": "Sales Invoice",
            "reference_name": "SINV-TEST",
            "invoice_currency": "USD",
            "company_currency": "USD",
            "invoice_total_snapshot": 100,
            "payment_entry": "PE-TEST",
            "payment_reference": "PER-TEST",
            "party_account_currency": "USD",
            "previous_allocated_amount": 0,
            "new_allocated_amount": 50,
            "allocation_delta": 50,
            "invoice_currency_allocation_delta": 50,
            "company_currency_allocation_delta": 50,
            "source_exchange_rate": 1,
            "previous_collection_ratio": 0,
            "new_collection_ratio": 0.5,
            "collection_ratio_delta": 0.5,
        }
        payload.update(overrides)
        return payload

    def test_insert_and_immutable(self):
        doc = frappe.get_doc(self._payload())
        doc.flags.ignore_links = True
        doc.insert(ignore_permissions=True)
        doc.reload()
        doc.allocation_delta = 60
        with self.assertRaises(frappe.ValidationError):
            doc.save(ignore_permissions=True)

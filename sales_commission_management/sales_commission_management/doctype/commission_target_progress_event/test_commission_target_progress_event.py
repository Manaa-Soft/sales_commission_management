# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestCommissionTargetProgressEvent(_BaseTestCase):
    def _payload(self, **overrides):
        payload = {
            "doctype": "Commission Target Progress Event",
            "event_key": overrides.pop("event_key", "evt-" + frappe.generate_hash(length=12)),
            "source_event_key": "src-" + frappe.generate_hash(length=12),
            "event_type": "Invoice Credit",
            "calculation_status": "Complete",
            "posting_date": "2026-01-01",
            "company": "_Test Company",
            "commission_plan": "PLAN-TEST",
            "commission_target_row_id": "row-test",
            "beneficiary_type": "Sales Person",
            "sales_person": "SP-TEST",
            "source_doctype": "Sales Invoice",
            "source_document": "SINV-TEST",
            "source_row": "row-1",
            "target_metric": "Net Sales",
            "source_currency": "USD",
            "source_amount": 100,
            "company_currency": "USD",
            "company_currency_amount": 100,
            "target_currency": "USD",
            "credited_amount": 100,
            "target_credit_method": "Full Value",
            "beneficiary_allocation_pct": 100,
            "target_value_snapshot": 1000,
            "target_period_type": "Yearly",
            "target_scope_type": "All Items",
            "target_config_hash": "hash",
        }
        payload.update(overrides)
        return payload

    def test_insert_and_immutable(self):
        doc = frappe.get_doc(self._payload())
        doc.flags.ignore_links = True
        doc.insert(ignore_permissions=True)
        doc.reload()
        doc.credited_amount = 200
        with self.assertRaises(frappe.ValidationError):
            doc.save(ignore_permissions=True)

    def test_delete_blocked(self):
        doc = frappe.get_doc(self._payload())
        doc.flags.ignore_links = True
        doc.insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            doc.delete(ignore_permissions=True)

import json
from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.target_progress import (
    _iter_invoice_target_events,
)
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    audit_ambiguous_attribution_snapshots,
)


class TestAttributionConsistency(IntegrationTestCase):
    def test_iter_invoice_target_events_raises_on_ambiguous_unresolved(self):
        doc = MagicMock()
        doc.name = "SINV-1"
        doc.get.return_value = []
        plan = MagicMock()
        plan.name = "PLAN-1"
        targets = [{"name": "T1"}]

        with patch(
            "sales_commission_management.sales_commission_management.target_progress._resolve_active_plans_for_doc",
            return_value=[{"name": "PLAN-1"}],
        ), patch(
            "sales_commission_management.sales_commission_management.target_progress._load_plan_targets",
            return_value=(plan, targets),
        ), patch(
            "sales_commission_management.sales_commission_management.target_progress._resolve_source_attribution",
            return_value={"sales_person_allocations": {}, "partner_info": None, "source": "ambiguous_unresolved", "_ambiguous_legacy": True},
        ), patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.throw",
            side_effect=Exception("ambiguous"),
        ):
            with self.assertRaises(Exception):
                _iter_invoice_target_events(doc)

    def test_audit_detects_invalid_contributor_source_without_marker(self):
        docs = [{"name": "SINV-2", "commission_attribution_snapshot": '{"contributor_source": "Bogus", "plan": "P1"}'}]
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.has_column",
            return_value=True,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            return_value=docs,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.parse_json",
            side_effect=lambda raw: json.loads(raw),
        ):
            rows = audit_ambiguous_attribution_snapshots()
        self.assertTrue(any(r.get("source_document") == "SINV-2" for r in rows))
        self.assertTrue(any(r.get("review_status") == "Unresolved" for r in rows))
        self.assertTrue(any(r.get("original_source") == "Bogus" for r in rows))

    def test_audit_includes_unreadable_snapshot(self):
        docs = [{"name": "SINV-3", "commission_attribution_snapshot": "not json"}]
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.has_column",
            return_value=True,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            return_value=docs,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.parse_json",
            side_effect=ValueError("bad"),
        ):
            rows = audit_ambiguous_attribution_snapshots()
        self.assertTrue(any(r.get("source_document") == "SINV-3" and r.get("review_status") == "Unreadable" for r in rows))

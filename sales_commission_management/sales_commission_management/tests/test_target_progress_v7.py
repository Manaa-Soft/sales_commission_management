import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import target_progress as tp


def _doc():
    item = SimpleNamespace(name="ROW-1", item_code="01111", qty=1, net_amount=1000)
    # frappe._dict mirrors a Frappe Document's .get() access used by the code.
    return frappe._dict(
        doctype="Sales Invoice", name="SI-1", company="C1",
        posting_date="2026-12-14", items=[item], sales_team=[],
    )


def _snapshot(components):
    return {
        "schema_version": 7,
        "invoice": {"doctype": "Sales Invoice", "name": "SI-1", "sales_partner": "PARTNER-1"},
        "items": {
            "ROW-1": {
                "item_code": "01111",
                "resolution_status": "Resolved",
                "components": components,
                "cost_snapshot": None,
            }
        },
    }


def _component(plan, group, btype="Sales Person"):
    return {
        "attribution_id": f"ATTR-{plan}-{group}",
        "plan": plan,
        "plan_version": f"CPV-{plan}",
        "plan_version_hash": "h",
        "rule": "R-1",
        "stack_group": group,
        "earning_event": "On Payment",
        "beneficiary_type": btype,
        "contributors": [{"sales_person": "SP-1", "allocated_percentage": 100}],
    }


class TestV7TargetEvents(unittest.TestCase):
    def _run(self, snapshot, targets):
        doc = _doc()
        plan = SimpleNamespace(name="CP-A")

        def fake_payload(doc, item, target, plan_name, pct, matched, **kw):
            return {
                "commission_plan": plan_name,
                "target": target.get("name"),
                "beneficiary_type": target.get("beneficiary_type"),
            }

        with patch.object(tp, "_load_v7_item_snapshot", return_value=snapshot), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, targets)), \
             patch.object(tp, "_item_matches_scope", return_value=True), \
             patch.object(tp, "_build_invoice_event_payload", side_effect=fake_payload), \
             patch.object(tp, "_beneficiary_allocation_for_target", return_value=(100, [{"sales_person": "SP-1"}])):
            return tp._iter_invoice_target_events(doc)

    def test_each_component_gets_its_own_target_events(self):
        targets = [{"name": "T-1", "target_metric": "Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1"}]
        events = self._run(
            _snapshot([_component("CP-A", "BASE"), _component("CP-B", "BASE")]), targets
        )
        self.assertEqual(len(events), 2)
        self.assertEqual(
            {e["attribution_id"] for e in events}, {"ATTR-CP-A-BASE", "ATTR-CP-B-BASE"}
        )
        self.assertEqual({e["plan_version"] for e in events}, {"CPV-CP-A", "CPV-CP-B"})

    def test_no_match_row_is_skipped(self):
        snap = _snapshot([])
        snap["items"]["ROW-1"]["resolution_status"] = "NO_MATCH"
        events = self._run(
            snap,
            [{"name": "T-1", "target_metric": "Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1"}],
        )
        self.assertEqual(events, [])

    def test_partner_target_booked_once_per_item(self):
        targets = [{"name": "T-P", "target_metric": "Net Sales", "beneficiary_type": "Sales Partner", "sales_partner": "PARTNER-1"}]
        components = [
            _component("CP-A", "BASE"),
            _component("CP-A", "EXTERNAL_PARTNER", btype="Sales Partner"),
        ]
        calls = []
        doc = _doc()
        plan = SimpleNamespace(name="CP-A")

        def alloc(target, sp_allocs, partner_info):
            calls.append(partner_info)
            if partner_info:
                return 100, [{"sales_partner": "PARTNER-1"}]
            return 0.0, []

        with patch.object(tp, "_load_v7_item_snapshot", return_value=_snapshot(components)), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, targets)), \
             patch.object(tp, "_item_matches_scope", return_value=True), \
             patch.object(tp, "_beneficiary_allocation_for_target", side_effect=alloc), \
             patch.object(tp, "_build_invoice_event_payload", return_value={"commission_plan": "CP-A", "target": "T-P"}):
            events = tp._iter_invoice_target_events(doc)
        self.assertEqual(len(events), 1)
        self.assertEqual(sum(1 for c in calls if c), 1)

    def test_collected_net_sales_target_skipped(self):
        targets = [{"name": "T-C", "target_metric": "Collected Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1"}]
        events = self._run(_snapshot([_component("CP-A", "BASE")]), targets)
        self.assertEqual(events, [])

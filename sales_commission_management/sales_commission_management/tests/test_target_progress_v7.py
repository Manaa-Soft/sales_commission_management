import json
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
    def _run(self, snapshot, targets, plans=None):
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        doc = _doc()
        plans = plans or [
            {"plan": SimpleNamespace(name="CP-A"), "version": "CPV-CP-A"}
        ]

        def fake_payload(doc, item, target, plan_name, pct, matched, **kw):
            return {
                "commission_plan": plan_name,
                "target": target.get("name"),
                "beneficiary_type": target.get("beneficiary_type"),
            }

        with patch.object(tp, "_load_v7_item_snapshot", return_value=snapshot), \
             patch.object(target_resolution, "resolve_applicable_plan_versions", return_value=plans), \
             patch.object(target_resolution, "load_frozen_targets", return_value=targets), \
             patch.object(tp, "_item_matches_scope", return_value=True), \
             patch.object(tp, "_build_invoice_event_payload", side_effect=fake_payload), \
             patch.object(tp, "_beneficiary_allocation_for_target", return_value=(100, [{"sales_person": "SP-1"}])):
            return tp._iter_invoice_target_events(doc)

    def test_each_applicable_plan_is_processed_once(self):
        targets = [{"name": "T-1", "target_metric": "Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1"}]
        events = self._run(
            _snapshot([_component("CP-A", "BASE"), _component("CP-B", "BASE")]),
            targets,
            plans=[
                {"plan": SimpleNamespace(name="CP-A"), "version": "CPV-CP-A"},
                {"plan": SimpleNamespace(name="CP-B"), "version": "CPV-CP-B"},
            ],
        )
        self.assertEqual(len(events), 2)
        self.assertEqual({e["commission_plan"] for e in events}, {"CP-A", "CP-B"})

    def test_kpi_target_credits_no_match_row(self):
        snap = _snapshot([])
        snap["items"]["ROW-1"]["resolution_status"] = "NO_MATCH"
        events = self._run(
            snap,
            [{"name": "T-K", "target_metric": "Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1", "target_qualification_basis": "Target Scope (KPI)"}],
        )
        self.assertEqual(len(events), 1)

    def test_matched_target_does_not_credit_no_match_row(self):
        snap = _snapshot([])
        snap["items"]["ROW-1"]["resolution_status"] = "NO_MATCH"
        events = self._run(
            snap,
            [{"name": "T-M", "target_metric": "Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1", "target_qualification_basis": "Matched Commission Component"}],
        )
        self.assertEqual(events, [])

    def test_matched_target_credits_frozen_same_plan_component(self):
        events = self._run(
            _snapshot([_component("CP-A", "BASE")]),
            [{"name": "T-M", "target_metric": "Net Sales", "beneficiary_type": "Sales Person", "sales_person": "SP-1", "target_qualification_basis": "Matched Commission Component"}],
        )
        self.assertEqual(len(events), 1)

    def test_partner_target_booked_once_per_item(self):
        targets = [{"name": "T-P", "target_metric": "Net Sales", "beneficiary_type": "Sales Partner", "sales_partner": "PARTNER-1"}]
        components = [
            _component("CP-A", "BASE"),
            _component("CP-A", "EXTERNAL_PARTNER", btype="Sales Partner"),
        ]
        calls = []

        def alloc(target, sp_allocs, partner_info):
            calls.append(partner_info)
            if partner_info:
                return 100, [{"sales_partner": "PARTNER-1"}]
            return 0.0, []

        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        doc = _doc()
        with patch.object(tp, "_load_v7_item_snapshot", return_value=_snapshot(components)), \
             patch.object(target_resolution, "resolve_applicable_plan_versions", return_value=[{"plan": SimpleNamespace(name="CP-A"), "version": "CPV-CP-A"}]), \
             patch.object(target_resolution, "load_frozen_targets", return_value=targets), \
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


class TestPerComponentCollectionAttribution(unittest.TestCase):
    def _doc(self):
        return frappe._dict(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14", items=[], sales_team=[])

    def _snapshot(self):
        return {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1", "sales_partner": "PARTNER-1"},
            "items": {
                "ROW-1": {
                    "resolution_status": "Resolved",
                    "components": [
                        {"attribution_id": "ATTR-A", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]},
                        {"attribution_id": "ATTR-B", "plan": "CP-B", "plan_version": "CPV-B", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-B", "allocated_percentage": 100}]},
                    ],
                }
            },
        }

    def test_active_plans_come_from_applicable_versions_not_components(self):
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()), \
             patch.object(target_resolution, "resolve_applicable_plan_versions", return_value=[
                 {"plan": SimpleNamespace(name="CP-A"), "version": "CPV-A"},
                 {"plan": SimpleNamespace(name="CP-B"), "version": "CPV-B"},
             ]):
            plans = tp._resolve_active_plans_for_doc(self._doc())
        self.assertEqual([p.get("name") for p in plans], ["CP-A", "CP-B"])

    def test_attribution_is_scoped_to_the_requested_plan(self):
        plan = SimpleNamespace(name="CP-A")
        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()):
            attribution = tp._resolve_source_attribution(self._doc(), plan=plan)
        self.assertEqual(set(attribution["sales_person_allocations"]), {"SP-A"})
        self.assertEqual(attribution["source"], "snapshot_v7")

    def test_partner_info_only_on_partner_owning_plan(self):
        snap = self._snapshot()
        snap["items"]["ROW-1"]["components"].append(
            {"attribution_id": "ATTR-P", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Partner", "contributors": []}
        )
        with patch.object(tp, "_load_v7_item_snapshot", return_value=snap):
            a = tp._resolve_source_attribution(self._doc(), plan=SimpleNamespace(name="CP-A"))
            b = tp._resolve_source_attribution(self._doc(), plan=SimpleNamespace(name="CP-B"))
        self.assertIsNotNone(a["partner_info"])
        self.assertIsNone(b["partner_info"])
        self.assertEqual(a["partner_info"]["allocated_percentage"], 100.0)
        self.assertEqual(a["partner_info"]["allocation_source"], "external_partner_pool")

    def _two_item_snapshot(self):
        return {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {
                "ROW-1": {"resolution_status": "Resolved", "components": [
                    {"attribution_id": "ATTR-A", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]},
                ]},
                "ROW-2": {"resolution_status": "Resolved", "components": [
                    {"attribution_id": "ATTR-B", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]},
                    {"attribution_id": "ATTR-C", "plan": "CP-B", "plan_version": "CPV-B", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-B", "allocated_percentage": 100}]},
                ]},
            },
        }

    def test_same_plan_two_items_keep_each_item_component_id(self):
        plan = SimpleNamespace(name="CP-A")
        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._two_item_snapshot()):
            a = tp._resolve_source_attribution(self._doc(), plan=plan, item=SimpleNamespace(name="ROW-1"))
            b = tp._resolve_source_attribution(self._doc(), plan=plan, item=SimpleNamespace(name="ROW-2"))
        self.assertEqual(a["attribution_id"], "ATTR-A")
        self.assertEqual(b["attribution_id"], "ATTR-B")

    def test_two_items_different_plans(self):
        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._two_item_snapshot()):
            a = tp._resolve_source_attribution(self._doc(), plan=SimpleNamespace(name="CP-A"), item=SimpleNamespace(name="ROW-2"))
            b = tp._resolve_source_attribution(self._doc(), plan=SimpleNamespace(name="CP-B"), item=SimpleNamespace(name="ROW-2"))
        self.assertEqual(a["attribution_id"], "ATTR-B")
        self.assertEqual(b["attribution_id"], "ATTR-C")
        self.assertEqual(set(a["sales_person_allocations"]), {"SP-A"})
        self.assertEqual(set(b["sales_person_allocations"]), {"SP-B"})

    def test_same_item_same_plan_two_groups_uses_deterministic_primary(self):
        snap = {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {"ROW-1": {"resolution_status": "Resolved", "components": [
                {"attribution_id": "ATTR-SPEC", "plan": "CP-A", "plan_version": "CPV-A", "stack_group": "SPECIALIST", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]},
                {"attribution_id": "ATTR-BASE", "plan": "CP-A", "plan_version": "CPV-A", "stack_group": "BASE", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]},
            ]}},
        }
        with patch.object(tp, "_load_v7_item_snapshot", return_value=snap):
            res = tp._resolve_source_attribution(self._doc(), plan=SimpleNamespace(name="CP-A"), item=SimpleNamespace(name="ROW-1"))
        self.assertEqual(res["attribution_id"], "ATTR-BASE")
        self.assertEqual(res["component_ids"], ["ATTR-BASE", "ATTR-SPEC"])

    def test_legacy_attribution_unchanged_without_plan(self):
        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()):
            attribution = tp._resolve_source_attribution(self._doc())
        self.assertEqual(set(attribution["sales_person_allocations"]), {"SP-A", "SP-B"})
        # Presence-only when no partner component exists: no invented share.
        self.assertIsNone(attribution["partner_info"]["allocated_percentage"])


class TestPartnerAllocationFromComponent(unittest.TestCase):
    def test_partner_component_freezes_full_pool_allocation(self):
        component = {"attribution_id": "ATTR-P", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Partner", "contributors": []}
        snapshot = {"schema_version": 7, "invoice": {"doctype": "Sales Invoice", "name": "SI-1", "sales_partner": "PARTNER-1"}, "items": {}}
        attribution = tp._attribution_from_v7_component(component, snapshot, include_partner=True)
        self.assertEqual(attribution["partner_info"]["allocated_percentage"], 100.0)
        self.assertEqual(attribution["partner_info"]["allocation_source"], "external_partner_pool")

    def test_internal_component_keeps_presence_only(self):
        component = {"attribution_id": "ATTR-A", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]}
        snapshot = {"schema_version": 7, "invoice": {"doctype": "Sales Invoice", "name": "SI-1", "sales_partner": "PARTNER-1"}, "items": {}}
        attribution = tp._attribution_from_v7_component(component, snapshot, include_partner=True)
        self.assertIsNone(attribution["partner_info"]["allocated_percentage"])


class TestPartnerFallbackDoesNotCrossItems(unittest.TestCase):
    def _doc(self):
        return frappe._dict(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14", items=[], sales_team=[])

    def _snapshot(self):
        return {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1", "sales_partner": "PARTNER-1"},
            "items": {
                "ROW-1": {"resolution_status": "Resolved", "components": [
                    {"attribution_id": "ATTR-A", "plan": "CP-A", "plan_version": "CPV-A", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-A", "allocated_percentage": 100}]},
                ]},
                "ROW-2": {"resolution_status": "Resolved", "components": [
                    {"attribution_id": "ATTR-C", "plan": "CP-B", "plan_version": "CPV-B", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-B", "allocated_percentage": 100}]},
                ]},
            },
        }

    def test_item_without_plan_component_gets_no_partner_fallback(self):
        plan = SimpleNamespace(name="CP-A")
        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()):
            row2 = tp._resolve_source_attribution(self._doc(), plan=plan, item=SimpleNamespace(name="ROW-2"))
        self.assertIsNone(row2["partner_info"])

    def test_item_with_plan_component_keeps_partner_fallback(self):
        plan = SimpleNamespace(name="CP-A")
        with patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()):
            row1 = tp._resolve_source_attribution(self._doc(), plan=plan, item=SimpleNamespace(name="ROW-1"))
        self.assertIsNotNone(row1["partner_info"])
        self.assertEqual(row1["partner_info"]["sales_partner"], "PARTNER-1")

    def test_collection_generation_does_not_credit_unattributed_item(self):
        invoice = frappe._dict(
            doctype="Sales Invoice", name="SI-1", docstatus=1, company="C1", posting_date="2026-12-14",
            items=[
                SimpleNamespace(name="ROW-1", item_code="01111", uom="Nos"),
                SimpleNamespace(name="ROW-2", item_code="S-C-1", uom="Nos"),
            ],
        )
        ev = frappe._dict(
            name="EV-1", reference_doctype="Sales Invoice", reference_name="SI-1",
            collection_ratio_delta=0.5, new_collection_ratio=0.5,
            posting_date="2026-12-14", event_key="EK", payment_entry="PE-1", payment_reference="PER-1",
        )
        target = frappe._dict(
            name="T-1", target_metric="Collected Net Sales", beneficiary_type="Sales Partner",
            sales_partner="PARTNER-1", target_credit_method="Full Value",
        )
        plan = SimpleNamespace(name="CP-A")
        captured = []

        def fake_payload(**kwargs):
            captured.append(kwargs["item"].name)
            return {"event_key": "K-" + kwargs["item"].name}

        with patch.object(tp, "_load_allocation_event", return_value=ev), \
             patch.object(tp.frappe, "get_doc", return_value=invoice), \
             patch.object(tp.frappe.db, "exists", return_value=True), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name="CP-A")]), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, [target])), \
             patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()), \
             patch.object(tp, "_item_matches_scope", return_value=True), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch.object(tp, "_build_collection_progress_payload", side_effect=fake_payload), \
             patch.object(tp, "insert_progress_event", side_effect=lambda p: p):
            tp.create_collection_target_progress_events_from_allocation("EV-1")
        self.assertEqual(captured, ["ROW-1"])

    def test_component_list_reaches_collection_payload_builder(self):
        invoice = frappe._dict(
            doctype="Sales Invoice", name="SI-1", docstatus=1, company="C1", posting_date="2026-12-14",
            items=[SimpleNamespace(name="ROW-1", item_code="01111", uom="Nos")],
        )
        ev = frappe._dict(
            name="EV-1", reference_doctype="Sales Invoice", reference_name="SI-1",
            collection_ratio_delta=0.5, new_collection_ratio=0.5,
            posting_date="2026-12-14", event_key="EK",
        )
        target = frappe._dict(
            name="T-1", target_metric="Collected Net Sales", beneficiary_type="Sales Partner",
            sales_partner="PARTNER-1", target_credit_method="Full Value",
        )
        plan = SimpleNamespace(name="CP-A")
        captured = {}

        def fake_payload(**kwargs):
            captured.update(kwargs)
            return {"event_key": "K"}

        with patch.object(tp, "_load_allocation_event", return_value=ev), \
             patch.object(tp.frappe, "get_doc", return_value=invoice), \
             patch.object(tp.frappe.db, "exists", return_value=True), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name="CP-A")]), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, [target])), \
             patch.object(tp, "_load_v7_item_snapshot", return_value=self._snapshot()), \
             patch.object(tp, "_item_matches_scope", return_value=True), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch.object(tp, "_build_collection_progress_payload", side_effect=fake_payload), \
             patch.object(tp, "insert_progress_event", side_effect=lambda p: p):
            tp.create_collection_target_progress_events_from_allocation("EV-1")
        self.assertEqual(captured.get("component_ids"), ["ATTR-A"])


class TestCollectionPayloadComponentAudit(unittest.TestCase):
    def test_calculation_snapshot_serializes_component_ids(self):
        payload = tp._build_collection_progress_payload(
            invoice=frappe._dict(
                doctype="Sales Invoice", name="SI-1", company="Manaa-soft",
                posting_date="2026-12-14", currency="YER",
            ),
            item=SimpleNamespace(
                name="ROW-1", item_code="01111", uom="Nos", stock_uom="Nos",
                qty=1, rate=1000, net_amount=1000,
            ),
            target=frappe._dict(
                name="T-1", target_metric="Collected Net Sales",
                beneficiary_type="Sales Person", sales_person="SP-1",
                target_credit_method="Full Value", target_currency="YER", target_uom="Nos",
            ),
            plan_name="CP-A",
            allocation_pct=100,
            matched_sources=[{"sales_person": "SP-1"}],
            allocation_event=frappe._dict(name="EV-1", event_key="EK", posting_date="2026-12-14"),
            ratio_delta=0.5,
            plan_version="CPV-A",
            attribution_id="ATTR-BASE",
            component_ids=["ATTR-BASE", "ATTR-SPECIALIST"],
        )
        snapshot = json.loads(payload["calculation_snapshot"])
        self.assertEqual(snapshot["component_ids"], ["ATTR-BASE", "ATTR-SPECIALIST"])
        self.assertEqual(payload["attribution_id"], "ATTR-BASE")


class TestQualificationBasis(unittest.TestCase):
    def _base(self):
        return frappe._dict(
            beneficiary_type="Sales Person", sales_person="SP-1",
            target_metric="Net Sales", target_value=100,
            target_currency="YER", period_type="Monthly",
        )

    def test_kpi_and_empty_basis_keep_legacy_hash(self):
        h_empty = tp._target_config_hash(self._base())
        h_kpi = tp._target_config_hash(
            frappe._dict(dict(self._base(), target_qualification_basis="Target Scope (KPI)"))
        )
        h_matched = tp._target_config_hash(
            frappe._dict(dict(self._base(), target_qualification_basis="Matched Commission Component"))
        )
        self.assertEqual(h_empty, h_kpi)
        self.assertNotEqual(h_empty, h_matched)

    def test_basis_defaults_and_rejects_invalid(self):
        from sales_commission_management.sales_commission_management.doctype.commission_target.commission_target import (
            CommissionTarget,
        )

        doc = CommissionTarget.__new__(CommissionTarget)
        doc.target_qualification_basis = None
        doc._validate_qualification_basis()
        self.assertEqual(doc.target_qualification_basis, "Target Scope (KPI)")
        doc.target_qualification_basis = "Bogus"
        with self.assertRaises(frappe.ValidationError):
            doc._validate_qualification_basis()

    def test_matched_basis_requires_rule_in_legacy_path(self):
        doc = frappe._dict(
            doctype="Sales Invoice", name="SI-1",
            items=[SimpleNamespace(name="ROW-1", item_code="ITEM-A", item_group=None)],
        )
        plan = frappe._dict(name="CP-A")
        targets = [
            frappe._dict(name="T-KPI", target_qualification_basis="Target Scope (KPI)"),
            frappe._dict(name="T-MATCH", target_qualification_basis="Matched Commission Component"),
        ]
        captured = []
        with patch.object(tp, "_load_v7_item_snapshot", return_value=None), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, targets)), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name="CP-A")]), \
             patch.object(tp, "_resolve_source_attribution", return_value={"sales_person_allocations": {}, "partner_info": None}), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_eligible_commission_rule", return_value=None), \
             patch.object(tp, "_collect_target_events_for_attribution", side_effect=lambda *a, **k: captured.append([t.name for t in a[3]]) or []):
            tp._iter_invoice_target_events(doc)
        self.assertEqual(captured, [["T-KPI"]])


class TestMatchedBasisEligibility(unittest.TestCase):
    def _run(self, eligible_rule):
        doc = frappe._dict(
            doctype="Sales Invoice", name="SI-1",
            items=[SimpleNamespace(name="ROW-1", item_code="ITEM-A", item_group=None)],
        )
        plan = frappe._dict(name="CP-A")
        targets = [
            frappe._dict(name="T-KPI", target_qualification_basis="Target Scope (KPI)"),
            frappe._dict(name="T-MATCH", target_qualification_basis="Matched Commission Component"),
        ]
        captured = []
        with patch.object(tp, "_load_v7_item_snapshot", return_value=None), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, targets)), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name="CP-A")]), \
             patch.object(tp, "_resolve_source_attribution", return_value={"sales_person_allocations": {}, "partner_info": None}), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_eligible_commission_rule", return_value=eligible_rule), \
             patch.object(tp, "_collect_target_events_for_attribution", side_effect=lambda *a, **k: captured.append([t.name for t in a[3]]) or []):
            tp._iter_invoice_target_events(doc)
        return captured

    def test_matching_rule_permits_matched_credit(self):
        self.assertEqual(self._run(SimpleNamespace(name="R-1")), [["T-KPI", "T-MATCH"]])

    def test_ineligible_item_blocks_matched_credit(self):
        self.assertEqual(self._run(None), [["T-KPI"]])


class TestBlankBasisUnrelatedSave(unittest.TestCase):
    def _fake(self, basis):
        from sales_commission_management.sales_commission_management.doctype.commission_target.commission_target import (
            CommissionTarget,
        )

        fields = {
            "beneficiary_type": "Sales Person", "sales_person": "SP-1", "sales_partner": "",
            "target_metric": "Net Sales", "period_type": "Monthly", "fiscal_year": "2026",
            "item_group": "", "item_code": "", "target_value": 100.0,
            "target_currency": "YER", "target_uom": "", "target_credit_method": "Full Value",
            "monthly_distribution": "", "target_qualification_basis": basis,
        }
        old = frappe._dict(fields)
        old["target_qualification_basis"] = ""
        new = frappe._dict(fields)
        new["name"] = "CT-1"
        new["parent"] = "CP-1"
        new["is_new"] = lambda: False
        new["get_doc_before_save"] = lambda: old
        return CommissionTarget, new

    def test_blank_historical_basis_does_not_block_unrelated_save(self):
        from unittest.mock import patch

        Target, fake = self._fake("Target Scope (KPI)")
        with patch("frappe.db.exists", return_value=True):
            Target._validate_immutable_after_progress_events(fake)

    def test_changing_basis_to_matched_still_blocks(self):
        from unittest.mock import patch

        Target, fake = self._fake("Matched Commission Component")
        with patch("frappe.db.exists", return_value=True):
            with self.assertRaises(frappe.ValidationError):
                Target._validate_immutable_after_progress_events(fake)


class TestMatchedBasisWithRealRule(unittest.TestCase):
    def test_matched_target_credits_before_any_commission_entry(self):
        import frappe

        doc = frappe._dict(
            doctype="Sales Invoice",
            name="SI-REAL",
            items=[
                SimpleNamespace(
                    name="ROW-1", item_code="ITEM-A", item_group=None,
                    grant_commission=1, rate=100, net_amount=100,
                )
            ],
        )
        # Real rule: no _match_rule / resolver mock. No Commission Entry exists.
        plan = SimpleNamespace(
            name="CP-A",
            rules=[SimpleNamespace(name="R-1", enabled=1, match_type="All Items", priority=0)],
        )
        targets = [frappe._dict(name="T-MATCH", target_qualification_basis="Matched Commission Component")]
        captured = []
        with patch.object(tp, "_load_v7_item_snapshot", return_value=None), \
             patch.object(tp, "_load_plan_targets", return_value=(plan, targets)), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name="CP-A")]), \
             patch.object(tp, "_resolve_source_attribution", return_value={"sales_person_allocations": {}, "partner_info": None}), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch.object(tp, "_collect_target_events_for_attribution", side_effect=lambda *a, **k: captured.append([t.name for t in a[3]]) or []):
            tp._iter_invoice_target_events(doc)
        self.assertEqual(captured, [["T-MATCH"]])
        self.assertEqual(frappe.db.count("Commission Entry", {"source_name": "SI-REAL"}), 0)


class TestMatchedQualificationLifecycle(unittest.TestCase):
    """One Matched-basis target across the lifecycle: credit, replay, return.

    The real All Items rule, the real payload builder and the real credit
    calculation run; only the plan/attribution/persistence boundaries are
    patched. This continues the positive real-rule test: the qualified credit
    must be stable across retries, and a linked return must reverse the same
    target evidence instead of re-qualifying a new credit.
    """

    def _target(self):
        return frappe._dict(
            name="T-MATCH",
            beneficiary_type="Sales Person",
            sales_person="SP-1",
            target_metric="Net Sales",
            target_value=1000,
            target_currency="YER",
            period_type="Monthly",
            target_credit_method="Full Value",
            target_qualification_basis="Matched Commission Component",
        )

    def _plan(self):
        return SimpleNamespace(
            name="CP-A",
            rules=[SimpleNamespace(name="R-1", enabled=1, match_type="All Items", priority=0)],
        )

    def _invoice(self):
        return frappe._dict(
            doctype="Sales Invoice",
            name="SI-LIFE",
            docstatus=1,
            company="Manaa-soft",
            currency="YER",
            posting_date="2026-12-15",
            items=[
                SimpleNamespace(
                    name="ROW-1", item_code="ITEM-A", item_group=None,
                    grant_commission=1, rate=100, net_amount=100, qty=1, uom="Nos",
                )
            ],
        )

    def _return(self):
        return frappe._dict(
            doctype="Sales Invoice",
            name="SI-RET",
            docstatus=1,
            is_return=1,
            return_against="SI-LIFE",
            company="Manaa-soft",
            currency="YER",
            posting_date="2026-12-15",
            items=[
                SimpleNamespace(
                    name="ROW-RET", item_code="ITEM-A", item_group=None,
                    grant_commission=1, rate=-100, net_amount=-100, qty=-1,
                    uom="Nos", sales_invoice_item="ROW-1",
                )
            ],
        )

    def _run_credit(self, captured):
        with patch.object(tp, "_load_v7_item_snapshot", return_value=None), \
             patch.object(tp, "_load_plan_targets", return_value=(self._plan(), [self._target()])), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name="CP-A")]), \
             patch.object(tp, "_resolve_source_attribution", return_value={"sales_person_allocations": {"SP-1": 100}, "partner_info": None}), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch.object(tp, "_company_currency", return_value="YER"), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_eligible_commission_rule", return_value=SimpleNamespace(name="R-1")), \
             patch.object(tp, "insert_progress_event", side_effect=lambda p: captured.append(p) or p):
            tp.create_invoice_target_progress_events(self._invoice())

    def test_credit_is_qualified_and_replay_keeps_the_event_key(self):
        captured = []
        self._run_credit(captured)
        self._run_credit(captured)
        self.assertEqual(len(captured), 2)
        credit = captured[0]
        self.assertEqual(credit["credited_amount"], 100.0)
        self.assertEqual(credit["company_currency_amount"], 100.0)
        self.assertEqual(credit["is_reversal"], 0)
        self.assertEqual(credit["event_type"], "Invoice Credit")
        # Date fields must be persisted-shape (date), or a replay conflicts.
        self.assertEqual(credit["exchange_rate_date"], tp.getdate("2026-12-15"))
        self.assertEqual(
            credit["target_config_hash"], tp._target_config_hash(self._target())
        )
        # Retry-safe: the deterministic event key is the idempotency identity.
        self.assertEqual(captured[1]["event_key"], credit["event_key"])

    def test_return_reverses_the_same_matched_credit(self):
        target = self._target()
        original_event = frappe._dict(
            name="EV-ORIG",
            event_key="EK-ORIG",
            commission_plan="CP-A",
            commission_target_row_id="T-MATCH",
            beneficiary_type="Sales Person",
            sales_person="SP-1",
            sales_partner=None,
            beneficiary_allocation_pct=100,
            target_credit_method="Full Value",
            target_metric="Net Sales",
            attribution_snapshot=json.dumps(
                [{"sales_person": "SP-1", "allocated_percentage": 100}]
            ),
            target_config_hash=tp._target_config_hash(target),
        )
        original_doc = frappe._dict(
            doctype="Sales Invoice", name="SI-LIFE",
            items=[SimpleNamespace(name="ROW-1", item_code="ITEM-A", item_group=None)],
        )

        def fake_get_all(doctype, filters=None, **kwargs):
            if (filters or {}).get("event_type") == "Correction":
                return []
            return [dict(original_event)]

        captured = []
        with patch.object(tp.frappe, "get_doc", return_value=original_doc), \
             patch.object(tp.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(tp, "_load_plan_targets", return_value=(self._plan(), [target])), \
             patch.object(tp, "_company_currency", return_value="YER"), \
             patch.object(tp, "insert_progress_event", side_effect=lambda p: captured.append(p) or p):
            tp.create_invoice_target_progress_events(self._return())

        self.assertEqual(len(captured), 1)
        reversal = captured[0]
        self.assertEqual(reversal["event_type"], "Return Reversal")
        self.assertEqual(reversal["is_reversal"], 1)
        self.assertEqual(reversal["reverses_event"], "EV-ORIG")
        self.assertEqual(reversal["credited_amount"], -100.0)
        self.assertEqual(
            reversal["target_config_hash"], tp._target_config_hash(target)
        )
        self.assertNotEqual(reversal["event_key"], "EK-ORIG")


class TestTargetProgressImports(unittest.TestCase):
    def test_item_group_ancestors_is_reexported(self):
        from sales_commission_management.sales_commission_management import (
            target_performance,
            target_progress,
        )
        from sales_commission_management.sales_commission_management.cost_evidence import (
            _item_group_ancestors as cost_item_group_ancestors,
        )

        self.assertTrue(callable(target_performance._item_group_ancestors))
        self.assertIs(
            target_progress._item_group_ancestors,
            target_performance._item_group_ancestors,
        )
        self.assertIs(
            target_performance._item_group_ancestors,
            cost_item_group_ancestors,
        )

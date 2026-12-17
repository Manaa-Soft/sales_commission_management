"""Partner allocation preservation in target progress.

The invariant: target-progress evidence preserves the partner allocation
frozen for the invoice item and attribution component. Invoice-level partner
presence is never a substitute for an allocated share, and the Sales Partner
commission rate is never an allocation percentage.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import (
    target_progress as tp,
)


def _item(name="ROW-1"):
    return SimpleNamespace(
        name=name, item_code="01111", qty=1, net_amount=1000.0, uom="Nos", stock_uom="Nos"
    )


def _doc(items=None):
    return frappe._dict(
        doctype="Sales Invoice",
        name="SI-1",
        company="C1",
        posting_date="2026-12-14",
        items=items or [_item()],
        sales_team=[],
    )


def _contributor(person=None, partner=None, pct=100.0):
    if person:
        return {
            "sales_person": person,
            "allocated_percentage": pct,
            "contributor_type": "Sales Person",
        }
    return {
        "sales_partner": partner,
        "allocated_percentage": pct,
        "contributor_type": "Sales Partner",
    }


def _component(
    plan="CP-A",
    group="BASE",
    contributors=None,
    btype="Sales Person",
    attr=None,
    version="CPV-A",
    partner=None,
    partner_rate=None,
):
    return {
        "attribution_id": attr or f"ATTR-{plan}-{group}",
        "plan": plan,
        "plan_version": version,
        "plan_version_hash": "h",
        "rule": "R-1",
        "stack_group": group,
        "earning_event": "On Invoice Submit",
        "beneficiary_type": btype,
        "contributors": contributors
        if contributors is not None
        else [_contributor(person="SP-1")],
        "partner": partner,
        "partner_rate": partner_rate,
    }


def _snapshot(components, partner="PARTNER-1", items=None):
    return {
        "schema_version": 7,
        "invoice": {
            "doctype": "Sales Invoice",
            "name": "SI-1",
            "sales_partner": partner,
            "sales_team": [],
        },
        "items": items
        or {
            "ROW-1": {"resolution_status": "Resolved", "components": components}
        },
    }


class TestPartnerAllocationResolution(unittest.TestCase):
    def _resolve(self, snapshot, item=None):
        with patch.object(tp, "_load_v7_item_snapshot", return_value=snapshot):
            return tp._resolve_source_attribution(
                _doc(), plan=SimpleNamespace(name="CP-A"), item=item or _item()
            )

    def test_frozen_partner_contributor_allocation(self):
        attribution = self._resolve(
            _snapshot(
                [
                    _component(
                        contributors=[
                            _contributor(person="SP-1", pct=60),
                            _contributor(partner="PARTNER-1", pct=40),
                        ]
                    )
                ]
            )
        )
        self.assertEqual(attribution["partner_info"]["allocated_percentage"], 40.0)
        self.assertIn(
            "frozen_partner_contributor",
            attribution["partner_info"]["allocation_source"],
        )

    def test_partner_presence_without_allocation(self):
        attribution = self._resolve(_snapshot([_component()]))
        self.assertIsNone(attribution["partner_info"]["allocated_percentage"])
        self.assertEqual(
            attribution["partner_info"]["allocation_source"],
            "snapshot_partner_presence",
        )

    def test_stack_groups_keep_their_own_partner_allocation(self):
        attribution = self._resolve(
            _snapshot(
                [
                    _component(
                        group="SPECIALIST",
                        attr="ATTR-SPECIALIST",
                        contributors=[_contributor(partner="PARTNER-1", pct=60)],
                    ),
                    _component(
                        group="BASE",
                        attr="ATTR-BASE",
                        contributors=[_contributor(partner="PARTNER-1", pct=40)],
                    ),
                ]
            )
        )
        # BASE has precedence and its component identity is the recorded source.
        self.assertEqual(attribution["partner_info"]["allocated_percentage"], 40.0)
        self.assertIn("ATTR-BASE", attribution["partner_info"]["allocation_source"])

    def test_item_rows_keep_their_own_partner_allocation(self):
        snapshot = _snapshot(
            [],
            items={
                "ROW-1": {
                    "resolution_status": "Resolved",
                    "components": [
                        _component(
                            attr="ATTR-ROW-1",
                            contributors=[_contributor(partner="PARTNER-1", pct=40)],
                        )
                    ],
                },
                "ROW-2": {
                    "resolution_status": "Resolved",
                    "components": [
                        _component(
                            attr="ATTR-ROW-2",
                            contributors=[_contributor(partner="PARTNER-1", pct=25)],
                        )
                    ],
                },
            },
        )
        self.assertEqual(
            self._resolve(snapshot, item=_item("ROW-1"))["partner_info"][
                "allocated_percentage"
            ],
            40.0,
        )
        self.assertEqual(
            self._resolve(snapshot, item=_item("ROW-2"))["partner_info"][
                "allocated_percentage"
            ],
            25.0,
        )

    def test_external_partner_pool_share(self):
        attribution = self._resolve(
            _snapshot(
                [
                    _component(),
                    _component(
                        group="EXTERNAL_PARTNER",
                        btype="Sales Partner",
                        contributors=[],
                        attr="ATTR-EXT",
                        partner="PARTNER-1",
                        partner_rate=7.5,
                    ),
                ]
            )
        )
        self.assertEqual(attribution["partner_info"]["allocated_percentage"], 100.0)
        self.assertEqual(
            attribution["partner_info"]["allocation_source"], "external_partner_pool"
        )

    def test_commission_rate_never_used_as_allocation(self):
        attribution = self._resolve(
            _snapshot(
                [
                    _component(),
                    _component(
                        group="EXTERNAL_PARTNER",
                        btype="Sales Partner",
                        contributors=[],
                        attr="ATTR-EXT",
                        partner="PARTNER-1",
                        partner_rate=7.5,
                    ),
                ]
            )
        )
        self.assertNotEqual(attribution["partner_info"]["allocated_percentage"], 7.5)


class TestAllocatedShareBehaviour(unittest.TestCase):
    def _target(self, method="Allocated Share"):
        return {
            "name": "T1",
            "beneficiary_type": "Sales Partner",
            "sales_partner": "PARTNER-1",
            "target_metric": "Net Sales",
            "target_credit_method": method,
            "target_value": 1000,
        }

    def _collect(self, target, attribution):
        captured = {}

        def fake_payload(doc, item, target, plan_name, pct, matched, **kwargs):
            captured["pct"] = pct
            captured["matched"] = matched
            return {"calculation_status": "Complete"}

        with patch.object(tp, "_item_matches_scope", return_value=True), patch.object(
            tp, "_build_invoice_event_payload", side_effect=fake_payload
        ):
            tp._collect_target_events_for_attribution(
                _doc(),
                _item(),
                SimpleNamespace(name="CP-A"),
                [target],
                attribution,
            )
        return captured

    def test_allocated_share_uses_frozen_partner_allocation(self):
        captured = self._collect(
            self._target(),
            {
                "sales_person_allocations": {},
                "partner_info": {
                    "sales_partner": "PARTNER-1",
                    "allocated_percentage": 40.0,
                },
            },
        )
        self.assertEqual(captured["pct"], 40.0)

    def test_allocated_share_incomplete_without_allocation(self):
        captured = self._collect(
            self._target(),
            {
                "sales_person_allocations": {},
                "partner_info": {
                    "sales_partner": "PARTNER-1",
                    "allocated_percentage": None,
                },
            },
        )
        self.assertEqual(captured["pct"], 0.0)

    def test_full_value_unaffected(self):
        captured = self._collect(
            self._target(method="Full Value"),
            {
                "sales_person_allocations": {},
                "partner_info": {
                    "sales_partner": "PARTNER-1",
                    "allocated_percentage": None,
                },
            },
        )
        self.assertEqual(captured["pct"], 100.0)


class TestReturnAllocation(unittest.TestCase):
    def test_return_uses_original_frozen_allocation(self):
        self.assertEqual(
            tp._return_allocation_pct(
                {
                    "beneficiary_allocation_pct": 40.0,
                    "target_credit_method": "Allocated Share",
                },
                {"target_credit_method": "Allocated Share"},
            ),
            (40.0, None),
        )

    def test_return_never_invents_allocation(self):
        _pct, reason = tp._return_allocation_pct(
            {
                "beneficiary_allocation_pct": None,
                "target_credit_method": "Allocated Share",
            },
            {"target_credit_method": "Allocated Share"},
        )
        self.assertEqual(reason, "missing_genuine_allocation_percentage")

    def test_return_full_value_uses_full_share(self):
        self.assertEqual(
            tp._return_allocation_pct(
                {"beneficiary_allocation_pct": None, "target_credit_method": "Full Value"},
                {"target_credit_method": "Full Value"},
            ),
            (100.0, None),
        )


class TestRepairTruthfulness(unittest.TestCase):
    def test_repair_does_not_claim_success_for_incomplete_evidence(self):
        self.assertEqual(
            tp._repair_outcome(
                {
                    "calculation_status": "Incomplete",
                    "credited_amount": None,
                    "credited_quantity": None,
                }
            ),
            ("unresolved", "incomplete_calculation"),
        )

    def test_repair_reports_success_only_for_countable_evidence(self):
        self.assertEqual(
            tp._repair_outcome(
                {"calculation_status": "Complete", "credited_amount": 100.0}
            ),
            ("repaired", None),
        )

    def test_repair_unresolved_without_credited_value(self):
        self.assertEqual(
            tp._repair_outcome(
                {
                    "calculation_status": "Complete",
                    "credited_amount": None,
                    "credited_quantity": None,
                }
            ),
            ("unresolved", "missing_credited_value"),
        )

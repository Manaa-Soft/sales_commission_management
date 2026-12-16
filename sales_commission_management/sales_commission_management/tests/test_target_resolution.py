"""Stage 1: independent target resolution.

Plan applicability and target definitions come from frozen Plan Versions, and
the qualification basis decides KPI vs Matched without requiring a Commission
Entry. Commission eligibility and target eligibility stay independent.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import target_resolution as tr

_ITEM_ATTR = "sales_commission_management.sales_commission_management.item_attribution"
_PLAN_VER = "sales_commission_management.sales_commission_management.plan_versioning"
_CE = (
    "sales_commission_management.sales_commission_management."
    "doctype.commission_entry.commission_entry"
)


class TestQualificationBasis(unittest.TestCase):
    def _plan(self):
        return SimpleNamespace(name="CP-A")

    def _target(self, basis):
        return frappe._dict(
            name="T-" + basis.split()[0], target_qualification_basis=basis
        )

    def _row(self, components):
        return {"components": components}

    def test_kpi_target_qualifies_on_no_match_row(self):
        targets = [self._target("Target Scope (KPI)")]
        qualified = tr.qualify_targets_for_item(
            self._plan(), targets, SimpleNamespace(item_code="I-1"),
            snapshot_row=self._row([]), plan_version="CPV-A",
        )
        self.assertEqual(qualified, targets)

    def test_matched_target_requires_same_plan_same_version_component(self):
        targets = [self._target("Matched Commission Component")]
        row = self._row([{"plan": "CP-A", "plan_version": "CPV-A"}])
        qualified = tr.qualify_targets_for_item(
            self._plan(), targets, SimpleNamespace(item_code="I-1"),
            snapshot_row=row, plan_version="CPV-A",
        )
        self.assertEqual(qualified, targets)

    def test_matched_target_rejects_other_plan_or_version(self):
        targets = [self._target("Matched Commission Component")]
        for components in (
            [{"plan": "CP-B", "plan_version": "CPV-A"}],
            [{"plan": "CP-A", "plan_version": "CPV-OLD"}],
        ):
            qualified = tr.qualify_targets_for_item(
                self._plan(), targets, SimpleNamespace(item_code="I-1"),
                snapshot_row=self._row(components), plan_version="CPV-A",
            )
            self.assertEqual(qualified, [], components)

    def test_matched_target_ignores_live_rule_on_v7(self):
        targets = [self._target("Matched Commission Component")]
        with patch(_CE + "._resolve_eligible_commission_rule", return_value=SimpleNamespace(name="R")) as live:
            tr.qualify_targets_for_item(
                self._plan(), targets, SimpleNamespace(item_code="I-1"),
                snapshot_row=self._row([]), plan_version="CPV-A",
            )
        live.assert_not_called()

    def test_legacy_matched_target_uses_live_rule(self):
        targets = [self._target("Matched Commission Component")]
        with patch(_CE + "._resolve_eligible_commission_rule", return_value=SimpleNamespace(name="R")):
            qualified = tr.qualify_targets_for_item(
                self._plan(), targets, SimpleNamespace(item_code="I-1")
            )
        self.assertEqual(qualified, targets)


class TestTargetBeneficiaries(unittest.TestCase):
    def _doc(self):
        return frappe._dict(sales_team=[], sales_partner=None)

    def _plan(self, source, contributors=None):
        return SimpleNamespace(
            name="CP-A", contributor_source=source, contributors=contributors or []
        )

    def test_invoice_sales_team_uses_frozen_snapshot(self):
        invoice = {
            "attribution_granularity": "Invoice",
            "sales_team": [{"sales_person": "SP-FROZEN", "allocated_percentage": 60.0}],
        }
        result = tr.resolve_target_beneficiaries(
            self._doc(), self._plan("Sales Invoice Sales Team"), invoice_snapshot=invoice
        )
        self.assertEqual(result["sales_person_allocations"], {"SP-FROZEN": 60.0})
        self.assertEqual(result["attribution_granularity"], "Invoice")
        self.assertEqual(result["source"], "frozen_invoice_sales_team")

    def test_missing_frozen_team_records_live_source(self):
        doc = self._doc()
        doc.sales_team = [
            SimpleNamespace(sales_person="SP-LIVE", allocated_percentage=100)
        ]
        result = tr.resolve_target_beneficiaries(
            doc, self._plan("Sales Invoice Sales Team"), invoice_snapshot={}
        )
        self.assertEqual(result["sales_person_allocations"], {"SP-LIVE": 100.0})
        self.assertEqual(result["source"], "live_invoice_sales_team")

    def test_plan_contributors_source(self):
        plan = self._plan(
            "Plan Contributors",
            [SimpleNamespace(contributor_type="Sales Person", sales_person="SP-PLAN", split_percentage=100)],
        )
        result = tr.resolve_target_beneficiaries(self._doc(), plan)
        self.assertEqual(result["sales_person_allocations"], {"SP-PLAN": 100.0})

    def test_no_internal_contributors(self):
        result = tr.resolve_target_beneficiaries(
            self._doc(), self._plan("No Internal Contributors")
        )
        self.assertEqual(result["sales_person_allocations"], {})

    def test_partner_comes_from_frozen_invoice(self):
        result = tr.resolve_target_beneficiaries(
            self._doc(),
            self._plan("Sales Invoice Sales Team"),
            invoice_snapshot={"sales_partner": "P-1"},
        )
        self.assertEqual(result["partner_info"]["sales_partner"], "P-1")
        self.assertIsNone(result["partner_info"]["allocated_percentage"])

    def test_conflicting_sales_team_splits_fail_explicitly(self):
        invoice = {
            "sales_team": [
                {"sales_person": "SP-1", "allocated_percentage": 60.0},
                {"sales_person": "SP-1", "allocated_percentage": 40.0},
            ]
        }
        with self.assertRaises(frappe.ValidationError):
            tr.resolve_target_beneficiaries(
                self._doc(), self._plan("Sales Invoice Sales Team"), invoice_snapshot=invoice
            )


class TestApplicablePlanVersions(unittest.TestCase):
    def _doc(self):
        return frappe._dict(
            doctype="Sales Invoice", name="SI-1", company="C1",
            posting_date="2026-12-15",
        )

    def test_returns_frozen_candidates_with_versions(self):
        plan = SimpleNamespace(name="CP-A")
        with patch(
            _ITEM_ATTR + "._discover_frozen_candidates",
            return_value=([{"config": plan, "version": {"name": "CPV-A"}}], {"CP-A"}),
        ), patch(_PLAN_VER + ".get_snapshot_required_from", return_value="2026-01-01"), \
           patch(_PLAN_VER + ".get_plan_version_config", return_value={}):
            resolved = tr.resolve_applicable_plan_versions(self._doc())
        self.assertEqual(resolved, [{"plan": plan, "version": "CPV-A"}])

    def test_frozen_targets_come_from_version_config(self):
        candidate = {
            "plan": SimpleNamespace(name="CP-A", company="C1"),
            "version": "CPV-A",
        }
        config = {
            "targets": [{"name": "T-1", "target_qualification_basis": "Target Scope (KPI)"}]
        }
        with patch(_PLAN_VER + ".get_plan_version_config", return_value=config):
            targets = tr.load_frozen_targets(candidate)
        self.assertEqual(targets[0]["name"], "T-1")
        self.assertEqual(targets[0]["parent"], "CP-A")

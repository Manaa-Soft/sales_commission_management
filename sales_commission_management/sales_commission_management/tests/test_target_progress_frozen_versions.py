"""Historical plan-version determinism for target progress.

Once an invoice has target-progress evidence, replay, repair and returns must
reuse the frozen plan versions recorded on that evidence instead of
rediscovering today's applicable plans.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import (
    target_progress as tp,
)


def _doc():
    return frappe._dict(
        doctype="Sales Invoice",
        name="SI-1",
        company="C1",
        posting_date="2026-12-14",
        items=[],
        sales_team=[],
    )


def _candidate(version="CPV-A"):
    return {"plan": SimpleNamespace(name="CP-A"), "version": version}


class TestHistoricalPlanVersionDeterminism(unittest.TestCase):
    def test_replay_reuses_frozen_versions(self):
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        frozen = [_candidate()]
        with patch.object(tp, "_frozen_target_plan_versions", return_value=frozen), \
             patch.object(
                 target_resolution,
                 "resolve_applicable_plan_versions",
                 side_effect=AssertionError("must not rediscover plan versions"),
             ):
            self.assertEqual(tp._target_plan_candidates(_doc()), frozen)

    def test_first_generation_discovers_versions(self):
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        plans = [_candidate()]
        with patch.object(tp, "_frozen_target_plan_versions", return_value=[]), \
             patch.object(
                 target_resolution, "resolve_applicable_plan_versions", return_value=plans
             ), \
             patch.object(tp, "_persist_target_plan_candidates") as persist:
            self.assertEqual(tp._target_plan_candidates(_doc()), plans)
        persist.assert_called_once()

    def test_persisted_set_used_without_rediscovery(self):
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        config = {"plan": "CP-A", "header": {}}
        with patch.object(tp, "_field_plan_versions", return_value={"CP-A": "CPV-A"}), \
             patch.object(tp, "_event_plan_versions", return_value={}), \
             patch(
                 "sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config",
                 return_value=config,
             ), \
             patch.object(
                 target_resolution,
                 "resolve_applicable_plan_versions",
                 side_effect=AssertionError("must not rediscover plan versions"),
             ):
            candidates = tp._target_plan_candidates(_doc())
        self.assertEqual([c["version"] for c in candidates], ["CPV-A"])

    def test_field_and_event_versions_conflict_fails_closed(self):
        with patch.object(tp, "_field_plan_versions", return_value={"CP-A": "CPV-A"}), \
             patch.object(tp, "_event_plan_versions", return_value={"CP-A": "CPV-B"}), \
             self.assertRaises(frappe.ValidationError):
            tp._frozen_target_plan_versions(_doc())

    def test_original_credit_query_selects_plan_version(self):
        # The return path reads plan_version from this query result.
        self.assertIn("plan_version", tp._ORIGINAL_CREDIT_EVENT_FIELDS)

    def test_conflicting_frozen_versions_fail_closed(self):
        rows = [
            {"commission_plan": "CP-A", "plan_version": "CPV-A"},
            {"commission_plan": "CP-A", "plan_version": "CPV-B"},
        ]
        with patch.object(tp.frappe, "get_all", return_value=rows), self.assertRaises(
            frappe.ValidationError
        ):
            tp._frozen_target_plan_versions(_doc())

    def test_unversioned_events_keep_legacy_path(self):
        rows = [
            {"commission_plan": "CP-A", "plan_version": None},
            {"commission_plan": "CP-A", "plan_version": ""},
        ]
        with patch.object(tp.frappe, "get_all", return_value=rows):
            self.assertEqual(tp._frozen_target_plan_versions(_doc()), [])

    def test_return_uses_original_frozen_version(self):
        original = {"plan_version": "CPV-A", "commission_plan": "CP-A"}
        with patch.object(
            tp, "_load_frozen_plan_targets", return_value=("plan", ["T1"])
        ) as frozen, patch.object(tp, "_load_plan_targets") as live:
            _plan, targets = tp._load_targets_for_original_event(original, "CP-A")
        frozen.assert_called_once_with("CP-A", "CPV-A")
        live.assert_not_called()
        self.assertEqual(targets, ["T1"])

    def test_return_falls_back_for_legacy_event(self):
        original = {"plan_version": None, "commission_plan": "CP-A"}
        with patch.object(tp, "_load_frozen_plan_targets") as frozen, \
             patch.object(
                 tp, "_load_plan_targets", return_value=("plan", ["T1"])
             ) as live:
            tp._load_targets_for_original_event(original, "CP-A")
        live.assert_called_once_with("CP-A", raise_on_error=True)
        frozen.assert_not_called()

    def test_frozen_targets_keep_original_config_hash(self):
        target = {
            "name": "T1",
            "beneficiary_type": "Sales Person",
            "sales_person": "SP-1",
            "target_metric": "Net Sales",
            "target_value": 1000,
            "period_type": "Monthly",
        }
        original_hash = tp._target_config_hash(frappe._dict(target))
        config = frappe._dict(
            {
                "plan": "CP-A",
                "header": {},
                "rules": [],
                "slabs": [],
                "contributors": [],
                "targets": [target],
            }
        )
        with patch(
            "sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config",
            return_value=config,
        ):
            plan, targets = tp._load_frozen_plan_targets("CP-A", "CPV-A")
        self.assertEqual(plan.name, "CP-A")
        self.assertEqual(tp._target_config_hash(targets[0]), original_hash)

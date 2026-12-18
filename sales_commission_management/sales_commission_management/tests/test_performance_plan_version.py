"""Stage 5 slice 1: Performance Plan and Performance Plan Version.

The version is the immutable, hashed performance configuration. It never
depends on a Commission Plan, and historical resolution uses effective dates,
never the plan's current pointer.
"""

import json
import unittest

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_performance.doctype.performance_plan_version.performance_plan_version import (
    compute_config_hash,
    resolve_effective_performance_plan_version,
)


def _config(**overrides):
    values = {
        "schema_version": 1,
        "measurement_engine_version": "1",
        "effective_from": "2026-01-01",
        "effective_to": None,
        "metrics_policy": json.dumps(
            [{"metric": "Net Sales", "basis": "Direct Sales Credit"}]
        ),
        "owner_types": json.dumps(["Sales Person"]),
        "scope_policy": json.dumps({"dimensions": ["region", "item_group"]}),
        "credit_factor_policy": "100",
        "currency_normalization_policy": "company_currency",
        "quota_policy": json.dumps({"method": "manual"}),
        "source_adapter_versions": json.dumps({"invoice": "1"}),
    }
    values.update(overrides)
    return frappe._dict(values)


class TestConfigHash(unittest.TestCase):
    def test_identical_semantic_config_hashes_identically(self):
        first = _config()
        second = _config()
        # Identity and audit metadata never change the hash.
        second["approved_by"] = "someone@example.com"
        second["approved_on"] = "2026-12-18 10:00:00"
        second["version_no"] = 7
        second["plan"] = "OTHER-PLAN"
        self.assertEqual(compute_config_hash(first), compute_config_hash(second))

    def test_meaningful_change_changes_hash(self):
        base = compute_config_hash(_config())
        self.assertNotEqual(
            base,
            compute_config_hash(
                _config(metrics_policy=json.dumps([{"metric": "Gross Profit"}]))
            ),
        )
        self.assertNotEqual(base, compute_config_hash(_config(effective_from="2026-02-01")))

    def test_json_formatting_does_not_change_hash(self):
        self.assertEqual(
            compute_config_hash(_config(owner_types='["Sales Person"]')),
            compute_config_hash(_config(owner_types='[ "Sales Person" ]')),
        )
        self.assertEqual(
            compute_config_hash(
                _config(scope_policy='{"dimensions": ["region", "item_group"]}')
            ),
            compute_config_hash(
                _config(scope_policy='{ "dimensions": ["region", "item_group"] }')
            ),
        )


class TestPerformancePlanVersionContract(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Perf Plan " + frappe.generate_hash(length=6),
                "company": self.company,
            }
        ).insert(ignore_permissions=True)

    def _version(self, **overrides):
        base = _config()
        values = {
            "doctype": "Performance Plan Version",
            "plan": self.plan.name,
            "effective_from": base["effective_from"],
            "metrics_policy": base["metrics_policy"],
            "owner_types": base["owner_types"],
            "scope_policy": base["scope_policy"],
            "source_adapter_versions": base["source_adapter_versions"],
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_plan_is_independent_of_commission_plan(self):
        linked = [
            field.fieldname
            for field in frappe.get_meta("Performance Plan").fields
            if field.options == "Commission Plan"
        ]
        self.assertEqual(linked, [])

    def test_version_number_is_sequential(self):
        first = self._version(effective_to="2026-06-30").insert(ignore_permissions=True)
        second = self._version(effective_from="2026-07-01").insert(ignore_permissions=True)
        self.assertEqual(first.version_no, 1)
        self.assertEqual(second.version_no, 2)

    def test_duplicate_version_number_rejected(self):
        self._version(version_no=1).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            self._version(effective_from="2026-07-01", version_no=1).insert(
                ignore_permissions=True
            )

    def test_invalid_window_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._version(effective_from="2026-06-01", effective_to="2026-01-01").insert(
                ignore_permissions=True
            )

    def test_malformed_json_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._version(metrics_policy="{not json").insert(ignore_permissions=True)

    def test_owner_types_must_be_a_non_empty_list(self):
        for bad in ("[]", '"Sales Person"'):
            with self.assertRaises(frappe.ValidationError):
                self._version(owner_types=bad).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            self._version(owner_types=None).insert(ignore_permissions=True)

    def test_overlap_of_approved_versions_rejected(self):
        first = self._version(effective_to="2026-06-30").insert(ignore_permissions=True)
        first.submit()
        overlapping = self._version(effective_from="2026-06-30").insert(
            ignore_permissions=True
        )
        with self.assertRaises(frappe.ValidationError):
            overlapping.submit()

    def test_historical_resolution_uses_effective_dates(self):
        first = self._version(effective_to="2026-06-30").insert(ignore_permissions=True)
        first.submit()
        second = self._version(effective_from="2026-07-01").insert(ignore_permissions=True)
        second.submit()
        self.assertEqual(
            resolve_effective_performance_plan_version(self.plan.name, "2026-06-30"),
            first.name,
        )
        self.assertEqual(
            resolve_effective_performance_plan_version(self.plan.name, "2026-07-01"),
            second.name,
        )
        self.assertIsNone(
            resolve_effective_performance_plan_version(self.plan.name, "2025-12-31")
        )

    def test_current_pointer_does_not_replace_historical_resolution(self):
        first = self._version(effective_to="2026-06-30").insert(ignore_permissions=True)
        first.submit()
        second = self._version(effective_from="2026-07-01").insert(ignore_permissions=True)
        second.submit()
        self.plan.reload()
        self.assertEqual(self.plan.current_version, second.name)
        self.assertEqual(
            resolve_effective_performance_plan_version(self.plan.name, "2026-03-01"),
            first.name,
        )

    def test_approval_immutability(self):
        version = self._version().insert(ignore_permissions=True)
        version.submit()
        version.reload()
        version.notes = "changed"
        with self.assertRaises(frappe.ValidationError):
            version.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            version.cancel()
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc(
                "Performance Plan Version", version.name, ignore_permissions=True
            )

    def test_approval_records_identity_and_hash(self):
        version = self._version().insert(ignore_permissions=True)
        self.assertEqual(len(version.config_hash), 64)
        version.submit()
        version.reload()
        self.assertEqual(version.approved_by, frappe.session.user)
        self.assertTrue(version.approved_on)
        self.assertEqual(version.config_hash, compute_config_hash(version))
        self.plan.reload()
        self.assertEqual(self.plan.current_version, version.name)
        self.assertEqual(self.plan.approval_status, "Approved")

    def test_draft_version_does_not_participate_in_resolution(self):
        self._version().insert(ignore_permissions=True)
        self.assertIsNone(
            resolve_effective_performance_plan_version(self.plan.name, "2026-03-01")
        )

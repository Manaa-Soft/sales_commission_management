"""Milestone B: structured V2 performance plan version configuration.

Covers the V1/V2 schema transition, hash compatibility, V2 validation, and the
version-aware target contract. V1 hash algorithm must remain byte-identical.
"""

import json

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_performance import performance_contract as contract
from sales_commission_management.sales_performance.doctype.performance_plan_version.performance_plan_version import (
    compute_config_hash,
    is_v2,
    version_contract,
)


def _ensure_registry():
    # Tests may run before the seed patch; make keys exist idempotently.
    for key in contract.OWNER_TYPES:
        if not frappe.db.exists("Performance Owner Type", key):
            frappe.get_doc(
                {
                    "doctype": "Performance Owner Type",
                    "owner_type_key": key,
                    "label": key,
                    "enabled": 1,
                }
            ).insert(ignore_permissions=True)
    for key in contract.SCOPE_DIMENSIONS:
        if not frappe.db.exists("Performance Scope Dimension", key):
            frappe.get_doc(
                {
                    "doctype": "Performance Scope Dimension",
                    "dimension_key": key,
                    "label": key,
                    "enabled": 1,
                }
            ).insert(ignore_permissions=True)


class TestPerformancePlanVersionV2(_BaseTestCase):
    def setUp(self):
        super().setUp()
        _ensure_registry()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "V2 Plan " + frappe.generate_hash(length=6),
                "company": self.company,
            }
        ).insert(ignore_permissions=True)

    # ---- helpers ---------------------------------------------------------

    def _v1_version(self, **overrides):
        values = {
            "doctype": "Performance Plan Version",
            "plan": self.plan.name,
            "effective_from": "2026-01-01",
            "metrics_policy": '[{"metric": "Net Sales"}, {"metric": "Quantity"}]',
            "owner_types": '["Sales Person", "Territory"]',
            "scope_policy": '{"dimensions": ["region"]}',
            "quota_policy": '{"method": "Manual"}',
            "source_adapter_versions": '{"invoice": "1"}',
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def _v2_version(self, **overrides):
        values = {
            "doctype": "Performance Plan Version",
            "plan": self.plan.name,
            "effective_from": "2026-01-01",
            "configuration_schema": "V2 Structured",
            "currency_normalization": "Company Currency",
            "target_credit_method": "Manual",
            "target_credit_factor": 100,
            "default_distribution_method": "Manual",
            "require_complete_allocation": 1,
            "allowed_owner_types": [
                {"owner_type": "Sales Person"},
                {"owner_type": "Territory"},
            ],
            "allowed_scope_dimensions": [{"dimension": "region"}],
            "metric_policies": [
                {
                    "metric_code": "NET_SALES",
                    "metric": "Net Sales",
                    "measurement_basis": "Direct Sales Credit",
                    "aggregation_method": "Sum",
                    "source_adapter": "Direct Sales Credit",
                    "enabled": 1,
                },
                {
                    "metric_code": "QTY",
                    "metric": "Quantity",
                    "measurement_basis": "Direct Sales Credit",
                    "aggregation_method": "Sum",
                    "source_adapter": "Direct Sales Credit",
                    "uom_policy": "transaction_uom",
                    "enabled": 1,
                },
            ],
        }
        values.update(overrides)
        return frappe.get_doc(values)

    # ---- V1 compatibility ------------------------------------------------

    def test_v1_version_still_validates_and_submits(self):
        doc = self._v1_version().insert(ignore_permissions=True)
        self.assertEqual(doc.configuration_schema, "V1 Legacy JSON")
        self.assertEqual(int(doc.schema_version), 1)
        doc.submit()
        self.assertEqual(doc.docstatus, 1)
        self.assertEqual(len(doc.config_hash), 64)

    def test_v1_hash_is_stable_for_same_semantics(self):
        a = self._v1_version()
        b = self._v1_version()
        self.assertEqual(compute_config_hash(a), compute_config_hash(b))

    def test_v1_hash_ignores_json_whitespace(self):
        a = self._v1_version(metrics_policy='[{"metric":"Net Sales"},{"metric":"Quantity"}]')
        b = self._v1_version(metrics_policy='[ {"metric" : "Net Sales"} , {"metric":"Quantity"} ]')
        self.assertEqual(compute_config_hash(a), compute_config_hash(b))

    def test_v1_approved_hash_not_changed_by_v2_code_path(self):
        # Simulate an already-approved V1 record: compute hash with V1 data.
        source = {
            "configuration_schema": "V1 Legacy JSON",
            "schema_version": 1,
            "measurement_engine_version": "1",
            "effective_from": "2026-01-01",
            "effective_to": "2026-12-31",
            "metrics_policy": '[{"metric":"Net Sales"}]',
            "owner_types": '["Sales Person"]',
            "scope_policy": '{"dimensions":["region"]}',
            "credit_factor_policy": "",
            "currency_normalization_policy": "",
            "quota_policy": "{}",
            "source_adapter_versions": '{"invoice":"1"}',
        }
        h1 = compute_config_hash(source)
        # Recomputing on the same source must be identical.
        self.assertEqual(h1, compute_config_hash(dict(source)))
        # Adding V2-only fields to a V1-flagged source must not affect V1 hash.
        source_with_v2_noise = dict(source)
        source_with_v2_noise["metric_policies"] = []
        source_with_v2_noise["allowed_owner_types"] = []
        self.assertEqual(h1, compute_config_hash(source_with_v2_noise))

    # ---- V2 validation ---------------------------------------------------

    def test_v2_requires_metric_policies_on_submit(self):
        doc = self._v2_version(metric_policies=[])
        # Draft save allowed (incomplete draft); submit is the completeness gate.
        doc.insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError) as ctx:
            doc.submit()
        self.assertIn("Metric Policies", str(ctx.exception))

    def test_v2_requires_owner_types_on_submit(self):
        doc = self._v2_version(allowed_owner_types=[])
        doc.insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError) as ctx:
            doc.submit()
        self.assertIn("Allowed Owner Types", str(ctx.exception))

    def test_v2_rejects_duplicate_metric_basis_pair(self):
        doc = self._v2_version(
            metric_policies=[
                {
                    "metric_code": "A",
                    "metric": "Net Sales",
                    "measurement_basis": "Direct Sales Credit",
                    "aggregation_method": "Sum",
                    "enabled": 1,
                },
                {
                    "metric_code": "B",
                    "metric": "Net Sales",
                    "measurement_basis": "Direct Sales Credit",
                    "aggregation_method": "Sum",
                    "enabled": 1,
                },
            ]
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            doc.insert(ignore_permissions=True)
        self.assertIn("duplicate pair", str(ctx.exception).lower())

    def test_v2_rejects_unsupported_metric_basis(self):
        doc = self._v2_version(
            metric_policies=[
                {
                    "metric_code": "BAD",
                    "metric": "Net Sales",
                    "measurement_basis": "Gross Profit",
                    "aggregation_method": "Sum",
                    "enabled": 1,
                }
            ]
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            doc.insert(ignore_permissions=True)
        msg = str(ctx.exception)
        self.assertIn("row 1", msg.lower())

    def test_v2_rejects_contradictory_legacy_json(self):
        doc = self._v2_version(
            metrics_policy='[{"metric": "Gross Profit", "basis": "Gross Profit"}]'
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            doc.insert(ignore_permissions=True)
        self.assertIn("contradict", str(ctx.exception).lower())

    def test_v2_accepts_matching_legacy_json(self):
        # Matching legacy JSON is allowed (not contradictory).
        doc = self._v2_version(
            metrics_policy=json.dumps(
                [
                    {"metric": "Net Sales", "basis": "Direct Sales Credit"},
                    {"metric": "Quantity", "basis": "Direct Sales Credit"},
                ]
            ),
            owner_types='["Sales Person", "Territory"]',
            scope_policy='{"dimensions": ["region"]}',
        )
        doc.insert(ignore_permissions=True)
        self.assertTrue(doc.name)

    # ---- V2 hash ---------------------------------------------------------

    def test_v2_hash_is_deterministic(self):
        a = self._v2_version()
        b = self._v2_version()
        self.assertEqual(compute_config_hash(a), compute_config_hash(b))

    def test_v2_hash_changes_when_metric_row_changes(self):
        a = self._v2_version()
        b = self._v2_version()
        b.metric_policies[0].aggregation_method = "Count"
        self.assertNotEqual(compute_config_hash(a), compute_config_hash(b))

    def test_v2_hash_ignores_registry_label_rename(self):
        # Hash uses stable keys, not labels.
        before = self._v2_version()
        h_before = compute_config_hash(before)
        dim = frappe.get_doc("Performance Scope Dimension", "region")
        original = dim.label
        try:
            dim.label = original + " RENAMED"
            dim.save(ignore_permissions=True)
            after = self._v2_version()
            self.assertEqual(h_before, compute_config_hash(after))
        finally:
            dim.reload()
            dim.label = original
            dim.save(ignore_permissions=True)

    def test_v2_hash_independent_of_row_order(self):
        a = self._v2_version()
        b = self._v2_version()
        b.metric_policies = list(reversed(b.metric_policies))
        # Document rows come in given order; canonicalization sorts by key/metric/basis.
        self.assertEqual(compute_config_hash(a), compute_config_hash(b))

    # ---- V2 submit / immutability ---------------------------------------

    def test_v2_submits_and_freezes(self):
        doc = self._v2_version().insert(ignore_permissions=True)
        doc.submit()
        doc.reload()
        self.assertEqual(doc.docstatus, 1)
        self.assertEqual(int(doc.schema_version), 2)
        self.assertEqual(doc.configuration_schema, "V2 Structured")
        self.assertEqual(len(doc.config_hash), 64)

    # ---- version contract ------------------------------------------------

    def test_version_contract_v1(self):
        doc = self._v1_version().insert(ignore_permissions=True)
        c = version_contract(doc)
        self.assertEqual(c["schema_version"], 1)
        self.assertIn("Sales Person", c["owner_types"])
        self.assertTrue(any(m["metric"] == "Net Sales" for m in c["metrics"]))

    def test_version_contract_v2(self):
        doc = self._v2_version().insert(ignore_permissions=True)
        c = version_contract(doc)
        self.assertEqual(c["schema_version"], 2)
        self.assertEqual(set(c["owner_types"]), {"Sales Person", "Territory"})
        self.assertEqual(c["scope_dimensions"], ["region"])
        net = [m for m in c["metrics"] if m["metric"] == "Net Sales"][0]
        self.assertEqual(net["basis"], "Direct Sales Credit")


    def test_legacy_approved_v2_count_still_resolves_and_hash_stable(self):
        # Simulate a legacy approved V2 record whose metric row used Count
        # (accepted before aggregation-compatibility). It must remain readable,
        # keep its original hash, and expose a legacy warning. The engine
        # measures by metric semantics (Sum) regardless of this field.
        doc = self._v2_version()
        doc.flags.ignore_validate = True
        doc.insert(ignore_permissions=True)
        # Force legacy Count into the stored child row (pre-rule data).
        row_name = doc.metric_policies[0].name
        frappe.db.set_value("Performance Metric Policy", row_name, "aggregation_method", "Count")
        doc.reload()
        doc.db_set("docstatus", 1)
        doc.db_set("configuration_schema", "V2 Structured")
        doc.db_set("schema_version", 2)
        legacy_hash = compute_config_hash(doc)
        doc.db_set("config_hash", legacy_hash)
        doc.reload()
        self.assertEqual(int(doc.docstatus), 1)
        self.assertEqual(doc.config_hash, legacy_hash)
        # Read-path: resolver works, warning surfaced, hash unchanged.
        c = version_contract(doc)
        self.assertEqual(c["metrics"][0]["aggregation_method"], "Count")
        self.assertTrue(any("legacy" in w.lower() for w in c.get("warnings", [])), c.get("warnings"))
        self.assertEqual(compute_config_hash(doc), legacy_hash)

    def test_new_v2_count_rejected_on_submit(self):
        doc = self._v2_version()
        doc.metric_policies[0].aggregation_method = "Count"
        with self.assertRaises(frappe.ValidationError) as ctx:
            doc.insert(ignore_permissions=True)
        self.assertIn("aggregation_method", str(ctx.exception).lower())


class TestPerformanceTargetV2Contract(_BaseTestCase):
    def setUp(self):
        super().setUp()
        _ensure_registry()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "V2 Target Plan " + frappe.generate_hash(length=6),
                "company": self.company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "configuration_schema": "V2 Structured",
                "currency_normalization": "Company Currency",
                "allowed_owner_types": [{"owner_type": "Sales Person"}],
                "allowed_scope_dimensions": [{"dimension": "region"}],
                "metric_policies": [
                    {
                        "metric_code": "NET_SALES",
                        "metric": "Net Sales",
                        "measurement_basis": "Direct Sales Credit",
                        "aggregation_method": "Sum",
                        "source_adapter": "Direct Sales Credit",
                        "enabled": 1,
                    }
                ],
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sp = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sp:
            sp = [
                frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "V2 SP"})
                .insert(ignore_permissions=True)
                .name
            ]
        self.sales_person = sp[0]

    def _target(self, **overrides):
        values = {
            "doctype": "Performance Target",
            "performance_plan": self.plan.name,
            "plan_version": self.version.name,
            "owner_type": "Sales Person",
            "target_owner": self.sales_person,
            "metric": "Net Sales",
            "measurement_basis": "Direct Sales Credit",
            "target_value": 1000,
            "currency": "USD",
            "period_from": "2026-01-01",
            "period_to": "2026-03-31",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_v2_target_accepts_authorized_metric_and_basis(self):
        t = self._target().insert(ignore_permissions=True)
        self.assertTrue(t.name)

    def test_v2_target_rejects_wrong_basis_for_metric(self):
        # Net Sales row pins Direct Sales Credit; Actual Transaction not allowed by metric row
        # (and also blocked by owner-scoped rule) so use another allowed pair mismatch.
        # Create a version that allows Actual Transaction via a different metric to be safe;
        # simpler: assert basis mismatch is caught.
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._target(measurement_basis="Team Roll-up").insert(ignore_permissions=True)
        self.assertIn("measurement basis", str(ctx.exception).lower())

    def test_v2_target_rejects_unauthorized_owner_type(self):
        territory = frappe.get_all("Territory", pluck="name", limit=1)[0]
        with self.assertRaises(frappe.ValidationError):
            self._target(owner_type="Territory", target_owner=territory).insert(
                ignore_permissions=True
            )

    def test_v2_target_rejects_unauthorized_scope_dimension(self):
        item = frappe.get_all("Item", pluck="name", limit=1)
        if not item:
            self.skipTest("No Item on the site")
        with self.assertRaises(frappe.ValidationError):
            self._target(item_code=item[0]).insert(ignore_permissions=True)

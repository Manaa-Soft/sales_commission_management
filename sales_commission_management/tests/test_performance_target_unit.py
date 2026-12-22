"""Unit tests for Performance Target semantic immutability and hash contract."""

import unittest
from unittest.mock import patch

from sales_commission_management.sales_performance.doctype.performance_target.performance_target import (
    PerformanceTarget,
    _SEMANTIC_FIELDS,
)


class TestPerformanceTargetSemanticContract(unittest.TestCase):
    def _make(self, **kwargs):
        doc = PerformanceTarget.__new__(PerformanceTarget)
        doc.__dict__.update(kwargs)
        doc.get = lambda key, default=None: doc.__dict__.get(key, default)
        return doc

    def test_semantic_fields_include_credit_and_governance_policy(self):
        required = {
            "company",
            "target_credit_method",
            "is_rollup",
            "legacy_source_type",
            "legacy_source_id",
        }
        self.assertTrue(required.issubset(set(_SEMANTIC_FIELDS)))

    def test_config_hash_changes_when_credit_method_changes(self):
        base = {f: None for f in _SEMANTIC_FIELDS}
        base.update({
            "performance_plan": "PLAN-1",
            "plan_version": "PV-1",
            "company": "ACME",
            "owner_type": "Sales Person",
            "target_owner": "SP-1",
            "metric": "Gross Profit",
            "measurement_basis": "Gross Profit",
            "target_value": 100,
            "period_from": "2026-01-01",
            "period_to": "2026-12-31",
            "target_credit_method": "Full Value",
            "is_rollup": 0,
        })
        a = self._make(**base)
        b = self._make(**{**base, "target_credit_method": "Allocated Share"})
        self.assertNotEqual(a._compute_config_hash(), b._compute_config_hash())

    def test_config_hash_changes_when_company_or_rollup_changes(self):
        base = {f: None for f in _SEMANTIC_FIELDS}
        base.update({
            "performance_plan": "PLAN-1",
            "plan_version": "PV-1",
            "company": "ACME",
            "owner_type": "Sales Person",
            "target_owner": "SP-1",
            "metric": "Gross Profit",
            "measurement_basis": "Gross Profit",
            "target_value": 100,
            "period_from": "2026-01-01",
            "period_to": "2026-12-31",
            "target_credit_method": "Full Value",
            "is_rollup": 0,
        })
        original = self._make(**base)._compute_config_hash()
        self.assertNotEqual(original, self._make(**{**base, "company": "OTHER"})._compute_config_hash())
        self.assertNotEqual(original, self._make(**{**base, "is_rollup": 1})._compute_config_hash())

    def test_before_update_after_submit_rejects_semantic_field_changes(self):
        base = {f: None for f in _SEMANTIC_FIELDS}
        base.update({
            "performance_plan": "PLAN-1",
            "plan_version": "PV-1",
            "company": "ACME",
            "owner_type": "Sales Person",
            "target_owner": "SP-1",
            "metric": "Gross Profit",
            "measurement_basis": "Gross Profit",
            "target_value": 100,
            "period_from": "2026-01-01",
            "period_to": "2026-12-31",
            "target_credit_method": "Full Value",
            "is_rollup": 0,
        })
        before = self._make(**base)

        for field, new_value in (
            ("company", "OTHER"),
            ("target_credit_method", "Allocated Share"),
            ("is_rollup", 1),
            ("legacy_source_type", "Manual"),
            ("legacy_source_id", "X-1"),
        ):
            with self.subTest(field=field):
                after = self._make(**{**base, field: new_value})
                after.get_doc_before_save = lambda b=before: b
                with patch("sales_commission_management.sales_performance.doctype.performance_target.performance_target.frappe.throw", side_effect=ValueError("immutable")) as throw:
                    with self.assertRaises(ValueError):
                        after.before_update_after_submit()
                msg = throw.call_args[0][0]
                self.assertIn(field, str(msg))

    def test_before_update_after_submit_allows_unchanged_semantic_fields(self):
        base = {f: None for f in _SEMANTIC_FIELDS}
        base.update({
            "performance_plan": "PLAN-1",
            "plan_version": "PV-1",
            "company": "ACME",
            "owner_type": "Sales Person",
            "target_owner": "SP-1",
            "metric": "Gross Profit",
            "measurement_basis": "Gross Profit",
            "target_value": 100,
            "period_from": "2026-01-01",
            "period_to": "2026-12-31",
            "target_credit_method": "Full Value",
            "is_rollup": 0,
        })
        before = self._make(**base)
        after = self._make(**dict(base))
        after.get_doc_before_save = lambda: before
        with patch("sales_commission_management.sales_performance.doctype.performance_target.performance_target.frappe.throw") as throw:
            after.before_update_after_submit()
        throw.assert_not_called()

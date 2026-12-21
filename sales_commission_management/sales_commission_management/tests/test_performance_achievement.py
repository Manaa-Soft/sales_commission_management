"""Stage 5: Performance Achievement projection.

The projection keeps the unrounded ratio for decisions, binds its inputs in an
evidence hash, and never claims attainment it cannot compute.
"""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestPerformanceAchievement(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Ach Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": "[{\"metric\": \"Net Sales\"}, {\"metric\": \"Quantity\"}]",
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc(
                    {"doctype": "Sales Person", "sales_person_name": "Ach Test SP"}
                )
                .insert(ignore_permissions=True)
                .name
            ]
        self.sales_person = sales_person[0]
        self.target = frappe.get_doc(
            {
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
                "period_to": "2026-12-31",
            }
        ).insert(ignore_permissions=True)

    def _achievement(self, **overrides):
        values = {
            "doctype": "Performance Achievement",
            "performance_target": self.target.name,
            "target_version": self.version.name,
            "achieved_amount": 500,
            "as_of_cutoff": "2026-06-30 23:59:59",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_valid_achievement_projected(self):
        doc = self._achievement().insert(ignore_permissions=True)
        self.assertEqual(doc.target_amount, 1000.0)
        self.assertEqual(doc.attainment_raw_pct, 50.0)
        self.assertEqual(doc.attainment_pct, 50.0)
        self.assertEqual(doc.status, "In Progress")
        self.assertEqual(len(doc.measurement_evidence_hash), 64)
        self.assertTrue(doc.rebuild_id.startswith("RB-"))

    def test_unrounded_source_kept(self):
        doc = self._achievement(achieved_amount=999.99).insert(ignore_permissions=True)
        self.assertEqual(doc.attainment_pct, 100.0)
        self.assertEqual(doc.status, "In Progress")
        self.assertLess(doc.attainment_raw_pct, 100.0)

    def test_status_thresholds(self):
        cases = (
            (0, "Not Started"),
            (500, "In Progress"),
            (1000, "Achieved"),
            (1200, "Achieved"),
        )
        for index, (achieved, expected) in enumerate(cases):
            doc = self._achievement(
                achieved_amount=achieved,
                as_of_cutoff=f"2026-07-0{index + 1} 00:00:00",
            ).insert(ignore_permissions=True)
            self.assertEqual(doc.status, expected, achieved)

    def test_evidence_hash_changes_with_evidence(self):
        first = self._achievement().insert(ignore_permissions=True)
        second = self._achievement(
            achieved_amount=600, as_of_cutoff="2026-07-01 00:00:00"
        ).insert(ignore_permissions=True)
        self.assertNotEqual(
            first.measurement_evidence_hash, second.measurement_evidence_hash
        )

    def test_rebuild_with_same_evidence_is_idempotent(self):
        doc = self._achievement().insert(ignore_permissions=True)
        rebuild_id = doc.rebuild_id
        doc.save(ignore_permissions=True)
        self.assertEqual(doc.rebuild_id, rebuild_id)

    def test_target_version_must_be_approved(self):
        # fetch_from resolves the version on insert, so the rule is checked
        # directly with an unapproved version.
        draft = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2027-01-01",
                "metrics_policy": "[{\"metric\": \"Net Sales\"}, {\"metric\": \"Quantity\"}]",
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        doc = self._achievement()
        doc.target_version = draft.name
        with self.assertRaises(frappe.ValidationError):
            doc.validate_target_version()

    def test_duplicate_snapshot_rejected(self):
        self._achievement().insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            self._achievement().insert(ignore_permissions=True)

    def test_non_finite_achieved_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._achievement(achieved_amount=float("nan")).insert(
                ignore_permissions=True
            )

    def test_direct_approval_status_change_is_rejected(self):
        doc = self._achievement().insert(ignore_permissions=True)
        doc.approval_status = "Approved"
        with self.assertRaises(frappe.ValidationError):
            doc.save(ignore_permissions=True)

    def test_review_action_records_approver_and_evidence(self):
        from sales_commission_management.sales_performance.doctype.performance_achievement.performance_achievement import (
            review_achievement,
        )

        doc = self._achievement().insert(ignore_permissions=True)
        review_achievement(doc.name, "Approved")
        doc.reload()
        self.assertEqual(doc.approval_status, "Approved")
        self.assertEqual(doc.approved_by, frappe.session.user)
        self.assertTrue(doc.approved_on)
        self.assertEqual(doc.approved_evidence_hash, doc.measurement_evidence_hash)

    def test_rebuild_with_new_evidence_resets_approval(self):
        from sales_commission_management.sales_performance.doctype.performance_achievement.performance_achievement import (
            review_achievement,
        )

        doc = self._achievement().insert(ignore_permissions=True)
        review_achievement(doc.name, "Approved")
        doc.reload()
        doc.achieved_amount = 700
        doc.save(ignore_permissions=True)
        self.assertEqual(doc.approval_status, "Draft")
        self.assertFalse(doc.approved_by)
        self.assertFalse(doc.approved_evidence_hash)

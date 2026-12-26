"""B2.2 — Performance Achievement Snapshot lifecycle tests (tests first).

B2.2.0: schema + lifecycle tests.  Controller and services are not yet
implemented, so validation tests are expected to be RED until B2.2.1+.
"""

import frappe
from unittest.mock import patch

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestPerformanceAchievementSnapshot(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Snap Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}, {"metric": "Quantity"}]',
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Snap Test SP"})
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

    def _projection(self, **overrides):
        values = {
            "doctype": "Performance Achievement",
            "performance_target": self.target.name,
            "target_version": self.version.name,
            "achieved_amount": 1000,
            "achieved_quantity": 10,
            "as_of_cutoff": "2026-06-30 23:59:59",
            "knowledge_cutoff": "2026-06-30 23:59:59",
            "measurement_status": "Complete",
            "coverage_status": "Covered",
            "coverage_established_on": "2026-06-30 23:59:59",
            "event_set_hash": "EVT-HASH-1",
            "measurement_evidence_hash": "EVID-HASH-1",
            "aggregation_version": "agg-v1",
            "config_hash": "CFG-1",
            "active_projection_key": self.target.name,
            "is_projection": 1,
        }
        values.update(overrides)
        doc = frappe.get_doc(values)
        doc.flags.from_measurement_rebuild = True
        return doc

    def _snapshot(self, projection, **overrides):
        values = {
            "doctype": "Performance Achievement Snapshot",
            "performance_achievement": projection.name,
            "performance_target": projection.performance_target,
            "plan_version": projection.target_version,
            "config_hash": projection.config_hash,
            "company": projection.company if hasattr(projection, "company") else None,
            "owner_type": projection.owner_type if hasattr(projection, "owner_type") else "Sales Person",
            "target_owner": projection.target_owner if hasattr(projection, "target_owner") else self.sales_person,
            "metric": projection.metric if hasattr(projection, "metric") else "Net Sales",
            "measurement_basis": projection.measurement_basis if hasattr(projection, "measurement_basis") else "Direct Sales Credit",
            "period_from": "2026-01-01",
            "period_to": "2026-12-31",
            "target_value": 1000,
            "achieved_amount": projection.achieved_amount,
            "achieved_quantity": projection.achieved_quantity,
            "currency": "USD",
            "uom": "Nos",
            "attainment_raw_pct": 100.0,
            "attainment_pct": 100.0,
            "measurement_status": projection.measurement_status,
            "coverage_status": projection.coverage_status,
            "active_event_count": 2,
            "complete_event_count": 2,
            "incomplete_event_count": 0,
            "error_event_count": 0,
            "effective_cutoff": "2026-06-30 23:59:59",
            "knowledge_cutoff": "2026-06-30 23:59:59",
            "event_set_hash": projection.event_set_hash,
            "measurement_evidence_hash": projection.measurement_evidence_hash,
            "aggregation_version": projection.aggregation_version,
            "coverage_established_on": "2026-06-30 23:59:59",
            "revision_no": 1,
        }
        values.update(overrides)
        return frappe.get_doc(values)

    # --- B2.2.0 schema / creation smoke tests ---

    def test_create_snapshot_copies_projection_evidence(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        self.assertEqual(snap.performance_achievement, proj.name)
        self.assertEqual(snap.event_set_hash, proj.event_set_hash)
        self.assertEqual(snap.measurement_evidence_hash, proj.measurement_evidence_hash)
        self.assertEqual(snap.measurement_status, "Complete")
        self.assertEqual(snap.coverage_status, "Covered")

    def test_no_projection_rejected(self):
        # Snapshot without a valid projection link should not be submittable.
        snap = self._snapshot(None) if False else None
        # Build a snapshot pointing at a non-existent projection.
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj)
        snap.performance_achievement = "PA-DOES-NOT-EXIST"
        with self.assertRaises(frappe.ValidationError):
            snap.insert(ignore_permissions=True)

    def test_docstatus_starts_draft(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        self.assertEqual(snap.docstatus, 0)

    # --- Submission validation (B2.2.3, expected RED until implemented) ---

    def test_incomplete_measurement_rejected(self):
        proj = self._projection(measurement_status="Incomplete").insert(ignore_permissions=True)
        snap = self._snapshot(proj, measurement_status="Incomplete").insert(ignore_permissions=True)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_error_measurement_rejected(self):
        proj = self._projection(measurement_status="Incomplete").insert(ignore_permissions=True)
        snap = self._snapshot(proj, measurement_status="Incomplete").insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_uncovered_period_rejected(self):
        proj = self._projection(coverage_status="Uncovered").insert(ignore_permissions=True)
        snap = self._snapshot(proj, coverage_status="Uncovered").insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_no_measurement_evidence_rejected(self):
        proj = self._projection(measurement_evidence_hash=None).insert(ignore_permissions=True)
        snap = self._snapshot(proj, measurement_evidence_hash=None).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_valid_reviewed_snapshot_submits(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        # review action (B2.2.2) records reviewer; until implemented, set directly.
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        self.assertEqual(snap.docstatus, 1)
        snap.reload()
        self.assertEqual(snap.docstatus, 1)
        self.assertEqual(snap.approved_by, frappe.session.user)
        self.assertTrue(snap.approved_on)
        self.assertEqual(snap.approved_evidence_hash, snap.measurement_evidence_hash)

    def test_submitted_immutable(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        snap.achieved_amount = 999
        with self.assertRaises(frappe.ValidationError):
            snap.save(ignore_permissions=True)

    def test_cancellation_requires_authorized_role(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        # Cancellation by a non-authorized user should be rejected.
        with patch("frappe.get_roles", return_value=["Sales Performance User"]):
            with self.assertRaises(frappe.PermissionError):
                snap.cancel()

    def test_cancellation_without_reason_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        with self.assertRaises(frappe.ValidationError):
            snap.cancel()

    def test_authorized_cancellation_succeeds(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "cancellation_reason", "Test revocation", update_modified=False)
        snap.reload()
        snap.cancel()
        self.assertEqual(snap.docstatus, 2)
        self.assertEqual(snap.cancelled_by, frappe.session.user)
        self.assertTrue(snap.cancelled_on)

    def test_successor_snapshot_lineage(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap1 = self._snapshot(proj).insert(ignore_permissions=True)
        snap1.reviewed_by = "Guest"
        snap1.flags.from_review_action = True
        snap1.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap1.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap1)
        snap1.save(ignore_permissions=True)
        snap1.submit()
        # Create successor
        snap2 = self._snapshot(proj, revision_no=2, supersedes_snapshot=snap1.name).insert(ignore_permissions=True)
        self.assertEqual(snap2.supersedes_snapshot, snap1.name)
        self.assertEqual(snap2.revision_no, 2)



    # --- B2.2.2 service tests ---

    def test_service_create_from_projection(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        self.assertEqual(snap.performance_achievement, proj.name)
        self.assertEqual(snap.event_set_hash, proj.event_set_hash)
        self.assertEqual(snap.measurement_evidence_hash, proj.measurement_evidence_hash)

    def test_service_create_from_archived_rejected(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        # archive the projection
        proj.active_projection_key = None
        proj.is_projection = 0
        proj.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            svc.create_achievement_snapshot(self.target.name)

    def test_service_repeated_creation_idempotent(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        n1 = svc.create_achievement_snapshot(self.target.name)
        n2 = svc.create_achievement_snapshot(self.target.name)
        self.assertEqual(n1, n2)

    def test_service_unauthorized_review_rejected(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        with patch("frappe.get_roles", return_value=["Sales Performance User"]):
            with self.assertRaises(frappe.PermissionError):
                svc.review_snapshot(snap_name)

    def test_service_review_records_identity_timestamp(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        svc.review_snapshot(snap_name, review_notes="looks good")
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        self.assertEqual(snap.reviewed_by, frappe.session.user)
        self.assertTrue(snap.reviewed_on)
        self.assertEqual(snap.review_notes, "looks good")

    def test_service_review_does_not_change_hash(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        before = frappe.get_doc("Performance Achievement Snapshot", snap_name).measurement_evidence_hash
        svc.review_snapshot(snap_name)
        after = frappe.get_doc("Performance Achievement Snapshot", snap_name).measurement_evidence_hash
        self.assertEqual(before, after)

    def test_service_revocation_with_reason(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        svc.revoke_snapshot(snap_name, "revoked for test")
        snap.reload()
        self.assertEqual(snap.docstatus, 2)
        self.assertEqual(snap.cancellation_reason, "revoked for test")
        self.assertTrue(snap.cancelled_by)

    def test_service_revocation_empty_reason_rejected(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        with self.assertRaises(frappe.ValidationError):
            svc.revoke_snapshot(snap_name, "")

    def test_service_revocation_unauthorized_rejected(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        with patch("frappe.get_roles", return_value=["Sales Performance User"]):
            with self.assertRaises(frappe.PermissionError):
                svc.revoke_snapshot(snap_name, "reason")

    def test_service_evidence_changed_before_submit_rejected(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        # tamper evidence
        snap.event_set_hash = "TAMPERED"
        snap.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            svc.validate_snapshot_for_submission(snap_name)

    def test_service_no_commission_dependency(self):
        import os
        path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "sales_commission_management",
            "sales_performance",
            "performance_achievement_snapshot_service.py",
        )
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        for forbidden in ("commission_entry", "commission_target", "commission_plan", "Commission Entry", "Commission Target"):
            self.assertNotIn(forbidden, source)

    def test_make_measurement_evidence_hash_deterministic(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        h1 = svc.make_measurement_evidence_hash(snap)
        h2 = svc.make_measurement_evidence_hash(snap)
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 64)



    # --- B2.2.3 submission evidence verification tests ---

    def test_projection_changes_before_submit_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap_name = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"]).create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        # mutate the projection's config hash
        proj.config_hash = "CHANGED"
        proj.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_event_set_hash_change_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        svc = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"])
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        # tamper the projection's event set hash in DB
        frappe.db.set_value("Performance Achievement", proj.name, "event_set_hash", "TAMPERED-EVT", update_modified=False)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_config_change_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        svc = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"])
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.config_hash = "CHANGED-CFG"
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_evidence_hash_change_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        svc = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"])
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.measurement_evidence_hash = "TAMPERED-EVID"
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_archived_projection_before_submit_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        svc = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"])
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        # archive the projection
        proj.active_projection_key = None
        proj.is_projection = 0
        proj.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_failed_submission_no_partial_approval(self):
        proj = self._projection().insert(ignore_permissions=True)
        svc = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"])
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.measurement_status = "Incomplete"
        snap.save(ignore_permissions=True)
        try:
            snap.submit()
        except frappe.ValidationError:
            pass
        snap.reload()
        self.assertIsNone(snap.approved_by)
        self.assertIsNone(snap.approved_on)
        self.assertIsNone(snap.approved_evidence_hash)
        self.assertEqual(snap.docstatus, 0)

    def test_successful_submission_immutable_approved(self):
        proj = self._projection().insert(ignore_permissions=True)
        svc = __import__("sales_commission_management.sales_performance.performance_achievement_snapshot_service", fromlist=["create_achievement_snapshot"])
        snap_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        self.assertEqual(snap.docstatus, 1)
        snap.reload()
        self.assertEqual(snap.docstatus, 1)
        self.assertEqual(snap.approved_by, frappe.session.user)
        self.assertTrue(snap.approved_on)
        self.assertEqual(snap.approved_evidence_hash, snap.measurement_evidence_hash)
        # immutability
        snap.achieved_amount = 999
        with self.assertRaises(frappe.ValidationError):
            snap.save(ignore_permissions=True)

    def test_no_direct_measurement_dependency_b223(self):
        import os
        path = os.path.join(
            os.path.dirname(__file__), "..", "..",
            "sales_commission_management", "sales_performance",
            "performance_achievement_snapshot_service.py",
        )
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        for forbidden in ("_measure_performance_target", "_gross_profit_facts", "record_target_measurement", "Sales Invoice"):
            self.assertNotIn(forbidden, source)



    # --- B2.2.4 revision lineage tests ---

    def test_create_successor_snapshot(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap1_name = svc.create_achievement_snapshot(self.target.name)
        snap1 = frappe.get_doc("Performance Achievement Snapshot", snap1_name)
        snap1.reviewed_by = "Guest"
        snap1.flags.from_review_action = True
        snap1.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap1.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap1)
        snap1.save(ignore_permissions=True)
        snap1.submit()
        snap2_name = svc.create_successor_snapshot(snap1_name)
        snap2 = frappe.get_doc("Performance Achievement Snapshot", snap2_name)
        self.assertEqual(snap2.supersedes_snapshot, snap1_name)
        self.assertEqual(snap2.revision_no, snap1.revision_no + 1)
        self.assertEqual(snap2.performance_target, snap1.performance_target)
        # previous remains unchanged
        snap1.reload()
        self.assertEqual(snap1.docstatus, 1)

    def test_successor_from_non_submitted_rejected(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap1_name = svc.create_achievement_snapshot(self.target.name)
        with self.assertRaises(frappe.ValidationError):
            svc.create_successor_snapshot(snap1_name)

    def test_self_referencing_lineage_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap = self._snapshot(proj).insert(ignore_permissions=True)
        snap.supersedes_snapshot = snap.name
        with self.assertRaises(frappe.ValidationError):
            snap.save(ignore_permissions=True)

    def test_cross_target_lineage_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap1 = self._snapshot(proj).insert(ignore_permissions=True)
        # second target
        target2 = frappe.get_doc(
            {
                "doctype": "Performance Target",
                "performance_plan": self.plan.name,
                "plan_version": self.version.name,
                "owner_type": "Sales Person",
                "target_owner": self.sales_person,
                "metric": "Net Sales",
                "measurement_basis": "Direct Sales Credit",
                "target_value": 500,
                "currency": "USD",
                "period_from": "2026-01-01",
                "period_to": "2026-12-31",
            }
        ).insert(ignore_permissions=True)
        proj2 = self._projection()
        proj2.performance_target = target2.name
        proj2.active_projection_key = target2.name
        proj2.insert(ignore_permissions=True)
        snap2 = self._snapshot(proj2).insert(ignore_permissions=True)
        snap2.performance_target = self.target.name
        snap2.supersedes_snapshot = snap1.name
        with self.assertRaises(frappe.ValidationError):
            snap2.save(ignore_permissions=True)

    def test_cyclic_lineage_rejected(self):
        proj = self._projection().insert(ignore_permissions=True)
        snap1 = self._snapshot(proj).insert(ignore_permissions=True)
        snap2 = self._snapshot(proj, revision_no=2, supersedes_snapshot=snap1.name).insert(ignore_permissions=True)
        # make snap1 point back to snap2 -> cycle
        snap1.supersedes_snapshot = snap2.name
        with self.assertRaises(frappe.ValidationError):
            snap1.save(ignore_permissions=True)

    def test_monotonic_revision_no_reuse(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._projection().insert(ignore_permissions=True)
        snap1_name = svc.create_achievement_snapshot(self.target.name)
        snap1 = frappe.get_doc("Performance Achievement Snapshot", snap1_name)
        snap1.reviewed_by = "Guest"
        snap1.flags.from_review_action = True
        snap1.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap1.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap1)
        snap1.save(ignore_permissions=True)
        snap1.submit()
        svc.revoke_snapshot(snap1.name, "test")
        # new snapshot should get revision 2, not reuse 1
        snap2_name = svc.create_achievement_snapshot(self.target.name)
        snap2 = frappe.get_doc("Performance Achievement Snapshot", snap2_name)
        self.assertEqual(snap2.revision_no, 2)

    def test_revision_lineage_no_commission_dependency(self):
        import os
        path = os.path.join(
            os.path.dirname(__file__), "..", "..",
            "sales_commission_management", "sales_performance",
            "performance_achievement_snapshot_service.py",
        )
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        for forbidden in ("commission_entry", "commission_target", "commission_plan", "Commission Entry", "Commission Target"):
            self.assertNotIn(forbidden, source)

    # --- Static dependency guard ---

    def test_no_commission_dependency(self):
        import os
        path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "sales_commission_management",
            "sales_performance",
            "performance_achievement_snapshot_service.py",
        )
        if not os.path.exists(path):
            self.skipTest("snapshot service not implemented yet (B2.2 tests-first)")
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        for forbidden in ("commission_entry", "commission_target", "commission_plan", "Commission Entry", "Commission Target"):
            self.assertNotIn(forbidden, source)


class TestSegregationOfDuties(_BaseTestCase):
    """B2.4.2.2.1 — Segregation of duties and native submission tests."""

    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "SoD Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}]',
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "SoD Test SP"})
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

    def _make_projection(self):
        proj = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": self.target.name,
                "target_version": self.version.name,
                "achieved_amount": 1000,
                "achieved_quantity": 10,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "coverage_established_on": "2026-06-30 23:59:59",
                "event_set_hash": "EVT-HASH-SOD",
                "measurement_evidence_hash": "EVID-HASH-SOD",
                "aggregation_version": "agg-v1",
                "config_hash": "CFG-1",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        proj.flags.from_measurement_rebuild = True
        proj.insert(ignore_permissions=True)
        return proj

    def _make_snapshot(self, proj):
        snap = frappe.get_doc(
            {
                "doctype": "Performance Achievement Snapshot",
                "performance_achievement": proj.name,
                "performance_target": proj.performance_target,
                "plan_version": proj.target_version,
                "config_hash": proj.config_hash,
                "company": None,
                "owner_type": "Sales Person",
                "target_owner": self.sales_person,
                "metric": "Net Sales",
                "measurement_basis": "Direct Sales Credit",
                "period_from": "2026-01-01",
                "period_to": "2026-12-31",
                "target_value": 1000,
                "achieved_amount": proj.achieved_amount,
                "achieved_quantity": proj.achieved_quantity,
                "currency": "USD",
                "uom": "Nos",
                "attainment_raw_pct": 100.0,
                "attainment_pct": 100.0,
                "measurement_status": proj.measurement_status,
                "coverage_status": proj.coverage_status,
                "active_event_count": 2,
                "complete_event_count": 2,
                "incomplete_event_count": 0,
                "error_event_count": 0,
                "effective_cutoff": "2026-06-30 23:59:59",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "event_set_hash": proj.event_set_hash,
                "measurement_evidence_hash": proj.measurement_evidence_hash,
                "aggregation_version": proj.aggregation_version,
                "coverage_established_on": "2026-06-30 23:59:59",
                "revision_no": 1,
            }
        )
        snap.insert(ignore_permissions=True)
        return snap

    def test_reviewer_cannot_submit_own_snapshot(self):
        """SoD: reviewer != submitter."""
        proj = self._make_projection()
        snap = self._make_snapshot(proj)
        snap.reviewed_by = frappe.session.user
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        with self.assertRaises(frappe.PermissionError):
            snap.submit()

    def test_modification_after_submission_denied(self):
        """Submitted Snapshot is immutable."""
        proj = self._make_projection()
        snap = self._make_snapshot(proj)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        self.assertEqual(snap.docstatus, 1)
        snap.achieved_amount = 999
        with self.assertRaises(frappe.ValidationError):
            snap.save(ignore_permissions=True)

    def test_successful_submission_records_audit_metadata(self):
        """Native submit records approver, timestamp, evidence hash."""
        proj = self._make_projection()
        snap = self._make_snapshot(proj)
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        snap.submit()
        self.assertEqual(snap.docstatus, 1)
        snap.reload()
        self.assertEqual(snap.docstatus, 1)
        self.assertEqual(snap.approved_by, frappe.session.user)
        self.assertTrue(snap.approved_on)
        self.assertEqual(snap.approved_evidence_hash, snap.measurement_evidence_hash)


class TestNativeSubmissionAuthority(_BaseTestCase):
    """B2.4.2.2.2 — Native submission authority tests (tests first)."""

    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Native Sub Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}]',
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Native Sub SP"})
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

    def _make_projection(self):
        proj = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": self.target.name,
                "target_version": self.version.name,
                "achieved_amount": 1000,
                "achieved_quantity": 10,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "coverage_established_on": "2026-06-30 23:59:59",
                "event_set_hash": "EVT-HASH-NATIVE",
                "measurement_evidence_hash": "EVID-HASH-NATIVE",
                "aggregation_version": "agg-v1",
                "config_hash": "CFG-1",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        proj.flags.from_measurement_rebuild = True
        proj.insert(ignore_permissions=True)
        return proj

    def _make_reviewed_snapshot(self, proj):
        snap = frappe.get_doc(
            {
                "doctype": "Performance Achievement Snapshot",
                "performance_achievement": proj.name,
                "performance_target": proj.performance_target,
                "plan_version": proj.target_version,
                "config_hash": proj.config_hash,
                "company": None,
                "owner_type": "Sales Person",
                "target_owner": self.sales_person,
                "metric": "Net Sales",
                "measurement_basis": "Direct Sales Credit",
                "period_from": "2026-01-01",
                "period_to": "2026-12-31",
                "target_value": 1000,
                "achieved_amount": proj.achieved_amount,
                "achieved_quantity": proj.achieved_quantity,
                "currency": "USD",
                "uom": "Nos",
                "attainment_raw_pct": 100.0,
                "attainment_pct": 100.0,
                "measurement_status": proj.measurement_status,
                "coverage_status": proj.coverage_status,
                "active_event_count": 2,
                "complete_event_count": 2,
                "incomplete_event_count": 0,
                "error_event_count": 0,
                "effective_cutoff": "2026-06-30 23:59:59",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "event_set_hash": proj.event_set_hash,
                "measurement_evidence_hash": proj.measurement_evidence_hash,
                "aggregation_version": proj.aggregation_version,
                "coverage_established_on": "2026-06-30 23:59:59",
                "revision_no": 1,
            }
        )
        snap.insert(ignore_permissions=True)
        # Low-level reviewed fixture (not an end-to-end review operation).
        # Establishes review metadata and hash directly for test setup.
        snap.reviewed_by = "Guest"
        snap.flags.from_review_action = True
        snap.reviewed_on = frappe.utils.now()
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap.reviewed_snapshot_hash = svc.make_measurement_evidence_hash(snap)
        snap.save(ignore_permissions=True)
        return snap

    def test_submit_without_reviewer_denied(self):
        """Missing reviewer identity -> Denied."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        # Clear reviewed_by
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "reviewed_by", None, update_modified=False)
        snap.reload()
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_submit_without_review_timestamp_denied(self):
        """Missing review timestamp -> Denied."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "reviewed_on", None, update_modified=False)
        snap.reload()
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_submit_without_reviewed_hash_denied(self):
        """Missing reviewed evidence hash -> Denied."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "reviewed_snapshot_hash", None, update_modified=False)
        snap.reload()
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_submit_with_invalid_reviewed_hash_denied(self):
        """Invalid reviewed evidence hash -> Denied."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "reviewed_snapshot_hash", "INVALID-HASH", update_modified=False)
        snap.reload()
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_submit_evidence_tampered_in_memory_denied(self):
        """Snapshot evidence modified in memory after review -> Denied."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        snap.achieved_amount = 9999
        with self.assertRaises(frappe.ValidationError):
            snap.submit()

    def test_failed_submission_leaves_draft(self):
        """Failed submission: no partial approval metadata, remains Draft."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        # Tamper evidence to cause failure
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "reviewed_snapshot_hash", "BAD-HASH", update_modified=False)
        snap.reload()
        with self.assertRaises(frappe.ValidationError):
            snap.submit()
        snap.reload()
        self.assertEqual(snap.docstatus, 0)
        self.assertFalse(snap.approved_by)
        self.assertFalse(snap.approved_on)
        self.assertFalse(snap.approved_evidence_hash)

    def test_persisted_reviewer_identity_tampered_denied(self):
        """Persisted reviewer identity changed to submitter -> Denied."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        # Tamper reviewed_by to match submitter
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "reviewed_by", frappe.session.user, update_modified=False)
        snap.reload()
        with self.assertRaises(frappe.PermissionError):
            snap.submit()
        snap.reload()
        self.assertEqual(snap.docstatus, 0)
        self.assertFalse(snap.approved_by)

    def test_successful_submission_records_audit(self):
        """Successful native submit records correct audit metadata."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        snap.submit()
        self.assertEqual(snap.docstatus, 1)
        snap.reload()
        self.assertEqual(snap.docstatus, 1)
        self.assertEqual(snap.approved_by, frappe.session.user)
        self.assertTrue(snap.approved_on)
        self.assertEqual(snap.approved_evidence_hash, snap.measurement_evidence_hash)


    def test_native_cancellation_succeeds_for_authorized_user(self):
        """Native cancel by authorized user succeeds via controller hook."""
        proj = self._make_projection()
        snap = self._make_reviewed_snapshot(proj)
        snap.submit()
        frappe.db.set_value("Performance Achievement Snapshot", snap.name, "cancellation_reason", "Test", update_modified=False)
        snap.reload()
        snap.cancel()
        self.assertEqual(snap.docstatus, 2)
        self.assertEqual(snap.cancelled_by, frappe.session.user)


class TestReviewIntegrity(_BaseTestCase):
    """B2.4.2.1 regression: review-time projection validation."""

    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Review Int Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}]',
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Review Int SP"})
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

    def _make_projection(self):
        proj = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": self.target.name,
                "target_version": self.version.name,
                "achieved_amount": 1000,
                "achieved_quantity": 10,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "coverage_established_on": "2026-06-30 23:59:59",
                "event_set_hash": "EVT-HASH-RI",
                "measurement_evidence_hash": "EVID-HASH-RI",
                "aggregation_version": "agg-v1",
                "config_hash": "CFG-1",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        proj.flags.from_measurement_rebuild = True
        proj.insert(ignore_permissions=True)
        return proj

    def test_review_rejects_mismatched_target(self):
        """Review rejects Snapshot whose performance_target differs from projection."""
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._make_projection()
        snap_name = svc.create_achievement_snapshot(self.target.name)
        # Tamper performance_target on the snapshot
        frappe.db.set_value("Performance Achievement Snapshot", snap_name, "performance_target", "PT-NONEXISTENT", update_modified=False)
        with self.assertRaises(frappe.ValidationError):
            svc.review_snapshot(snap_name)
        # Verify no review metadata was left behind
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        self.assertFalse(snap.reviewed_by)
        self.assertFalse(snap.reviewed_on)
        self.assertFalse(snap.reviewed_snapshot_hash)

    def test_review_rejects_tampered_achieved_amount(self):
        """Review rejects Snapshot with altered achieved_amount."""
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = self._make_projection()
        snap_name = svc.create_achievement_snapshot(self.target.name)
        frappe.db.set_value("Performance Achievement Snapshot", snap_name, "achieved_amount", 9999, update_modified=False)
        with self.assertRaises(frappe.ValidationError):
            svc.review_snapshot(snap_name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        self.assertFalse(snap.reviewed_by)
        self.assertFalse(snap.reviewed_on)
        self.assertFalse(snap.reviewed_snapshot_hash)


class TestReviewMissingField(_BaseTestCase):
    """B2.4.2.1.15 — Review rejects missing required Projection field."""

    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Missing Field Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}]',
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "MF Test SP"})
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

    def test_review_rejects_missing_projection_field(self):
        """Review rejects when a required Projection field is missing from DB row."""
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        proj = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": self.target.name,
                "target_version": self.version.name,
                "achieved_amount": 1000,
                "achieved_quantity": 10,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "coverage_established_on": "2026-06-30 23:59:59",
                "event_set_hash": "EVT-HASH-MF",
                "measurement_evidence_hash": "EVID-HASH-MF",
                "aggregation_version": "agg-v1",
                "config_hash": "CFG-1",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        proj.flags.from_measurement_rebuild = True
        proj.insert(ignore_permissions=True)
        snap_name = svc.create_achievement_snapshot(self.target.name)
        # Patch frappe.db.sql to return a row without achieved_amount
        original_sql = frappe.db.sql
        def patched_sql(query, *args, **kwargs):
            if "tabPerformance Achievement" in str(query) and "for update" in str(query):
                rows = original_sql(query, *args, **kwargs)
                if rows and kwargs.get("as_dict"):
                    # Remove achieved_amount from the row
                    for r in rows:
                        if hasattr(r, "achieved_amount"):
                            del r["achieved_amount"]
                return rows
            return original_sql(query, *args, **kwargs)
        frappe.db.sql = patched_sql
        try:
            with self.assertRaises(frappe.ValidationError):
                svc.review_snapshot(snap_name)
        finally:
            frappe.db.sql = original_sql
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        self.assertFalse(snap.reviewed_by)
        self.assertFalse(snap.reviewed_on)
        self.assertFalse(snap.reviewed_snapshot_hash)


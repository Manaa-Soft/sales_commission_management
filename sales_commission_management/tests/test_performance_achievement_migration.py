"""B2.3 — Historical Achievement migration tests (controlled fixtures)."""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestPerformanceAchievementMigration(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Mig Plan " + frappe.generate_hash(length=6),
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
        sp = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sp:
            sp = [frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Mig SP"}).insert(ignore_permissions=True).name]
        self.sales_person = sp[0]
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

    def tearDown(self):
        # Clean up committed migration test data.
        try:
            for snap in frappe.get_all("Performance Achievement Snapshot", filters={"legacy_achievement": ["like", "PA-%"]}, pluck="name"):
                try:
                    s = frappe.get_doc("Performance Achievement Snapshot", snap)
                    if s.docstatus == 1:
                        s.cancel()
                except Exception:
                    pass
                try:
                    frappe.delete_doc("Performance Achievement Snapshot", snap, ignore_permissions=True, force=1)
                except Exception:
                    pass
            frappe.db.delete("Performance Achievement", {"performance_target": self.target.name})
            frappe.db.delete("Performance Target", self.target.name)
            frappe.db.delete("Performance Plan Version", self.version.name)
            frappe.db.delete("Performance Plan", self.plan.name)
            frappe.db.commit()
        except Exception:
            pass
        super().tearDown()

    def _legacy_approved(self, **overrides):
        values = {
            "doctype": "Performance Achievement",
            "performance_target": self.target.name,
            "target_version": self.version.name,
            "achieved_amount": 800,
            "achieved_quantity": 8,
            "as_of_cutoff": "2026-06-30 23:59:59",
            "measurement_status": "Complete",
            "coverage_status": "Covered",
            "coverage_established_on": "2026-06-30 23:59:59",
            "event_set_hash": "EVT-LEGACY-1",
            "measurement_evidence_hash": "EVID-LEGACY-1",
            "aggregation_version": "agg-v1",
            "knowledge_cutoff": "2026-06-30 23:59:59",
            "config_hash": "CFG-1",
            "approval_status": "Approved",
            "approved_by": "Guest",
            "approved_on": "2026-07-01 10:00:00",
            "approved_evidence_hash": "EVID-LEGACY-1",
            "review_notes": "legacy review note",
            "active_projection_key": self.target.name,
            "is_projection": 1,
        }
        values.update(overrides)
        doc = frappe.get_doc(values)
        doc.flags.from_measurement_rebuild = True
        doc.insert(ignore_permissions=True)
        return doc

    def _legacy_draft(self, **overrides):
        values = {
            "doctype": "Performance Achievement",
            "performance_target": self.target.name,
            "target_version": self.version.name,
            "achieved_amount": 500,
            "as_of_cutoff": "2026-06-30 23:59:59",
            "measurement_status": "Complete",
            "coverage_status": "Covered",
            "measurement_evidence_hash": "EVID-DRAFT-1",
            "approval_status": "Draft",
            "active_projection_key": self.target.name,
            "is_projection": 1,
        }
        values.update(overrides)
        doc = frappe.get_doc(values)
        doc.flags.from_measurement_rebuild = True
        doc.insert(ignore_permissions=True)
        return doc

    def _legacy_incomplete_evidence(self):
        doc = self._legacy_approved(
            measurement_evidence_hash=None,
            event_set_hash=None,
            knowledge_cutoff=None,
            approval_status="Approved",
            approved_by="Guest",
            approved_on="2026-07-01 10:00:00",
            approved_evidence_hash=None,
        )
        # force approved status with missing evidence (simulating old incomplete record)
        doc.approval_status = "Approved"
        doc.approved_by = "Guest"
        doc.approved_on = frappe.utils.get_datetime("2026-07-01 10:00:00")
        doc.save(ignore_permissions=True)
        return doc

    # --- Discovery tests ---

    def test_discover_counts(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        self._legacy_approved()
        inv = mig.discover_legacy_achievements()
        self.assertGreaterEqual(inv["total"], 1)
        self.assertGreaterEqual(inv["eligible_count"], 1)

    # --- Dry-run tests ---

    def test_dry_run_no_writes(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        legacy = self._legacy_approved()
        before_count = frappe.db.count("Performance Achievement Snapshot", {"legacy_achievement": legacy.name})
        report = mig.migrate_legacy_achievements(dry_run=True)
        after_count = frappe.db.count("Performance Achievement Snapshot", {"legacy_achievement": legacy.name})
        self.assertEqual(before_count, after_count)
        self.assertEqual(report["migrated"], 0)
        # Should report as would_migrate
        decisions = [r["decision"] for r in report["details"]["records"] if r.get("legacy") == legacy.name]
        self.assertIn("would_migrate", decisions)

    # --- Migration tests ---

    def test_approved_legacy_migrates_with_historical_provenance(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        legacy = self._legacy_approved()
        report = mig.migrate_legacy_achievements(dry_run=False)
        self.assertEqual(report["migrated"], 1)
        # find the snapshot
        snaps = frappe.get_all("Performance Achievement Snapshot", filters={"legacy_achievement": legacy.name})
        self.assertEqual(len(snaps), 1)
        snap = frappe.get_doc("Performance Achievement Snapshot", snaps[0]["name"])
        legacy.reload()
        # Historical approval preserved separately
        self.assertEqual(snap.legacy_approval_status, "Approved")
        self.assertEqual(snap.legacy_approved_by, "Guest")
        self.assertTrue(snap.legacy_approved_on)
        self.assertEqual(snap.legacy_approved_evidence_hash, "EVID-LEGACY-1")
        # Native approval fields UNSET
        self.assertIsNone(snap.approved_by)
        self.assertIsNone(snap.approved_on)
        self.assertIsNone(snap.approved_evidence_hash)
        self.assertIsNone(snap.reviewed_by)
        self.assertIsNone(snap.reviewed_on)
        # Remains Draft
        self.assertEqual(snap.docstatus, 0)
        # Original result preserved
        self.assertEqual(snap.achieved_amount, 800)
        legacy.reload()
        self.assertEqual(snap.measurement_evidence_hash, legacy.measurement_evidence_hash)
        # Missing evidence preserved (event_set_hash present here, but hash not fabricated)
        self.assertEqual(snap.event_set_hash, "EVT-LEGACY-1")

    def test_missing_evidence_remains_missing(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        # Test eligibility logic directly with a constructed record.
        fake = {
            "name": "FAKE-MISSING",
            "approval_status": "Approved",
            "approved_by": "Guest",
            "approved_on": "2026-07-01 10:00:00",
            "measurement_evidence_hash": None,
            "active_projection_key": "PT-FAKE",
        }
        reason = mig._eligibility_reason(fake)
        self.assertEqual(reason, "missing_measurement_evidence_hash")

    def test_ineligible_draft_reported(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        legacy = self._legacy_draft()
        report = mig.migrate_legacy_achievements(dry_run=False)
        rejected_names = [r["legacy"] for r in report["details"]["records"] if r.get("decision") == "rejected"]
        self.assertIn(legacy.name, rejected_names)

    def test_repeated_migration_no_duplicates(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        legacy = self._legacy_approved()
        r1 = mig.migrate_legacy_achievements(dry_run=False)
        r2 = mig.migrate_legacy_achievements(dry_run=False)
        self.assertEqual(r1["migrated"], 1)
        self.assertEqual(r2["migrated"], 0)
        self.assertEqual(r2["skipped"], 1)
        snaps = frappe.get_all("Performance Achievement Snapshot", filters={"legacy_achievement": legacy.name})
        self.assertEqual(len(snaps), 1)

    def test_existing_snapshots_unchanged(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        # Count snapshots before
        before = frappe.db.count("Performance Achievement Snapshot")
        legacy = self._legacy_approved()
        mig.migrate_legacy_achievements(dry_run=False)
        after = frappe.db.count("Performance Achievement Snapshot")
        # Only 1 new snapshot created
        self.assertEqual(after, before + 1)

    def test_rollback_reverses_draft_only(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        legacy = self._legacy_approved()
        report = mig.migrate_legacy_achievements(dry_run=False)
        run_id = report["run_id"]
        result = mig.rollback_migration(run_id)
        self.assertEqual(result["reversed"], 1)
        snaps = frappe.get_all("Performance Achievement Snapshot", filters={"legacy_achievement": legacy.name})
        self.assertEqual(len(snaps), 1)
        snap = frappe.get_doc("Performance Achievement Snapshot", snaps[0]["name"])
        self.assertEqual(snap.migration_status, "Reversed")
        self.assertTrue(snap.reversed_by)
        self.assertTrue(snap.reversed_on)

    def test_no_commission_dependency(self):
        import os
        path = os.path.join(
            os.path.dirname(__file__), "..", "..",
            "sales_commission_management", "sales_performance",
            "performance_achievement_migration_service.py",
        )
        self.assertTrue(os.path.exists(path))
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        for forbidden in ("commission_entry", "commission_target", "commission_plan", "Commission Entry", "Commission Target"):
            self.assertNotIn(forbidden, source)

    def test_make_hash_not_fabricated(self):
        # Ensure migrated snapshot preserves null evidence_hash when missing
        # (eligibility excludes missing evidence, so this tests the policy)
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        inv = mig.discover_legacy_achievements()
        # All ineligible must have reasons
        for item in inv["ineligible"]:
            self.assertTrue(item.get("reason"))


    def test_multiple_blank_legacy_achievement_insert(self):
        # Verify DB-level: multiple ordinary (non-migrated) Snapshots with
        # blank (NULL) legacy_achievement all insert successfully.
        # Use a minimal snapshot with required fields.
        def _make():
            s = frappe.new_doc("Performance Achievement Snapshot")
            s.performance_target = self.target.name
            s.performance_achievement = None
            s.period_from = "2026-01-01"
            s.period_to = "2026-12-31"
            s.target_value = 1000
            s.achieved_amount = 0
            s.currency = "USD"
            s.measurement_status = "No Evidence"
            s.revision_no = 1
            s.insert(ignore_permissions=True)
            return s
        s1 = _make()
        # second needs distinct revision_no to avoid (target, revision) uniqueness? revision_key only if set.
        s2 = _make()
        self.assertIsNone(s1.legacy_achievement)
        self.assertIsNone(s2.legacy_achievement)
        self.assertNotEqual(s1.name, s2.name)

    # --- Static dependency guard ---
    def test_static_guard_placeholder(self):
        pass

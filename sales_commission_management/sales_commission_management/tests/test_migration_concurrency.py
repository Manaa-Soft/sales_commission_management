"""B2.3 migration concurrency tests (real threads, separate connections)."""

import threading

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestMigrationConcurrency(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "MigConc3 " + frappe.generate_hash(length=6),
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
            sp = [frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "MigConc3 SP"}).insert(ignore_permissions=True).name]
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
        self.legacy = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": self.target.name,
                "target_version": self.version.name,
                "achieved_amount": 800,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "coverage_established_on": "2026-06-30 23:59:59",
                "event_set_hash": "EVT-MCONC3",
                "measurement_evidence_hash": "EVID-MCONC3",
                "aggregation_version": "agg-v1",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "config_hash": "CFG-1",
                "approval_status": "Approved",
                "approved_by": "Guest",
                "approved_on": "2026-07-01 10:00:00",
                "approved_evidence_hash": "EVID-MCONC3",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        self.legacy.flags.from_measurement_rebuild = True
        self.legacy.insert(ignore_permissions=True)
        frappe.db.commit()

    def tearDown(self):
        try:
            frappe.db.delete("Performance Achievement Snapshot", {"performance_target": self.target.name})
            frappe.db.delete("Performance Achievement", {"performance_target": self.target.name})
            frappe.db.delete("Performance Target", self.target.name)
            frappe.db.delete("Performance Plan Version", self.version.name)
            frappe.db.delete("Performance Plan", self.plan.name)
            frappe.db.commit()
        except Exception:
            pass
        super().tearDown()

    def _worker(self, results, idx, site):
        frappe.init(site=site, sites_path="/home/Manaa-soft/frappe-bench/sites")
        frappe.connect()
        try:
            from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
            r = mig.migrate_legacy_achievements(dry_run=False)
            frappe.db.commit()
            results[idx] = r
        except Exception as e:
            frappe.db.rollback()
            results[idx] = ("ERR", str(e))
        finally:
            frappe.destroy()

    def test_concurrent_same_legacy(self):
        site = "manaa-soft"
        results = [None, None]
        t1 = threading.Thread(target=self._worker, args=(results, 0, site))
        t2 = threading.Thread(target=self._worker, args=(results, 1, site))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        self.assertNotIn(None, results)
        for r in results:
            self.assertFalse(isinstance(r, tuple) and r[0] == "ERR", r)
        snaps = frappe.get_all("Performance Achievement Snapshot", filters={"legacy_achievement": self.legacy.name})
        self.assertEqual(len(snaps), 1)

    def test_unique_key_conflict_returns_matching_source(self):
        from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
        mig.migrate_legacy_achievements(dry_run=False)
        frappe.db.commit()
        snap_name = mig._migrate_one(self.legacy.name)
        snaps = frappe.get_all("Performance Achievement Snapshot", filters={"legacy_achievement": self.legacy.name})
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["name"], snap_name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
        self.assertEqual(snap.legacy_achievement, self.legacy.name)
        self.assertEqual(snap.migration_status, "Migrated")
        self.assertTrue(snap.migration_run)
        self.assertEqual(snap.aggregation_version, "agg-v1")

    def test_blank_legacy_achievement_multiple_insert(self):
        s1 = frappe.new_doc("Performance Achievement Snapshot")
        s1.performance_target = self.target.name
        s1.period_from = "2026-01-01"
        s1.period_to = "2026-12-31"
        s1.target_value = 1000
        s1.achieved_amount = 0
        s1.currency = "USD"
        s1.measurement_status = "No Evidence"
        s1.revision_no = 80
        s1.insert(ignore_permissions=True)
        s2 = frappe.new_doc("Performance Achievement Snapshot")
        s2.performance_target = self.target.name
        s2.period_from = "2026-01-01"
        s2.period_to = "2026-12-31"
        s2.target_value = 1000
        s2.achieved_amount = 0
        s2.currency = "USD"
        s2.measurement_status = "No Evidence"
        s2.revision_no = 81
        s2.insert(ignore_permissions=True)
        frappe.db.commit()
        self.assertIsNone(s1.legacy_achievement)
        self.assertIsNone(s2.legacy_achievement)
        self.assertNotEqual(s1.name, s2.name)

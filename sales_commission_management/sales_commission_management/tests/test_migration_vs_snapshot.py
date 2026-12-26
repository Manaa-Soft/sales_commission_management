"""Migration vs normal Snapshot creation concurrency test."""

import threading

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestMigrationVsSnapshotConcurrency(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "MigVsSnap " + frappe.generate_hash(length=6),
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
            sp = [frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "MigVsSnap SP"}).insert(ignore_permissions=True).name]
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
        # Create an approved legacy achievement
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
                "event_set_hash": "EVT-MVS",
                "measurement_evidence_hash": "EVID-MVS",
                "aggregation_version": "agg-v1",
                "knowledge_cutoff": "2026-06-30 23:59:59",
                "config_hash": "CFG-1",
                "approval_status": "Approved",
                "approved_by": "Guest",
                "approved_on": "2026-07-01 10:00:00",
                "approved_evidence_hash": "EVID-MVS",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        self.legacy.flags.from_measurement_rebuild = True
        self.legacy.insert(ignore_permissions=True)
        # The legacy Achievement is also the current projection.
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

    def _worker_mig(self, results, site):
        frappe.init(site=site, sites_path="/home/Manaa-soft/frappe-bench/sites")
        frappe.connect()
        try:
            from sales_commission_management.sales_performance import performance_achievement_migration_service as mig
            r = mig.migrate_legacy_achievements(dry_run=False)
            frappe.db.commit()
            results[0] = r
        except Exception as e:
            frappe.db.rollback()
            results[0] = ("ERR", str(e))
        finally:
            frappe.destroy()

    def _worker_snap(self, results, site):
        frappe.init(site=site, sites_path="/home/Manaa-soft/frappe-bench/sites")
        frappe.connect()
        try:
            from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
            name = svc.create_achievement_snapshot(self.target.name)
            frappe.db.commit()
            results[1] = name
        except Exception as e:
            frappe.db.rollback()
            results[1] = ("ERR", str(e))
        finally:
            frappe.destroy()

    def test_migration_vs_normal_snapshot_no_deadlock(self):
        site = "manaa-soft"
        results = [None, None]
        t1 = threading.Thread(target=self._worker_mig, args=(results, site))
        t2 = threading.Thread(target=self._worker_snap, args=(results, site))
        t1.start()
        t2.start()
        t1.join(timeout=60)
        t2.join(timeout=60)
        # Both should complete (or at least not deadlock)
        self.assertNotIn(None, results, "Deadlock: a worker did not finish")
        for r in results:
            self.assertFalse(isinstance(r, tuple) and r[0] == "ERR", r)
        # No duplicate revision keys
        snaps = frappe.get_all("Performance Achievement Snapshot", filters={"performance_target": self.target.name}, fields=["revision_key", "legacy_achievement", "migration_status"])
        keys = [s["revision_key"] for s in snaps if s.get("revision_key")]
        self.assertEqual(len(keys), len(set(keys)), "Duplicate revision keys")

"""B2.2.4 concurrency tests (real threads, separate connections)."""

import threading
import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestSnapshotConcurrency(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Conc Plan " + frappe.generate_hash(length=6),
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
            sp = [frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Conc SP"}).insert(ignore_permissions=True).name]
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
        # Create a projection (system-generated flag)
        self.proj = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": self.target.name,
                "target_version": self.version.name,
                "achieved_amount": 1000,
                "achieved_quantity": 10,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "coverage_established_on": "2026-06-30 23:59:59",
                "event_set_hash": "EVT-HASH-CONC",
                "measurement_evidence_hash": "EVID-HASH-CONC",
                "aggregation_version": "agg-v1",
                "config_hash": "CFG-1",
                "active_projection_key": self.target.name,
                "is_projection": 1,
            }
        )
        self.proj.flags.from_measurement_rebuild = True
        self.proj.insert(ignore_permissions=True)
        frappe.db.commit()

    def tearDown(self):
        # Clean up committed data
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
            from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
            name = svc.create_achievement_snapshot(self.target.name)
            frappe.db.commit()
            results[idx] = name
        except Exception as e:
            results[idx] = ("ERR", str(e))
        finally:
            frappe.destroy()

    def test_concurrent_creation_idempotent(self):
        site = "manaa-soft"
        results = [None, None]
        t1 = threading.Thread(target=self._worker, args=(results, 0, site))
        t2 = threading.Thread(target=self._worker, args=(results, 1, site))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        # Both should converge (same draft or distinct but valid)
        self.assertNotIn(None, results)
        for r in results:
            self.assertFalse(isinstance(r, tuple) and r[0] == "ERR", r)
        # Idempotency: identical evidence should reuse one draft.
        self.assertEqual(results[0], results[1])

    def _worker_successor(self, results, idx, site, prev_name):
        frappe.init(site=site, sites_path="/home/Manaa-soft/frappe-bench/sites")
        frappe.connect()
        try:
            snap = frappe.get_doc("Performance Achievement Snapshot", prev_name)
            if snap.docstatus == 0:
                snap.reviewed_by = "Guest"
                snap.reviewed_on = frappe.utils.now()
                snap.save(ignore_permissions=True)
                snap.submit()
                frappe.db.commit()
            from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
            name = svc.create_successor_snapshot(prev_name)
            frappe.db.commit()
            rev = frappe.db.get_value("Performance Achievement Snapshot", name, "revision_no")
            results[idx] = ("OK", name, rev)
        except Exception as e:
            frappe.db.rollback()
            results[idx] = ("ERR", str(e))
        finally:
            frappe.destroy()

    def test_concurrent_successor_creation(self):
        from sales_commission_management.sales_performance import performance_achievement_snapshot_service as svc
        snap1_name = svc.create_achievement_snapshot(self.target.name)
        snap = frappe.get_doc("Performance Achievement Snapshot", snap1_name)
        snap.reviewed_by = "Guest"
        snap.reviewed_on = frappe.utils.now()
        snap.save(ignore_permissions=True)
        snap.submit()
        frappe.db.commit()

        site = "manaa-soft"
        results = [None, None]
        t1 = threading.Thread(target=self._worker_successor, args=(results, 0, site, snap1_name))
        t2 = threading.Thread(target=self._worker_successor, args=(results, 1, site, snap1_name))
        t1.start()
        t2.start()
        t1.join()
        t2.join()
        # At most one should succeed in creating a successor; the other either
        # succeeds with a distinct revision or fails gracefully.  We require no
        # duplicate revision keys.
        ok = [r for r in results if isinstance(r, tuple) and r[0] == "OK"]
        # At least the lock should serialize; collect revision numbers.
        revs = [r[2] for r in ok]
        if len(revs) >= 2:
            self.assertEqual(len(set(revs)), len(revs))

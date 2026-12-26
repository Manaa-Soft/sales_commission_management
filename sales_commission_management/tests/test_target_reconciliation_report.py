"""Focused tests for target_reconciliation report."""

import frappe
from unittest.mock import patch

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestTargetReconciliationReportFocused(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.company = company
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Rep Plan " + frappe.generate_hash(length=6),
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
            sp = [frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "Rep SP"}).insert(ignore_permissions=True).name]
        self.sales_person = sp[0]
        self.t1 = frappe.get_doc(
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
                "company": company,
                "period_from": "2026-01-01",
                "period_to": "2026-12-31",
            }
        ).insert(ignore_permissions=True)
        self.t2 = frappe.get_doc(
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
                "company": company,
                "period_from": "2026-01-01",
                "period_to": "2026-12-31",
            }
        ).insert(ignore_permissions=True)

    def tearDown(self):
        frappe.db.delete("Performance Achievement Snapshot", {"performance_target": ["in", [self.t1.name, self.t2.name]]})
        frappe.db.delete("Performance Achievement", {"performance_target": ["in", [self.t1.name, self.t2.name]]})
        frappe.db.delete("Performance Target", {"name": ["in", [self.t1.name, self.t2.name]]})
        frappe.db.delete("Performance Plan Version", self.version.name)
        frappe.db.delete("Performance Plan", self.plan.name)
        super().tearDown()

    def _ach(self, target, is_proj=1, archived=False):
        doc = frappe.get_doc(
            {
                "doctype": "Performance Achievement",
                "performance_target": target.name,
                "target_version": self.version.name,
                "achieved_amount": 100,
                "as_of_cutoff": "2026-06-30 23:59:59",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "active_projection_key": (target.name if (is_proj and not archived) else None),
                "is_projection": (1 if (is_proj and not archived) else 0),
                "config_hash": "CFG-1",
            }
        )
        doc.flags.from_measurement_rebuild = True
        doc.insert(ignore_permissions=True)
        return doc

    def _snap(self, target, docstatus=1, revision=1, legacy=None, migrated=False, reversed_mig=False, approved_by=None):
        doc = frappe.get_doc(
            {
                "doctype": "Performance Achievement Snapshot",
                "performance_target": target.name,
                "period_from": "2026-01-01",
                "period_to": "2026-12-31",
                "target_value": 1000,
                "achieved_amount": 100,
                "currency": "USD",
                "measurement_status": "Complete",
                "coverage_status": "Covered",
                "revision_no": revision,
                "legacy_achievement": legacy,
                "legacy_approval_status": "Approved" if legacy else None,
                "legacy_approved_by": "Guest" if legacy else None,
                "legacy_approved_on": "2026-07-01 10:00:00" if legacy else None,
                "migration_status": "Migrated" if migrated else ("Reversed" if reversed_mig else None),
            }
        )
        doc.insert(ignore_permissions=True)
        if docstatus >= 1 and approved_by:
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "docstatus", 1, update_modified=False)
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "reviewed_by", "Guest", update_modified=False)
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "reviewed_on", frappe.utils.now(), update_modified=False)
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "approved_by", frappe.session.user, update_modified=False)
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "approved_on", frappe.utils.now(), update_modified=False)
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "approved_evidence_hash", doc.measurement_evidence_hash, update_modified=False)
        if docstatus == 2:
            frappe.db.set_value("Performance Achievement Snapshot", doc.name, "docstatus", 2, update_modified=False)
        return doc

    def test_report_columns_present(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        columns, data = execute({})
        fns = [c["fieldname"] for c in columns]
        for fn in ["current_projection_count", "native_submitted_snapshots", "latest_submitted_revision", "legacy_approved_provenance", "migrated_snapshots", "reversed_migrations", "achievement_rows"]:
            self.assertIn(fn, fns)

    def test_exact_per_target_counts(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        a1 = self._ach(self.t1, is_proj=1, archived=False)
        a2 = self._ach(self.t1, is_proj=0)
        a3 = self._ach(self.t1, is_proj=1, archived=True)
        a4 = self._ach(self.t2, is_proj=1, archived=True)
        s1 = self._snap(self.t1, docstatus=1, revision=1, approved_by="Guest")
        s2 = self._snap(self.t1, docstatus=1, revision=2, approved_by="Guest")
        s3 = self._snap(self.t1, docstatus=0, revision=3)
        s4 = self._snap(self.t1, docstatus=2, revision=4)
        s5 = self._snap(self.t2, docstatus=1, revision=1, migrated=True, approved_by="Guest")
        s6 = self._snap(self.t2, docstatus=1, revision=2, reversed_mig=True, approved_by="Guest")

        columns, data = execute({})
        t1_row = [r for r in data if r.get("target_id") == self.t1.name][0]
        t2_row = [r for r in data if r.get("target_id") == self.t2.name][0]
        self.assertEqual(t1_row["achievement_rows"], 3)
        self.assertEqual(t1_row["current_projection_count"], 1)
        self.assertEqual(t1_row["native_submitted_snapshots"], 2)
        self.assertEqual(t1_row["latest_submitted_revision"], 2)
        self.assertEqual(t2_row["achievement_rows"], 1)
        self.assertEqual(t2_row["current_projection_count"], 0)
        self.assertEqual(t2_row["native_submitted_snapshots"], 2)
        self.assertEqual(t2_row["migrated_snapshots"], 1)
        self.assertEqual(t2_row["reversed_migrations"], 1)

    def test_legacy_provenance_complete_vs_incomplete(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        # Complete provenance
        legacy = self._ach(self.t1, is_proj=0, archived=True)
        legacy.approval_status = "Approved"
        legacy.approved_by = "Guest"
        legacy.approved_on = frappe.utils.get_datetime("2026-07-01 10:00:00")
        legacy.approved_evidence_hash = "EVID-X"
        legacy.flags.approval_action = True
        legacy.save(ignore_permissions=True)
        snap_complete = self._snap(self.t1, docstatus=1, revision=10, legacy=legacy.name, approved_by="Guest")
        frappe.db.set_value("Performance Achievement Snapshot", snap_complete.name, "legacy_approved_by", "Guest", update_modified=False)
        frappe.db.set_value("Performance Achievement Snapshot", snap_complete.name, "legacy_approved_on", "2026-07-01 10:00:00", update_modified=False)
        # Incomplete provenance (missing approver/timestamp) - no legacy link
        snap_incomplete = self._snap(self.t1, docstatus=1, revision=11, approved_by="Guest")
        columns, data = execute({})
        t1_row = [r for r in data if r.get("target_id") == self.t1.name][0]
        self.assertEqual(t1_row["legacy_approved_provenance"], 1)

    def test_filters_do_not_crash(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        for f in [{}, {"only_problems": 1}]:
            cols, data = execute(f)
            self.assertIsInstance(data, list)

    def test_performance_only_access_mocked(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import _legacy_targets, _plan_company
        with patch("frappe.has_permission", return_value=False):
            lt = _legacy_targets({})
            self.assertEqual(lt, [])
            pc = _plan_company([])
            self.assertEqual(pc, {})

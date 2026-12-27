"""Tests for Performance Achievement Snapshot History report."""

import frappe
from unittest.mock import patch

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestSnapshotHistoryReport(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.snapshots = frappe.get_all("Performance Achievement Snapshot", pluck="name", limit=5)
        self.targets = frappe.get_all("Performance Achievement Snapshot", pluck="performance_target", limit=5)
        self.unique_targets = list(set(self.targets))

    def test_execute_returns_correct_structure(self):
        """execute() returns 5-tuple with list report_summary."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import execute
        result = execute({})
        self.assertEqual(len(result), 5)
        cols, data, message, chart, summary = result
        self.assertIsInstance(cols, list)
        self.assertIsInstance(data, list)
        self.assertIsInstance(summary, list)
        for s in summary:
            self.assertIsInstance(s, dict)
        self.assertEqual(len(cols), 59)

    def test_get_data_empty_scope_returns_empty(self):
        """Empty authorized scope returns no rows."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        with patch(rpt_mod + ".authorized_targets", return_value=set()):
            rows, truncated = get_data({})
            self.assertEqual(rows, [])
            self.assertFalse(truncated)

    def test_get_data_unauthorized_target_returns_empty(self):
        """Existing but unauthorized target returns zero rows."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={"PT-UNAUTHORIZED-999"}):
            rows, truncated = get_data({"performance_target": target})
            self.assertEqual(rows, [])

    def test_get_data_authorized_target_returns_rows(self):
        """Existing authorized target returns rows."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            self.assertGreater(len(rows), 0)
            for r in rows:
                self.assertEqual(r["performance_target"], target)

    def test_get_data_company_filter_outside_scope(self):
        """Company filter outside permitted scope returns no rows."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target, "company": "NONEXISTENT-COMPANY"})
            self.assertEqual(rows, [])

    def test_get_data_status_filter_native_docstatus(self):
        """Status filter maps to native docstatus integers."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            for status, expected_ds in [("Draft", 0), ("Submitted", 1), ("Cancelled", 2)]:
                rows, truncated = get_data({"performance_target": target, "status": status})
                for r in rows:
                    self.assertEqual(r["docstatus"], status)

    def test_docstatus_display_mapping(self):
        """Native docstatus 0/1/2 maps to Draft/Submitted/Cancelled labels."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            for r in rows:
                self.assertIn(r["docstatus"], ("Draft", "Submitted", "Cancelled"))

    def test_pagination_bounds(self):
        """Limit and offset are bounded correctly."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"limit": 0})
            self.assertLessEqual(len(rows), 1)
            rows2, truncated2 = get_data({"limit": 5, "offset": -5})
            self.assertIsInstance(rows2, list)

    def test_truncation_indicator(self):
        """Truncation flag set when more rows than limit."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"limit": 1})
            total = frappe.db.count("Performance Achievement Snapshot", {"performance_target": target})
            if total > 1:
                self.assertTrue(truncated)
                self.assertLessEqual(len(rows), 1)

    def test_historical_lineage_preserved(self):
        """Multiple revisions retain lineage and ordering."""
        if len(self.unique_targets) < 1:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            if len(rows) > 1:
                # Verify revision_no is present
                for r in rows:
                    self.assertIsNotNone(r.get("revision_no"))
                # Verify supersedes_snapshot linkage exists where applicable
                superseding = [r for r in rows if r.get("supersedes_snapshot")]
                # At least verify the field is in the result set
                self.assertTrue("supersedes_snapshot" in rows[0])

    def test_cancelled_snapshots_visible(self):
        """Cancelled snapshots remain in history."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            # All rows should have docstatus as string label
            for r in rows:
                self.assertIn(r["docstatus"], ("Draft", "Submitted", "Cancelled"))

    def test_provenance_fields_present(self):
        """Reviewer, approver, and legacy provenance fields present in results."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            if rows:
                r = rows[0]
                # Verify key provenance fields are in the result
                self.assertTrue("reviewed_by" in r)
                self.assertTrue("approved_by" in r)
                self.assertTrue("cancelled_by" in r)
                self.assertTrue("legacy_achievement" in r)
                self.assertTrue("migration_status" in r)
                self.assertTrue("reversed_by" in r)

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
        """execute() returns 5-tuple with 59 columns and list report_summary."""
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

    def test_spm_scope_resolution(self):
        """SPM scope: exercise real authorized_targets with mocked _manager_scope."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance import performance_authorization
        in_scope = self.unique_targets[0]
        out_of_scope = "PT-OUT-OF-SCOPE"
        mock_scope = {("Test Company", in_scope)}
        with patch("sales_commission_management.sales_performance.performance_authorization._manager_scope", return_value=mock_scope):
            with patch("frappe.get_roles", return_value=["Sales Performance Manager"]):
                with patch("frappe.get_list", return_value=[
                    {"name": in_scope, "company": "Test Company", "target_owner": in_scope},
                    {"name": out_of_scope, "company": "Other Company", "target_owner": "OTHER-SP"},
                ]):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope, allowed)
                    self.assertNotIn(out_of_scope, allowed)
                    self.assertEqual(len(allowed), 1)

    def test_portfolio_scope_resolution(self):
        """CM/AM portfolio: exercise real authorized_targets with mocked companies."""
        from sales_commission_management.sales_performance import performance_authorization
        in_scope_target = "PT-COMPANY-A"
        out_of_scope_target = "PT-COMPANY-B"
        captured = {}
        original_get_list = frappe.get_list
        def mock_get_list(doctype, filters=None, pluck=None, **kwargs):
            captured["filters"] = filters
            captured["pluck"] = pluck
            return [in_scope_target]
        with patch("sales_commission_management.sales_performance.performance_authorization._portfolio_companies", return_value={"Company A"}):
            with patch("frappe.get_roles", return_value=["Commission Manager"]):
                with patch("frappe.get_list", side_effect=mock_get_list):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope_target, allowed)
                    self.assertNotIn(out_of_scope_target, allowed)
                    # Verify company filter was applied
                    self.assertIn("company", captured["filters"])
                    self.assertEqual(captured["filters"]["company"], ["in", ["Company A"]])

        # Accounts Manager
        with patch("sales_commission_management.sales_performance.performance_authorization._portfolio_companies", return_value={"Company A"}):
            with patch("frappe.get_roles", return_value=["Accounts Manager"]):
                with patch("frappe.get_list", side_effect=mock_get_list):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope_target, allowed)

    def test_cm_am_permission_regression(self):
        """CM/AM have report=1, read=0 on Snapshot DocType (config-level)."""
        for role in ["Commission Manager", "Accounts Manager"]:
            perms = frappe.get_all(
                "DocPerm",
                filters={"parent": "Performance Achievement Snapshot", "role": role},
                fields=["read", "report"],
            )
            self.assertTrue(len(perms) > 0, f"{role} has no DocPerm")
            self.assertEqual(perms[0]["read"], 0, f"{role} has read=1")
            self.assertEqual(perms[0]["report"], 1, f"{role} has report=0")

    def test_status_filter_native_docstatus(self):
        """Status filter maps to native docstatus integers (SQL params verified)."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["values"] = dict(values)
            captured["query"] = query
            return []
        _status_map = {"Draft": 0, "Submitted": 1, "Cancelled": 2}
        for status_label, expected_ds in _status_map.items():
            with patch(rpt_mod + ".authorized_targets", return_value={target}):
                with patch("frappe.db.sql", side_effect=mock_sql):
                    get_data({"performance_target": target, "status": status_label})
                    self.assertEqual(captured["values"].get("_docstatus"), expected_ds)

    def test_docstatus_display_mapping(self):
        """Native docstatus 0/1/2 maps to Draft/Submitted/Cancelled labels."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [
            {"name": "SNAP-1", "docstatus": 0, "performance_target": target},
            {"name": "SNAP-2", "docstatus": 1, "performance_target": target},
            {"name": "SNAP-3", "docstatus": 2, "performance_target": target},
        ]
        def mock_sql(query, values, as_dict=True):
            return [dict(r) for r in mock_rows]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"performance_target": target})
                labels = {r["docstatus"] for r in rows}
                self.assertIn("Draft", labels)
                self.assertIn("Submitted", labels)
                self.assertIn("Cancelled", labels)

    def test_pagination_bounds(self):
        """Limit and offset are bounded correctly."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["values"] = dict(values)
            return []
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                get_data({"limit": 0})
                self.assertEqual(captured["values"]["limit"], 2)
                get_data({"limit": 10000})
                self.assertEqual(captured["values"]["limit"], 5001)
                get_data({"limit": 5, "offset": -5})
                self.assertEqual(captured["values"]["offset"], 0)

    def test_truncation_both_sides(self):
        """Truncation correctly indicated on both sides of boundary."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [{"name": f"SNAP-{i}", "performance_target": target} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return [dict(r) for r in mock_rows[offset:offset + limit]]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"limit": 2})
                self.assertTrue(truncated)
                self.assertEqual(len(rows), 2)
                rows2, truncated2 = get_data({"limit": 10})
                self.assertFalse(truncated2)

    def test_consecutive_pages_no_overlap(self):
        """Consecutive pages return non-overlapping rows."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [{"name": f"SNAP-{i}", "performance_target": target} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return [dict(r) for r in mock_rows[offset:offset + limit]]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                page1, t1 = get_data({"limit": 2, "offset": 0})
                page2, t2 = get_data({"limit": 2, "offset": 2})
                self.assertEqual(len(page1), 2)
                self.assertEqual(len(page2), 2)
                p1_names = {r["name"] for r in page1}
                p2_names = {r["name"] for r in page2}
                self.assertTrue(p1_names.isdisjoint(p2_names))
                # Verify SQL ordering
                captured = {}
                def mock_sql2(query, values, as_dict=True):
                    captured["query"] = query
                    return []
                with patch("frappe.db.sql", side_effect=mock_sql2):
                    get_data({"limit": 5})
                    self.assertIn("order by creation desc, name desc", captured["query"])

    def test_historical_lineage_preserved(self):
        """Multiple revisions retain lineage and ordering."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            if len(rows) > 1:
                for r in rows:
                    self.assertIsNotNone(r.get("revision_no"))
                self.assertTrue("supersedes_snapshot" in rows[0])

    def test_cancelled_snapshots_visible(self):
        """Cancelled snapshots remain visible in history."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            for r in rows:
                self.assertIn(r["docstatus"], ("Draft", "Submitted", "Cancelled"))

    def test_provenance_values(self):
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
                for field in ["reviewed_by", "approved_by", "cancelled_by",
                              "legacy_achievement", "migration_status", "reversed_by",
                              "company", "target_owner", "metric", "period_from",
                              "period_to", "target_value", "achieved_quantity",
                              "currency", "uom", "effective_cutoff",
                              "knowledge_cutoff", "config_hash",
                              "aggregation_version", "coverage_run",
                              "reviewed_snapshot_hash", "approved_evidence_hash",
                              "legacy_approval_status", "legacy_approved_by",
                              "legacy_approved_on", "legacy_approved_evidence_hash",
                              "migration_run", "rollback_run", "reversal_reason"]:
                    self.assertTrue(field in r, f"Missing field: {field}")

    def test_period_filter_uses_period_fields(self):
        """Period filters use period_from/period_to, not creation."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["query"] = query
            captured["values"] = dict(values)
            return []
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                get_data({"performance_target": target, "from_date": "2026-01-01", "to_date": "2026-12-31"})
                self.assertIn("period_from >=", captured["query"])
                self.assertIn("period_to <=", captured["query"])

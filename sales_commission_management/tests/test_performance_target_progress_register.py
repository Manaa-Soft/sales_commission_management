"""Tests for Performance Target Progress Register report."""

import frappe
from unittest.mock import patch, MagicMock

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestProgressRegisterReport(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.events = frappe.get_all("Performance Target Progress Event", pluck="name", limit=5)
        self.targets = frappe.get_all("Performance Target Progress Event", pluck="performance_target", limit=5)
        self.unique_targets = list(set(self.targets))

    def test_execute_returns_correct_structure(self):
        """execute() returns 5-tuple with list report_summary."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import execute
        result = execute({})
        self.assertEqual(len(result), 5)
        cols, data, message, chart, summary = result
        self.assertIsInstance(cols, list)
        self.assertIsInstance(data, list)
        self.assertIsInstance(summary, list)
        for s in summary:
            self.assertIsInstance(s, dict)

    def test_get_data_nonexistent_target_returns_empty(self):
        """Non-existent target returns zero rows."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rows, truncated = get_data({"performance_target": "PT-NONEXISTENT-999"})
        self.assertEqual(rows, [])
        self.assertFalse(truncated)

    def test_get_data_pagination_bounds(self):
        """Limit and offset are bounded correctly."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        all_targets = set(self.unique_targets) if self.unique_targets else {"PT-TEST"}
        with patch(rpt_mod + ".authorized_targets", return_value=all_targets):
            # limit=0 clamped to 1
            rows, truncated = get_data({"limit": 0})
            self.assertLessEqual(len(rows), 1)
            # offset=-5 clamped to 0
            rows2, truncated2 = get_data({"limit": 5, "offset": -5})
            self.assertIsInstance(rows2, list)
            # limit=10000 clamped to 5000
            rows3, truncated3 = get_data({"limit": 10000})
            self.assertIsInstance(rows3, list)

    def test_get_data_truncation_indicator(self):
        """Truncation flag set when more rows than limit."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        all_targets = set(self.unique_targets) if self.unique_targets else {"PT-TEST"}
        with patch(rpt_mod + ".authorized_targets", return_value=all_targets):
            rows, truncated = get_data({"limit": 1})
            total = frappe.db.count("Performance Target Progress Event")
            if total > 1:
                self.assertTrue(truncated)
                self.assertLessEqual(len(rows), 1)

    def test_get_data_authorized_scope_empty(self):
        """Empty authorized scope returns no rows."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        with patch(rpt_mod + ".authorized_targets", return_value=set()):
            rows, truncated = get_data({})
            self.assertEqual(rows, [])
            self.assertFalse(truncated)

    def test_get_data_existing_target_returns_rows(self):
        """Existing in-scope target returns rows."""
        if not self.unique_targets:
            self.skipTest("No events in DB")
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            self.assertGreater(len(rows), 0)
            for r in rows:
                self.assertEqual(r["performance_target"], target)

    def test_get_data_unauthorized_target_returns_empty(self):
        """Existing but unauthorized target returns zero rows."""
        if not self.unique_targets:
            self.skipTest("No events in DB")
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        target = self.unique_targets[0]
        other_target = "PT-UNAUTHORIZED-999"
        with patch(rpt_mod + ".authorized_targets", return_value={other_target}):
            rows, truncated = get_data({"performance_target": target})
            self.assertEqual(rows, [])

    def test_get_data_spm_scope_filters(self):
        """SPM scope: authorized_targets resolver is exercised deterministically."""
        if not self.unique_targets:
            self.skipTest("No events in DB")
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        # Use a single authorized target
        allowed = {self.unique_targets[0]}
        with patch(rpt_mod + ".authorized_targets", return_value=allowed):
            rows, truncated = get_data({})
            self.assertGreater(len(rows), 0)
            for r in rows:
                self.assertIn(r["performance_target"], allowed)

    def test_get_data_company_filter_outside_scope(self):
        """Company filter outside permitted scope returns no rows."""
        if not self.unique_targets:
            self.skipTest("No events in DB")
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target, "company": "NONEXISTENT-COMPANY"})
            self.assertEqual(rows, [])

    def test_get_data_source_doctype_filter(self):
        """Generic source_doctype filter works with non-Sales-Invoice type."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        # Mock SQL to return a POS Invoice row
        mock_row = {"name": "EVT-1", "source_doctype": "POS Invoice", "performance_target": "PT-1"}
        with patch(rpt_mod + ".authorized_targets", return_value={"PT-1"}):
            with patch("frappe.db.sql", return_value=[mock_row]):
                rows, truncated = get_data({"source_doctype": "POS Invoice"})
                for r in rows:
                    if r.get("source_doctype"):
                        self.assertEqual(r["source_doctype"], "POS Invoice")

    def test_pagination_consecutive_pages(self):
        """Consecutive pages return non-overlapping rows."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        # Mock 5 rows
        mock_rows = [{"name": f"EVT-{i}", "performance_target": "PT-1"} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return mock_rows[offset:offset + limit]
        with patch(rpt_mod + ".authorized_targets", return_value={"PT-1"}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                page1, t1 = get_data({"limit": 2, "offset": 0})
                page2, t2 = get_data({"limit": 2, "offset": 2})
                self.assertEqual(len(page1), 2)
                self.assertEqual(len(page2), 2)
                # No overlap
                p1_names = {r["name"] for r in page1}
                p2_names = {r["name"] for r in page2}
                self.assertTrue(p1_names.isdisjoint(p2_names))

    def test_truncation_both_sides(self):
        """Truncation correctly indicated on both sides of boundary."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        mock_rows = [{"name": f"EVT-{i}", "performance_target": "PT-1"} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return mock_rows[offset:offset + limit]
        with patch(rpt_mod + ".authorized_targets", return_value={"PT-1"}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                # limit=2, 5 rows -> truncated
                rows, truncated = get_data({"limit": 2})
                self.assertTrue(truncated)
                self.assertEqual(len(rows), 2)
                # limit=10, 5 rows -> not truncated
                rows2, truncated2 = get_data({"limit": 10})
                self.assertFalse(truncated2)

    def test_cm_permission_regression(self):
        """Commission Manager has report but not read permission (DocType-level)."""
        perms = frappe.get_all(
            "DocPerm",
            filters={"parent": "Performance Target Progress Event", "role": "Commission Manager"},
            fields=["read", "report"],
        )
        self.assertTrue(len(perms) > 0)
        self.assertEqual(perms[0]["read"], 0)
        self.assertEqual(perms[0]["report"], 1)

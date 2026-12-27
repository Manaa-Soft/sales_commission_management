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
        """Limit and offset are bounded correctly (SQL params verified)."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        all_targets = set(self.unique_targets) if self.unique_targets else {"PT-TEST"}
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["values"] = dict(values)
            return []
        with patch(rpt_mod + ".authorized_targets", return_value=all_targets):
            with patch("frappe.db.sql", side_effect=mock_sql):
                get_data({"limit": 0})
                self.assertEqual(captured["values"]["limit"], 2)  # 0 clamped to 1, +1 for truncation
                get_data({"limit": 10000})
                self.assertEqual(captured["values"]["limit"], 5001)  # 5000 clamped, +1
                get_data({"limit": 5, "offset": -5})
                self.assertEqual(captured["values"]["offset"], 0)

    def test_get_data_truncation_indicator(self):
        """Truncation flag set when more rows than limit."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
        all_targets = set(self.unique_targets) if self.unique_targets else {"PT-TEST"}
        mock_rows = [{"name": f"EVT-{i}", "performance_target": "PT-1"} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return mock_rows[offset:offset + limit]
        with patch(rpt_mod + ".authorized_targets", return_value=all_targets):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"limit": 2})
                self.assertTrue(truncated)
                self.assertEqual(len(rows), 2)
                rows2, truncated2 = get_data({"limit": 10})
                self.assertFalse(truncated2)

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
        """SPM scope: exercise real authorized_targets resolver."""
        if not self.unique_targets:
            self.skipTest("No events in DB")
        from sales_commission_management.sales_performance import performance_authorization
        # Mock _manager_scope to return a controlled scope
        # Mock _manager_scope to return a set of (company, sales_person) tuples
        in_scope_target = self.unique_targets[0]
        out_of_scope_target = "PT-OUT-OF-SCOPE"
        mock_scope = {("Test Company", in_scope_target)}
        with patch("sales_commission_management.sales_performance.performance_authorization._manager_scope", return_value=mock_scope):
            with patch("frappe.get_roles", return_value=["Sales Performance Manager"]):
                with patch("frappe.get_list", return_value=[
                    {"name": in_scope_target, "company": "Test Company", "target_owner": in_scope_target},
                    {"name": out_of_scope_target, "company": "Other Company", "target_owner": "OTHER-SP"},
                ]):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope_target, allowed)
                    self.assertNotIn(out_of_scope_target, allowed)
                    self.assertEqual(len(allowed), 1)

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
        mock_row = {"name": "EVT-1", "source_doctype": "POS Invoice", "performance_target": "PT-1"}
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["query"] = query
            captured["values"] = dict(values)
            return [mock_row]
        with patch(rpt_mod + ".authorized_targets", return_value={"PT-1"}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"source_doctype": "POS Invoice"})
                # Verify SQL contains the exact source_doctype predicate
                self.assertIn("source_doctype = %(source_doctype)s", captured["query"])
                self.assertEqual(captured["values"].get("source_doctype"), "POS Invoice")
                # Verify non-empty result
                self.assertGreater(len(rows), 0)
                # Verify non-empty result
                self.assertGreater(len(rows), 0)

    def test_pagination_consecutive_pages(self):
        """Consecutive pages return non-overlapping rows."""
        from sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_target_progress_register.performance_target_progress_register"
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
                rows, truncated = get_data({"limit": 2})
                self.assertTrue(truncated)
                self.assertEqual(len(rows), 2)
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

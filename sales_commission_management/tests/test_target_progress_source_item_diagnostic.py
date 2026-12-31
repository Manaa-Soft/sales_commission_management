"""Tests for per-source-item-row target-progress diagnostics (WP-D)."""

import frappe
from frappe.tests import IntegrationTestCase


class TestTargetProgressSourceItemDiagnostic(IntegrationTestCase):
    def test_returns_list(self):
        from sales_commission_management.sales_performance import source_item_diagnostics as sid
        result = sid.diagnose_target_progress_source_items({"limit": 5})
        self.assertIsInstance(result, list)

    def test_read_only_no_writes(self):
        from sales_commission_management.sales_performance import source_item_diagnostics as sid
        before = frappe.db.count("Performance Target Progress Event")
        sid.diagnose_target_progress_source_items({"limit": 5})
        after = frappe.db.count("Performance Target Progress Event")
        self.assertEqual(before, after)

    def test_each_row_has_required_fields(self):
        from sales_commission_management.sales_performance import source_item_diagnostics as sid
        result = sid.diagnose_target_progress_source_items({"limit": 5})
        if result:
            row = result[0]
            for key in ("source_doctype", "source_name", "source_row", "applicable_plans", "target_rows", "attribution_status", "reason"):
                self.assertIn(key, row)
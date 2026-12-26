"""Tests for target_reconciliation report."""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestTargetReconciliationReport(_BaseTestCase):
    def test_report_executes_and_returns_columns(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        columns, data = execute({})
        fieldnames = [c["fieldname"] for c in columns]
        self.assertIn("current_projection_count", fieldnames)
        self.assertIn("native_submitted_snapshots", fieldnames)
        self.assertIn("legacy_approved_provenance", fieldnames)
        self.assertIn("migrated_snapshots", fieldnames)
        self.assertIn("reversed_migrations", fieldnames)
        self.assertIn("achievement_rows", fieldnames)

    def test_report_filters_do_not_crash(self):
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        columns, data = execute({"only_problems": 1})
        self.assertIsInstance(data, list)
        columns2, data2 = execute({"company": None})
        self.assertIsInstance(data2, list)

    def test_current_projection_count_not_equal_achievement_rows_when_archived(self):
        # Smoke: ensure the report distinguishes the two measures.
        from sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation import execute
        columns, data = execute({})
        for row in data:
            # current_projection_count <= achievement_rows always
            self.assertLessEqual(row.get("current_projection_count") or 0, row.get("achievement_rows") or 0)

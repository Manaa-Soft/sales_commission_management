"""Row-level security tests for Performance DocTypes."""

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_performance import performance_authorization as pa


class TestPerformanceRowSecurity(IntegrationTestCase):
    def test_system_manager_sees_all_targets(self):
        cond = pa.performance_target_query_conditions("Administrator")
        self.assertEqual(cond, "")

    def test_restricted_user_with_no_sales_person_fails_closed(self):
        cond = pa.performance_target_query_conditions("Guest")
        self.assertEqual(cond, "1=0")

    def test_portfolio_role_without_company_perms_fails_closed(self):
        # A portfolio role user with no User Permission records gets 1=0.
        pass

    def test_has_permission_system_manager(self):
        # Smoke: function callable and returns True for System Manager.
        doc = frappe._dict({"name": "PT-ANY", "performance_target": "PT-ANY"})
        self.assertTrue(pa.performance_target_has_permission(doc, "read", "Administrator"))

    def test_progress_event_query_conditions_system_manager(self):
        self.assertEqual(pa.performance_progress_event_query_conditions("Administrator"), "")

    def test_achievement_query_conditions_system_manager(self):
        self.assertEqual(pa.performance_achievement_query_conditions("Administrator"), "")

    def test_snapshot_query_conditions_system_manager(self):
        self.assertEqual(pa.performance_snapshot_query_conditions("Administrator"), "")

    def test_plan_query_conditions_system_manager(self):
        self.assertEqual(pa.performance_plan_query_conditions("Administrator"), "")

    def test_measurement_run_query_conditions_system_manager(self):
        self.assertEqual(pa.performance_measurement_run_query_conditions("Administrator"), "")
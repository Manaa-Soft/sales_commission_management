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

    def test_sales_performance_user_scope_is_owner_filter(self):
        # A Sales Performance User with a sales person gets an owner filter.
        import sales_commission_management.sales_performance.performance_authorization as pa_mod
        from sales_commission_management.sales_commission_management import permissions as perm_mod
        orig_roles = pa_mod.user_roles
        orig_sp = perm_mod.get_user_sales_person
        pa_mod.user_roles = lambda user=None: {"Sales Performance User"}
        perm_mod.get_user_sales_person = lambda user=None: "SP-TEST"
        try:
            cond = pa_mod.performance_target_query_conditions("someuser@example.com")
            self.assertIn("SP-TEST", cond)
            self.assertIn("target_owner", cond)
            # has_permission allows own target, denies another's.
            own_doc = frappe._dict({"name": "PT-OWN", "target_owner": "SP-TEST", "owner_type": "Sales Person", "company": "ACME"})
            other_doc = frappe._dict({"name": "PT-OTHER", "target_owner": "SP-OTHER", "owner_type": "Sales Person", "company": "ACME"})
            self.assertTrue(pa_mod.performance_target_has_permission(own_doc, "read", "someuser@example.com"))
            self.assertFalse(pa_mod.performance_target_has_permission(other_doc, "read", "someuser@example.com"))
        finally:
            pa_mod.user_roles = orig_roles
            perm_mod.get_user_sales_person = orig_sp

    def test_portfolio_role_without_company_perms_fails_closed(self):
        # Simulate a portfolio role by monkeypatching user_roles.
        import sales_commission_management.sales_performance.performance_authorization as pa_mod
        orig = pa_mod.user_roles
        pa_mod.user_roles = lambda user=None: {"Commission Manager"}
        try:
            cond = pa_mod.performance_target_query_conditions("someuser@example.com")
            self.assertEqual(cond, "1=0")
            # Also portfolio companies empty.
            self.assertEqual(pa_mod._portfolio_companies("someuser@example.com"), set())
        finally:
            pa_mod.user_roles = orig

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
"""Authorization policy tests for Sales Performance."""

import frappe
from unittest.mock import patch

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestPerformanceAuthorization(_BaseTestCase):
    def test_can_read_full_roles(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        with patch("frappe.get_roles", return_value=["System Manager"]):
            self.assertTrue(auth.can_read())
            self.assertTrue(auth.can_create_snapshot())
            self.assertTrue(auth.can_review_snapshot())
            self.assertTrue(auth.can_migrate())

    def test_can_read_sp_user(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        with patch("frappe.get_roles", return_value=["Sales Performance User"]):
            self.assertTrue(auth.can_read())
            self.assertFalse(auth.can_create_snapshot())
            self.assertFalse(auth.can_review_snapshot())
            self.assertFalse(auth.can_migrate())
            self.assertFalse(auth.can_rebuild_projection())

    def test_portfolio_roles_read_only(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        for role in ["Commission Manager", "Accounts Manager"]:
            with patch("frappe.get_roles", return_value=[role]):
                self.assertTrue(auth.can_read())
                self.assertFalse(auth.can_create_snapshot())
                self.assertFalse(auth.can_review_snapshot())
                self.assertFalse(auth.can_submit_snapshot())
                self.assertFalse(auth.can_cancel_snapshot())
                self.assertFalse(auth.can_migrate())

    def test_segregation_of_duties(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        doc = frappe._dict({"reviewed_by": "alice"})
        with patch("frappe.get_roles", return_value=["System Manager"]):
            # reviewer == submitter -> denied
            self.assertFalse(auth.can_submit_snapshot("alice", doc))
            # different user -> allowed
            self.assertTrue(auth.can_submit_snapshot("bob", doc))

    def test_assert_migrate_denies_non_admin(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        with patch("frappe.get_roles", return_value=["Sales Performance Manager"]):
            with self.assertRaises(frappe.PermissionError):
                auth.assert_migrate()

    def test_assert_create_snapshot_denies_user(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        with patch("frappe.get_roles", return_value=["Sales Performance User"]):
            with self.assertRaises(frappe.PermissionError):
                auth.assert_create_snapshot()

    def test_authorized_targets_empty_for_unauthorized(self):
        from sales_commission_management.sales_performance import performance_authorization as auth
        with patch("frappe.get_roles", return_value=["Guest"]):
            targets = auth.authorized_targets("Guest")
            self.assertEqual(targets, [])

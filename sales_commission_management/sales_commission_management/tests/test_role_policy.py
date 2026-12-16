"""One privileged-role policy is shared by every commission module."""

import unittest
from unittest.mock import patch

from sales_commission_management.sales_commission_management.utils import (
    PRIVILEGED_COMMISSION_ROLES,
    is_commission_privileged,
)

_MODULE = "sales_commission_management.sales_commission_management.utils"


class TestPrivilegedRolePolicy(unittest.TestCase):
    def test_commission_manager_is_privileged(self):
        with patch(_MODULE + ".frappe.get_roles", return_value=["Commission Manager"]):
            self.assertTrue(is_commission_privileged())

    def test_accounts_and_system_manager_are_privileged(self):
        for role in ("System Manager", "Accounts Manager", "Sales Manager"):
            with patch(_MODULE + ".frappe.get_roles", return_value=[role]):
                self.assertTrue(is_commission_privileged(), role)

    def test_ordinary_sales_person_is_not_privileged(self):
        with patch(_MODULE + ".frappe.get_roles", return_value=["Sales Person"]):
            self.assertFalse(is_commission_privileged())

    def test_role_lookup_failure_is_not_privileged(self):
        with patch(_MODULE + ".frappe.get_roles", side_effect=RuntimeError("no session")):
            self.assertFalse(is_commission_privileged())

    def test_policy_lists_commission_manager(self):
        self.assertIn("Commission Manager", PRIVILEGED_COMMISSION_ROLES)

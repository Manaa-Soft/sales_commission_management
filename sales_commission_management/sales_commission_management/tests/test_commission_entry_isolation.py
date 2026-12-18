"""Phase 3: Commission Entry record isolation.

Owner, recipient and authorized viewer are different concepts. A user holding
only seller roles reads only entries addressed to their own Sales Person;
privileged roles keep portfolio access. The rules are enforced on the server by
the has_permission and permission_query_conditions hooks.
"""

import unittest
from unittest.mock import patch

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import (
    permissions as perm,
)


class TestCommissionEntryPermissionRules(unittest.TestCase):
    def test_recipient_can_read_own_entry(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value="SP-A"):
            self.assertTrue(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-A"))
            )

    def test_other_salesperson_entry_denied(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value="SP-A"):
            self.assertFalse(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-B"))
            )

    def test_entry_without_recipient_denied(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value="SP-A"):
            self.assertFalse(
                perm.commission_entry_has_permission(frappe._dict(sales_person=None))
            )

    def test_unlinked_user_denied_and_not_widened(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value=None):
            self.assertFalse(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-A"))
            )
            self.assertEqual(perm.commission_entry_query_conditions(), "1=0")

    def test_privileged_role_is_not_restricted(self):
        with patch.object(perm.frappe, "get_roles", return_value=["Commission Manager", "Sales Person"]), \
             patch.object(perm, "is_commission_privileged", return_value=True):
            self.assertFalse(perm.has_restricted_role("user@example.com"))

    def test_seller_role_is_restricted(self):
        with patch.object(perm.frappe, "get_roles", return_value=["Sales Person"]), \
             patch.object(perm, "is_commission_privileged", return_value=False):
            self.assertTrue(perm.has_restricted_role("user@example.com"))

    def test_query_condition_scopes_to_sales_person(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value="SP-A"):
            condition = perm.commission_entry_query_conditions()
        self.assertIn("`tabCommission Entry`.`sales_person`", condition)
        self.assertIn("SP-A", condition)

    def test_query_condition_unrestricted_is_empty(self):
        with patch.object(perm, "has_restricted_role", return_value=False):
            self.assertEqual(perm.commission_entry_query_conditions(), "")

    def test_hooks_registered(self):
        self.assertIn("Commission Entry", frappe.get_hooks("has_permission"))
        self.assertIn("Commission Entry", frappe.get_hooks("permission_query_conditions"))


class TestCommissionEntryIsolationInDatabase(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.sales_person_a = self._ensure_sales_person("Isolation A")
        self.sales_person_b = self._ensure_sales_person("Isolation B")
        self.user = self._ensure_user()
        self.entry_a = self._make_entry(self.sales_person_a, "a")
        self.entry_b = self._make_entry(self.sales_person_b, "b")

    def _ensure_sales_person(self, name):
        existing = frappe.db.get_value("Sales Person", {"sales_person_name": name})
        if existing:
            return existing
        parent = frappe.get_all("Sales Person", filters={"is_group": 1}, pluck="name", limit=1)
        if not parent:
            parent = [
                frappe.get_doc(
                    {
                        "doctype": "Sales Person",
                        "sales_person_name": "Isolation Group",
                        "is_group": 1,
                    }
                )
                .insert(ignore_permissions=True)
                .name
            ]
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Person",
                    "sales_person_name": name,
                    "parent_sales_person": parent[0],
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_user(self, email="isolation-test@example.com", roles=None):
        roles = roles or ["Sales Person", "Desk User"]
        if not frappe.db.exists("User", email):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": email,
                    "first_name": "Isolation",
                    "send_welcome_email": 0,
                    "roles": [{"role": role} for role in roles],
                }
            ).insert(ignore_permissions=True)
        return email

    def _make_entry(self, sales_person, tag):
        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "event_type": "Invoice Earned",
                "company": self.company,
                "event_key": f"isolation-{tag}-{frappe.generate_hash(length=8)}",
                "posting_date": frappe.utils.nowdate(),
                "status": "Payable",
                "beneficiary_type": "Sales Person",
                "sales_person": sales_person,
                "earned_commission": 100,
                "commission_basis": "Net Total",
            }
        )
        entry.flags.ignore_permissions = True
        entry.insert()
        return entry

    def _as_user(self, callback):
        frappe.set_user(self.user)
        try:
            return callback()
        finally:
            frappe.set_user("Administrator")

    def test_direct_document_access_is_isolated(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value=self.sales_person_a):
            self.assertTrue(
                self._as_user(
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_a
                    )
                )
            )
            self.assertFalse(
                self._as_user(
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    )
                )
            )

    def test_list_query_is_scoped(self):
        names = [self.entry_a.name, self.entry_b.name]

        def read_list():
            return frappe.get_list(
                "Commission Entry",
                filters={"name": ["in", names]},
                pluck="name",
            )

        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value=self.sales_person_a):
            rows = self._as_user(read_list)
        self.assertIn(self.entry_a.name, rows)
        self.assertNotIn(self.entry_b.name, rows)

    def test_get_all_bypasses_permissions_by_design(self):
        # Documents the Frappe contract: get_all is permissionless, so every
        # whitelisted API (api.py) must scope its own filters.
        names = [self.entry_a.name, self.entry_b.name]

        def read_all():
            return frappe.get_all(
                "Commission Entry", filters={"name": ["in", names]}, pluck="name"
            )

        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_user_sales_person", return_value=self.sales_person_a):
            rows = self._as_user(read_all)
        self.assertIn(self.entry_b.name, rows)

    def test_privileged_user_keeps_portfolio_access(self):
        names = [self.entry_a.name, self.entry_b.name]

        def read_list():
            return frappe.get_list(
                "Commission Entry",
                filters={"name": ["in", names]},
                pluck="name",
            )

        manager = self._ensure_user(
            "isolation-manager@example.com", ["Commission Manager", "Desk User"]
        )
        frappe.set_user(manager)
        try:
            rows = read_list()
        finally:
            frappe.set_user("Administrator")
        self.assertIn(self.entry_a.name, rows)
        self.assertIn(self.entry_b.name, rows)

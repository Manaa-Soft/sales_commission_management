"""Phase 3: Commission Entry record isolation.

Owner, recipient and authorized viewer are different concepts. A user whose
only Commission Entry roles are seller roles reads only entries addressed to
their own Sales Person; portfolio roles keep their existing access. The rules
are enforced on the server by the has_permission and permission_query_conditions
hooks.

The database tests create a real User -> Employee.user_id -> Sales Person.employee
chain and never mock the resolver.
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
             patch.object(perm, "get_visible_sales_persons", return_value={"SP-A"}):
            self.assertTrue(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-A"))
            )

    def test_other_salesperson_entry_denied(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_sales_persons", return_value={"SP-A"}):
            self.assertFalse(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-B"))
            )

    def test_entry_without_recipient_denied(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_sales_persons", return_value={"SP-A"}):
            self.assertFalse(
                perm.commission_entry_has_permission(frappe._dict(sales_person=None))
            )

    def test_unlinked_user_denied_and_not_widened(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_sales_persons", return_value=set()):
            self.assertFalse(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-A"))
            )
            self.assertEqual(perm.commission_entry_query_conditions(), "1=0")

    def test_seller_role_is_restricted(self):
        with patch.object(perm.frappe, "get_roles", return_value=["Sales Person"]):
            self.assertTrue(perm.has_restricted_role("user@example.com"))

    def test_performance_user_is_restricted(self):
        with patch.object(
            perm.frappe, "get_roles", return_value=["Sales Performance User"]
        ):
            self.assertTrue(perm.has_restricted_role("user@example.com"))

    def test_commission_manager_keeps_portfolio_access(self):
        with patch.object(
            perm.frappe, "get_roles", return_value=["Commission Manager", "Sales Person"]
        ):
            self.assertFalse(perm.has_restricted_role("user@example.com"))

    def test_accounts_user_keeps_portfolio_access(self):
        # Accounts User has DocType read permission, so a seller who also holds
        # it keeps portfolio access. The shared privileged-role helper is not
        # widened for this.
        with patch.object(
            perm.frappe, "get_roles", return_value=["Sales Person", "Accounts User"]
        ):
            self.assertFalse(perm.has_restricted_role("user@example.com"))

    def test_query_condition_scopes_to_sales_person(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_sales_persons", return_value={"SP-A"}):
            condition = perm.commission_entry_query_conditions()
        self.assertIn("`tabCommission Entry`.`sales_person`", condition)
        self.assertIn("SP-A", condition)

    def test_query_condition_unrestricted_is_empty(self):
        with patch.object(perm, "has_restricted_role", return_value=False):
            self.assertEqual(perm.commission_entry_query_conditions(), "")

    def test_subordinate_entry_visible_through_hierarchy(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(
                 perm, "get_visible_sales_persons", return_value={"SP-MGR", "SP-SUB"}
             ):
            self.assertTrue(
                perm.commission_entry_has_permission(frappe._dict(sales_person="SP-SUB"))
            )

    def test_visible_sales_persons_follow_reporting_line(self):
        holders = {"P-DIR": "SP-DIR", "P-LEAF": "SP-LEAF"}
        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch("sales_commission_management.sales_commission_management.organization.get_active_positions", return_value=["P-MGR"]), \
             patch("sales_commission_management.sales_commission_management.organization.get_child_positions", side_effect=lambda p, d, relationship_type=None: {"P-MGR": ["P-DIR"], "P-DIR": ["P-LEAF"]}.get(p, [])), \
             patch("sales_commission_management.sales_commission_management.organization.get_position_units", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.organization.get_position_holder", side_effect=lambda p, d: ("Sales Person", holders[p]) if p in holders else None):
            visible = perm.get_visible_sales_persons(
                "manager@example.com", on_date="2026-12-18"
            )
        self.assertEqual(visible, {"SP-MGR", "SP-DIR", "SP-LEAF"})

    def test_unit_members_are_visible(self):
        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch("sales_commission_management.sales_commission_management.organization.get_active_positions", return_value=["P-MGR"]), \
             patch("sales_commission_management.sales_commission_management.organization.get_child_positions", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.organization.get_position_units", return_value=["U-1"]), \
             patch("sales_commission_management.sales_commission_management.organization.get_unit_members", return_value=[frappe._dict(position="P-MEMBER")]), \
             patch("sales_commission_management.sales_commission_management.organization.get_position_holder", side_effect=lambda p, d: ("Sales Person", "SP-MEMBER") if p == "P-MEMBER" else None):
            visible = perm.get_visible_sales_persons("manager@example.com")
        self.assertEqual(visible, {"SP-MGR", "SP-MEMBER"})

    def test_no_linked_sales_person_has_no_visibility(self):
        with patch.object(perm, "get_user_sales_person", return_value=None):
            self.assertEqual(perm.get_visible_sales_persons("x@example.com"), set())

    def test_hooks_registered(self):
        self.assertIn("Commission Entry", frappe.get_hooks("has_permission"))
        self.assertIn("Commission Entry", frappe.get_hooks("permission_query_conditions"))


class TestCommissionEntryIsolationInDatabase(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.seller = self._ensure_user(
            "isolation-test@example.com", ["Sales Person", "Desk User"]
        )
        self.unlinked = self._ensure_user(
            "isolation-unlinked@example.com", ["Sales Person", "Desk User"]
        )
        self.accounts_seller = self._ensure_user(
            "isolation-accounts@example.com",
            ["Sales Person", "Accounts User", "Desk User"],
        )
        self.performance_user = self._ensure_user(
            "isolation-perf@example.com", ["Sales Performance User", "Desk User"]
        )
        self.manager = self._ensure_user(
            "isolation-manager@example.com", ["Commission Manager", "Desk User"]
        )
        self.sales_person_a = self._ensure_sales_person(
            "Isolation A", employee=self._ensure_employee(self.seller)
        )
        self.sales_person_b = self._ensure_sales_person(
            "Isolation B", employee=self._ensure_employee(self.performance_user)
        )
        self.entry_a = self._make_entry(self.sales_person_a, "a")
        self.entry_b = self._make_entry(self.sales_person_b, "b")

    def _ensure_user(self, email, roles):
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

    def _ensure_employee(self, user):
        existing = frappe.db.get_value("Employee", {"user_id": user}, "name")
        if existing:
            return existing
        gender = frappe.get_all("Gender", pluck="name", limit=1)
        if not gender:
            gender = [
                frappe.get_doc({"doctype": "Gender", "gender": "Other"})
                .insert(ignore_permissions=True)
                .name
            ]
        return (
            frappe.get_doc(
                {
                    "doctype": "Employee",
                    "first_name": "Isolation",
                    "company": self.company,
                    "status": "Active",
                    "gender": gender[0],
                    "date_of_birth": "1990-01-01",
                    "date_of_joining": "2020-01-01",
                    "user_id": user,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_sales_person(self, name, employee=None):
        existing = frappe.db.get_value("Sales Person", {"sales_person_name": name})
        if existing:
            if employee:
                frappe.db.set_value("Sales Person", existing, "employee", employee)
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
                    "employee": employee,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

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

    def _as_user(self, user, callback):
        frappe.set_user(user)
        try:
            return callback()
        finally:
            frappe.set_user("Administrator")

    def _list_entries(self):
        return frappe.get_list(
            "Commission Entry",
            filters={"name": ["in", [self.entry_a.name, self.entry_b.name]]},
            pluck="name",
        )

    def test_real_employee_mapping_isolates_documents(self):
        # No resolver mock: the chain User -> Employee.user_id -> Sales Person.employee.
        self.assertTrue(
            self._as_user(
                self.seller,
                lambda: frappe.has_permission(
                    "Commission Entry", "read", doc=self.entry_a
                ),
            )
        )
        self.assertFalse(
            self._as_user(
                self.seller,
                lambda: frappe.has_permission(
                    "Commission Entry", "read", doc=self.entry_b
                ),
            )
        )

    def test_real_employee_mapping_scopes_list(self):
        rows = self._as_user(self.seller, self._list_entries)
        self.assertIn(self.entry_a.name, rows)
        self.assertNotIn(self.entry_b.name, rows)

    def test_unlinked_seller_sees_nothing(self):
        self.assertFalse(
            self._as_user(
                self.unlinked,
                lambda: frappe.has_permission(
                    "Commission Entry", "read", doc=self.entry_a
                ),
            )
        )
        self.assertEqual(self._as_user(self.unlinked, self._list_entries), [])

    def test_sales_performance_user_reads_own_entries(self):
        rows = self._as_user(self.performance_user, self._list_entries)
        self.assertIn(self.entry_b.name, rows)
        self.assertNotIn(self.entry_a.name, rows)

    def test_mixed_seller_and_accounts_user_keeps_portfolio(self):
        rows = self._as_user(self.accounts_seller, self._list_entries)
        self.assertIn(self.entry_a.name, rows)
        self.assertIn(self.entry_b.name, rows)

    def test_privileged_manager_keeps_portfolio(self):
        rows = self._as_user(self.manager, self._list_entries)
        self.assertIn(self.entry_a.name, rows)
        self.assertIn(self.entry_b.name, rows)

    def test_get_all_bypasses_permissions_by_design(self):
        # Frappe's get_all is permissionless: every whitelisted API using it
        # must scope its own filters (api.py does).
        rows = self._as_user(
            self.seller,
            lambda: frappe.get_all(
                "Commission Entry",
                filters={"name": ["in", [self.entry_a.name, self.entry_b.name]]},
                pluck="name",
            ),
        )
        self.assertIn(self.entry_b.name, rows)

    def _ensure_position(self, name, company):
        existing = frappe.db.get_value("Sales Position", {"position_name": name})
        if existing:
            return existing
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Position",
                    "position_name": name,
                    "company": company,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_assignment(self, position, sales_person):
        if frappe.db.exists(
            "Sales Position Assignment", {"position": position, "participant": sales_person}
        ):
            return
        frappe.get_doc(
            {
                "doctype": "Sales Position Assignment",
                "position": position,
                "participant_type": "Sales Person",
                "participant": sales_person,
                "valid_from": "2020-01-01",
            }
        ).insert(ignore_permissions=True)

    def _ensure_relationship(self, parent, child):
        if frappe.db.exists(
            "Sales Position Relationship",
            {"parent_position": parent, "child_position": child, "relationship_type": "Reporting"},
        ):
            return
        frappe.get_doc(
            {
                "doctype": "Sales Position Relationship",
                "parent_position": parent,
                "child_position": child,
                "relationship_type": "Reporting",
                "valid_from": "2020-01-01",
            }
        ).insert(ignore_permissions=True)

    def test_hierarchy_scopes_manager_visibility(self):
        # A Reporting relationship makes the subordinate's entry visible to
        # the manager, through the effective-dated organization model.
        # Rolled back so later tests in this class start without a hierarchy.
        frappe.db.savepoint("hierarchy_scope")
        try:
            pos_mgr = self._ensure_position("Isolation Manager Seat", self.company)
            pos_sub = self._ensure_position("Isolation Sub Seat", self.company)
            self._ensure_assignment(pos_mgr, self.sales_person_a)
            self._ensure_assignment(pos_sub, self.sales_person_b)
            self._ensure_relationship(pos_mgr, pos_sub)
            self.assertTrue(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )
            rows = self._as_user(self.seller, self._list_entries)
            self.assertIn(self.entry_b.name, rows)
        finally:
            frappe.db.rollback(save_point="hierarchy_scope")

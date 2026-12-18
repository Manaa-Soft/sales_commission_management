"""Phase 3: Commission Entry record isolation.

Owner, recipient and authorized viewer are different concepts. A user whose
only Commission Entry roles are seller roles reads their own recipient entries
plus the team they oversee through effective-dated Reporting relationships,
company-scoped. Portfolio roles keep their existing access. The rules are
enforced on the server by the has_permission and permission_query_conditions
hooks.

The database tests create real User -> Employee.user_id -> Sales Person.employee
chains and never mock the resolver.
"""

import unittest
from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import (
    permissions as perm,
)

ORG = "sales_commission_management.sales_commission_management.organization"


class TestCommissionEntryPermissionRules(unittest.TestCase):
    def _scope(self, own="SP-A", team=None):
        return {"own": own, "team": set(team or set())}

    def test_own_entry_visible_in_any_company(self):
        # Own recipient entries are company-independent; delegated team
        # entries are the ones that are company-scoped.
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_scope", return_value=self._scope()):
            self.assertTrue(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person="SP-A", company="C2")
                )
            )

    def test_multi_company_participant_keeps_each_company_context(self):
        companies = {"P-C1": "C1", "P-C2": "C2"}
        holders = {"P-SUB1": "SP-SUB1", "P-SUB2": "SP-SUB2"}

        def _children(position, on_date, relationship_type=None):
            return {"P-C1": ["P-SUB1"], "P-C2": ["P-SUB2"]}.get(position, [])

        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch(ORG + ".get_active_positions", return_value=["P-C1", "P-C2"]), \
             patch(ORG + ".get_child_positions", side_effect=_children), \
             patch(ORG + ".get_position_units", return_value=[]), \
             patch(ORG + ".get_unit_members", return_value=[]), \
             patch(ORG + ".get_position_holder", side_effect=lambda p, d: ("Sales Person", holders[p]) if p in holders else None), \
             patch.object(perm.frappe.db, "get_value", side_effect=lambda dt, name, field=None: companies.get(name)):
            scope = perm.get_visible_scope("manager@example.com")
        self.assertEqual(scope["team"], {("C1", "SP-SUB1"), ("C2", "SP-SUB2")})

    def test_recipient_can_read_own_entry(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_scope", return_value=self._scope()):
            self.assertTrue(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person="SP-A", company="C1")
                )
            )

    def test_other_salesperson_entry_denied(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_scope", return_value=self._scope()):
            self.assertFalse(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person="SP-B", company="C1")
                )
            )

    def test_team_entry_visible_only_in_granting_company(self):
        scope = self._scope(team={("C1", "SP-B")})
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_scope", return_value=scope):
            self.assertTrue(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person="SP-B", company="C1")
                )
            )
            # Same Sales Person, other company: not disclosed.
            self.assertFalse(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person="SP-B", company="C2")
                )
            )

    def test_entry_without_recipient_denied(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_scope", return_value=self._scope()):
            self.assertFalse(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person=None, company="C1")
                )
            )

    def test_unlinked_user_denied_and_not_widened(self):
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(
                 perm, "get_visible_scope", return_value={"own": None, "team": set()}
             ):
            self.assertFalse(
                perm.commission_entry_has_permission(
                    frappe._dict(sales_person="SP-A", company="C1")
                )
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
        with patch.object(
            perm.frappe, "get_roles", return_value=["Sales Person", "Accounts User"]
        ):
            self.assertFalse(perm.has_restricted_role("user@example.com"))

    def test_query_condition_scopes_own_and_company_team(self):
        scope = self._scope(team={("C1", "SP-B")})
        with patch.object(perm, "has_restricted_role", return_value=True), \
             patch.object(perm, "get_visible_scope", return_value=scope):
            condition = perm.commission_entry_query_conditions()
        self.assertIn("`tabCommission Entry`.`sales_person` = ", condition)
        self.assertIn("`tabCommission Entry`.`company` = ", condition)
        self.assertIn("SP-A", condition)
        self.assertIn("SP-B", condition)

    def test_query_condition_unrestricted_is_empty(self):
        with patch.object(perm, "has_restricted_role", return_value=False):
            self.assertEqual(perm.commission_entry_query_conditions(), "")

    def test_hooks_registered(self):
        self.assertIn("Commission Entry", frappe.get_hooks("has_permission"))
        self.assertIn("Commission Entry", frappe.get_hooks("permission_query_conditions"))

    def test_visible_scope_follows_reporting_line(self):
        holders = {"P-DIR": "SP-DIR", "P-LEAF": "SP-LEAF"}
        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch(ORG + ".get_active_positions", return_value=["P-MGR"]), \
             patch(ORG + ".get_child_positions", side_effect=lambda p, d, relationship_type=None: {"P-MGR": ["P-DIR"], "P-DIR": ["P-LEAF"]}.get(p, [])), \
             patch(ORG + ".get_position_units", return_value=[]), \
             patch(ORG + ".get_position_holder", side_effect=lambda p, d: ("Sales Person", holders[p]) if p in holders else None), \
             patch.object(perm.frappe.db, "get_value", return_value="C1"):
            scope = perm.get_visible_scope("manager@example.com", on_date="2026-12-18")
        self.assertEqual(scope["own"], "SP-MGR")
        self.assertEqual(
            scope["team"], {("C1", "SP-DIR"), ("C1", "SP-LEAF")}
        )

    def test_commission_rollup_never_queried_for_visibility(self):
        requested = []

        def _children(position, on_date, relationship_type=None):
            requested.append(relationship_type)
            return []

        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch(ORG + ".get_active_positions", return_value=["P-MGR"]), \
             patch(ORG + ".get_child_positions", side_effect=_children), \
             patch(ORG + ".get_position_units", return_value=[]), \
             patch.object(perm.frappe.db, "get_value", return_value="C1"):
            perm.get_visible_scope("manager@example.com")
        self.assertTrue(requested)
        self.assertEqual(set(requested), {"Reporting"})

    def test_unit_members_visible_through_leader(self):
        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch(ORG + ".get_active_positions", return_value=["P-MGR"]), \
             patch(ORG + ".get_child_positions", return_value=[]), \
             patch(ORG + ".get_position_units", return_value=["U-1"]), \
             patch(ORG + ".get_unit_leader", return_value="P-MGR"), \
             patch(ORG + ".get_unit_members", return_value=[frappe._dict(position="P-MEMBER")]), \
             patch(ORG + ".get_position_holder", side_effect=lambda p, d: ("Sales Person", "SP-MEMBER") if p == "P-MEMBER" else None), \
             patch.object(perm.frappe.db, "get_value", return_value="C1"):
            scope = perm.get_visible_scope("manager@example.com")
        self.assertEqual(scope["team"], {("C1", "SP-MEMBER")})

    def test_unit_members_not_visible_for_plain_member(self):
        # Least privilege: membership alone grants no peer visibility.
        with patch.object(perm, "get_user_sales_person", return_value="SP-MGR"), \
             patch(ORG + ".get_active_positions", return_value=["P-MGR"]), \
             patch(ORG + ".get_child_positions", return_value=[]), \
             patch(ORG + ".get_position_units", return_value=["U-1"]), \
             patch(ORG + ".get_unit_leader", return_value="P-OTHER"), \
             patch(ORG + ".get_unit_members", return_value=[frappe._dict(position="P-MEMBER")]), \
             patch(ORG + ".get_position_holder", side_effect=lambda p, d: ("Sales Person", "SP-MEMBER") if p == "P-MEMBER" else None), \
             patch.object(perm.frappe.db, "get_value", return_value="C1"):
            scope = perm.get_visible_scope("manager@example.com")
        self.assertEqual(scope["team"], set())

    def test_no_linked_sales_person_has_no_visibility(self):
        with patch.object(perm, "get_user_sales_person", return_value=None):
            self.assertEqual(
                perm.get_visible_scope("x@example.com"), {"own": None, "team": set()}
            )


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

    def _make_entry(self, sales_person, tag, company=None):
        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "event_type": "Invoice Earned",
                "company": company or self.company,
                "event_key": f"isolation-{tag}-{frappe.generate_hash(length=8)}",
                "posting_date": nowdate(),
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

    def _list_entries(self, entry_a=None, entry_b=None):
        names = [(entry_a or self.entry_a).name, (entry_b or self.entry_b).name]
        return frappe.get_list(
            "Commission Entry", filters={"name": ["in", names]}, pluck="name"
        )

    def _ensure_position(self, name):
        existing = frappe.db.get_value("Sales Position", {"position_name": name})
        if existing:
            return existing
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Position",
                    "position_name": name,
                    "company": self.company,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_assignment(self, position, sales_person, valid_to=None):
        existing = frappe.db.get_value(
            "Sales Position Assignment",
            {"position": position, "participant": sales_person},
            "name",
        )
        if existing:
            return existing
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Position Assignment",
                    "position": position,
                    "participant_type": "Sales Person",
                    "participant": sales_person,
                    "valid_from": "2020-01-01",
                    "valid_to": valid_to,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_relationship(self, parent, child, relationship_type="Reporting", valid_to=None):
        existing = frappe.db.get_value(
            "Sales Position Relationship",
            {
                "parent_position": parent,
                "child_position": child,
                "relationship_type": relationship_type,
            },
            "name",
        )
        if existing:
            return existing
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Position Relationship",
                    "parent_position": parent,
                    "child_position": child,
                    "relationship_type": relationship_type,
                    "valid_from": "2020-01-01",
                    "valid_to": valid_to,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_unit(self, name):
        existing = frappe.db.get_value("Sales Organization Unit", {"unit_name": name})
        if existing:
            return existing
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Organization Unit",
                    "unit_name": name,
                    "company": self.company,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_membership(self, unit, position, is_leader=0, valid_to=None):
        existing = frappe.db.get_value(
            "Sales Organization Unit Membership",
            {"organization_unit": unit, "position": position},
            "name",
        )
        if existing:
            return existing
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Organization Unit Membership",
                    "organization_unit": unit,
                    "position": position,
                    "is_leader": is_leader,
                    "valid_from": "2020-01-01",
                    "valid_to": valid_to,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _with_savepoint(self, callback):
        frappe.db.savepoint("isolation_case")
        try:
            return callback()
        finally:
            frappe.db.rollback(save_point="isolation_case")

    # -- real Employee mapping ------------------------------------------------

    def test_real_employee_mapping_isolates_documents(self):
        self.assertTrue(
            self._as_user(
                self.seller,
                lambda: frappe.has_permission("Commission Entry", "read", doc=self.entry_a),
            )
        )
        self.assertFalse(
            self._as_user(
                self.seller,
                lambda: frappe.has_permission("Commission Entry", "read", doc=self.entry_b),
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
                lambda: frappe.has_permission("Commission Entry", "read", doc=self.entry_a),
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
        rows = self._as_user(
            self.seller,
            lambda: frappe.get_all(
                "Commission Entry",
                filters={"name": ["in", [self.entry_a.name, self.entry_b.name]]},
                pluck="name",
            ),
        )
        self.assertIn(self.entry_b.name, rows)

    # -- hierarchy ------------------------------------------------------------

    def _build_hierarchy(self):
        pos_mgr = self._ensure_position("Isolation Manager Seat")
        pos_sub = self._ensure_position("Isolation Sub Seat")
        self._ensure_assignment(pos_mgr, self.sales_person_a)
        self._ensure_assignment(pos_sub, self.sales_person_b)
        return pos_mgr, pos_sub

    def test_hierarchy_scopes_manager_visibility(self):
        def scenario():
            pos_mgr, pos_sub = self._build_hierarchy()
            self._ensure_relationship(pos_mgr, pos_sub)
            self.assertTrue(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )
            self.assertIn(self.entry_b.name, self._as_user(self.seller, self._list_entries))

        self._with_savepoint(scenario)

    def test_expired_reporting_relationship_grants_nothing(self):
        def scenario():
            pos_mgr, pos_sub = self._build_hierarchy()
            self._ensure_relationship(
                pos_mgr, pos_sub, valid_to=add_days(nowdate(), -1)
            )
            self.assertFalse(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )
            # Own entry stays readable.
            self.assertTrue(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_a
                    ),
                )
            )

        self._with_savepoint(scenario)

    def test_expired_assignment_grants_nothing(self):
        def scenario():
            pos_mgr = self._ensure_position("Isolation Manager Seat")
            pos_sub = self._ensure_position("Isolation Sub Seat")
            frappe.get_doc(
                {
                    "doctype": "Sales Position Assignment",
                    "position": pos_mgr,
                    "participant_type": "Sales Person",
                    "participant": self.sales_person_a,
                    "valid_from": "2020-01-01",
                    "valid_to": add_days(nowdate(), -1),
                }
            ).insert(ignore_permissions=True)
            self._ensure_assignment(pos_sub, self.sales_person_b)
            self._ensure_relationship(pos_mgr, pos_sub)
            self.assertFalse(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )

        self._with_savepoint(scenario)

    def test_expired_unit_membership_grants_nothing(self):
        def scenario():
            pos_mgr, pos_sub = self._build_hierarchy()
            unit = self._ensure_unit("Isolation Unit")
            frappe.get_doc(
                {
                    "doctype": "Sales Organization Unit Membership",
                    "organization_unit": unit,
                    "position": pos_mgr,
                    "is_leader": 1,
                    "valid_from": "2020-01-01",
                    "valid_to": add_days(nowdate(), -1),
                }
            ).insert(ignore_permissions=True)
            self._ensure_membership(unit, pos_sub)
            self.assertFalse(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )

        self._with_savepoint(scenario)

    def test_commission_rollup_grants_no_read(self):
        def scenario():
            pos_mgr, pos_sub = self._build_hierarchy()
            self._ensure_relationship(
                pos_mgr, pos_sub, relationship_type="Commission Roll-up"
            )
            self.assertFalse(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )

        self._with_savepoint(scenario)

    def test_unit_member_gets_no_peer_visibility(self):
        def scenario():
            pos_mgr, pos_sub = self._build_hierarchy()
            unit = self._ensure_unit("Isolation Unit")
            self._ensure_membership(unit, pos_mgr, is_leader=0)
            self._ensure_membership(unit, pos_sub)
            self.assertFalse(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )

        self._with_savepoint(scenario)

    def test_unit_leader_sees_members(self):
        def scenario():
            pos_mgr, pos_sub = self._build_hierarchy()
            unit = self._ensure_unit("Isolation Unit")
            self._ensure_membership(unit, pos_mgr, is_leader=1)
            self._ensure_membership(unit, pos_sub)
            self.assertTrue(
                self._as_user(
                    self.seller,
                    lambda: frappe.has_permission(
                        "Commission Entry", "read", doc=self.entry_b
                    ),
                )
            )

        self._with_savepoint(scenario)

    def test_company_boundary_in_query(self):
        # A team grant in another company must never disclose this company's
        # entry, even for the same Sales Person (real SQL execution).
        scope = {"own": self.sales_person_a, "team": {("Other Company", self.sales_person_b)}}
        with patch.object(perm, "get_visible_scope", return_value=scope):
            rows = self._as_user(self.seller, self._list_entries)
        self.assertIn(self.entry_a.name, rows)
        self.assertNotIn(self.entry_b.name, rows)

    # -- API and export authorization ----------------------------------------

    def test_summary_api_scoped_for_seller(self):
        from sales_commission_management.sales_commission_management.api import (
            get_commission_summary,
        )

        rows = self._as_user(self.seller, lambda: get_commission_summary())
        names = {row.get("name") for row in rows or []}
        self.assertIn(self.entry_a.name, names)
        self.assertNotIn(self.entry_b.name, names)

    def test_summary_api_is_narrower_for_accounts_user(self):
        # api.py uses is_commission_privileged(), which excludes Accounts User,
        # so the API is narrower than the DocType read permission. Recorded in
        # the access matrix as a policy to resolve.
        from sales_commission_management.sales_commission_management.api import (
            get_commission_summary,
            get_commission_totals,
        )

        rows = self._as_user(self.accounts_seller, lambda: get_commission_summary())
        self.assertEqual(rows, [])
        totals = self._as_user(self.accounts_seller, lambda: get_commission_totals())
        self.assertEqual(totals.get("count"), 0)

    def test_totals_api_scoped_for_seller(self):
        from sales_commission_management.sales_commission_management.api import (
            get_commission_totals,
        )

        totals = self._as_user(self.seller, lambda: get_commission_totals())
        expected = frappe.db.sql(
            "select count(*) from `tabCommission Entry` where docstatus < 2 and sales_person = %s",
            (self.sales_person_a,),
        )[0][0]
        self.assertEqual(totals.get("count"), expected)

    def test_export_permission_follows_document_scope(self):
        self.assertTrue(
            frappe.has_permission(
                "Commission Entry", "export", doc=self.entry_a, user=self.seller
            )
        )
        self.assertFalse(
            frappe.has_permission(
                "Commission Entry", "export", doc=self.entry_b, user=self.seller
            )
        )

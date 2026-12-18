"""Phase 2: Frappe module scaffolding is discoverable and behavior-preserving.

Module boundaries are packaging only. Existing DocTypes keep their module and
their identity, and every workspace link must point at an existing record.
"""

import importlib
import os
import unittest

import frappe

MODULE_PACKAGES = {
    "Sales Commission Management": "sales_commission_management",
    "Sales Performance": "sales_performance",
    "Sales Organization": "sales_organization",
    "Sales Credit Governance": "sales_credit_governance",
}

NEW_WORKSPACES = ("Sales Performance", "Sales Organization", "Sales Credit Governance")


class TestModuleScaffolding(unittest.TestCase):
    def test_modules_txt_lists_every_module(self):
        app_path = frappe.get_app_path("sales_commission_management")
        with open(os.path.join(app_path, "modules.txt"), encoding="utf-8") as handle:
            modules = [line.strip() for line in handle if line.strip()]
        self.assertEqual(sorted(modules), sorted(MODULE_PACKAGES))

    def test_each_module_package_is_importable(self):
        for package in MODULE_PACKAGES.values():
            module = importlib.import_module(f"sales_commission_management.{package}")
            self.assertTrue(module.__name__)

    def test_module_defs_exist_after_migrate(self):
        existing = {
            row.name
            for row in frappe.get_all(
                "Module Def", filters={"app_name": "sales_commission_management"}
            )
        }
        for module in MODULE_PACKAGES:
            self.assertIn(module, existing)

    def test_workspace_shells_exist(self):
        for name in NEW_WORKSPACES:
            self.assertTrue(frappe.db.exists("Workspace", name), name)

    def test_workspace_links_resolve(self):
        for name in NEW_WORKSPACES:
            workspace = frappe.get_doc("Workspace", name)
            for link in workspace.links:
                if link.type == "Card Break":
                    continue
                if link.link_type == "DocType":
                    self.assertTrue(
                        frappe.db.exists("DocType", link.link_to),
                        f"{name}: {link.link_to}",
                    )
                elif link.link_type == "Report":
                    self.assertTrue(
                        frappe.db.exists("Report", link.link_to),
                        f"{name}: {link.link_to}",
                    )

    def test_module_ownership_guards(self):
        # The financial commission ledger never leaves Sales Commission
        # Management, and Sales Credit Event stays there until its own move is
        # approved. This guard does not need editing when a new Performance
        # DocType is added - only when a move is approved.
        financial = {
            "Commission Entry",
            "Commission Settlement",
            "Commission Settlement Item",
            "Commission Accrual Batch",
            "Commission Accrual Batch Item",
            "Commission Payout Event",
            "Commission Period",
            "Commission Plan",
            "Commission Plan Version",
            "Commission Rule",
            "Commission Slab",
            "Commission Contributor",
            "Commission Target",
            "Commission Settings",
            "Commission Account Mapping",
            "Commission GL Idempotency",
            "Commission Collection Event",
            "Commission Salary Allocation",
        }
        for name in financial:
            self.assertEqual(
                frappe.db.get_value("DocType", name, "module"),
                "Sales Commission Management",
                name,
            )
        self.assertEqual(
            frappe.db.get_value("DocType", "Sales Credit Event", "module"),
            "Sales Commission Management",
        )
        approved_organization = {
            "Sales Position",
            "Sales Position Assignment",
            "Sales Organization Unit",
            "Sales Organization Unit Membership",
            "Sales Position Relationship",
            "Sales Territory Alignment",
        }
        self.assertEqual(
            set(
                frappe.get_all(
                    "DocType",
                    filters={"module": "Sales Organization", "custom": 0},
                    pluck="name",
                )
            ),
            approved_organization,
        )
        self.assertEqual(
            frappe.get_all(
                "DocType",
                filters={"module": "Sales Credit Governance", "custom": 0},
                pluck="name",
            ),
            [],
        )

    def test_workspaces_are_standard(self):
        for name in NEW_WORKSPACES:
            workspace = frappe.get_doc("Workspace", name)
            self.assertEqual(workspace.standard, 1, name)

    def test_sidebar_shells_carry_items(self):
        for name in NEW_WORKSPACES:
            sidebar = frappe.get_doc("Sidebar", name)
            self.assertEqual(sidebar.standard, 1, name)
            self.assertTrue(sidebar.items, name)

    def test_dock_lists_every_module_sidebar(self):
        # The desk app rail (dock) renders the app's Dock record. Without it
        # the app's modules never appear next to Accounts, Selling, ...
        dock = frappe.get_doc("Dock", "sales_commission_management")
        links = sorted(
            row.link_to for row in dock.items if row.link_type == "Sidebar"
        )
        self.assertEqual(links, sorted(MODULE_PACKAGES))
        for name in links:
            self.assertTrue(frappe.db.exists("Sidebar", name), name)

    def test_module_roles_exist(self):
        for role in (
            "Sales Performance User",
            "Sales Performance Manager",
            "Sales Organization Manager",
        ):
            self.assertTrue(frappe.db.exists("Role", role), role)

    def test_new_workspaces_are_role_restricted(self):
        # Visibility is navigation, not security, but the workspaces must not
        # be public once the module role model exists.
        for name in NEW_WORKSPACES:
            workspace = frappe.get_doc("Workspace", name)
            self.assertTrue(workspace.roles, name)

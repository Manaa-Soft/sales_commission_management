"""Milestone B step 1: the performance registries are seeded and key-stable.

Registry keys are permanent identities hashed by approved versions; labels are
cosmetic. The registries are controlled configuration, read-only for users.
"""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_performance import performance_contract as contract


class TestPerformanceRegistries(_BaseTestCase):
    def test_owner_types_are_seeded_from_the_contract(self):
        for key in contract.OWNER_TYPES:
            self.assertTrue(
                frappe.db.exists("Performance Owner Type", key), key
            )

    def test_scope_dimensions_are_seeded_from_the_contract(self):
        for key in contract.SCOPE_DIMENSIONS:
            self.assertTrue(
                frappe.db.exists("Performance Scope Dimension", key), key
            )

    def test_registry_key_is_immutable(self):
        doc = frappe.get_doc("Performance Owner Type", "Sales Person")
        doc.owner_type_key = "Sales Person Renamed"
        with self.assertRaises(frappe.ValidationError):
            doc.save(ignore_permissions=True)

    def test_registry_label_is_editable_without_changing_the_key(self):
        doc = frappe.get_doc("Performance Scope Dimension", "region")
        original = doc.label
        doc.label = original + " (label)"
        doc.save(ignore_permissions=True)
        doc.reload()
        self.assertEqual(doc.dimension_key, "region")
        self.assertNotEqual(doc.label, original)

    def test_registries_are_read_only_for_non_admin_roles(self):
        for doctype in ("Performance Owner Type", "Performance Scope Dimension"):
            permissions = {row.role: row for row in frappe.get_meta(doctype).permissions}
            self.assertEqual(permissions["System Manager"].write, 1)
            self.assertEqual(permissions["Sales Performance Manager"].write, 0)
            self.assertEqual(permissions["Commission Manager"].write, 0)
            self.assertEqual(permissions["Accounts Manager"].write, 0)

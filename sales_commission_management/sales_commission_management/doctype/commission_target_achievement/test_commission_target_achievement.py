import frappe
try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestCommissionTargetAchievement(_BaseTestCase):
    def test_details_field_marked_summary_only(self):
        """Achievement details are deferred: no drill-down audit rows in this phase."""
        field = frappe.get_meta("Commission Target Achievement").get_field("details")
        self.assertIsNotNone(field)
        self.assertEqual(field.fieldtype, "Table")
        self.assertEqual(field.options, "Commission Target Achievement Detail")
        self.assertTrue(field.read_only)
        self.assertTrue(field.hidden)
        self.assertIn("Summary only", field.description or "")
        self.assertIn("not generated", (field.description or "").lower())

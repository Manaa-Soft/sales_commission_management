import unittest

import frappe


class TestCommissionPlanVersionDocType(unittest.TestCase):
    def test_doctype_exists_and_is_submittable(self):
        self.assertTrue(frappe.db.exists("DocType", "Commission Plan Version"))
        self.assertTrue(frappe.get_meta("Commission Plan Version").is_submittable)

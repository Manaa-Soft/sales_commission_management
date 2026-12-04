from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase


class TestCommissionSettings(IntegrationTestCase):
    def _make_settings(self, default_payout_account="ACC-PAYOUT"):
        doc = frappe.get_doc("Commission Settings")
        doc.default_payout_account = default_payout_account
        return doc

    def test_missing_default_payout_account_throws_explicit_message(self):
        doc = self._make_settings("MISSING-ACCOUNT")
        with patch("frappe.db.get_value", return_value=None):
            with self.assertRaises(frappe.ValidationError) as ctx:
                doc.validate()
        self.assertIn("does not exist", str(ctx.exception))
        self.assertIn("MISSING-ACCOUNT", str(ctx.exception))

    def test_invalid_default_payout_account_validation_preserved(self):
        doc = self._make_settings("ACC-INVALID")
        invalid_info = {
            "company": "Test Co",
            "account_type": "Receivable",
            "is_group": 0,
            "disabled": 0,
        }
        with patch("frappe.db.get_value", return_value=invalid_info):
            with self.assertRaises(frappe.ValidationError) as ctx:
                doc.validate()
        self.assertIn(
            "enabled, non-group Cash or Bank account",
            str(ctx.exception),
        )

    def test_unexpected_database_exception_surfaces(self):
        doc = self._make_settings("ACC-DB-ERR")

        def boom(*args, **kwargs):
            raise RuntimeError("db connection lost")

        with patch("frappe.db.get_value", side_effect=boom):
            with self.assertRaises(RuntimeError) as ctx:
                doc.validate()
        self.assertIn("db connection lost", str(ctx.exception))

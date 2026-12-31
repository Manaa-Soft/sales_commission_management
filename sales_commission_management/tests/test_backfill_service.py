"""Tests for the controlled historical backfill service (WP-G)."""

import frappe
from frappe.tests import IntegrationTestCase


class TestBackfillService(IntegrationTestCase):
    def test_preview_returns_dict_with_required_keys(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        result = bs.backfill_preview({})
        self.assertIsInstance(result, dict)
        for key in ("to_create", "to_skip", "to_reject", "to_fail"):
            self.assertIn(key, result)
            self.assertIsInstance(result[key], list)

    def test_preview_performs_no_writes(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        before = frappe.db.count("Performance Target Progress Event")
        bs.backfill_preview({})
        after = frappe.db.count("Performance Target Progress Event")
        self.assertEqual(before, after)

    def test_execute_requires_approved_by(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        with self.assertRaises(Exception):
            bs.backfill_execute({}, approved_by=None)

    def test_execute_rejects_invalid_approver(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        with self.assertRaises(Exception):
            bs.backfill_execute({}, approved_by="nonexistent_user@example.com")

    def test_execute_rejects_self_approval(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        with self.assertRaises(Exception):
            bs.backfill_execute({}, approved_by=frappe.session.user)

    def test_execute_returns_audit_record(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        import unittest.mock as mock
        with mock.patch.object(bs.frappe, "session", mock.MagicMock(user="other_user")), \
             mock.patch.object(bs.frappe, "has_permission", return_value=True), \
             mock.patch.object(bs.frappe, "get_roles", return_value=["System Manager"]):
            audit = bs.backfill_execute({}, approved_by="Administrator")
        self.assertIsInstance(audit, dict)
        self.assertIn("approved_by", audit)
        self.assertEqual(audit["approved_by"], "Administrator")
        for key in ("created", "skipped", "rejected", "failed"):
            self.assertIn(key, audit)
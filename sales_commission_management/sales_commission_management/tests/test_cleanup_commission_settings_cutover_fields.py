"""Tests for the cleanup_commission_settings_cutover_fields migration patch."""

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.patches import cleanup_commission_settings_cutover_fields as patch


class TestCleanupCommissionSettingsCutoverFields(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        # Seed obsolete and unrelated Singles rows via raw SQL.
        for field, value in (
            ("target_progress_cutover_date", "2026-01-15"),
            ("sales_credit_cutover_date", "2026-02-20"),
            ("unrelated_field", "keep-me"),
        ):
            frappe.db.sql(
                "INSERT INTO `tabSingles` (doctype, field, value) "
                "VALUES (%s, %s, %s) "
                "ON DUPLICATE KEY UPDATE value = VALUES(value)",
                ("Commission Settings", field, value),
            )

    def _obsolete_rows(self):
        return frappe.db.sql(
            "SELECT field, value FROM `tabSingles` "
            "WHERE doctype = %s AND field IN (%s, %s)",
            ("Commission Settings",) + patch.OBSOLETE_FIELDS,
            as_dict=True,
        )

    def _unrelated_value(self):
        rows = frappe.db.sql(
            "SELECT value FROM `tabSingles` "
            "WHERE doctype = %s AND field = %s",
            ("Commission Settings", "unrelated_field"),
            as_dict=True,
        )
        return rows[0]["value"] if rows else None

    def test_captures_and_deletes_only_obsolete_fields(self):
        before = {r["field"]: r["value"] for r in self._obsolete_rows()}
        self.assertEqual(before.get("target_progress_cutover_date"), "2026-01-15")
        self.assertEqual(before.get("sales_credit_cutover_date"), "2026-02-20")

        patch.execute()

        # Obsolete rows gone.
        self.assertEqual(self._obsolete_rows(), [])
        # Unrelated row preserved.
        self.assertEqual(self._unrelated_value(), "keep-me")

    def test_read_failure_aborts_before_deletion(self):
        original_sql = frappe.db.sql
        call_count = {"n": 0}

        def failing_sql(*args, **kwargs):
            # First invocation is the audit SELECT; raise to simulate read failure.
            if call_count["n"] == 0:
                call_count["n"] += 1
                raise RuntimeError("simulated read failure")
            call_count["n"] += 1
            return original_sql(*args, **kwargs)

        frappe.db.sql = failing_sql
        try:
            with self.assertRaises(Exception):
                patch.execute()
        finally:
            frappe.db.sql = original_sql

        # Rows must still be present after the aborted run.
        remaining = {r["field"]: r["value"] for r in self._obsolete_rows()}
        self.assertIn("target_progress_cutover_date", remaining)
        self.assertIn("sales_credit_cutover_date", remaining)

    def test_idempotent_second_run_is_noop(self):
        patch.execute()
        self.assertEqual(self._obsolete_rows(), [])

        # Second run must not raise and must leave unrelated row intact.
        patch.execute()
        self.assertEqual(self._obsolete_rows(), [])
        self.assertEqual(self._unrelated_value(), "keep-me")
"""
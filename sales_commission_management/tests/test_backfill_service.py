"""Tests for the controlled historical backfill service (WP-G)."""

import frappe
import unittest.mock as mock
from frappe.tests import IntegrationTestCase


class _BackfillFixture(IntegrationTestCase):
    """Shared fixture: two approved Performance Targets with no progress events."""

    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Backfill Test Plan " + frappe.generate_hash(length=6),
                "company": self.company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}]',
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        sp_group = frappe.get_all("Sales Person", filters={"is_group": 1}, pluck="name", limit=1)
        if not sp_group:
            frappe.get_doc({"doctype": "Sales Person", "sales_person_name": "BF Group", "is_group": 1}).insert(ignore_permissions=True)
        self.sales_person = frappe.get_doc(
            {"doctype": "Sales Person", "sales_person_name": "BF SP " + frappe.generate_hash(length=6),
             "parent_sales_person": frappe.get_all("Sales Person", filters={"is_group": 1}, pluck="name", limit=1)[0]}
        ).insert(ignore_permissions=True).name
        self.target_a = frappe.get_doc(
            {
                "doctype": "Performance Target",
                "performance_plan": self.plan.name,
                "plan_version": self.version.name,
                "owner_type": "Sales Person",
                "target_owner": self.sales_person,
                "metric": "Net Sales",
                "measurement_basis": "Direct Sales Credit",
                "target_value": 1000,
                "currency": "USD",
                "period_from": "2026-01-01",
                "period_to": "2026-06-30",
                "company": self.company,
            }
        ).insert(ignore_permissions=True)
        self.target_a.submit()
        self.target_b = frappe.get_doc(
            {
                "doctype": "Performance Target",
                "performance_plan": self.plan.name,
                "plan_version": self.version.name,
                "owner_type": "Sales Person",
                "target_owner": self.sales_person,
                "metric": "Net Sales",
                "measurement_basis": "Direct Sales Credit",
                "target_value": 500,
                "currency": "USD",
                "period_from": "2026-07-01",
                "period_to": "2026-12-31",
                "company": self.company,
            }
        ).insert(ignore_permissions=True)
        self.target_b.submit()
        # Create a source Sales Credit Event so targets are eligible for backfill.
        from sales_commission_management.sales_commission_management.sales_credit import build_credit_event_key
        event_data = frappe._dict(
            {
                "source_doctype": "Sales Invoice",
                "source_document": "SI-TEST-1",
                "source_row": "ROW-1",
                "credit_rule_version": None,
                "rollup_policy_version": None,
                "recipient_type": "Sales Person",
                "recipient_id": self.sales_person,
                "position_assignment": None,
                "credit_pool": "PRIMARY_SELLER",
                "credit_type": "PRIMARY_SELLER",
                "metric": "Net Sales",
                "credit_stream_key": "BASE:SP-1",
                "event_type": "Credit",
                "derived_from_credit_event": None,
                "reverses_event": None,
                "cumulative_reversed_amount": None,
                "cumulative_reversed_quantity": None,
            }
        )
        event_key = build_credit_event_key(event_data)
        frappe.get_doc(
            {
                "doctype": "Sales Credit Event",
                "source_doctype": "Sales Invoice",
                "source_document": "SI-TEST-1",
                "source_row": "ROW-1",
                "credit_type": "PRIMARY_SELLER",
                "credit_pool": "PRIMARY_SELLER",
                "credit_stream_key": "BASE:SP-1",
                "recipient_type": "Sales Person",
                "recipient_id": self.sales_person,
                "company": self.company,
                "metric": "Net Sales",
                "credited_amount": 1000.0,
                "credited_quantity": 10.0,
                "currency": "USD",
                "event_key": event_key,
                "event_type": "Credit",
            }
        ).insert(ignore_permissions=True)


class TestBackfillService(_BackfillFixture):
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
        with mock.patch.object(bs.frappe, "session", mock.MagicMock(user="other_user")), \
             mock.patch.object(bs.frappe, "has_permission", return_value=True), \
             mock.patch.object(bs.frappe, "get_roles", return_value=["System Manager"]):
            audit = bs.backfill_execute({}, approved_by="Administrator")
        self.assertIsInstance(audit, dict)
        self.assertIn("approved_by", audit)
        self.assertEqual(audit["approved_by"], "Administrator")
        for key in ("created", "skipped", "rejected", "failed"):
            self.assertIn(key, audit)

    def test_savepoint_isolation(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        from sales_commission_management.sales_performance import performance_refresh as pr

        # Monkeypatch refresh_for_target to succeed for target_a, fail for target_b.
        import sales_commission_management.sales_performance.performance_refresh as pr_mod
        original = pr_mod.refresh_for_target
        def patched(target_name):
            if target_name == self.target_b.name:
                raise RuntimeError("simulated failure for target B")
            return original(target_name)
        pr_mod.refresh_for_target = patched
        try:
            with mock.patch.object(bs.frappe, "session", mock.MagicMock(user="other_user")), \
                 mock.patch.object(bs.frappe, "has_permission", return_value=True), \
                 mock.patch.object(bs.frappe, "get_roles", return_value=["System Manager"]):
                audit = bs.backfill_execute({}, approved_by="Administrator")
        finally:
            pr.refresh_for_target = original

        # target_a should be in created or skipped (no events before, so created if refresh succeeded).
        # target_b should be in failed.
        self.assertIn(self.target_b.name, [f.get("target") for f in audit["failed"]])
        # target_a should not be in failed.
        self.assertNotIn(self.target_a.name, [f.get("target") for f in audit["failed"]])

    def test_retry_after_partial_failure(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        from sales_commission_management.sales_performance import performance_refresh as pr

        # First run: target_a succeeds, target_b fails.
        import sales_commission_management.sales_performance.performance_refresh as pr_mod
        original = pr_mod.refresh_for_target
        def patched(target_name):
            if target_name == self.target_b.name:
                raise RuntimeError("simulated failure for target B")
            return original(target_name)
        pr_mod.refresh_for_target = patched
        try:
            with mock.patch.object(bs.frappe, "session", mock.MagicMock(user="other_user")), \
                 mock.patch.object(bs.frappe, "has_permission", return_value=True), \
                 mock.patch.object(bs.frappe, "get_roles", return_value=["System Manager"]):
                audit1 = bs.backfill_execute({}, approved_by="Administrator")
        finally:
            pr.refresh_for_target = original

        # Second run: both should succeed (target_a already done, target_b retried).
        with mock.patch.object(bs.frappe, "session", mock.MagicMock(user="other_user")), \
             mock.patch.object(bs.frappe, "has_permission", return_value=True), \
             mock.patch.object(bs.frappe, "get_roles", return_value=["System Manager"]):
            audit2 = bs.backfill_execute({}, approved_by="Administrator")

        # target_b should now be created or skipped (not failed).
        self.assertNotIn(self.target_b.name, [f.get("target") for f in audit2["failed"]])

    def test_approver_scope_rejection(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        # Approver without roles should be rejected.
        with mock.patch.object(bs.frappe, "get_roles", return_value=[]):
            with self.assertRaises(Exception):
                bs.backfill_execute({}, approved_by="Administrator")

    def test_audit_persistence_failure_propagates(self):
        from sales_commission_management.sales_performance import backfill_service as bs
        with mock.patch.object(bs.frappe, "session", mock.MagicMock(user="other_user")), \
             mock.patch.object(bs.frappe, "has_permission", return_value=True), \
             mock.patch.object(bs.frappe, "get_roles", return_value=["System Manager"]), \
             mock.patch.object(bs.frappe, "get_doc", side_effect=RuntimeError("audit persist failed")):
            with self.assertRaises(Exception):
                bs.backfill_execute({}, approved_by="Administrator")
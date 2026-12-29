"""Closed Commission Periods are immutable until explicitly reopened."""

import unittest

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management.doctype.commission_period.commission_period import (
    CommissionPeriod,
    reopen_commission_period,
)


class TestClosedPeriodGovernance(unittest.TestCase):
    def _before(self, **values):
        fields = {
            "company": "C1",
            "period_type": "Monthly",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": None,
            "status": "Closed",
        }
        fields.update(values)
        return fields

    def _doc(self, before, **values):
        fields = self._before(status="Closed")
        fields.update(values)
        doc = CommissionPeriod.__new__(CommissionPeriod)
        for key, value in fields.items():
            setattr(doc, key, value)
        doc.get_doc_before_save = lambda: frappe._dict(before)
        return doc

    def test_closed_period_cannot_change_boundaries(self):
        doc = self._doc(self._before(), period_to="2026-02-28")
        with self.assertRaises(frappe.ValidationError):
            doc._validate_closed_immutability()

    def test_closed_period_cannot_change_company(self):
        doc = self._doc(self._before(), company="C2")
        with self.assertRaises(frappe.ValidationError):
            doc._validate_closed_immutability()

    def test_reopen_through_the_operation_is_allowed(self):
        doc = self._doc(
            self._before(),
            status="Reopened",
            reopen_reason="month-end correction",
            reopened_by="Administrator",
            reopened_on="2026-02-01 10:00:00",
        )
        doc.flags = frappe._dict(in_period_reopen=True)
        doc._validate_closed_immutability()

    def test_direct_status_change_with_reason_is_blocked(self):
        # Only reopen_period() may leave Closed, even with a reason typed in.
        doc = self._doc(
            self._before(),
            status="Reopened",
            reopen_reason="month-end correction",
            reopened_by="Administrator",
            reopened_on="2026-02-01 10:00:00",
        )
        doc.flags = frappe._dict()
        with self.assertRaises(frappe.ValidationError):
            doc._validate_closed_immutability()

    def test_reopen_without_audit_fields_is_blocked(self):
        doc = self._doc(self._before(), status="Reopened", reopen_reason="why")
        doc.flags = frappe._dict(in_period_reopen=True)
        with self.assertRaises(frappe.ValidationError):
            doc._validate_closed_immutability()

    def test_open_period_can_change_boundaries(self):
        doc = self._doc(self._before(status="Open"), status="Open", period_to="2026-02-28")
        doc._validate_closed_immutability()


class TestReopenOperation(_BaseTestCase):
    """The real reopen operation, not a hand-built document."""

    def _closed_period(self):
        companies = frappe.get_all("Company", limit=1, pluck="name")
        if not companies:
            # Create a minimal company for test purposes
            comp = frappe.get_doc({
                "doctype": "Company",
                "company_name": "Test Company",
                "default_currency": "USD",
                "country": "United States",
            })
            comp.insert(ignore_permissions=True)
            frappe.db.commit()
            companies = [comp.name]
        company = companies[0]
        doc = frappe.get_doc({
            "doctype": "Commission Period",
            "company": company,
            "period_type": "Monthly",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
        }).insert(ignore_permissions=True)
        frappe.db.set_value("Commission Period", doc.name, "status", "Closed")
        doc.reload()
        return doc

    def test_reopen_operation_records_audit_fields_and_clears_flag(self):
        doc = self._closed_period()
        doc.reopen_period("month-end correction")
        self.assertEqual(doc.status, "Reopened")
        self.assertEqual(doc.reopen_reason, "month-end correction")
        self.assertTrue(doc.reopened_by)
        self.assertTrue(doc.reopened_on)
        self.assertNotIn("in_period_reopen", doc.flags)
        doc.reload()
        self.assertEqual(doc.status, "Reopened")
        # All three audit values must survive the round trip, not just memory.
        self.assertEqual(doc.reopen_reason, "month-end correction")
        self.assertTrue(doc.reopened_by)
        self.assertTrue(doc.reopened_on)

    def test_reopen_flag_is_cleared_when_save_fails(self):
        from unittest.mock import patch

        doc = self._closed_period()
        with patch.object(CommissionPeriod, "save", side_effect=RuntimeError("save failed")):
            with self.assertRaises(RuntimeError):
                doc.reopen_period("reason")
        self.assertNotIn("in_period_reopen", doc.flags)

    def test_whitelisted_operation_reopens(self):
        doc = self._closed_period()
        reopen_commission_period(doc.name, "api reason")
        doc.reload()
        self.assertEqual(doc.status, "Reopened")
        self.assertEqual(doc.reopen_reason, "api reason")

    def _call_api(self, http_method, docname, reason):
        from types import SimpleNamespace
        from unittest.mock import patch

        from frappe.handler import execute_cmd

        cmd = (
            "sales_commission_management.sales_commission_management."
            "doctype.commission_period.commission_period.reopen_commission_period"
        )
        with patch.object(
            frappe.local, "request", SimpleNamespace(method=http_method), create=True
        ), patch.dict(frappe.form_dict, {"docname": docname, "reason": reason}):
            return execute_cmd(cmd)

    def test_api_accepts_post_and_rejects_get(self):
        if not hasattr(frappe, "allowed_http_methods_for_whitelisted_func"):
            self.skipTest("HTTP method metadata not available on this Frappe version")
        doc = self._closed_period()
        with self.assertRaises(frappe.PermissionError):
            self._call_api("GET", doc.name, "reason")
        doc.reload()
        self.assertEqual(doc.status, "Closed")
        self._call_api("POST", doc.name, " reason ")
        doc.reload()
        self.assertEqual(doc.status, "Reopened")
        # The operation normalizes the reason before storing it.
        self.assertEqual(doc.reopen_reason, "reason")

    def test_whitelisted_operation_rejects_unauthorized_role(self):
        from unittest.mock import patch

        doc = self._closed_period()
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_period.commission_period.frappe.get_roles",
            return_value=["Sales Person"],
        ):
            with self.assertRaises(frappe.PermissionError):
                reopen_commission_period(doc.name, "reason")
        doc.reload()
        self.assertEqual(doc.status, "Closed")

"""Closed Commission Periods are immutable until explicitly reopened."""

import unittest

import frappe

from sales_commission_management.sales_commission_management.doctype.commission_period.commission_period import (
    CommissionPeriod,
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

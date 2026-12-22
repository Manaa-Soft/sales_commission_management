"""Phase 1 schema/validation tests for Performance Target Progress Event."""

import json
import os
import unittest
from unittest.mock import patch

from sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event import (
    PerformanceTargetProgressEvent,
)


def _make(**kwargs):
    doc = PerformanceTargetProgressEvent.__new__(PerformanceTargetProgressEvent)
    base = {
        "name": "EVT-1",
        "event_key": "EVT-1",
        "logical_key": "LOG-1",
        "event_type": "Credit",
        "calculation_status": "Complete",
        "posting_date": "2026-01-01",
        "company": "ACME",
        "performance_target": "PT-1",
        "plan_version": "PPV-1",
        "config_hash": "abc123",
        "owner_type": "Sales Person",
        "target_owner": "SP-1",
        "metric": "Gross Profit",
        "measurement_basis": "Gross Profit",
        "period_from": "2026-01-01",
        "period_to": "2026-12-31",
        "source_doctype": "Sales Invoice",
        "source_document": "SINV-1",
        "source_row": "row-1",
        "credited_amount": 100,
        "metric_amount": 100,
        "reverses_event": None,
        "supersedes_event": None,
        "reason_code": None,
    }
    base.update(kwargs)
    doc.__dict__.update(base)
    doc.get = lambda key, default=None: doc.__dict__.get(key, default)
    doc.is_new = lambda: True
    return doc


class TestPerformanceTargetProgressEventPhase1(unittest.TestCase):
    def test_schema_has_no_commission_dependency_fields(self):
        path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "sales_performance",
            "doctype",
            "performance_target_progress_event",
            "performance_target_progress_event.json",
        )
        schema = json.load(open(path, encoding="utf-8"))
        names = {f["fieldname"] for f in schema["fields"]}
        forbidden = {
            "commission_plan",
            "commission_entry",
            "commission_target_progress_event",
            "commission_target_row_id",
        }
        self.assertFalse(names & forbidden)
        self.assertIn("logical_key", names)
        self.assertIn("event_key", names)
        self.assertIn("supersedes_event", names)
        self.assertIn("reverses_event", names)

    def test_immutable_on_update(self):
        doc = _make()
        doc.is_new = lambda: False
        with patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.throw",
            side_effect=ValueError("immutable"),
        ) as throw:
            with self.assertRaises(ValueError):
                doc.validate()
        self.assertIn("immutable", str(throw.call_args[0][0]).lower())

    def test_delete_blocked(self):
        doc = _make()
        with patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.throw",
            side_effect=ValueError("no-delete"),
        ):
            with self.assertRaises(ValueError):
                doc.on_trash()

    def test_reversal_requires_reference(self):
        doc = _make(event_type="Reversal", reverses_event=None, credited_amount=-10, metric_amount=-10)
        with patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.throw",
            side_effect=ValueError("bad"),
        ) as throw:
            with self.assertRaises(ValueError):
                doc.validate()
        self.assertIn("reverses_event", str(throw.call_args[0][0]))

    def test_reversal_must_be_negative(self):
        doc = _make(event_type="Reversal", reverses_event="EVT-0", credited_amount=10, metric_amount=10)
        fake_original = type("Obj", (), {})()
        fake_original.name = "EVT-0"
        fake_original.event_type = "Credit"
        fake_original.performance_target = "PT-1"
        fake_original.logical_key = "LOG-1"
        with patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.db.get_value",
            return_value=fake_original,
        ), patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.db.exists",
            return_value=None,
        ), patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.throw",
            side_effect=ValueError("positive"),
        ) as throw:
            with self.assertRaises(ValueError):
                doc.validate()
        self.assertIn("positive", str(throw.call_args[0][0]).lower())

    def test_duplicate_reversal_blocked(self):
        doc = _make(event_type="Reversal", reverses_event="EVT-0", credited_amount=-10, metric_amount=-10)
        fake_original = type("Obj", (), {})()
        fake_original.name = "EVT-0"
        fake_original.event_type = "Credit"
        fake_original.performance_target = "PT-1"
        fake_original.logical_key = "LOG-1"
        with patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.db.get_value",
            return_value=fake_original,
        ), patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.db.exists",
            return_value="EVT-REV-1",
        ), patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.throw",
            side_effect=ValueError("dup"),
        ) as throw:
            with self.assertRaises(ValueError):
                doc.validate()
        self.assertIn("already been reversed", str(throw.call_args[0][0]).lower())

    def test_adjustment_requires_reason(self):
        doc = _make(event_type="Adjustment", reason_code=None, credited_amount=5)
        with patch(
            "sales_commission_management.sales_performance.doctype.performance_target_progress_event.performance_target_progress_event.frappe.throw",
            side_effect=ValueError("reason"),
        ) as throw:
            with self.assertRaises(ValueError):
                doc.validate()
        self.assertIn("reason", str(throw.call_args[0][0]).lower())

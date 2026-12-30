"""End-to-end credit-to-achievement lifecycle tests (P1).

These tests pin the contract that a credit-basis Performance Target measurement
produces Progress Events with the correct amount, quantity, source identity and
target identity, and that distinct Sales Credit Events are not collapsed.

Baseline gap: before the credit-row adapter fix, _measure_performance_target
returned a measurement result without measurement_rows, so no Progress Events
were written and the Achievement projection stayed stale.  A second gap: the
raw Sales Credit Event rows expose credited_amount / credited_quantity rather
than the generic amount / quantity keys, and their identity (name) was not
included in the Progress Event logical key.
"""

import frappe
import unittest
from unittest.mock import patch


class _Target:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

    def get(self, key, default=None):
        return self.__dict__.get(key, default)

import sales_commission_management.sales_performance.performance_measurement as pm
from sales_commission_management.sales_commission_management import performance_engine as pe


def _credit_event(name, credited_amount=100.0, credited_quantity=5.0):
    return {
        "name": name,
        "recipient_type": "Sales Person",
        "recipient_id": "SP-1",
        "credit_pool": "Direct",
        "credit_type": "Direct Sales Credit",
        "event_type": "Credit",
        "metric": "Net Sales",
        "credited_amount": credited_amount,
        "credited_quantity": credited_quantity,
        "currency": "USD",
        "uom": "Nos",
        "company": "ACME",
        "source_doctype": "Sales Invoice",
        "source_document": "SINV-1",
        "source_row": "ROW-1",
        "posting_date": "2026-01-15",
        "target_credit_method": "Full Value",
    }


class TestCreditToAchievementE2E(unittest.TestCase):
    def _target(self, **kwargs):
        t = _Target(
            name="PT-1",
            plan_version="PV-1",
            company="ACME",
            owner_type="Sales Person",
            target_owner="SP-1",
            metric="Net Sales",
            measurement_basis="Direct Sales Credit",
            currency="USD",
            uom="Nos",
            period_from="2026-01-01",
            period_to="2026-12-31",
            target_credit_method="Full Value",
        )
        t.__dict__.update(kwargs)
        return t

    def test_credit_basis_result_includes_measurement_rows_with_amounts(self):
        target = self._target()
        version = _Target(plan="PLAN-1")
        contract = {"warnings": []}
        credit_events = [_credit_event("SCE-1", credited_amount=250.0, credited_quantity=12.0)]

        with patch.object(pm, "_load_target", return_value=target), \
             patch.object(pm, "_load_version", return_value=version), \
             patch.object(pm, "version_contract", return_value=contract), \
             patch.object(pm, "_credit_events_for_target", return_value=(credit_events, [])):
            result = pm._measure_performance_target("PT-1", as_of_cutoff="2026-12-31 23:59:59")

        self.assertIn("measurement_rows", result)
        self.assertEqual(len(result["measurement_rows"]), 1)
        row = result["measurement_rows"][0]
        # Credit rows carry credited_amount / credited_quantity (mapped to
        # amount / quantity by the Progress Event writer).
        self.assertEqual(row.get("credited_amount"), 250.0)
        self.assertEqual(row.get("credited_quantity"), 12.0)
        # Source identity must be preserved.
        self.assertEqual(row.get("source_document"), "SINV-1")
        self.assertEqual(row.get("source_row"), "ROW-1")

    def test_two_distinct_credit_events_are_not_collapsed(self):
        target = self._target()
        version = _Target(plan="PLAN-1")
        contract = {"warnings": []}
        credit_events = [
            _credit_event("SCE-A", credited_amount=100.0, credited_quantity=4.0),
            _credit_event("SCE-B", credited_amount=200.0, credited_quantity=8.0),
        ]

        with patch.object(pm, "_load_target", return_value=target), \
             patch.object(pm, "_load_version", return_value=version), \
             patch.object(pm, "version_contract", return_value=contract), \
             patch.object(pm, "_credit_events_for_target", return_value=(credit_events, [])):
            result = pm._measure_performance_target("PT-1", as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(len(result["measurement_rows"]), 2)
        # Distinct source identities must survive.
        keys = {r.get("name") or r.get("attribution_reference") for r in result["measurement_rows"]}
        self.assertEqual(len(keys), 2)

    def test_credit_basis_measurement_rows_feed_progress_event_writer(self):
        # Verify that record_target_measurement creates one event per credit row
        # with the correct amount, using the real ledger writer.
        import sales_commission_management.sales_performance.performance_ledger as ledger
        target = self._target()
        target.config_hash = "CFG-1"
        target.period_from = "2026-01-01"
        target.period_to = "2026-12-31"
        credit_events = [_credit_event("SCE-1", credited_amount=300.0, credited_quantity=15.0)]
        measurement = {"measurement": {}, "amount": 300.0, "quantity": 15.0, "currency": "USD", "uom": "Nos", "as_of_cutoff": "2026-12-31 23:59:59"}
        result = {
            "measurement": measurement,
            "measurement_rows": credit_events,
            "as_of_cutoff": "2026-12-31 23:59:59",
            "currency": "USD",
            "uom": "Nos",
            "diagnostics": [],
        }
        # Patch the DB write to capture the payload instead of persisting.
        captured = []
        original_insert = ledger.frappe.get_doc
        def fake_get_doc(*args, **kwargs):
            doc = args[0] if args else kwargs
            captured.append(doc)
            class _D:
                def insert(self, *a, **k):
                    return self
                name = "PE-1"
            return _D()
        with patch.object(ledger.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(ledger, "_find_latest_credit", return_value=None):
            out = ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="SINV-1")
        self.assertEqual(out["events_created"], 1)
        self.assertEqual(len(captured), 1)
        payload = captured[0]
        self.assertEqual(payload.get("credited_amount"), 300.0)
        self.assertEqual(payload.get("metric_amount"), 300.0)
        self.assertEqual(payload.get("attribution_reference"), "SCE-1")

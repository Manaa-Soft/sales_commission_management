"""ADR-0012 stacked-credit allocation acceptance tests (Conservative package).

Production activation is disabled by default; these tests exercise the pure
allocation service and the integration boundaries directly.
"""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    performance_engine,
    sales_credit,
)
from sales_commission_management.sales_commission_management.stacked_credit_allocation import (
    ALLOCATION_METHOD,
    ALLOCATION_VERSION,
    CREDIT_POOL_SPECIALIST_OVERLAY,
    CREDIT_TYPE_SPECIALIST_OVERLAY,
    allocate_row_components,
)


def _measurement(amount=1000.0, quantity=10.0):
    return {
        "metric": "Net Sales",
        "amount": amount,
        "quantity": quantity,
        "currency": "USD",
        "uom": "Nos",
    }


def _source():
    return {
        "source_doctype": "Sales Invoice",
        "source_document": "SI-STACK-1",
        "source_row": "ROW-1",
    }


def _contributor(sales_person, pct):
    return {
        "contributor_type": "Sales Person",
        "sales_person": sales_person,
        "allocated_percentage": pct,
    }


def _component(stack_group, attribution_id, contributors=None, **kwargs):
    out = {
        "stack_group": stack_group,
        "attribution_id": attribution_id,
        "rule": "R-" + stack_group,
        "plan_version": "PV-1",
        "contributors": contributors or [],
    }
    out.update(kwargs)
    return out


class TestStackedCreditAllocation(unittest.TestCase):
    def test_base_primary_equals_source_row_value(self):
        events = allocate_row_components(
            _source(),
            _measurement(),
            [_component("BASE", "BASE-1", [_contributor("SP-A", 100.0)])],
        )
        primary = [e for e in events if e["credit_pool"] == sales_credit.CREDIT_POOL_PRIMARY]
        self.assertEqual(len(primary), 1)
        self.assertEqual(primary[0]["credited_amount"], 1000.0)
        self.assertEqual(primary[0]["credited_quantity"], 10.0)
        self.assertEqual(primary[0]["credit_type"], sales_credit.CREDIT_TYPE_DIRECT)

    def test_multiple_base_recipients_largest_remainder_tie_break(self):
        events = allocate_row_components(
            _source(),
            _measurement(100.0, 10.0),
            [
                _component(
                    "BASE",
                    "BASE-1",
                    [
                        _contributor("SP-A", 33.33),
                        _contributor("SP-B", 33.33),
                        _contributor("SP-C", 33.34),
                    ],
                )
            ],
            precision=2,
        )
        primary = [e for e in events if e["credit_pool"] == sales_credit.CREDIT_POOL_PRIMARY]
        self.assertEqual(
            sorted(e["credited_amount"] for e in primary), [33.33, 33.33, 33.34]
        )
        self.assertEqual(sum(e["credited_amount"] for e in primary), 100.0)
        # Equal remainders must break ties deterministically by contributor order.
        first = allocate_row_components(
            _source(), _measurement(100.0),
            [_component("BASE", "BASE-1", [_contributor("SP-A", 33.33), _contributor("SP-B", 33.33), _contributor("SP-C", 33.34)])],
        )
        second = allocate_row_components(
            _source(), _measurement(100.0),
            [_component("BASE", "BASE-1", [_contributor("SP-A", 33.33), _contributor("SP-B", 33.33), _contributor("SP-C", 33.34)])],
        )
        self.assertEqual([e["event_key"] for e in first], [e["event_key"] for e in second])

    def test_specialist_overlay_does_not_inflate_primary_totals(self):
        events = allocate_row_components(
            _source(),
            _measurement(),
            [
                _component("BASE", "BASE-1", [_contributor("SP-A", 100.0)]),
                _component("SPECIALIST", "SPEC-1", [_contributor("SP-B", 100.0)]),
            ],
        )
        primary_total = performance_engine.measure_credit_basis(
            events, "Direct Sales Credit"
        )["amount"]
        self.assertEqual(primary_total, 1000.0)
        overlays = [e for e in events if e["credit_pool"] == CREDIT_POOL_SPECIALIST_OVERLAY]
        self.assertEqual(len(overlays), 1)
        self.assertEqual(overlays[0]["credit_type"], CREDIT_TYPE_SPECIALIST_OVERLAY)
        self.assertEqual(overlays[0]["credited_amount"], 1000.0)

    def test_partner_stream_separate_from_primary(self):
        events = allocate_row_components(
            _source(),
            _measurement(),
            [
                _component("BASE", "BASE-1", [_contributor("SP-A", 100.0)]),
                _component(
                    "EXTERNAL_PARTNER",
                    "PARTNER-1",
                    beneficiary_type="Sales Partner",
                    partner="PARTNER-A",
                    partner_rate=10.0,
                ),
            ],
        )
        primary_total = performance_engine.measure_credit_basis(
            events, "Direct Sales Credit"
        )["amount"]
        partner_total = performance_engine.measure_credit_basis(
            events, "Partner Credit"
        )["amount"]
        self.assertEqual(primary_total, 1000.0)
        self.assertEqual(partner_total, 100.0)

    def test_audit_evidence_persisted(self):
        events = allocate_row_components(
            _source(),
            _measurement(),
            [
                _component("BASE", "BASE-1", [_contributor("SP-A", 100.0)]),
                _component("SPECIALIST", "SPEC-1", [_contributor("SP-B", 100.0)]),
            ],
        )
        for event in events:
            snap = event["calculation_snapshot"]
            self.assertEqual(snap["allocation_method"], ALLOCATION_METHOD)
            self.assertEqual(snap["allocation_version"], ALLOCATION_VERSION)
            self.assertIn("allocation_percentage", snap)
            self.assertTrue(event["event_key"])

    def test_reversal_reproduces_original_allocation_and_method(self):
        events = allocate_row_components(
            _source(),
            _measurement(),
            [_component("BASE", "BASE-1", [_contributor("SP-A", 100.0)])],
        )
        original = events[0]
        reversal = sales_credit.reverse_credit_event(
            original, reversed_amount=250.0, reason="Return SI-RET-1"
        )
        self.assertEqual(reversal["credit_pool"], original["credit_pool"])
        self.assertEqual(reversal["credit_type"], original["credit_type"])
        self.assertEqual(reversal["credit_stream_key"], original["credit_stream_key"])
        self.assertEqual(
            reversal["calculation_snapshot"]["allocation_method"],
            original["calculation_snapshot"]["allocation_method"],
        )
        self.assertEqual(
            reversal["calculation_snapshot"]["allocation_percentage"],
            original["calculation_snapshot"]["allocation_percentage"],
        )
        self.assertEqual(reversal["reverses_event"], original["event_key"])
        self.assertEqual(reversal["credited_amount"], -250.0)

    def test_ledger_validation_passes(self):
        events = allocate_row_components(
            _source(),
            _measurement(),
            [
                _component("BASE", "BASE-1", [_contributor("SP-A", 60.0), _contributor("SP-B", 40.0)]),
                _component("SPECIALIST", "SPEC-1", [_contributor("SP-C", 100.0)]),
                _component(
                    "EXTERNAL_PARTNER", "PARTNER-1",
                    beneficiary_type="Sales Partner", partner="PARTNER-A", partner_rate=10.0,
                ),
            ],
        )
        self.assertTrue(sales_credit.validate_credit_ledger(events))

    def test_failure_handling_missing_rule_version(self):
        components = [_component("BASE", "BASE-1", [_contributor("SP-A", 100.0)])]
        components[0]["plan_version"] = None
        with self.assertRaises(Exception):
            allocate_row_components(_source(), _measurement(), components)

    def test_failure_handling_zero_weights(self):
        components = [_component("BASE", "BASE-1", [_contributor("SP-A", 0.0)])]
        with self.assertRaises(Exception):
            allocate_row_components(_source(), _measurement(), components)

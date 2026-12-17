"""Stage 5: Independent Performance Engine contract tests.

Targets, measurements (credit-based and fact-based) and quota distribution,
with plain dict inputs so the engine is testable without a database.
"""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    performance_engine as pe,
)


def _credit(**overrides):
    event = {
        "recipient_type": "Sales Person",
        "recipient_id": "SP-1",
        "credit_pool": "PRIMARY_SELLER",
        "credit_type": "Split",
        "event_type": "Credit",
        "metric": "Net Sales",
        "credited_amount": 600.0,
        "credited_quantity": 6.0,
        "currency": "YER",
        "uom": None,
        "region": "T-WEST",
        "item_group": "Products",
        "item_code": "01111",
        "customer": "CUST-1",
        "company": "C1",
        "derived_from_credit_event": None,
    }
    event.update(overrides)
    return event


def _measurement(basis="Direct Sales Credit", **overrides):
    values = pe.measure_credit_basis([_credit()], basis)
    values["owner_type"] = "Position"
    values["owner"] = "P-1"
    values.update(overrides)
    return values


def _target(**overrides):
    target = {
        "name": "PT-1",
        "owner_type": "Position",
        "owner": "P-1",
        "metric": "Net Sales",
        "target_value": 1000.0,
        "uom": None,
        "currency": "YER",
        "period_from": "2027-01-01",
        "period_to": "2027-12-31",
    }
    target.update(overrides)
    return target


def _parent(**overrides):
    parent = {
        "name": "PERF-PARENT",
        "metric": "Net Sales",
        "target_value": 1000.0,
        "uom": None,
        "currency": "YER",
        "period_from": "2027-01-01",
        "period_to": "2027-12-31",
        "scope": {"region": "T-WEST"},
    }
    parent.update(overrides)
    return parent


def _child(name="C-1", pct=60.0, **overrides):
    child = {
        "child": name,
        "distribution_pct": pct,
        "metric": "Net Sales",
        "uom": None,
        "currency": "YER",
        "period_from": "2027-01-01",
        "period_to": "2027-12-31",
        "scope": {"region": "T-WEST"},
        "is_rollup": False,
    }
    child.update(overrides)
    return child


class TestCreditMeasurement(unittest.TestCase):
    def test_direct_sales_credit_sums_primary_credits(self):
        events = [
            _credit(credit_type="Direct", credited_amount=1000.0),
            _credit(recipient_id="SP-2", credited_amount=500.0),
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                credited_amount=300.0,
            ),
            _credit(
                recipient_type="Sales Partner",
                credit_pool="PARTNER_OVERLAY",
                credit_type="Partner Overlay",
                credited_amount=200.0,
            ),
        ]
        result = pe.measure_credit_basis(events, "Direct Sales Credit")
        self.assertEqual(result["amount"], 1500.0)
        self.assertEqual(result["count"], 2)

    def test_reversals_net_out(self):
        events = [
            _credit(credited_amount=600.0, credit_split_pct=60.0),
            _credit(
                event_type="Reversal",
                credited_amount=-600.0,
                credit_split_pct=-60.0,
            ),
        ]
        self.assertEqual(pe.measure_credit_basis(events, "Direct Sales Credit")["amount"], 0.0)

    def test_team_rollup_basis_only_counts_team_rollups(self):
        events = [
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Team Roll-up",
                credited_amount=300.0,
            ),
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                credited_amount=200.0,
            ),
        ]
        self.assertEqual(pe.measure_credit_basis(events, "Team Roll-up")["amount"], 300.0)

    def test_management_rollup_basis(self):
        events = [
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Team Roll-up",
                credited_amount=300.0,
            ),
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                credited_amount=200.0,
            ),
        ]
        self.assertEqual(pe.measure_credit_basis(events, "Management Roll-up")["amount"], 200.0)

    def test_partner_credit_counts_partner_recipients(self):
        events = [
            _credit(
                recipient_type="Sales Partner",
                credit_pool="PARTNER_OVERLAY",
                credit_type="Partner Overlay",
                credited_amount=40.0,
            ),
            _credit(
                recipient_type="Sales Partner",
                recipient_id="PARTNER-1",
                credited_amount=40.0,
            ),
            _credit(credited_amount=100.0),
        ]
        self.assertEqual(pe.measure_credit_basis(events, "Partner Credit")["amount"], 80.0)

    def test_mixed_currencies_fail(self):
        events = [_credit(currency="YER"), _credit(currency="USD")]
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis(events, "Direct Sales Credit")

    def test_untagged_amount_is_not_labeled_with_another_rows_currency(self):
        events = [_credit(currency="YER"), _credit(currency=None)]
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis(events, "Direct Sales Credit")

    def test_monetary_measurement_across_uoms(self):
        # A Net Sales total is valid across stock UOMs; the quantity is not.
        events = [_credit(uom="Box"), _credit(uom="Each")]
        result = pe.measure_credit_basis(events, "Direct Sales Credit")
        self.assertEqual(result["amount"], 1200.0)
        self.assertIsNone(result["quantity"])
        self.assertIsNone(result["uom"])

    def test_untagged_quantity_is_not_labeled_with_another_rows_uom(self):
        events = [_credit(uom="Box"), _credit(uom=None)]
        result = pe.measure_credit_basis(events, "Direct Sales Credit")
        self.assertEqual(result["amount"], 1200.0)
        self.assertIsNone(result["quantity"])
        self.assertIsNone(result["uom"])

    def test_scope_filters_dimensions(self):
        events = [
            _credit(region="T-WEST", credited_amount=600.0),
            _credit(region="T-EAST", credited_amount=400.0),
        ]
        result = pe.measure_credit_basis(
            events, "Direct Sales Credit", scope={"region": "T-WEST"}
        )
        self.assertEqual(result["amount"], 600.0)

    def test_unknown_basis_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis([_credit()], "Whatever")

    def test_empty_measurement_is_zero(self):
        result = pe.measure_credit_basis([], "Direct Sales Credit")
        self.assertEqual(result["amount"], 0.0)
        self.assertIsNone(result["currency"])
        self.assertEqual(result["count"], 0)

    def test_non_finite_credit_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis(
                [_credit(credited_amount=float("nan"))], "Direct Sales Credit"
            )

    def test_mixed_metrics_fail(self):
        events = [_credit(metric="Net Sales"), _credit(metric="Gross Profit")]
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis(events, "Direct Sales Credit")

    def test_rollup_reversal_nets_out(self):
        events = [
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                credited_amount=300.0,
            ),
            _credit(
                recipient_type="Position",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                event_type="Reversal",
                credited_amount=-300.0,
            ),
        ]
        self.assertEqual(
            pe.measure_credit_basis(events, "Management Roll-up")["amount"], 0.0
        )

    def test_unsupported_scope_key_rejected(self):
        # An unknown scope key must never silently measure the whole population.
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis(
                [_credit()], "Direct Sales Credit", scope={"territory": "T-WEST"}
            )

    def test_owner_filter_limits_rollups_to_the_owner(self):
        events = [
            _credit(
                recipient_type="Position",
                recipient_id="P-MGR-1",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                credited_amount=300.0,
            ),
            _credit(
                recipient_type="Position",
                recipient_id="P-MGR-2",
                credit_pool="TEAM_ROLLUP",
                credit_type="Management Roll-up",
                credited_amount=200.0,
            ),
        ]
        result = pe.measure_credit_basis(
            events,
            "Management Roll-up",
            owner={"owner_type": "Position", "owner": "P-MGR-1"},
        )
        self.assertEqual(result["amount"], 300.0)
        self.assertEqual(result["owner"], "P-MGR-1")

    def test_missing_amount_field_fails(self):
        event = _credit()
        del event["credited_amount"]
        with self.assertRaises(frappe.ValidationError):
            pe.measure_credit_basis([event], "Direct Sales Credit")


class TestFactMeasurement(unittest.TestCase):
    def _fact(self, metric, amount, **overrides):
        fact = {
            "metric": metric,
            "amount": amount,
            "quantity": 1.0,
            "currency": "YER",
            "uom": None,
            "region": "T-WEST",
        }
        fact.update(overrides)
        return fact

    def test_gross_profit_basis_requires_gp_facts(self):
        facts = [self._fact("Gross Profit", 300.0)]
        self.assertEqual(pe.measure_fact_basis(facts, "Gross Profit")["amount"], 300.0)

    def test_collected_sales_basis(self):
        facts = [self._fact("Collected Net Sales", 250.0)]
        self.assertEqual(pe.measure_fact_basis(facts, "Collected Sales")["amount"], 250.0)

    def test_actual_transaction_sums_raw_facts(self):
        facts = [self._fact("Net Sales", 1000.0), self._fact("Net Sales", 500.0)]
        self.assertEqual(pe.measure_fact_basis(facts, "Actual Transaction")["amount"], 1500.0)

    def test_wrong_fact_metric_fails_closed(self):
        with self.assertRaises(frappe.ValidationError):
            pe.measure_fact_basis([self._fact("Net Sales", 1000.0)], "Gross Profit")

    def test_fact_scope_filters_dimensions(self):
        facts = [
            self._fact("Gross Profit", 300.0, region="T-WEST"),
            self._fact("Gross Profit", 100.0, region="T-EAST"),
        ]
        result = pe.measure_fact_basis(facts, "Gross Profit", scope={"region": "T-WEST"})
        self.assertEqual(result["amount"], 300.0)

    def test_non_finite_fact_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.measure_fact_basis([self._fact("Gross Profit", float("inf"))], "Gross Profit")

    def test_unknown_fact_basis_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.measure_fact_basis([], "Direct Sales Credit")

    def test_fact_owner_carried_into_measurement(self):
        result = pe.measure_fact_basis(
            [self._fact("Net Sales", 500.0)],
            "Actual Transaction",
            owner={"owner_type": "Position", "owner": "P-1"},
        )
        self.assertEqual(result["owner_type"], "Position")
        self.assertEqual(result["owner"], "P-1")


class TestEvaluateTarget(unittest.TestCase):
    def test_attainment_from_amount(self):
        result = pe.evaluate_target(
            _target(), _measurement(amount=500.0, quantity=5.0), precision=2
        )
        self.assertEqual(result["attainment_pct"], 50.0)
        self.assertEqual(result["achieved_value"], 500.0)
        self.assertEqual(result["status"], "In Progress")

    def test_quantity_target_uses_quantity(self):
        result = pe.evaluate_target(
            _target(metric="Quantity", target_value=10.0, uom="Package"),
            _measurement(amount=500.0, quantity=5.0, uom="Package"),
            precision=2,
        )
        self.assertEqual(result["achieved_value"], 5.0)
        self.assertEqual(result["attainment_pct"], 50.0)

    def test_metric_mismatch_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(
                _target(metric="Gross Profit"),
                _measurement(amount=500.0),
                precision=2,
            )

    def test_currency_mismatch_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(
                _target(),
                _measurement(amount=500.0, currency="USD"),
                precision=2,
            )

    def test_zero_target_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(target_value=0), _measurement(amount=1.0), precision=2)

    def test_status_thresholds(self):
        cases = [
            (0.0, "Not Started"),
            (500.0, "In Progress"),
            (1000.0, "Achieved"),
            (1200.0, "Achieved"),
        ]
        for amount, expected in cases:
            result = pe.evaluate_target(_target(), _measurement(amount=amount), precision=2)
            self.assertEqual(result["status"], expected, amount)

    def test_over_attainment_reported_not_capped(self):
        result = pe.evaluate_target(_target(), _measurement(amount=1200.0), precision=2)
        self.assertEqual(result["attainment_pct"], 120.0)

    def test_negative_target_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(target_value=-5), _measurement(amount=1.0), precision=2)

    def test_non_finite_measurement_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(), _measurement(amount=float("nan")), precision=2)

    def test_rounding_boundary_is_not_achieved(self):
        # 999.99 / 1000 rounds to 100.00% for display but is still a miss.
        result = pe.evaluate_target(_target(), _measurement(amount=999.99), precision=2)
        self.assertEqual(result["attainment_pct"], 100.0)
        self.assertEqual(result["status"], "In Progress")

    def test_measurement_owner_must_match_target_owner(self):
        measurement = _measurement(amount=500.0)
        measurement["owner_type"] = "Position"
        measurement["owner"] = "P-OTHER"
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(), measurement, precision=2)

    def test_owner_required_when_target_has_owner(self):
        measurement = pe.measure_credit_basis([_credit()], "Direct Sales Credit")
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(), measurement, precision=2)

    def test_currency_required_when_target_has_currency(self):
        measurement = pe.measure_credit_basis(
            [_credit(currency=None)], "Direct Sales Credit"
        )
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(), measurement, precision=2)

    def test_non_numeric_target_value_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(_target(target_value="abc"), _measurement(), precision=2)

    def test_measurement_basis_mismatch_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.evaluate_target(
                _target(measurement_basis="Actual Transaction"),
                _measurement(),
                precision=2,
            )

    def test_empty_measurement_is_not_started(self):
        empty = pe.measure_credit_basis(
            [], "Direct Sales Credit", owner={"owner_type": "Position", "owner": "P-1"}
        )
        result = pe.evaluate_target(_target(), empty, precision=2)
        self.assertEqual(result["status"], "Not Started")
        self.assertEqual(result["achieved_value"], 0.0)
        self.assertEqual(result["currency"], "YER")

    def test_unrounded_attainment_exposed(self):
        result = pe.evaluate_target(_target(), _measurement(amount=999.99), precision=2)
        self.assertEqual(result["attainment_pct"], 100.0)
        self.assertLess(result["attainment_raw_pct"], 100.0)


class TestQuotaDistribution(unittest.TestCase):
    def test_complete_distribution_validates(self):
        self.assertTrue(
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 60.0), _child("C-2", 40.0)]
            )
        )

    def test_incomplete_distribution_allowed(self):
        self.assertTrue(
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 60.0), _child("C-2", None)]
            )
        )

    def test_complete_but_not_100_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 60.0), _child("C-2", 30.0)]
            )

    def test_duplicate_child_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 60.0), _child("C-1", 40.0)]
            )

    def test_negative_pct_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 120.0), _child("C-2", -20.0)]
            )

    def test_rollup_child_never_distributed_or_counted(self):
        # A roll-up target is not a distributed child and never adds into the
        # parent: the 100% check ignores it entirely.
        self.assertTrue(
            pe.validate_quota_distribution(
                _parent(),
                [
                    _child("C-1", 60.0),
                    _child("C-2", 40.0),
                    _child("ROLL-1", 50.0, is_rollup=True),
                ],
            )
        )
        values = pe.resolve_distribution_values(
            _parent(),
            [
                _child("C-1", 60.0),
                _child("C-2", 40.0),
                _child("ROLL-1", 50.0, is_rollup=True),
            ],
            precision=2,
        )
        self.assertEqual([row["child"] for row in values], ["C-1", "C-2"])

    def test_incompatible_metric_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 100.0, metric="Gross Profit")]
            )

    def test_incompatible_uom_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 100.0, uom="Package")]
            )

    def test_child_period_must_be_inside_parent(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(),
                [_child("C-1", 100.0, period_from="2026-12-01", period_to="2027-06-30")],
            )
        self.assertTrue(
            pe.validate_quota_distribution(
                _parent(),
                [_child("C-1", 60.0, period_from="2027-01-01", period_to="2027-06-30"),
                 _child("C-2", 40.0, period_from="2027-07-01", period_to="2027-12-31")],
            )
        )

    def test_scope_mismatch_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 100.0, scope={"region": "T-EAST"})]
            )

    def test_resolved_values_sum_to_parent(self):
        values = pe.resolve_distribution_values(
            _parent(target_value=1000.0),
            [_child("C-1", 60.0), _child("C-2", 40.0)],
            precision=2,
        )
        self.assertEqual(
            {row["child"]: row["resulting_value"] for row in values},
            {"C-1": 600.0, "C-2": 400.0},
        )

    def test_resolved_values_keep_parent_total_with_residual(self):
        values = pe.resolve_distribution_values(
            _parent(target_value=100.0),
            [_child("C-1", 33.33), _child("C-2", 33.33), _child("C-3", 33.34)],
            precision=2,
        )
        self.assertEqual(sum(row["resulting_value"] for row in values), 100.0)

    def test_even_distribution_residual_on_last(self):
        values = pe.even_distribution(1000.0, 3, precision=2)
        self.assertEqual(values, [333.33, 333.33, 333.34])

    def test_invalid_method_rejected(self):
        self.assertEqual(pe.validate_distribution_method("Even"), "Even")
        with self.assertRaises(frappe.ValidationError):
            pe.validate_distribution_method("Vibes")

    def test_all_rollup_distribution_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(), [_child("ROLL-1", 50.0, is_rollup=True)]
            )

    def test_resolve_incomplete_group(self):
        values = pe.resolve_distribution_values(
            _parent(), [_child("C-1", 60.0), _child("C-2", None)], precision=2
        )
        self.assertEqual([row["child"] for row in values], ["C-1"])

    def test_resolve_rejects_invalid_parent_value(self):
        with self.assertRaises(frappe.ValidationError):
            pe.resolve_distribution_values(
                _parent(target_value=0), [_child("C-1", 100.0)], precision=2
            )

    def test_child_period_order_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(),
                [_child("C-1", 100.0, period_from="2027-06-30", period_to="2027-01-01")],
            )

    def test_half_specified_parent_period_still_checked(self):
        with self.assertRaises(frappe.ValidationError):
            pe.validate_quota_distribution(
                _parent(period_to=None),
                [_child("C-1", 100.0, period_from="2026-12-01", period_to="2027-06-30")],
            )

    def test_empty_string_pct_is_unallocated(self):
        self.assertTrue(
            pe.validate_quota_distribution(
                _parent(), [_child("C-1", 100.0), _child("C-2", "")]
            )
        )

    def test_even_distribution_never_negative(self):
        values = pe.even_distribution(0.04, 6, precision=2)
        self.assertEqual(sum(values), 0.04)
        self.assertTrue(all(value >= 0 for value in values))

    def test_resolve_never_negative(self):
        values = pe.resolve_distribution_values(
            _parent(target_value=0.03),
            [
                _child("C-1", 21.0),
                _child("C-2", 21.0),
                _child("C-3", 21.0),
                _child("C-4", 21.0),
                _child("C-5", 16.0),
            ],
            precision=2,
        )
        self.assertEqual(sum(row["resulting_value"] for row in values), 0.03)
        self.assertTrue(all(row["resulting_value"] >= 0 for row in values))

    def test_even_distribution_count_bounds(self):
        with self.assertRaises(frappe.ValidationError):
            pe.even_distribution(100, 0, precision=2)
        with self.assertRaises(frappe.ValidationError):
            pe.even_distribution(100, 2.9, precision=2)
        self.assertEqual(pe.even_distribution(100, 1, precision=2), [100.0])

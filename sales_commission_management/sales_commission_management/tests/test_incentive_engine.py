"""Stage 6: Incentive engine contract tests.

Direct commission with accelerators and the manager override rule, with plain
dict inputs so the engine is testable without a database.
"""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    incentive_engine as ie,
)


def _tiers():
    return [
        {"attainment_from_pct": 0, "rate_factor": 1.0},
        {"attainment_from_pct": 100, "rate_factor": 1.2},
        {"attainment_from_pct": 120, "rate_factor": 1.5},
    ]


def _rule(**overrides):
    rule = {
        "management_override_pct": 1.0,
        "basis": "Net Sales",
        "include_own_sales": False,
        "include_partner_sales": False,
        "reduce_on_returns": False,
        "reduce_on_collection_failure": False,
        "mode": "Additive",
    }
    rule.update(overrides)
    return rule


def _context(**overrides):
    # The team figures are the manager's credited basis (after any roll-up
    # factor) and never include the manager's own or partner sales.
    context = {
        "credited_net_sales": 100000.0,
        "credited_gross_profit": 40000.0,
        "credited_subordinate_commission": 8000.0,
        "own_net_sales": 20000.0,
        "own_gross_profit": 5000.0,
        "own_commission": 1000.0,
        "partner_net_sales": 15000.0,
        "returns_amount": 10000.0,
        "uncollected_amount": 5000.0,
    }
    context.update(overrides)
    return context


class TestAccelerators(unittest.TestCase):
    def test_no_tiers_means_no_acceleration(self):
        self.assertEqual(ie.accelerator_factor(150.0), 1.0)

    def test_below_first_threshold_uses_first_tier(self):
        self.assertEqual(ie.accelerator_factor(-10.0, _tiers()), 1.0)

    def test_threshold_is_inclusive(self):
        self.assertEqual(ie.accelerator_factor(100.0, _tiers()), 1.2)
        self.assertEqual(ie.accelerator_factor(120.0, _tiers()), 1.5)

    def test_between_thresholds_uses_lower_tier(self):
        self.assertEqual(ie.accelerator_factor(119.99, _tiers()), 1.2)

    def test_above_top_tier_uses_top(self):
        self.assertEqual(ie.accelerator_factor(500.0, _tiers()), 1.5)

    def test_unsorted_tiers_are_sorted(self):
        tiers = [
            {"attainment_from_pct": 120, "rate_factor": 1.5},
            {"attainment_from_pct": 0, "rate_factor": 1.0},
            {"attainment_from_pct": 100, "rate_factor": 1.2},
        ]
        self.assertEqual(ie.accelerator_factor(110.0, tiers), 1.2)

    def test_tier_objects_supported(self):
        tier = frappe._dict(attainment_from_pct=0, rate_factor=1.1)
        self.assertEqual(ie.accelerator_factor(10.0, [tier]), 1.1)

    def test_tiers_must_start_at_zero(self):
        with self.assertRaises(frappe.ValidationError):
            ie.accelerator_factor(50.0, [{"attainment_from_pct": 10, "rate_factor": 1.1}])

    def test_negative_threshold_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.accelerator_factor(
                50.0, [{"attainment_from_pct": -10, "rate_factor": 1.1}]
            )

    def test_thresholds_must_be_strictly_ascending(self):
        with self.assertRaises(frappe.ValidationError):
            ie.accelerator_factor(
                50.0,
                [
                    {"attainment_from_pct": 0, "rate_factor": 1.0},
                    {"attainment_from_pct": 100, "rate_factor": 1.2},
                    {"attainment_from_pct": 100, "rate_factor": 1.3},
                ],
            )

    def test_invalid_factor_rejected(self):
        for bad in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(frappe.ValidationError):
                ie.accelerator_factor(
                    50.0, [{"attainment_from_pct": 0, "rate_factor": bad}]
                )

    def test_non_finite_attainment_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.accelerator_factor(float("nan"), _tiers())

    def test_attainment_is_compared_unrounded(self):
        # 99.9996 is below 100: a caller must pass the unrounded attainment.
        self.assertEqual(ie.accelerator_factor(99.9996, _tiers()), 1.0)


class TestDirectCommission(unittest.TestCase):
    def test_basic_commission(self):
        result = ie.compute_direct_commission(1000.0, 5.0, precision=2)
        self.assertEqual(result["commission_amount"], 50.0)
        self.assertEqual(result["accelerator_factor"], 1.0)
        self.assertEqual(result["effective_rate_pct"], 5.0)

    def test_accelerated_commission(self):
        result = ie.compute_direct_commission(
            1000.0, 5.0, attainment_pct=120.0, accelerator_tiers=_tiers(), precision=2
        )
        self.assertEqual(result["accelerator_factor"], 1.5)
        self.assertEqual(result["effective_rate_pct"], 7.5)
        self.assertEqual(result["commission_amount"], 75.0)

    def test_tiers_without_attainment_use_zero_attainment(self):
        result = ie.compute_direct_commission(
            1000.0, 5.0, accelerator_tiers=_tiers(), precision=2
        )
        self.assertEqual(result["accelerator_factor"], 1.0)

    def test_effective_rate_reproduces_amount(self):
        result = ie.compute_direct_commission(
            100000.0,
            3.333,
            attainment_pct=120.0,
            accelerator_tiers=_tiers(),
            precision=2,
        )
        self.assertEqual(
            result["commission_amount"],
            round(100000.0 * result["effective_rate_pct"] / 100, 2),
        )

    def test_negative_rate_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_direct_commission(1000.0, -5.0, precision=2)

    def test_rate_above_100_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_direct_commission(1000.0, 101.0, precision=2)

    def test_non_finite_amount_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_direct_commission(float("nan"), 5.0, precision=2)

    def test_non_finite_attainment_rejected_without_tiers(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_direct_commission(1000.0, 5.0, attainment_pct=float("nan"))

    def test_rounds_at_accounting_precision(self):
        result = ie.compute_direct_commission(100.005, 50.0, precision=2)
        self.assertEqual(result["commission_amount"], 50.0)

    def test_non_numeric_inputs_rejected_not_coerced(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_direct_commission("abc", 5.0, precision=2)
        with self.assertRaises(frappe.ValidationError):
            ie.compute_direct_commission(1000.0, "abc", precision=2)
        with self.assertRaises(frappe.ValidationError):
            ie.accelerator_factor("100", _tiers())
        with self.assertRaises(frappe.ValidationError):
            ie.accelerator_factor(
                100.0, [{"attainment_from_pct": "0", "rate_factor": 1.0}]
            )


class TestManagerOverride(unittest.TestCase):
    def test_net_sales_basis(self):
        result = ie.compute_manager_override(_rule(), _context(), precision=2)
        self.assertEqual(result["override_base_amount"], 100000.0)
        self.assertEqual(result["override_amount"], 1000.0)

    def test_gross_profit_basis(self):
        result = ie.compute_manager_override(
            _rule(basis="Gross Profit"), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 40000.0)
        self.assertEqual(result["override_amount"], 400.0)

    def test_subordinate_commission_basis(self):
        result = ie.compute_manager_override(
            _rule(basis="Subordinate Commission"), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 8000.0)
        self.assertEqual(result["override_amount"], 80.0)

    def test_include_own_sales(self):
        result = ie.compute_manager_override(
            _rule(include_own_sales=True), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 120000.0)

    def test_include_own_gross_profit(self):
        result = ie.compute_manager_override(
            _rule(basis="Gross Profit", include_own_sales=True), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 45000.0)

    def test_include_own_commission_on_subordinate_basis(self):
        result = ie.compute_manager_override(
            _rule(basis="Subordinate Commission", include_own_sales=True),
            _context(),
            precision=2,
        )
        self.assertEqual(result["override_base_amount"], 9000.0)

    def test_include_partner_sales_on_net_sales(self):
        result = ie.compute_manager_override(
            _rule(include_partner_sales=True), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 115000.0)

    def test_include_partner_sales_rejected_for_other_bases(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(
                _rule(basis="Gross Profit", include_partner_sales=True),
                _context(),
                precision=2,
            )

    def test_reduce_on_returns(self):
        result = ie.compute_manager_override(
            _rule(reduce_on_returns=True), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 90000.0)

    def test_reduce_on_collection_failure(self):
        result = ie.compute_manager_override(
            _rule(reduce_on_collection_failure=True), _context(), precision=2
        )
        self.assertEqual(result["override_base_amount"], 95000.0)

    def test_reduction_order_with_inclusions(self):
        result = ie.compute_manager_override(
            _rule(
                include_own_sales=True,
                include_partner_sales=True,
                reduce_on_returns=True,
                reduce_on_collection_failure=True,
            ),
            _context(),
            precision=2,
        )
        # 100000 + 20000 + 15000 - 10000 - 5000
        self.assertEqual(result["override_base_amount"], 120000.0)

    def test_negative_reduction_never_inflates_basis(self):
        result = ie.compute_manager_override(
            _rule(reduce_on_returns=True),
            _context(returns_amount=-5000.0),
            precision=2,
        )
        self.assertEqual(result["override_base_amount"], 100000.0)

    def test_reductions_rejected_on_subordinate_commission_basis(self):
        # Sales-side returns are not a commission basis reduction; that would
        # mix units and double count return-driven commission reversals.
        for flag in ("reduce_on_returns", "reduce_on_collection_failure"):
            with self.assertRaises(frappe.ValidationError):
                ie.compute_manager_override(
                    _rule(basis="Subordinate Commission", **{flag: True}),
                    _context(),
                    precision=2,
                )

    def test_missing_context_key_fails(self):
        context = _context()
        del context["credited_net_sales"]
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(_rule(), context, precision=2)

    def test_missing_own_key_fails_when_included(self):
        context = _context()
        del context["own_net_sales"]
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(
                _rule(include_own_sales=True), context, precision=2
            )

    def test_non_numeric_context_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(
                _rule(reduce_on_returns=True),
                _context(returns_amount="abc"),
                precision=2,
            )

    def test_base_clamped_at_zero(self):
        result = ie.compute_manager_override(
            _rule(reduce_on_returns=True),
            _context(credited_net_sales=1000.0, returns_amount=5000.0),
            precision=2,
        )
        self.assertEqual(result["override_base_amount"], 0.0)
        self.assertEqual(result["override_amount"], 0.0)

    def test_share_mode_capped_at_subordinate_commission(self):
        result = ie.compute_manager_override(
            _rule(management_override_pct=100.0, mode="Share"),
            _context(credited_subordinate_commission=500.0),
            precision=2,
        )
        self.assertEqual(result["computed_override_amount"], 100000.0)
        self.assertEqual(result["override_amount"], 500.0)
        self.assertEqual(result["subordinate_remaining"], 0.0)
        self.assertTrue(result["cap_applied"])

    def test_share_mode_positive_remainder(self):
        result = ie.compute_manager_override(
            _rule(management_override_pct=1.0, basis="Subordinate Commission", mode="Share"),
            _context(credited_subordinate_commission=8000.0),
            precision=2,
        )
        self.assertEqual(result["override_amount"], 80.0)
        self.assertEqual(result["subordinate_remaining"], 7920.0)
        self.assertFalse(result["cap_applied"])

    def test_share_mode_on_net_sales_basis(self):
        result = ie.compute_manager_override(
            _rule(management_override_pct=1.0, mode="Share"),
            _context(credited_subordinate_commission=2000.0),
            precision=2,
        )
        self.assertEqual(result["override_amount"], 1000.0)
        self.assertEqual(result["subordinate_remaining"], 1000.0)

    def test_share_mode_splits_the_rounded_pool(self):
        result = ie.compute_manager_override(
            _rule(
                management_override_pct=100.0,
                basis="Subordinate Commission",
                mode="Share",
            ),
            _context(credited_subordinate_commission=100.005),
            precision=2,
        )
        self.assertEqual(
            result["override_amount"] + result["subordinate_remaining"], 100.0
        )

    def test_additive_mode_keeps_subordinate_commission(self):
        result = ie.compute_manager_override(
            _rule(mode="Additive"), _context(), precision=2
        )
        self.assertIsNone(result["subordinate_remaining"])
        self.assertIsNone(result["cap_applied"])

    def test_additive_mode_allows_100_pct(self):
        result = ie.compute_manager_override(
            _rule(management_override_pct=100.0), _context(), precision=2
        )
        self.assertEqual(result["override_amount"], 100000.0)

    def test_pct_bounds(self):
        for bad in (0, -1, 101, float("nan"), float("inf")):
            with self.assertRaises(frappe.ValidationError):
                ie.compute_manager_override(
                    _rule(management_override_pct=bad), _context(), precision=2
                )

    def test_invalid_basis_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(_rule(basis="Vibes"), _context(), precision=2)

    def test_invalid_mode_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(_rule(mode="Maybe"), _context(), precision=2)

    def test_non_finite_context_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            ie.compute_manager_override(
                _rule(), _context(credited_net_sales=float("nan")), precision=2
            )

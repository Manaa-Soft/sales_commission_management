"""Unit tests for the shared measurement and policy contract.

Pure module (no frappe import), so it runs on a plain Python host.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from sales_commission_management.sales_performance import performance_contract as contract


class TestMeasurementContract(unittest.TestCase):
    def test_valid_credit_measurement(self):
        self.assertEqual(
            contract.measurement_contract_errors(
                "Net Sales", "Direct Sales Credit", currency="USD"
            ),
            [],
        )

    def test_valid_quantity_measurement(self):
        self.assertEqual(
            contract.measurement_contract_errors(
                "Quantity", "Direct Sales Credit", uom="Nos"
            ),
            [],
        )

    def test_incompatible_metric_and_basis_is_rejected(self):
        errors = contract.measurement_contract_errors(
            "Net Sales", "Gross Profit", currency="USD"
        )
        self.assertTrue(any("cannot be measured" in error for error in errors))

    def test_unknown_metric_is_rejected(self):
        errors = contract.measurement_contract_errors(
            "Turnover", "Direct Sales Credit", currency="USD"
        )
        self.assertTrue(any("Metric Turnover" in error for error in errors))

    def test_unknown_basis_is_rejected(self):
        errors = contract.measurement_contract_errors(
            "Net Sales", "Vibes", currency="USD"
        )
        self.assertTrue(any("Measurement Basis Vibes" in error for error in errors))

    def test_quantity_requires_uom(self):
        errors = contract.measurement_contract_errors("Quantity", "Direct Sales Credit")
        self.assertTrue(any("requires a UOM" in error for error in errors))

    def test_quantity_currency_is_not_rejected(self):
        # Frappe fills the site default currency after validation, so the
        # contract cannot require it to be empty.
        self.assertEqual(
            contract.measurement_contract_errors(
                "Quantity", "Direct Sales Credit", currency="USD", uom="Nos"
            ),
            [],
        )

    def test_monetary_requires_currency_and_rejects_uom(self):
        errors = contract.measurement_contract_errors("Net Sales", "Direct Sales Credit", uom="Nos")
        self.assertTrue(any("requires a Currency" in error for error in errors))
        self.assertTrue(any("cannot carry a UOM" in error for error in errors))

    def test_actual_transaction_is_rejected_for_an_owner_scoped_target(self):
        errors = contract.measurement_contract_errors(
            "Net Sales", "Actual Transaction", currency="USD", owner_type="Sales Person"
        )
        self.assertTrue(any("does not attribute facts by owner" in error for error in errors))

    def test_actual_transaction_is_rejected_as_unsupported(self):
        errors = contract.measurement_contract_errors(
            "Net Sales", "Actual Transaction", currency="USD"
        )
        self.assertTrue(
            any("not yet supported" in error for error in errors)
        )


class TestAggregationCompatibility(unittest.TestCase):
    def test_all_current_metrics_require_sum(self):
        for metric in contract.METRICS:
            self.assertEqual(contract.AGGREGATION_BY_METRIC.get(metric), ("Sum",))

    def test_count_rejected_for_gross_profit(self):
        errors = contract._metric_policy_row_errors(
            {"metric_code": "GP", "metric": "Gross Profit", "measurement_basis": "Gross Profit", "aggregation_method": "Count", "enabled": 1},
            1,
        )
        self.assertTrue(any("aggregation" in e.lower() and "Gross Profit" in e for e in errors), errors)

    def test_sum_accepted_for_gross_profit(self):
        errors = contract._metric_policy_row_errors(
            {"metric_code": "GP", "metric": "Gross Profit", "measurement_basis": "Gross Profit", "aggregation_method": "Sum", "enabled": 1},
            1,
        )
        self.assertEqual(errors, [])

    def test_count_rejected_for_quantity(self):
        errors = contract._metric_policy_row_errors(
            {"metric_code": "Q", "metric": "Quantity", "measurement_basis": "Direct Sales Credit", "aggregation_method": "Count", "uom_policy": "transaction_uom", "enabled": 1},
            1,
        )
        self.assertTrue(any("aggregation" in e.lower() for e in errors), errors)


class TestVersionPolicies(unittest.TestCase):
    def test_metrics_policy_must_be_a_non_empty_list(self):
        self.assertTrue(contract.metrics_policy_errors([]))
        self.assertTrue(contract.metrics_policy_errors("[]"))

    def test_metrics_policy_rejects_unknown_metric(self):
        errors = contract.metrics_policy_errors([{"metric": "Turnover"}])
        self.assertTrue(any("not supported" in error for error in errors))

    def test_metrics_policy_rejects_incompatible_basis(self):
        errors = contract.metrics_policy_errors(
            [{"metric": "Net Sales", "basis": "Gross Profit"}]
        )
        self.assertTrue(errors)

    def test_metrics_policy_accepts_a_valid_list(self):
        self.assertEqual(
            contract.metrics_policy_errors(
                [{"metric": "Net Sales"}, {"metric": "Net Sales", "basis": "Direct Sales Credit"}]
            ),
            [],
        )

    def test_owner_types_must_be_known_and_non_empty(self):
        self.assertTrue(contract.owner_types_errors([]))
        self.assertTrue(contract.owner_types_errors(["Wizard"]))
        self.assertEqual(contract.owner_types_errors(["Sales Person"]), [])

    def test_scope_policy_rejects_unmeasurable_dimensions(self):
        errors = contract.scope_policy_errors({"dimensions": ["region", "channel"]})
        self.assertTrue(any("channel" in error for error in errors))

    def test_scope_policy_rejects_duplicates(self):
        errors = contract.scope_policy_errors({"dimensions": ["region", "region"]})
        self.assertTrue(any("unique" in error for error in errors))

    def test_scope_policy_empty_is_allowed(self):
        self.assertEqual(contract.scope_policy_errors({}), [])
        self.assertEqual(contract.scope_policy_errors({"dimensions": ["region"]}), [])

    def test_quota_policy_method_is_case_insensitive(self):
        self.assertEqual(contract.quota_policy_errors({"method": "manual"}), [])
        self.assertEqual(contract.quota_policy_errors({"method": "Manual"}), [])
        self.assertTrue(contract.quota_policy_errors({"method": "magic"}))

    def test_credit_factor_policy_must_be_a_non_negative_number(self):
        self.assertTrue(contract.credit_factor_policy_errors("abc"))
        self.assertTrue(contract.credit_factor_policy_errors(-1))
        self.assertEqual(contract.credit_factor_policy_errors("100"), [])

    def test_version_policy_errors_aggregates_every_problem(self):
        errors = contract.version_policy_errors(
            metrics_policy=[],
            owner_types=["Wizard"],
            scope_policy={"dimensions": ["channel"]},
        )
        self.assertGreaterEqual(len(errors), 3)


if __name__ == "__main__":
    unittest.main()

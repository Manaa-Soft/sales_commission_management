from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _event_key,
    _item_group_path,
    _load_invoice_attribution,
    _freeze_invoice_attribution,
    reconcile_return_cancellation,
    _compute_refresh_target_eligible,
    _METRIC_TO_BASIS,
    _calculate_basis,
)


class TestCommissionEngine(IntegrationTestCase):
    def test_item_group_path(self):
        # basic smoke: function returns a list
        result = _item_group_path(None)
        self.assertIsInstance(result, list)

    def test_event_key_uniqueness(self):
        k1 = _event_key(
            "Sales Invoice",
            "SI-001",
            "row1",
            "PLAN-1",
            "INTERNAL",
            "Sales Person",
            "SP-1",
            "Invoice Earned",
        )
        k2 = _event_key(
            "Sales Invoice",
            "SI-001",
            "row1",
            "PLAN-1",
            "INTERNAL",
            "Sales Person",
            "SP-1",
            "Invoice Earned",
        )
        self.assertEqual(k1, k2)
        k3 = _event_key(
            "Sales Invoice",
            "SI-001",
            "row1",
            "PLAN-1",
            "INTERNAL",
            "Sales Person",
            "SP-1",
            "Return Adjustment",
        )
        self.assertNotEqual(k1, k3)

    def test_reconcile_function_callable(self):
        self.assertTrue(callable(reconcile_return_cancellation))

    def test_attribution_helpers_callable(self):
        self.assertTrue(callable(_freeze_invoice_attribution))
        self.assertTrue(callable(_load_invoice_attribution))

    def test_refresh_target_eligible_positive(self):
        # Ordinary positive entry tracks accrued, capped at earned.
        self.assertEqual(_compute_refresh_target_eligible(100, 100, False), 100)
        self.assertEqual(_compute_refresh_target_eligible(100, 40, False), 40)
        self.assertEqual(_compute_refresh_target_eligible(100, 0, False), 0)
        self.assertEqual(_compute_refresh_target_eligible(100, -5, False), 0)

    def test_refresh_target_eligible_return_fully_accrued(self):
        # Fully accrued return adjustment preserves negative eligibility.
        self.assertEqual(_compute_refresh_target_eligible(-100, -100, True), -100)

    def test_refresh_target_eligible_return_partially_accrued(self):
        # Partially accrued return adjustment capped by accrued.
        self.assertEqual(_compute_refresh_target_eligible(-100, -40, True), -40)

    def test_refresh_target_eligible_return_zero_accrual(self):
        # Return adjustment with zero accrual yields zero eligibility.
        self.assertEqual(_compute_refresh_target_eligible(-100, 0, True), 0)

    def test_refresh_target_eligible_return_not_over_negative(self):
        # Accrued more negative than earned is capped at earned.
        self.assertEqual(_compute_refresh_target_eligible(-40, -100, True), -40)

    def test_metric_to_basis_mapping(self):
        self.assertEqual(_METRIC_TO_BASIS["Net Sales"], "Net Total")
        self.assertEqual(_METRIC_TO_BASIS["Gross Profit"], "Gross Profit")
        self.assertEqual(_METRIC_TO_BASIS["Net Profit"], "Net Profit")
        self.assertEqual(_METRIC_TO_BASIS["Collected Net Sales"], "Net Total")

    def test_metric_to_basis_no_collapse(self):
        # Net Profit and Gross Profit must remain distinct so historical
        # aggregation cannot silently mix them.
        self.assertNotEqual(
            _METRIC_TO_BASIS["Net Profit"], _METRIC_TO_BASIS["Gross Profit"]
        )


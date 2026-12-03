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
from sales_commission_management.sales_commission_management.doctype.commission_rule.commission_rule import (
    _BASIS_TO_CALCULATION_BASIS,
    synchronise_rule_basis_fields,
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

    def test_sync_helper_net_profit(self):
        # basis authoritative: Net Profit -> Net Profit
        row = type("Row", (), {})()
        row.basis = "Net Profit"
        row.calculation_basis = "Net Sales"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Net Profit")
        self.assertEqual(row.calculation_basis, "Net Profit")

    def test_sync_helper_gross_profit(self):
        row = type("Row", (), {})()
        row.basis = "Gross Profit"
        row.calculation_basis = "Net Sales"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Gross Profit")
        self.assertEqual(row.calculation_basis, "Gross Profit")

    def test_sync_helper_fixed_amount(self):
        row = type("Row", (), {})()
        row.basis = "Fixed Amount"
        row.calculation_basis = None
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Fixed Amount")
        self.assertEqual(row.calculation_basis, "Fixed")

    def test_sync_helper_calculation_basis_backfills_basis(self):
        row = type("Row", (), {})()
        row.basis = None
        row.calculation_basis = "Net Profit"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Net Profit")
        self.assertEqual(row.calculation_basis, "Net Profit")

    def test_sync_helper_legacy_quantity_preserved(self):
        # Legacy Quantity calculation_basis is preserved; basis defaults to
        # Net Total (explicit compatibility policy, Phase A.1.1).
        row = type("Row", (), {})()
        row.basis = None
        row.calculation_basis = "Quantity"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.calculation_basis, "Quantity")
        self.assertEqual(row.basis, "Net Total")

    def test_sync_helper_conflict_prefers_basis(self):
        # Conflicting values resolve according to authoritative basis.
        row = type("Row", (), {})()
        row.basis = "Net Profit"
        row.calculation_basis = "Gross Profit"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Net Profit")
        self.assertEqual(row.calculation_basis, "Net Profit")

    def test_basis_to_calculation_mapping_complete(self):
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Net Total"], "Net Sales")
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Net Profit"], "Net Profit")
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Gross Profit"], "Gross Profit")
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Fixed Amount"], "Fixed")

    def test_submitted_entry_rejects_target_snapshot_field_changes(self):
        """Phase 1: all four target snapshot fields must be immutable after submit."""
        import frappe
        from frappe.utils import nowdate

        company = frappe.db.get_value("Company", {}, "name")
        if not company:
            self.skipTest("No Company available for integration test")

        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "company": company,
                "event_type": "Invoice Earned",
                "posting_date": nowdate(),
                "target_net_sales_company_amount": 1000,
                "target_cogs_company_amount": 600,
                "target_gross_profit_company_amount": 400,
                "beneficiary_allocation_pct": 100,
            }
        )
        entry.insert(ignore_permissions=True)
        entry.submit()

        fields = [
            ("target_net_sales_company_amount", 900),
            ("target_cogs_company_amount", 500),
            ("target_gross_profit_company_amount", 300),
            ("beneficiary_allocation_pct", 70),
        ]
        for fieldname, value in fields:
            submitted = frappe.get_doc("Commission Entry", entry.name)
            submitted.set(fieldname, value)
            with self.assertRaises(frappe.ValidationError, msg=fieldname):
                submitted.validate()


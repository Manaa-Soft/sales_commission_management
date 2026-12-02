from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_plan.commission_plan import (
    CommissionPlan,
)
from sales_commission_management.sales_commission_management.doctype.commission_rule.commission_rule import (
    synchronise_plan_rule_basis_fields,
)
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _plan_quantity_target_uom,
    _validate_plan_target_consistency,
    _conversion_factor_item_to_uom,
)


class TestCommissionPlan(IntegrationTestCase):
    def test_controller_importable(self):
        self.assertTrue(callable(CommissionPlan.validate))

    def test_sync_helper_callable(self):
        self.assertTrue(callable(synchronise_plan_rule_basis_fields))

    def test_plan_sync_net_profit(self):
        # Simulate a parent plan with a conflicting child rule and verify the
        # parent-level sync resolves it according to the authoritative basis.
        plan = type("Plan", (), {})()
        row = type("Row", (), {})()
        row.basis = "Net Profit"
        row.calculation_basis = "Gross Profit"
        plan.rules = [row]
        synchronise_plan_rule_basis_fields(plan)
        self.assertEqual(row.basis, "Net Profit")
        self.assertEqual(row.calculation_basis, "Net Profit")

    def test_plan_sync_fixed_amount(self):
        plan = type("Plan", (), {})()
        row = type("Row", (), {})()
        row.basis = "Fixed Amount"
        row.calculation_basis = "Net Sales"
        plan.rules = [row]
        synchronise_plan_rule_basis_fields(plan)
        self.assertEqual(row.basis, "Fixed Amount")
        self.assertEqual(row.calculation_basis, "Fixed")

    def test_plan_sync_legacy_quantity(self):
        plan = type("Plan", (), {})()
        row = type("Row", (), {})()
        row.basis = None
        row.calculation_basis = "Quantity"
        plan.rules = [row]
        synchronise_plan_rule_basis_fields(plan)
        self.assertEqual(row.calculation_basis, "Quantity")
        self.assertEqual(row.basis, "Net Total")

    def test_plan_sync_empty_rules(self):
        plan = type("Plan", (), {})()
        plan.rules = None
        # Must not raise.
        synchronise_plan_rule_basis_fields(plan)

    def test_quantity_target_uom_single(self):
        plan = type("Plan", (), {})()
        plan.target_metric = "Quantity"
        t1 = type("T", (), {})()
        t1.target_uom = "Box"
        plan.targets = [t1]
        self.assertEqual(_plan_quantity_target_uom(plan), "Box")

    def test_quantity_target_uom_mixed_raises(self):
        plan = type("Plan", (), {})()
        plan.target_metric = "Quantity"
        t1 = type("T", (), {})()
        t1.target_uom = "Box"
        t2 = type("T", (), {})()
        t2.target_uom = "Nos"
        plan.targets = [t1, t2]
        with self.assertRaises(Exception):
            _plan_quantity_target_uom(plan)

    def test_validate_target_consistency_ok(self):
        plan = type("Plan", (), {})()
        plan.name = "P"
        plan.target_metric = "Quantity"
        t1 = type("T", (), {})()
        t1.target_metric = "Quantity"
        t1.target_uom = "Nos"
        t1.period_type = "Monthly"
        plan.targets = [t1]
        # Must not raise.
        _validate_plan_target_consistency(plan)

    def test_validate_target_consistency_independent_metrics_allowed(self):
        # Targets may use a metric different from the plan-level target metric,
        # and a plan may contain targets with different metrics.
        plan = type("Plan", (), {})()
        plan.name = "P"
        plan.target_metric = "Gross Profit"
        t1 = type("T", (), {})()
        t1.target_metric = "Quantity"
        t1.target_uom = "Nos"
        t1.period_type = "Monthly"
        t2 = type("T", (), {})()
        t2.target_metric = "Net Sales"
        t2.target_uom = None
        t2.period_type = "Monthly"
        plan.targets = [t1, t2]
        # Must not raise.
        _validate_plan_target_consistency(plan)

    def test_conversion_factor_same_uom(self):
        self.assertEqual(_conversion_factor_item_to_uom("ITEM", "Nos", "Nos"), 1.0)

    def test_conversion_factor_empty(self):
        self.assertEqual(_conversion_factor_item_to_uom(None, None, None), 1.0)
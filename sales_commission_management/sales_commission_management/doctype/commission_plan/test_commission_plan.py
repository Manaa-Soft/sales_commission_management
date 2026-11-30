from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_plan.commission_plan import (
    CommissionPlan,
)
from sales_commission_management.sales_commission_management.doctype.commission_rule.commission_rule import (
    synchronise_plan_rule_basis_fields,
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
import frappe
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

    # --- Regression: target config validation (fix/commission-target-validation) ---

    def _ensure_company(self):
        company = frappe.db.get_value("Company", {}, "name")
        if not company:
            self.skipTest("No Company available")
        return company

    def _company_currency(self, company):
        return frappe.get_cached_value("Company", company, "default_currency") or "USD"

    def _make_sales_person(self, name):
        existing = frappe.db.get_value("Sales Person", {"sales_person_name": name}, "name")
        if existing:
            return existing
        parent = frappe.db.get_value("Sales Person", {"is_group": 1}, "name") or "Sales Team"
        doc = frappe.get_doc(
            {
                "doctype": "Sales Person",
                "sales_person_name": name,
                "parent_sales_person": parent,
                "is_group": 0,
            }
        )
        doc.insert(ignore_permissions=True)
        return doc.name

    def _make_plan(self, targets=None, **kwargs):
        company = self._ensure_company()
        defaults = {
            "doctype": "Commission Plan",
            "plan_name": kwargs.pop("plan_name", f"_Test Plan {frappe.generate_hash(length=8)}"),
            "company": company,
            "enabled": 1,
            "applies_to": "All",
            "targets": targets or [],
        }
        defaults.update(kwargs)
        return frappe.get_doc(defaults)

    def test_target_credit_method_select_options_loaded(self):
        """Select options must be two separate choices, not escaped literal \\n."""
        field = frappe.get_meta("Commission Target").get_field("target_credit_method")
        self.assertIsNotNone(field)
        options = [opt for opt in (field.options or "").split("\n") if opt]
        self.assertEqual(options, ["Full Value", "Allocated Share"])

    def test_valid_target_rows_saved_through_commission_plan(self):
        sp = self._make_sales_person("_Test Plan Target SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        plan = self._make_plan(
            plan_name=f"_Test Valid Target Plan {frappe.generate_hash(length=6)}",
            targets=[
                {
                    "beneficiary_type": "Sales Person",
                    "sales_person": sp,
                    "target_metric": "Net Sales",
                    "target_value": 1000,
                    "target_currency": currency,
                    "period_type": "Monthly",
                    "target_credit_method": "Allocated Share",
                }
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 1)
        self.assertEqual(plan.targets[0].target_credit_method, "Allocated Share")

    def test_missing_beneficiary_rejected_through_commission_plan(self):
        company = self._ensure_company()
        currency = self._company_currency(company)
        plan = self._make_plan(
            plan_name=f"_Test Missing Ben {frappe.generate_hash(length=6)}",
            targets=[
                {
                    "beneficiary_type": "Sales Person",
                    "sales_person": "",
                    "target_metric": "Net Sales",
                    "target_value": 1000,
                    "target_currency": currency,
                    "period_type": "Monthly",
                }
            ],
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            plan.insert(ignore_permissions=True)
        self.assertIn("Sales Person is required", str(ctx.exception))

    def test_missing_currency_rejected_for_monetary_metric_through_commission_plan(self):
        sp = self._make_sales_person("_Test Plan Currency SP")
        plan = self._make_plan(
            plan_name=f"_Test Missing Currency {frappe.generate_hash(length=6)}",
            targets=[
                {
                    "beneficiary_type": "Sales Person",
                    "sales_person": sp,
                    "target_metric": "Net Sales",
                    "target_value": 1000,
                    "target_currency": "",
                    "period_type": "Monthly",
                }
            ],
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            plan.insert(ignore_permissions=True)
        self.assertIn("Target Currency is required", str(ctx.exception))

    def test_missing_uom_rejected_for_quantity_metric_through_commission_plan(self):
        sp = self._make_sales_person("_Test Plan UOM SP")
        plan = self._make_plan(
            plan_name=f"_Test Missing UOM {frappe.generate_hash(length=6)}",
            targets=[
                {
                    "beneficiary_type": "Sales Person",
                    "sales_person": sp,
                    "target_metric": "Quantity",
                    "target_value": 10,
                    "target_uom": "",
                    "period_type": "Monthly",
                }
            ],
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            plan.insert(ignore_permissions=True)
        self.assertIn("Target UOM is required", str(ctx.exception))

    def test_invalid_child_row_cannot_bypass_by_saving_parent_plan(self):
        """Saving the parent Commission Plan must validate embedded target rows."""
        sp = self._make_sales_person("_Test Plan Bypass SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        plan = self._make_plan(
            plan_name=f"_Test Bypass Plan {frappe.generate_hash(length=6)}",
            targets=[
                {
                    "beneficiary_type": "Sales Person",
                    "sales_person": sp,
                    "target_metric": "Net Sales",
                    "target_value": 1000,
                    "target_currency": currency,
                    "period_type": "Monthly",
                }
            ],
        )
        plan.insert(ignore_permissions=True)

        # Corrupt child row in memory and attempt to save parent - must be rejected.
        plan.targets[0].sales_person = ""
        plan.targets[0].beneficiary_type = "Sales Person"
        with self.assertRaises(frappe.ValidationError) as ctx:
            plan.save(ignore_permissions=True)
        self.assertIn("Sales Person is required", str(ctx.exception))
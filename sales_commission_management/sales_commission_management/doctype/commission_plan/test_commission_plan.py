import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_plan.commission_plan import (
    CommissionPlan,
    _validate_contributor_configuration,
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

    def test_contributor_source_defaults_to_invoice_sales_team_and_is_required(self):
        meta = frappe.get_meta("Commission Plan")
        source = meta.get_field("contributor_source")
        contributors = meta.get_field("contributors")
        self.assertIsNotNone(source)
        self.assertEqual(source.default, "Sales Invoice Sales Team")
        self.assertEqual(source.reqd, 1)
        self.assertIsNotNone(contributors)
        self.assertEqual(
            contributors.depends_on,
            "eval:doc.contributor_source=='Plan Contributors'",
        )
        self.assertEqual(
            contributors.mandatory_depends_on,
            "eval:doc.contributor_source=='Plan Contributors'",
        )

    def test_blank_contributor_source_is_rejected(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            _validate_contributor_configuration({"contributor_source": "", "contributors": []})
        self.assertIn("Contributor Source is required", str(ctx.exception))

    def test_invoice_sales_team_source_does_not_require_plan_contributors(self):
        _validate_contributor_configuration(
            {"contributor_source": "Sales Invoice Sales Team", "contributors": []}
        )

    def test_no_internal_contributors_source_does_not_require_plan_contributors(self):
        _validate_contributor_configuration(
            {"contributor_source": "No Internal Contributors", "contributors": []}
        )

    def test_plan_contributors_rejects_empty_table(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            _validate_contributor_configuration(
                {"contributor_source": "Plan Contributors", "contributors": []}
            )
        self.assertIn("At least one Contributor is required", str(ctx.exception))

    def test_plan_contributors_rejects_blank_beneficiary_row(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            _validate_contributor_configuration(
                {
                    "contributor_source": "Plan Contributors",
                    "contributors": [{"contributor_type": "Sales Person", "sales_person": ""}],
                }
            )
        self.assertIn("Sales Person is required", str(ctx.exception))

    def test_plan_contributors_accepts_valid_sales_person(self):
        _validate_contributor_configuration(
            {
                "contributor_source": "Plan Contributors",
                "contributors": [
                    {"contributor_type": "Sales Person", "sales_person": "SP-TEST"}
                ],
            }
        )

    def test_plan_contributors_accepts_valid_sales_partner_without_changing_invoice_partner_path(self):
        # Fixed contributors remain an advanced option; the invoice-level
        # Sales Partner snapshot/generation path is separate and unchanged.
        _validate_contributor_configuration(
            {
                "contributor_source": "Plan Contributors",
                "contributors": [
                    {"contributor_type": "Sales Partner", "sales_partner": "PARTNER-TEST"}
                ],
            }
        )


    def test_plan_sync_net_profit(self):
        # Net Profit basis is intentionally blocked until item-level direct
        # expense/overhead allocation is implemented.
        import frappe

        plan = type("Plan", (), {})()
        row = type("Row", (), {})()
        row.basis = "Net Profit"
        row.calculation_basis = "Gross Profit"
        plan.rules = [row]
        with self.assertRaises(frappe.ValidationError):
            synchronise_plan_rule_basis_fields(plan)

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

    def _make_sales_partner(self, name):
        existing = frappe.db.get_value("Sales Partner", {"partner_name": name}, "name")
        if existing:
            return existing
        territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or frappe.db.get_value(
            "Territory", {}, "name"
        )
        if not territory:
            territory_doc = frappe.get_doc(
                {
                    "doctype": "Territory",
                    "territory_name": "_Test Territory",
                    "parent_territory": frappe.db.get_value("Territory", {"is_group": 1}, "name") or "All Territories",
                    "is_group": 0,
                }
            )
            territory_doc.insert(ignore_permissions=True)
            territory = territory_doc.name
        partner_type = frappe.db.get_value("Sales Partner Type", {}, "name")
        if not partner_type and frappe.db.exists("DocType", "Sales Partner Type"):
            partner_type = frappe.get_doc(
                {"doctype": "Sales Partner Type", "sales_partner_type": "_Test Partner Type"}
            ).insert(ignore_permissions=True).name
        doc = frappe.get_doc(
            {
                "doctype": "Sales Partner",
                "partner_name": name,
                "partner_type": partner_type,
                "territory": territory,
                "commission_rate": 0,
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
        self.assertIn("Target currency is required", str(ctx.exception))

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

    # --- Target uniqueness scope (#2) ---

    def _ensure_fiscal_year(self):
        fy = frappe.db.get_value("Fiscal Year", {}, "name")
        if fy:
            return fy
        year = "2099"
        if frappe.db.exists("Fiscal Year", year):
            return year
        doc = frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": year,
                "year_start_date": f"{year}-01-01",
                "year_end_date": f"{year}-12-31",
            }
        )
        doc.insert(ignore_permissions=True)
        return doc.name

    def _ensure_item_group(self, name, parent_item_group="All Item Groups", is_group=0):
        existing = frappe.db.get_value("Item Group", {"item_group_name": name}, "name")
        if existing:
            return existing
        if not frappe.db.exists("Item Group", parent_item_group):
            parent_item_group = frappe.db.get_value("Item Group", {"is_group": 1}, "name") or "All Item Groups"
        doc = frappe.get_doc(
            {
                "doctype": "Item Group",
                "item_group_name": name,
                "parent_item_group": parent_item_group,
                "is_group": is_group,
            }
        )
        doc.insert(ignore_permissions=True)
        return doc.name

    def _ensure_item(self, item_code, item_group):
        existing = frappe.db.get_value("Item", {"item_code": item_code}, "name")
        if existing:
            return existing
        doc = frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": item_code,
                "item_name": item_code,
                "item_group": item_group,
                "stock_uom": "Nos",
                "is_stock_item": 0,
            }
        )
        doc.insert(ignore_permissions=True)
        return doc.name

    def _target_row(self, sp, currency, fiscal_year, **kwargs):
        row = {
            "beneficiary_type": "Sales Person",
            "sales_person": sp,
            "target_metric": "Net Sales",
            "target_value": 1000,
            "target_currency": currency,
            "period_type": "Monthly",
            "fiscal_year": fiscal_year,
        }
        row.update(kwargs)
        return row

    def test_all_items_and_item_group_overlap_allowed_independent_kpi(self):
        sp = self._make_sales_person("_Test Scope AllItems SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group("_Test Scope Group A")
        plan = self._make_plan(
            plan_name=f"_Test AllItems Group {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy),
                self._target_row(sp, currency, fy, item_group=group),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_parent_and_descendant_item_groups_overlap_allowed_independent_kpi(self):
        sp = self._make_sales_person("_Test Scope ParentChild SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        parent = self._ensure_item_group("_Test Scope Parent", is_group=1)
        child = self._ensure_item_group("_Test Scope Child", parent_item_group=parent)
        plan = self._make_plan(
            plan_name=f"_Test Parent Child {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=parent),
                self._target_row(sp, currency, fy, item_group=child),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_item_code_overlaps_with_containing_and_ancestor_item_group_allowed(self):
        sp = self._make_sales_person("_Test Scope ItemCode SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        parent = self._ensure_item_group("_Test Scope Ancestor", is_group=1)
        child = self._ensure_item_group("_Test Scope Leaf", parent_item_group=parent)
        item = self._ensure_item(f"_TEST-SCOPE-ITEM-{frappe.generate_hash(length=6)}", child)

        plan_ancestor = self._make_plan(
            plan_name=f"_Test Item Ancestor {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=parent),
                self._target_row(sp, currency, fy, item_code=item),
            ],
        )
        plan_ancestor.insert(ignore_permissions=True)
        self.assertEqual(len(plan_ancestor.targets), 2)

        plan_containing = self._make_plan(
            plan_name=f"_Test Item Containing {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=child),
                self._target_row(sp, currency, fy, item_code=item),
            ],
        )
        plan_containing.insert(ignore_permissions=True)
        self.assertEqual(len(plan_containing.targets), 2)

    def test_identical_item_codes_overlap(self):
        sp = self._make_sales_person("_Test Scope Identical Item SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group("_Test Scope Item Group")
        item = self._ensure_item(f"_TEST-SCOPE-DUP-{frappe.generate_hash(length=6)}", group)
        plan = self._make_plan(
            plan_name=f"_Test Identical Item {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_code=item),
                self._target_row(sp, currency, fy, item_code=item),
            ],
        )
        with self.assertRaises(frappe.ValidationError):
            plan.insert(ignore_permissions=True)

    def test_separate_non_overlapping_item_groups_and_codes_allowed(self):
        sp = self._make_sales_person("_Test Scope Separate SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group_a = self._ensure_item_group("_Test Scope Separate A")
        group_b = self._ensure_item_group("_Test Scope Separate B")
        item_a = self._ensure_item(f"_TEST-SCOPE-A-{frappe.generate_hash(length=6)}", group_a)
        plan = self._make_plan(
            plan_name=f"_Test Separate Scopes {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=group_b),
                self._target_row(sp, currency, fy, item_code=item_a),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_blank_item_group_and_item_code_means_all_items_overlap_allowed(self):
        sp = self._make_sales_person("_Test Scope Blank SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        item = self._ensure_item(
            f"_TEST-SCOPE-BLANK-{frappe.generate_hash(length=6)}",
            self._ensure_item_group("_Test Scope Blank Group"),
        )
        plan = self._make_plan(
            plan_name=f"_Test Blank All Items {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group="", item_code=""),
                self._target_row(sp, currency, fy, item_code=item),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_conflicting_configuration_attributes_for_same_target_identity_rejected(self):
        sp = self._make_sales_person("_Test Scope Config SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group("_Test Scope Config Group")
        plan = self._make_plan(
            plan_name=f"_Test Config Conflict {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=group, target_value=1000),
                self._target_row(sp, currency, fy, item_group=group, target_value=2000),
            ],
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            plan.insert(ignore_permissions=True)
        self.assertIn("Conflicting configuration attributes", str(ctx.exception))

    def test_different_fiscal_years_do_not_conflict(self):
        sp = self._make_sales_person("_Test Scope FY SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy1 = self._ensure_fiscal_year()
        fy2 = "2098" if str(fy1) != "2098" else "2099"
        if not frappe.db.exists("Fiscal Year", fy2):
            frappe.get_doc(
                {
                    "doctype": "Fiscal Year",
                    "year": fy2,
                    "year_start_date": f"{fy2}-01-01",
                    "year_end_date": f"{fy2}-12-31",
                }
            ).insert(ignore_permissions=True)
        plan = self._make_plan(
            plan_name=f"_Test Different FY {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy1),
                self._target_row(sp, currency, fy2),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_beneficiary_type_is_part_of_identity_bucket(self):
        """Sales Person and Sales Partner targets with same identity fields must not collide."""
        sp = self._make_sales_person(f"_Test BT SP {frappe.generate_hash(length=6)}")
        partner = self._make_sales_partner(f"_Test BT Partner {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        plan = self._make_plan(
            plan_name=f"_Test BT Independent {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy),
                {
                    "beneficiary_type": "Sales Partner",
                    "sales_partner": partner,
                    "target_metric": "Net Sales",
                    "target_value": 1000,
                    "target_currency": currency,
                    "period_type": "Monthly",
                    "fiscal_year": fy,
                },
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_same_target_identity_same_plan_rejected(self):
        sp = self._make_sales_person(f"_Test SamePlan SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        plan = self._make_plan(
            plan_name=f"_Test SamePlan Reject {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy),
                self._target_row(sp, currency, fy),
            ],
        )
        with self.assertRaises(frappe.ValidationError):
            plan.insert(ignore_permissions=True)

    def test_same_target_identity_different_plan_allowed(self):
        sp = self._make_sales_person(f"_Test DiffPlan SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        target = self._target_row(sp, currency, fy)

        plan_a = self._make_plan(
            plan_name=f"_Test DiffPlan A {frappe.generate_hash(length=6)}",
            targets=[dict(target)],
        )
        plan_a.insert(ignore_permissions=True)

        plan_b = self._make_plan(
            plan_name=f"_Test DiffPlan B {frappe.generate_hash(length=6)}",
            targets=[dict(target)],
        )
        plan_b.insert(ignore_permissions=True)
        self.assertEqual(len(plan_b.targets), 1)

    def test_same_plan_overlapping_item_scopes_allowed_independent_kpi(self):
        sp = self._make_sales_person(f"_Test Overlap Scope SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group(f"_Test Overlap Group {frappe.generate_hash(length=6)}")
        plan = self._make_plan(
            plan_name=f"_Test Overlap Scope {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy),
                self._target_row(sp, currency, fy, item_group=group),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_same_plan_separate_item_scopes_allowed(self):
        sp = self._make_sales_person(f"_Test Separate Scope SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group_a = self._ensure_item_group(f"_Test Separate A {frappe.generate_hash(length=6)}")
        group_b = self._ensure_item_group(f"_Test Separate B {frappe.generate_hash(length=6)}")
        plan = self._make_plan(
            plan_name=f"_Test Separate Scope {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=group_a),
                self._target_row(sp, currency, fy, item_group=group_b),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)


    def test_ambiguous_item_scope_rejected(self):
        sp = self._make_sales_person("_Test Scope Ambiguous SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group("_Test Scope Ambiguous Group")
        item = self._ensure_item(f"_TEST-SCOPE-AMBIG-{frappe.generate_hash(length=6)}", group)
        plan = self._make_plan(
            plan_name=f"_Test Ambiguous Scope {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_group=group, item_code=item),
            ],
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            plan.insert(ignore_permissions=True)
        self.assertIn("ambiguous", str(ctx.exception).lower())

    def test_all_items_and_item_code_overlap_allowed_independent_kpi(self):
        sp = self._make_sales_person("_Test Scope AllItems Code SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group("_Test Scope AllItems Code Group")
        item = self._ensure_item(f"_TEST-SCOPE-ALLCODE-{frappe.generate_hash(length=6)}", group)
        plan = self._make_plan(
            plan_name=f"_Test AllItems Code {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy),
                self._target_row(sp, currency, fy, item_code=item),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_separate_non_overlapping_item_codes_allowed(self):
        sp = self._make_sales_person("_Test Scope Separate Codes SP")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group("_Test Scope Separate Codes Group")
        item_a = self._ensure_item(f"_TEST-SCOPE-CODE-A-{frappe.generate_hash(length=6)}", group)
        item_b = self._ensure_item(f"_TEST-SCOPE-CODE-B-{frappe.generate_hash(length=6)}", group)
        plan = self._make_plan(
            plan_name=f"_Test Separate Codes {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy, item_code=item_a),
                self._target_row(sp, currency, fy, item_code=item_b),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_different_beneficiaries_same_type_do_not_conflict(self):
        sp_a = self._make_sales_person(f"_Test DiffBen A {frappe.generate_hash(length=6)}")
        sp_b = self._make_sales_person(f"_Test DiffBen B {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        plan = self._make_plan(
            plan_name=f"_Test DiffBen SameType {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp_a, currency, fy),
                self._target_row(sp_b, currency, fy),
            ],
        )
        plan.insert(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_same_identity_different_plans_allowed_for_item_scope(self):
        sp = self._make_sales_person(f"_Test DiffPlan Scope SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        group = self._ensure_item_group(f"_Test DiffPlan Scope Group {frappe.generate_hash(length=6)}")
        target = self._target_row(sp, currency, fy, item_group=group)

        plan_a = self._make_plan(
            plan_name=f"_Test DiffPlan Scope A {frappe.generate_hash(length=6)}",
            targets=[dict(target)],
        )
        plan_a.insert(ignore_permissions=True)

        plan_b = self._make_plan(
            plan_name=f"_Test DiffPlan Scope B {frappe.generate_hash(length=6)}",
            targets=[dict(target)],
        )
        plan_b.insert(ignore_permissions=True)
        self.assertEqual(len(plan_b.targets), 1)

    def test_parent_commission_plan_save_allows_overlapping_targets_independent_kpi(self):
        sp = self._make_sales_person(f"_Test Save Overlap SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        parent_group = self._ensure_item_group(f"_Test Save Parent {frappe.generate_hash(length=6)}", is_group=1)
        child_group = self._ensure_item_group(
            f"_Test Save Child {frappe.generate_hash(length=6)}", parent_item_group=parent_group
        )
        plan = self._make_plan(
            plan_name=f"_Test Save Overlap {frappe.generate_hash(length=6)}",
            targets=[self._target_row(sp, currency, fy, item_group=parent_group)],
        )
        plan.insert(ignore_permissions=True)

        plan.append("targets", self._target_row(sp, currency, fy, item_group=child_group))
        plan.save(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)

    def test_replace_target_row_with_same_identity_on_save_does_not_match_stale_db_row(self):
        sp = self._make_sales_person(f"_Test Replace Target SP {frappe.generate_hash(length=6)}")
        company = self._ensure_company()
        currency = self._company_currency(company)
        fy = self._ensure_fiscal_year()
        item = self._ensure_item(
            f"_TEST-REPLACE-{frappe.generate_hash(length=6)}",
            self._ensure_item_group("_Test Replace Group"),
        )
        plan = self._make_plan(
            plan_name=f"_Test Replace Target {frappe.generate_hash(length=6)}",
            targets=[
                self._target_row(sp, currency, fy),
                self._target_row(sp, currency, fy, item_code=item),
            ],
        )
        plan.insert(ignore_permissions=True)

        # Replace item-scoped row with a new row of same identity in one save.
        plan.targets = [plan.targets[0]]
        plan.append("targets", self._target_row(sp, currency, fy, item_code=item))
        plan.save(ignore_permissions=True)
        self.assertEqual(len(plan.targets), 2)
        self.assertEqual(plan.targets[1].item_code, item)

    def test_fixed_currency_policy_requires_currency(self):
        from sales_commission_management.sales_commission_management.doctype.commission_plan.commission_plan import (
            CommissionPlan,
        )

        plan = CommissionPlan.__new__(CommissionPlan)
        plan.commission_currency_policy = "Fixed Currency"
        plan.commission_currency = None
        with self.assertRaises(frappe.ValidationError):
            plan._validate_commission_currency()
        plan.commission_currency = "USD"
        plan._validate_commission_currency()

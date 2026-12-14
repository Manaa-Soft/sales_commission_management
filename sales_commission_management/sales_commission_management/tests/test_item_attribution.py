import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import item_attribution as ia


def _rule(
    name,
    match_type="All Items",
    item_code=None,
    item_group=None,
    priority=0,
    stack_group=None,
    enabled=1,
):
    return SimpleNamespace(
        name=name,
        match_type=match_type,
        item_code=item_code,
        item_group=item_group,
        priority=priority,
        stack_group=stack_group,
        enabled=enabled,
        rate_percentage=10,
    )


def _plan(name, stack="No Stacking", priority=10, applies="All", customer=None, rules=()):
    return SimpleNamespace(
        name=name,
        stacking_policy=stack,
        priority=priority,
        applies_to=applies,
        customer=customer,
        enabled=1,
        rules=list(rules),
        earning_event="On Payment",
        beneficiary_type="Both",
    )


def _doc(items, posting_date="2026-12-14"):
    return SimpleNamespace(
        doctype="Sales Invoice",
        name="SI-1",
        company="C1",
        customer="CUST-1",
        customer_group="G1",
        territory="T1",
        posting_date=posting_date,
        items=[
            SimpleNamespace(name=row_name, item_code=code, item_group=group)
            for row_name, code, group in items
        ],
    )


def _resolve(doc, plans, version=lambda plan, date: {"name": f"CPV-{plan}", "config_hash": f"h-{plan}"}, cutover="2026-12-01"):
    return ia.resolve_item_components(
        doc,
        plans=plans,
        version_resolver=version,
        cutover_getter=lambda: cutover,
        group_path_resolver=lambda group: ["All Item Groups", group] if group else [],
    )


class TestMultiPlanItemResolution(unittest.TestCase):
    def test_different_items_resolve_different_plans(self):
        plan_a = _plan("CP-A", rules=[_rule("RA", match_type="Item", item_code="01111")])
        plan_b = _plan("CP-B", rules=[_rule("RB", match_type="Item", item_code="S-C-1")])
        res = _resolve(_doc([("ROW-1", "01111", "Products"), ("ROW-2", "S-C-1", "Products")]), [plan_a, plan_b])
        self.assertEqual([c["plan"] for c in res["items"]["ROW-1"]["components"]], ["CP-A"])
        self.assertEqual([c["plan"] for c in res["items"]["ROW-2"]["components"]], ["CP-B"])
        self.assertEqual(res["invoice"]["resolution_status"], "Resolved")

    def test_same_item_two_stack_groups_both_earn(self):
        plan_a = _plan(
            "CP-A", stack="Explicit Stack Groups",
            rules=[_rule("RA", stack_group="BASE")],
        )
        plan_b = _plan(
            "CP-B", stack="Explicit Stack Groups",
            rules=[_rule("RB", stack_group="SPECIALIST")],
        )
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a, plan_b])
        comps = res["items"]["ROW-1"]["components"]
        self.assertEqual({c["stack_group"] for c in comps}, {"BASE", "SPECIALIST"})
        self.assertEqual(len(comps), 2)

    def test_same_group_only_higher_plan_priority_wins(self):
        plan_a = _plan("CP-A", priority=10, rules=[_rule("RA")])
        plan_b = _plan("CP-B", priority=20, rules=[_rule("RB")])
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a, plan_b])
        comps = res["items"]["ROW-1"]["components"]
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0]["plan"], "CP-B")

    def test_same_group_full_tie_raises(self):
        plan_a = _plan("CP-A", priority=10, rules=[_rule("RA")])
        plan_b = _plan("CP-B", priority=10, rules=[_rule("RB")])
        with self.assertRaises(frappe.ValidationError):
            _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a, plan_b])

    def test_no_stacking_forces_base_group(self):
        plan_a = _plan("CP-A", stack="No Stacking", rules=[_rule("RA", stack_group="SPECIALIST")])
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])
        comps = res["items"]["ROW-1"]["components"]
        self.assertEqual([c["stack_group"] for c in comps], ["BASE"])

    def test_explicit_policy_requires_stack_group(self):
        plan_a = _plan("CP-A", stack="Explicit Stack Groups", rules=[_rule("RA", stack_group=None)])
        with self.assertRaises(frappe.ValidationError):
            _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])

    def test_no_match_is_explicit(self):
        plan_a = _plan("CP-A", rules=[_rule("RA", match_type="Item", item_code="OTHER")])
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")
        self.assertEqual(res["items"]["ROW-1"]["components"], [])

    def test_attribution_id_stable_and_group_specific(self):
        one = ia.build_attribution_id("Sales Invoice", "SI-1", "ROW-1", "CP-A", "CPV-A", "RA", "BASE")
        two = ia.build_attribution_id("Sales Invoice", "SI-1", "ROW-1", "CP-A", "CPV-A", "RA", "BASE")
        other = ia.build_attribution_id("Sales Invoice", "SI-1", "ROW-1", "CP-A", "CPV-A", "RA", "SPECIALIST")
        self.assertEqual(one, two)
        self.assertNotEqual(one, other)
        self.assertEqual(len(one), 64)

    def test_same_plan_two_rules_different_groups(self):
        plan_a = _plan(
            "CP-A", stack="Explicit Stack Groups",
            rules=[_rule("RA", stack_group="BASE"), _rule("RB", stack_group="SPECIALIST")],
        )
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])
        comps = res["items"]["ROW-1"]["components"]
        self.assertEqual({c["stack_group"] for c in comps}, {"BASE", "SPECIALIST"})

    def test_customer_scope_precedence_beats_priority(self):
        plan_all = _plan("CP-ALL", priority=99, rules=[_rule("RA")])
        plan_cust = _plan("CP-CUST", priority=1, applies="Specific Customer", customer="CUST-1", rules=[_rule("RB")])
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_all, plan_cust])
        comps = res["items"]["ROW-1"]["components"]
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0]["plan"], "CP-CUST")

    def test_same_plan_same_group_more_specific_rule_wins(self):
        plan_a = _plan(
            "CP-A", stack="Explicit Stack Groups",
            rules=[
                _rule("R-ALL", match_type="All Items", stack_group="BASE"),
                _rule("R-ITEM", match_type="Item", item_code="01111", stack_group="BASE"),
            ],
        )
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])
        comps = res["items"]["ROW-1"]["components"]
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0]["rule"], "R-ITEM")

    def test_disabled_rule_is_ignored(self):
        plan_a = _plan("CP-A", rules=[_rule("RA", enabled=0)])
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")


class TestCandidateNormalization(unittest.TestCase):
    def test_name_only_frappedict_row_loads_full_plan(self):
        # frappe._dict returns None (not AttributeError) for missing keys, so
        # hasattr(row, 'rules') is True even for a name-only row. The resolver
        # must load the full plan instead of treating the row as a plan.
        plan_a = _plan("CP-A", rules=[_rule("RA")])
        name_only = frappe._dict({"name": "CP-A"})
        with patch.object(ia.frappe, "get_doc", return_value=plan_a) as get_doc:
            res = ia.resolve_item_components(
                _doc([("ROW-1", "01111", "Products")]),
                plans=[name_only],
                version_resolver=lambda p, d: {"name": "CPV-A", "config_hash": "h"},
                cutover_getter=lambda: "2026-12-01",
                group_path_resolver=lambda g: ["All Item Groups", g],
            )
        get_doc.assert_called_once_with("Commission Plan", "CP-A")
        self.assertEqual(res["component_count"], 1)


class TestVersionStampPolicy(unittest.TestCase):
    def test_missing_version_post_cutover_raises(self):
        plan_a = _plan("CP-A", rules=[_rule("RA")])
        with self.assertRaises(frappe.ValidationError):
            _resolve(_doc([("ROW-1", "01111", "Products")], posting_date="2026-12-14"), [plan_a], version=lambda p, d: None)

    def test_pre_cutover_missing_version_allowed(self):
        plan_a = _plan("CP-A", rules=[_rule("RA")])
        res = _resolve(
            _doc([("ROW-1", "01111", "Products")], posting_date="2026-11-01"),
            [plan_a],
            version=lambda p, d: None,
        )
        comp = res["items"]["ROW-1"]["components"][0]
        self.assertIsNone(comp["plan_version"])
        self.assertIsNone(comp["plan_version_hash"])

    def test_version_stamped_on_component(self):
        plan_a = _plan("CP-A", rules=[_rule("RA")])
        res = _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a])
        comp = res["items"]["ROW-1"]["components"][0]
        self.assertEqual(comp["plan_version"], "CPV-CP-A")
        self.assertEqual(comp["plan_version_hash"], "h-CP-A")

    def test_unset_cutover_fails_closed(self):
        plan_a = _plan("CP-A", rules=[_rule("RA")])
        with self.assertRaises(frappe.ValidationError):
            _resolve(_doc([("ROW-1", "01111", "Products")]), [plan_a], version=lambda p, d: None, cutover=None)

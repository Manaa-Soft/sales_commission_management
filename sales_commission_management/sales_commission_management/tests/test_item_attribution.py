import json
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


def _version(name, plan, no=1, cfg_hash="h1", ef="2026-01-01", et=None, schema=None):
    from sales_commission_management.sales_commission_management import plan_versioning

    return SimpleNamespace(
        name=name,
        commission_plan=plan,
        version_no=no,
        config_hash=cfg_hash,
        effective_from=ef,
        effective_to=et,
        schema_version=schema
        if schema is not None
        else plan_versioning.PLAN_VERSION_CONFIG_SCHEMA_VERSION,
    )


def _frozen_config(plan, rules=None, stack="No Stacking", priority=10, applies="All", customer=None, enabled=1):
    return {
        "plan": plan,
        "header": {
            "company": "C1",
            "enabled": enabled,
            "priority": priority,
            "valid_from": "2026-01-01",
            "valid_to": None,
            "applies_to": applies,
            "customer": customer,
            "customer_group": None,
            "territory": None,
            "beneficiary_type": "Both",
            "commission_period": "Per Invoice",
            "slab_calculation_method": "Progressive",
            "earning_event": "On Payment",
            "payout_basis": "Accrued",
            "hold_days": 0,
            "target_metric": "Net Sales",
            "stacking_policy": stack,
            "commission_currency_policy": "Company Currency",
            "commission_currency": "YER",
            "contributor_source": "Sales Invoice Sales Team",
        },
        "rules": rules
        if rules is not None
        else [{"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}],
        "slabs": [],
        "contributors": [],
        "targets": [],
    }


def _fixed_versions(versions, configs):
    """Rebuild version rows with hashes matching the injected configs."""
    from sales_commission_management.sales_commission_management import plan_versioning

    fixed = []
    for v in versions:
        cfg = configs.get(v.name)
        if cfg is None:
            fixed.append(v)
            continue
        data = dict(vars(v))
        data["config_hash"] = plan_versioning.compute_plan_config_hash(cfg)
        fixed.append(SimpleNamespace(**data))
    return fixed


class TestFrozenVersionResolution(unittest.TestCase):
    def _resolve(self, doc, versions, configs, live_plans=None, fix_hashes=True):
        return ia.resolve_item_components(
            doc,
            version_rows=_fixed_versions(versions, configs) if fix_hashes else versions,
            config_loader=lambda name, **kw: configs[name],
            live_plans=live_plans if live_plans is not None else [],
            cutover_getter=lambda: "2026-01-01",
            group_path_resolver=lambda g: ["All Item Groups", g] if g else [],
            version_resolver=lambda p, d: None,
        )

    def test_backdated_invoice_uses_older_frozen_version(self):
        versions = [_version("CPV-V1", "CP-A", 1, "h1", "2026-01-01"), _version("CPV-V2", "CP-A", 2, "h2", "2026-06-01")]
        configs = {
            "CPV-V1": _frozen_config("CP-A", rules=[{"name": "R-V1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}]),
            "CPV-V2": _frozen_config("CP-A", rules=[{"name": "R-V2", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}]),
        }
        res = self._resolve(_doc([("ROW-1", "01111", "Products")], posting_date="2026-03-01"), versions, configs)
        comp = res["items"]["ROW-1"]["components"][0]
        from sales_commission_management.sales_commission_management import plan_versioning

        self.assertEqual(comp["plan_version"], "CPV-V1")
        self.assertEqual(comp["rule"], "R-V1")
        self.assertEqual(
            comp["plan_version_hash"],
            plan_versioning.compute_plan_config_hash(configs["CPV-V1"]),
        )

    def test_expired_version_never_selected(self):
        versions = [
            _version("CPV-OLD", "CP-A", 1, "h1", "2026-01-01", None),
            _version("CPV-EXPIRED", "CP-A", 2, "h2", "2026-03-01", "2026-05-01"),
        ]
        configs = {
            "CPV-OLD": _frozen_config("CP-A", rules=[{"name": "R-OLD", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}]),
            "CPV-EXPIRED": _frozen_config("CP-A", rules=[{"name": "R-EXP", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}]),
        }
        res = self._resolve(_doc([("ROW-1", "01111", "Products")], posting_date="2026-06-01"), versions, configs)
        self.assertEqual(res["items"]["ROW-1"]["components"][0]["plan_version"], "CPV-OLD")

    def test_expired_newest_version_does_not_mask_older_valid_version(self):
        # Production ordering: newest first. An expired version must not claim
        # the plan before the older, still-effective version is considered.
        versions = [
            _version("CPV-EXPIRED", "CP-A", 2, ef="2026-03-01", et="2026-05-01"),
            _version("CPV-OLD", "CP-A", 1, ef="2026-01-01", et=None),
        ]
        configs = {
            "CPV-EXPIRED": _frozen_config("CP-A", rules=[{"name": "R-EXP", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}]),
            "CPV-OLD": _frozen_config("CP-A", rules=[{"name": "R-OLD", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}]),
        }
        res = self._resolve(_doc([("ROW-1", "01111", "Products")], posting_date="2026-12-14"), versions, configs)
        self.assertEqual(res["items"]["ROW-1"]["components"][0]["plan_version"], "CPV-OLD")
        self.assertEqual(res["items"]["ROW-1"]["components"][0]["rule"], "R-OLD")

    def test_missing_post_cutover_version_fails_closed(self):
        live = [_plan("CP-A", rules=[_rule("RA")])]
        with self.assertRaises(frappe.ValidationError):
            self._resolve(_doc([("ROW-1", "01111", "Products")]), [], {}, live_plans=live)

    def test_no_match_row_stays_no_match(self):
        versions = [_version("CPV-V1", "CP-A")]
        configs = {"CPV-V1": _frozen_config("CP-A", rules=[{"name": "R-1", "idx": 1, "enabled": 1, "match_type": "Item", "item_code": "OTHER", "priority": 0}])}
        res = self._resolve(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")
        snap = ia.build_item_attribution_snapshot(
            _doc([("ROW-1", "01111", "Products")]),
            version_rows=_fixed_versions(versions, configs),
            config_loader=lambda name, **kw: configs[name],
            live_plans=[],
            cutover_getter=lambda: "2026-01-01",
            group_path_resolver=lambda g: ["All Item Groups", g],
            cost_resolver=lambda d, item: None,
        )
        self.assertEqual(snap["items"]["ROW-1"]["resolution_status"], "NO_MATCH")
        self.assertEqual(snap["items"]["ROW-1"]["components"], [])
        self.assertTrue(ia.validate_item_attribution_snapshot(snap))

    def test_tampered_version_config_hash_fails_closed(self):
        versions = [_version("CPV-V1", "CP-A", 1, "expected-hash")]
        tampered = _frozen_config("CP-A")
        with self.assertRaises(frappe.ValidationError):
            self._resolve(
                _doc([("ROW-1", "01111", "Products")]),
                versions,
                {"CPV-V1": tampered},
                fix_hashes=False,
            )

    def test_historical_scope_comes_from_frozen_config(self):
        # Live plan no longer applies to this customer, but the frozen version did.
        versions = [_version("CPV-V1", "CP-A")]
        configs = {"CPV-V1": _frozen_config("CP-A", applies="Specific Customer", customer="CUST-1")}
        res = self._resolve(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        self.assertEqual(res["component_count"], 1)


class TestItemAttributionSnapshotV7(unittest.TestCase):
    def _snapshot(self, doc, versions, configs, cost=None):
        return ia.build_item_attribution_snapshot(
            doc,
            version_rows=_fixed_versions(versions, configs),
            config_loader=lambda name, **kw: configs[name],
            live_plans=[],
            cutover_getter=lambda: "2026-01-01",
            group_path_resolver=lambda g: ["All Item Groups", g],
            cost_resolver=cost or (lambda item, d: None),
        )

    def _plans(self):
        versions = [_version("CPV-A", "CP-A", 1, "hA"), _version("CPV-B", "CP-B", 1, "hB")]
        configs = {
            "CPV-A": _frozen_config("CP-A", rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "Item", "item_code": "01111", "priority": 0}]),
            "CPV-B": _frozen_config("CP-B", rules=[{"name": "R-B", "idx": 1, "enabled": 1, "match_type": "Item", "item_code": "S-C-1", "priority": 0}]),
        }
        return versions, configs

    def test_two_items_two_plans_both_preserved(self):
        versions, configs = self._plans()
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products"), ("ROW-2", "S-C-1", "Products")]), versions, configs)
        self.assertEqual(snap["schema_version"], ia.ITEM_ATTRIBUTION_SCHEMA_VERSION)
        self.assertEqual(snap["items"]["ROW-1"]["components"][0]["plan"], "CP-A")
        self.assertEqual(snap["items"]["ROW-2"]["components"][0]["plan"], "CP-B")
        ids = [c["attribution_id"] for r in snap["items"].values() for c in r["components"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(ia.validate_item_attribution_snapshot(snap))

    def test_one_item_two_stack_groups_preserved(self):
        versions = [_version("CPV-A", "CP-A", 1, "hA"), _version("CPV-B", "CP-B", 1, "hB")]
        configs = {
            "CPV-A": _frozen_config("CP-A", stack="Explicit Stack Groups", rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "stack_group": "BASE"}]),
            "CPV-B": _frozen_config("CP-B", stack="Explicit Stack Groups", rules=[{"name": "R-B", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "stack_group": "SPECIALIST"}]),
        }
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        groups = {c["stack_group"] for c in snap["items"]["ROW-1"]["components"]}
        self.assertEqual(groups, {"BASE", "SPECIALIST"})

    def test_snapshot_is_deterministic(self):
        versions, configs = self._plans()
        doc = _doc([("ROW-1", "01111", "Products"), ("ROW-2", "S-C-1", "Products")])
        first = self._snapshot(doc, versions, configs)
        second = self._snapshot(doc, versions, configs)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))

    def test_cost_snapshot_recorded_per_item_row(self):
        versions, configs = self._plans()
        costs = {
            "ROW-1": {"resolution_status": "Resolved", "amount_company": 100.0, "currency": "YER"},
            "ROW-2": {"resolution_status": "Resolved", "amount_company": 250.0, "currency": "YER"},
        }
        snap = self._snapshot(
            _doc([("ROW-1", "01111", "Products"), ("ROW-2", "S-C-1", "Products")]),
            versions,
            configs,
            cost=lambda d, item: costs[item.name],
        )
        self.assertEqual(snap["items"]["ROW-1"]["cost_snapshot"]["amount_company"], 100.0)
        self.assertEqual(snap["items"]["ROW-2"]["cost_snapshot"]["amount_company"], 250.0)

    def test_contributors_frozen_from_sales_team(self):
        versions, configs = self._plans()
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.sales_team = [SimpleNamespace(sales_person="SP-1", allocated_percentage=100)]
        with patch.object(ia.frappe, "get_cached_value", return_value="EMP-1"):
            snap = self._snapshot(doc, versions, configs)
        comp = snap["items"]["ROW-1"]["components"][0]
        self.assertEqual(comp["contributors"][0]["sales_person"], "SP-1")
        self.assertEqual(comp["contributors"][0]["employee"], "EMP-1")

    def test_contributors_frozen_from_plan_keep_both_types(self):
        versions, configs = self._plans()
        configs["CPV-A"]["header"]["contributor_source"] = "Plan Contributors"
        configs["CPV-A"]["contributors"] = [
            {"contributor_type": "Sales Person", "sales_person": "SP-1", "split_percentage": 60},
            {"contributor_type": "Sales Partner", "sales_partner": "PARTNER-1", "split_percentage": 40},
        ]
        with patch.object(ia.frappe, "get_cached_value", return_value="EMP-1"):
            snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        reps = snap["items"]["ROW-1"]["components"][0]["contributors"]
        self.assertEqual([r["contributor_type"] for r in reps], ["Sales Person", "Sales Partner"])
        self.assertEqual([r["allocated_percentage"] for r in reps], [60, 40])
        self.assertEqual(reps[1]["sales_partner"], "PARTNER-1")
        self.assertIsNone(reps[1]["sales_person"])
        self.assertTrue(ia.validate_item_attribution_snapshot(snap))

    def test_external_partner_component_not_duplicated_for_plan_partner(self):
        versions = [_version("CPV-A", "CP-A", 1, "hA")]
        configs = {
            "CPV-A": _frozen_config(
                "CP-A",
                rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}],
            )
        }
        configs["CPV-A"]["header"]["contributor_source"] = "Plan Contributors"
        configs["CPV-A"]["contributors"] = [
            {"contributor_type": "Sales Partner", "sales_partner": "PARTNER-1", "split_percentage": 100},
        ]
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.sales_partner = "PARTNER-1"
        doc.commission_rate = 5
        with patch.object(ia.frappe, "get_cached_value", return_value=None):
            snap = self._snapshot(doc, versions, configs)
        components = snap["items"]["ROW-1"]["components"]
        # The plan contributor already pays this partner; no second pool.
        self.assertEqual([c["stack_group"] for c in components], ["BASE"])

    def test_external_partner_kept_when_plan_disallows_partner_contributor(self):
        versions = [
            _version("CPV-A", "CP-A", 1, "hA"),
            _version("CPV-B", "CP-B", 1, "hB"),
        ]
        configs = {
            "CPV-A": _frozen_config(
                "CP-A",
                stack="Explicit Stack Groups",
                rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "stack_group": "BASE"}],
            ),
            "CPV-B": _frozen_config(
                "CP-B",
                stack="Explicit Stack Groups",
                rules=[{"name": "R-B", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "stack_group": "SPECIALIST"}],
            ),
        }
        # CP-A cannot pay its partner contributor, so the external component
        # for the same partner must not be suppressed.
        configs["CPV-A"]["header"]["contributor_source"] = "Plan Contributors"
        configs["CPV-A"]["header"]["beneficiary_type"] = "Sales Person"
        configs["CPV-A"]["contributors"] = [
            {"contributor_type": "Sales Partner", "sales_partner": "PARTNER-1", "split_percentage": 100},
        ]
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.sales_partner = "PARTNER-1"
        doc.commission_rate = 5
        with patch.object(ia.frappe, "get_cached_value", return_value=None):
            snap = self._snapshot(doc, versions, configs)
        groups = {c["stack_group"] for c in snap["items"]["ROW-1"]["components"]}
        self.assertIn("EXTERNAL_PARTNER", groups)

    def test_external_partner_component_kept_for_a_different_partner(self):
        versions = [_version("CPV-A", "CP-A", 1, "hA")]
        configs = {
            "CPV-A": _frozen_config(
                "CP-A",
                rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}],
            )
        }
        configs["CPV-A"]["header"]["contributor_source"] = "Plan Contributors"
        configs["CPV-A"]["contributors"] = [
            {"contributor_type": "Sales Partner", "sales_partner": "PARTNER-1", "split_percentage": 100},
        ]
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.sales_partner = "PARTNER-2"
        doc.commission_rate = 5
        with patch.object(ia.frappe, "get_cached_value", return_value=None):
            snap = self._snapshot(doc, versions, configs)
        groups = {c["stack_group"] for c in snap["items"]["ROW-1"]["components"]}
        self.assertEqual(groups, {"BASE", "EXTERNAL_PARTNER"})

    def test_validation_rejects_tampered_component(self):
        versions, configs = self._plans()
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        snap["items"]["ROW-1"]["components"][0]["rule"] = "R-TAMPERED"
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap)

    def test_validation_rejects_no_match_with_components(self):
        versions, configs = self._plans()
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        snap["items"]["ROW-1"]["resolution_status"] = "NO_MATCH"
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap)

    def test_load_returns_none_for_legacy_v6(self):
        doc = _doc([("ROW-1", "01111", "Products")])
        raw = json.dumps({"schema_version": 6, "plan": "CP-A", "plan_version": "CPV-A"})
        with patch.object(ia.frappe.db, "get_value", return_value=raw):
            self.assertIsNone(ia.load_item_attribution_snapshot(doc))

    def test_load_validates_current_schema(self):
        versions, configs = self._plans()
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        comp = snap["items"]["ROW-1"]["components"][0]
        version_row = {
            "commission_plan": comp["plan"],
            "docstatus": 1,
            "config_hash": comp["plan_version_hash"],
            "effective_from": "2026-01-01",
            "effective_to": None,
            "version_no": 1,
        }

        def fake_get_value(doctype, name, fields=None, **kw):
            if doctype == "Commission Plan Version":
                return version_row
            return json.dumps(snap)

        with patch.object(ia.frappe.db, "get_value", side_effect=fake_get_value):
            loaded = ia.load_item_attribution_snapshot(_doc([("ROW-1", "01111", "Products")]))
        self.assertEqual(loaded["schema_version"], ia.ITEM_ATTRIBUTION_SCHEMA_VERSION)

    def test_stored_v7_snapshot_still_loads(self):
        # A schema bump must never route an existing item-level snapshot to
        # the legacy reader.
        versions, configs = self._plans()
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        snap["schema_version"] = 7
        for row in snap["items"].values():
            dimensions = row.get("dimensions")
            if dimensions:
                dimensions.pop("seller_position_assignments", None)
                dimensions.pop("organization_policy_version", None)
        comp = snap["items"]["ROW-1"]["components"][0]
        version_row = {
            "commission_plan": comp["plan"],
            "docstatus": 1,
            "config_hash": comp["plan_version_hash"],
            "effective_from": "2026-01-01",
            "effective_to": None,
            "version_no": 1,
        }

        def fake_get_value(doctype, name, fields=None, **kw):
            if doctype == "Commission Plan Version":
                return version_row
            return json.dumps(snap)

        with patch.object(ia.frappe.db, "get_value", side_effect=fake_get_value):
            loaded = ia.load_item_attribution_snapshot(_doc([("ROW-1", "01111", "Products")]))
        self.assertEqual(loaded["schema_version"], 7)
        # A v7 snapshot is never mutated or given v8 evidence.
        for row in loaded["items"].values():
            dimensions = row.get("dimensions") or {}
            self.assertNotIn("seller_position_assignments", dimensions)
            self.assertNotIn("organization_policy_version", dimensions)

    def test_unknown_future_schema_is_rejected(self):
        snap = {"schema_version": 99, "items": {}}
        with patch.object(ia.frappe.db, "get_value", return_value=json.dumps(snap)):
            with self.assertRaises(frappe.ValidationError):
                ia.load_item_attribution_snapshot(_doc([("ROW-1", "01111", "Products")]))

    def test_missing_or_invalid_schema_version_is_rejected(self):
        for bad in (None, "", "abc", 6.5, 7.5, True, False):
            snap = {"items": {}}
            if bad is not None:
                snap["schema_version"] = bad
            with patch.object(ia.frappe.db, "get_value", return_value=json.dumps(snap)):
                with self.assertRaises(frappe.ValidationError):
                    ia.load_item_attribution_snapshot(_doc([("ROW-1", "01111", "Products")]))

    def test_fractional_or_boolean_schema_rejected_by_validator(self):
        # int() would truncate 7.5 to 7 and bool is an int subclass: both are
        # rejected by the shared strict parser.
        for bad in (6.5, 7.5, True, False):
            snap = {"schema_version": bad, "items": {}}
            with self.assertRaises(frappe.ValidationError):
                ia.validate_item_attribution_snapshot(snap)

    def test_v8_row_requires_dimensions(self):
        versions, configs = self._plans()
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        snap["items"]["ROW-1"]["dimensions"] = None
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap)

    def test_v8_seat_company_must_match_invoice(self):
        versions, configs = self._plans()
        doc = _doc([("ROW-1", "01111", "Products")])
        snap = self._snapshot(doc, versions, configs)
        seat = {
            "participant_type": "Sales Person",
            "participant": "SP-1",
            "position": "P-1",
            "position_assignment": "SPA-1",
            "valid_from": "2026-01-01",
            "company": "OTHER",
        }
        snap["items"]["ROW-1"]["dimensions"]["seller_position_assignments"] = [seat]
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap, doc=doc)
        seat["company"] = "C1"
        self.assertTrue(ia.validate_item_attribution_snapshot(snap, doc=doc))


def _dimensions(region="T-WEST", **overrides):
    block = {
        "customer_territory": "T1",
        "item_group": "Products",
        "customer_group": "G1",
        "channel": None,
        "seller_positions": [],
        "region": region,
        "region_source": "Sales Territory Alignment",
        "region_alignment": "STA-1",
        "region_candidates": [region],
        "region_ambiguous": 0,
        "seller_position_assignments": [],
        "organization_policy_version": "1",
    }
    block.update(overrides)
    return block


class TestTransactionDimensionsFrozen(unittest.TestCase):
    """Stage 3: effective-dated dimensions frozen on every item row."""

    def _plans(self):
        versions = [_version("CPV-A", "CP-A", 1, "hA")]
        configs = {
            "CPV-A": _frozen_config(
                "CP-A",
                rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "Item", "item_code": "01111", "priority": 0}],
            ),
        }
        return versions, configs

    def _snapshot(self, dimensions_resolver=None):
        versions, configs = self._plans()
        return ia.build_item_attribution_snapshot(
            _doc([("ROW-1", "01111", "Products"), ("ROW-2", "S-C-1", "Products")]),
            version_rows=_fixed_versions(versions, configs),
            config_loader=lambda name, **kw: configs[name],
            live_plans=[],
            cutover_getter=lambda: "2026-01-01",
            group_path_resolver=lambda g: ["All Item Groups", g],
            cost_resolver=lambda d, item: None,
            dimensions_resolver=dimensions_resolver
            or (lambda d, item: _dimensions(region="T-" + item.item_code)),
        )

    def test_dimensions_frozen_per_item_row(self):
        snap = self._snapshot()
        self.assertEqual(snap["items"]["ROW-1"]["dimensions"]["region"], "T-01111")
        self.assertEqual(snap["items"]["ROW-2"]["dimensions"]["region"], "T-S-C-1")
        self.assertTrue(ia.validate_item_attribution_snapshot(snap))

    def test_no_match_row_still_carries_dimensions(self):
        # Dimensions answer "what does the sale belong to", independently of
        # whether the row matched a commission plan.
        snap = self._snapshot()
        self.assertEqual(snap["items"]["ROW-2"]["resolution_status"], "NO_MATCH")
        self.assertIsNotNone(snap["items"]["ROW-2"]["dimensions"])

    def test_dimensions_resolution_failure_stops_the_snapshot(self):
        def _fail(doc, item):
            raise RuntimeError("organization data unavailable")

        with self.assertRaises(RuntimeError):
            self._snapshot(dimensions_resolver=_fail)

    def test_validation_rejects_incomplete_dimensions(self):
        snap = self._snapshot()
        del snap["items"]["ROW-1"]["dimensions"]["region_source"]
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap)

    def test_validation_rejects_region_not_top_candidate(self):
        snap = self._snapshot()
        snap["items"]["ROW-1"]["dimensions"]["region"] = "T-OTHER"
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap)

    def test_legacy_snapshot_without_dimensions_still_validates(self):
        # v7 keeps its original optional-dimensions behavior; v8 requires them.
        snap = self._snapshot()
        for row in snap["items"].values():
            row.pop("dimensions")
        snap["schema_version"] = 7
        self.assertTrue(ia.validate_item_attribution_snapshot(snap))


class TestStage21Hardening(unittest.TestCase):
    def _snapshot(self, doc, versions, configs):
        return ia.build_item_attribution_snapshot(
            doc,
            version_rows=_fixed_versions(versions, configs),
            config_loader=lambda name, **kw: configs[name],
            live_plans=[],
            cutover_getter=lambda: "2026-01-01",
            group_path_resolver=lambda g: ["All Item Groups", g],
            cost_resolver=lambda d, item: None,
        )

    def _doc_with_team(self):
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.sales_team = [SimpleNamespace(sales_person="SP-INVOICE", allocated_percentage=100)]
        return doc

    def _configs(self, source, contributors=None):
        cfg = _frozen_config("CP-A")
        cfg["header"]["contributor_source"] = source
        cfg["contributors"] = contributors or []
        return {"CPV-A": cfg}

    def test_plan_contributors_mode_uses_frozen_plan_contributors(self):
        configs = self._configs(
            "Plan Contributors",
            [{"sales_person": "SP-PLAN", "split_percentage": 60, "pool_code": "INTERNAL_SALES", "contributor_type": "Sales Person"}],
        )
        with patch.object(ia.frappe, "get_cached_value", return_value=None):
            snap = self._snapshot(self._doc_with_team(), [_version("CPV-A", "CP-A")], configs)
        comp = snap["items"]["ROW-1"]["components"][0]
        self.assertEqual(comp["contributor_source"], "Plan Contributors")
        self.assertEqual([c["sales_person"] for c in comp["contributors"]], ["SP-PLAN"])
        self.assertEqual(comp["contributors"][0]["allocated_percentage"], 60.0)

    def test_no_internal_contributors_mode_has_no_internal_contributors(self):
        configs = self._configs("No Internal Contributors")
        snap = self._snapshot(self._doc_with_team(), [_version("CPV-A", "CP-A")], configs)
        comp = snap["items"]["ROW-1"]["components"][0]
        self.assertEqual(comp["contributors"], [])

    def test_sales_invoice_team_mode_uses_invoice_team(self):
        configs = self._configs("Sales Invoice Sales Team")
        with patch.object(ia.frappe, "get_cached_value", return_value=None):
            snap = self._snapshot(self._doc_with_team(), [_version("CPV-A", "CP-A")], configs)
        comp = snap["items"]["ROW-1"]["components"][0]
        self.assertEqual([c["sales_person"] for c in comp["contributors"]], ["SP-INVOICE"])

    def _resolve_legacy_window(self, versions, configs, live_plans):
        return ia.resolve_item_components(
            _doc([("ROW-1", "01111", "Products")], posting_date="2026-11-15"),
            version_rows=_fixed_versions(versions, configs),
            config_loader=lambda name, **kw: configs[name],
            live_plans=live_plans,
            cutover_getter=lambda: "2026-12-01",
            group_path_resolver=lambda g: ["All Item Groups", g],
            version_resolver=lambda p, d: None,
        )

    def test_historical_version_excluding_customer_does_not_fall_back_to_live(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A", applies="Specific Customer", customer="OTHER-CUST")}
        live = [_plan("CP-A", rules=[_rule("RA")])]
        res = self._resolve_legacy_window(versions, configs, live)
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")

    def test_no_historical_version_keeps_legacy_live_behavior(self):
        live = [_plan("CP-A", rules=[_rule("RA")])]
        res = self._resolve_legacy_window([], {}, live)
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "Resolved")
        self.assertIsNone(res["items"]["ROW-1"]["components"][0]["plan_version"])

    def test_historical_version_wins_over_changed_live_plan(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A", rules=[{"name": "R-FROZEN", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}])}
        live = [_plan("CP-A", rules=[_rule("R-LIVE-CHANGED")])]
        res = self._resolve_legacy_window(versions, configs, live)
        self.assertEqual(res["items"]["ROW-1"]["components"][0]["rule"], "R-FROZEN")

    def test_old_config_schema_fails_closed_for_v7(self):
        versions = [_version("CPV-A", "CP-A", schema=6)]
        configs = {"CPV-A": _frozen_config("CP-A")}
        with self.assertRaises(frappe.ValidationError):
            self._resolve_legacy_window(versions, configs, [])

    def test_validation_requires_exact_invoice_identity(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A")}
        doc = _doc([("ROW-1", "01111", "Products")])
        snap = self._snapshot(doc, versions, configs)
        snap["invoice"]["name"] = "SI-OTHER"
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap, doc=doc)

    def test_validation_requires_exact_row_set(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A")}
        doc = _doc([("ROW-1", "01111", "Products"), ("ROW-2", "S-C-1", "Products")])
        snap = self._snapshot(doc, versions, configs)
        snap["items"].pop("ROW-2")
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap, doc=doc)
        snap["items"]["ROW-EXTRA"] = {"resolution_status": "NO_MATCH", "components": []}
        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap, doc=doc)

    def test_validation_checks_plan_version_integrity(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A")}
        snap = self._snapshot(_doc([("ROW-1", "01111", "Products")]), versions, configs)
        snap["items"]["ROW-1"]["components"][0]["plan_version_hash"] = "tampered-hash"

        def validator(component):
            from sales_commission_management.sales_commission_management.plan_versioning import (
                PlanVersionValidationError,
            )

            if component.get("plan_version_hash") != "real-hash":
                raise PlanVersionValidationError("hash mismatch", status="CORRUPT")

        with self.assertRaises(frappe.ValidationError):
            ia.validate_item_attribution_snapshot(snap, version_validator=validator)

    def test_load_rejects_unsupported_future_schema(self):
        doc = _doc([("ROW-1", "01111", "Products")])
        raw = json.dumps({"schema_version": 8, "items": {}})
        with patch.object(ia.frappe.db, "get_value", return_value=raw):
            with self.assertRaises(frappe.ValidationError):
                ia.load_item_attribution_snapshot(doc)


class TestEventKeyComponentIdentity(unittest.TestCase):
    def _key(self, component_identity=None):
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _event_key,
        )

        return _event_key(
            "Sales Invoice", "SI-1", "ROW-1", "CP-A", "INTERNAL_SALES",
            "Sales Person", "SP-1", "Invoice Earned",
            component_identity=component_identity,
        )

    def test_legacy_key_unchanged_without_component_identity(self):
        self.assertEqual(
            self._key(),
            "Sales Invoice|SI-1|ROW-1|CP-A|INTERNAL_SALES|Sales Person|SP-1|Invoice Earned",
        )

    def test_component_identity_distinguishes_stack_groups(self):
        one = self._key("ID-BASE")
        two = self._key("ID-SPECIALIST")
        self.assertNotEqual(one, two)
        # Event Key is capped at 140 chars: only a 12-char identity prefix
        # is appended (the full id lives on the Commission Entry).
        self.assertTrue(one.endswith("|C:" + "ID-BASE"[:12]))
        self.assertTrue(two.endswith("|C:" + "ID-SPECIALIST"[:12]))


    def test_long_key_is_compacted_deterministically(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _event_key,
        )

        long_name = "X" * 60

        def key(component_identity):
            return _event_key(
                "Sales Invoice", long_name, "ROW-1", "CP-A", "INTERNAL_SALES",
                "Sales Person", long_name, "Invoice Earned",
                component_identity=component_identity,
            )

        one = key("ID-ONE")
        two = key("ID-TWO")
        again = key("ID-ONE")
        self.assertLessEqual(len(one), 140)
        self.assertLessEqual(len(two), 140)
        self.assertNotEqual(one, two)
        self.assertEqual(one, again)


    def test_long_key_component_prefix_collision_is_resolved(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _event_key,
        )

        long_name = "X" * 60
        shared_prefix = "abcdef123456"  # first 12 chars identical

        def key(component_identity):
            return _event_key(
                "Sales Invoice", long_name, "ROW-1", "CP-A", "INTERNAL_SALES",
                "Sales Person", long_name, "Invoice Earned",
                component_identity=component_identity,
            )

        one = key(shared_prefix + "AAA")
        two = key(shared_prefix + "BBB")
        self.assertLessEqual(len(one), 140)
        self.assertLessEqual(len(two), 140)
        self.assertNotEqual(one, two)


class TestItemAttributionGeneration(unittest.TestCase):
    def _si(self, posting="2026-12-14"):
        return SimpleNamespace(
            doctype="Sales Invoice", name="SI-1", company="C1", posting_date=posting,
            items=[], currency="YER", conversion_rate=1, customer="CUST-1",
            customer_group="G1", territory="T1", sales_partner=None,
        )

    def _routing(self, posting="2026-12-14", cutover="2026-12-01"):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._si(posting)
        with patch.object(ce, "_source_enabled", return_value=True), \
             patch.object(ce, "_native_overlap_guard"), \
             patch.object(ce, "get_snapshot_required_from", return_value=cutover), \
             patch.object(ce, "generate_item_attribution_entries") as v7, \
             patch.object(ce, "_resolve_plan", return_value=None) as legacy:
            ce.generate_commission_entries(doc)
        return v7, legacy

    def test_routes_to_v7_by_default_after_cutover(self):
        # No feature flag exists any more.
        v7, legacy = self._routing()
        v7.assert_called_once()
        legacy.assert_not_called()

    def test_pre_cutover_routes_to_legacy(self):
        v7, legacy = self._routing(posting="2026-11-01")
        legacy.assert_called_once()
        v7.assert_not_called()

    def test_missing_cutover_fails_closed(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_source_enabled", return_value=True), \
             patch.object(ce, "_native_overlap_guard"), \
             patch.object(ce, "get_snapshot_required_from", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                ce.generate_commission_entries(self._si())

    def _run_executor(self, components, rule_overrides=None):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._si()
        doc.items = [SimpleNamespace(name="ROW-1", item_code="01111", item_group="Products", qty=1, net_amount=1000, base_net_amount=1000, uom="Nos")]
        snapshot = {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {"ROW-1": {"item_code": "01111", "resolution_status": "Resolved", "components": components, "cost_snapshot": None}},
        }
        _rule = {"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "rate_percentage": 10, "calculation_method": "Percentage", "basis": "Net Total"}
        _rule.update(rule_overrides or {})
        config = _frozen_config("CP-A", rules=[_rule])
        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}
        calc = {"basis_name": "Net Total", "basis_company": 1000.0, "basis_txn": 1000.0, "source_qty": 1.0, "source_uom": "Nos", "cost_result": None, "item_commission": 100.0, "selected_slab_rate": 0.0, "prev_att": 0.0, "after_att": 0.0}
        inserts = []

        def fake_insert(*args, **kwargs):
            inserts.append(kwargs)
            return "CE"

        with patch("sales_commission_management.sales_commission_management.item_attribution.build_item_attribution_snapshot", return_value=snapshot), \
             patch("sales_commission_management.sales_commission_management.item_attribution.validate_item_attribution_snapshot", return_value=True), \
             patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_dn_group_state", return_value=state), \
             patch.object(ce, "_compute_component_amounts", return_value=calc), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce.frappe.db, "set_value"), \
             patch.object(ce, "_insert_entry", side_effect=fake_insert):
            ce.generate_item_attribution_entries(doc)
        return inserts

    def _component(self, group, event="On Invoice Submit"):
        return {
            "attribution_id": "ID-" + group,
            "plan": "CP-A",
            "plan_version": "CPV-A",
            "plan_version_hash": "hA",
            "rule": "R-1",
            "stack_group": group,
            "earning_event": event,
            "beneficiary_type": "Sales Person",
            "contributors": [{"sales_person": "SP-1", "employee": "E1", "allocated_percentage": 100, "pool_code": "INTERNAL_SALES"}],
        }

    def test_executor_creates_one_entry_per_stack_group(self):
        inserts = self._run_executor([self._component("BASE"), self._component("SPECIALIST")])
        self.assertEqual(len(inserts), 2)
        self.assertEqual({i["stack_group"] for i in inserts}, {"BASE", "SPECIALIST"})
        self.assertEqual({i["attribution_id"] for i in inserts}, {"ID-BASE", "ID-SPECIALIST"})
        self.assertTrue(all(i["plan_version"] == "CPV-A" for i in inserts))

    def test_executor_skips_non_on_invoice_submit_components(self):
        inserts = self._run_executor([self._component("BASE", event="On Payment")])
        self.assertEqual(inserts, [])

    def test_executor_runs_partner_and_internal_components(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._si()
        doc.sales_partner = "PARTNER-1"
        doc.items = [SimpleNamespace(name="ROW-1", item_code="01111", item_group="Products", qty=1, rate=1000, net_amount=1000, grant_commission=1)]
        partner = {
            "attribution_id": "ID-PARTNER", "plan": "CP-A", "plan_version": "CPV-A",
            "plan_version_hash": "hA", "rule": "R-1", "stack_group": "EXTERNAL_PARTNER",
            "earning_event": "On Invoice Submit", "beneficiary_type": "Sales Partner",
            "contributors": [], "partner": "PARTNER-1", "partner_rate": 5.0,
            "partner_rate_source": "Sales Invoice", "partner_supplier": "SUP-1",
        }
        internal = self._component("BASE")
        snapshot = {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {"ROW-1": {"item_code": "01111", "resolution_status": "Resolved", "components": [internal, partner], "cost_snapshot": None}},
        }
        config = _frozen_config("CP-A", rules=[{"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "rate_percentage": 10, "calculation_method": "Percentage", "basis": "Net Total"}])
        config["header"]["beneficiary_type"] = "Both"
        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}
        calc = {"basis_name": "Net Total", "basis_company": 1000.0, "basis_txn": 1000.0, "source_qty": 1.0, "source_uom": "Nos", "cost_result": None, "item_commission": 100.0, "selected_slab_rate": 0.0, "prev_att": 0.0, "after_att": 0.0}
        inserts = []
        with patch("sales_commission_management.sales_commission_management.item_attribution.build_item_attribution_snapshot", return_value=snapshot), \
             patch("sales_commission_management.sales_commission_management.item_attribution.validate_item_attribution_snapshot", return_value=True), \
             patch("sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot", return_value=snapshot), \
             patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_dn_group_state", return_value=state), \
             patch.object(ce, "_compute_component_amounts", return_value=calc), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce.frappe.db, "set_value"), \
             patch.object(ce.frappe.db, "get_value", return_value=None), \
             patch.object(ce.frappe.db, "sql"), \
             patch.object(ce, "_insert_entry", side_effect=lambda *a, **k: inserts.append((a, k))):
            ce.generate_item_attribution_entries(doc)
        self.assertEqual(len(inserts), 2)
        self.assertEqual({a[4] for a, _ in inserts}, {"Sales Person", "Sales Partner"})

class TestStage31Hardening(unittest.TestCase):
    def _si(self):
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.items[0].qty = 1
        doc.items[0].net_amount = 1000
        doc.items[0].base_net_amount = 1000
        doc.items[0].uom = "Nos"
        doc.items[0].rate = 500
        doc.items[0].grant_commission = 1
        doc.currency = "YER"
        doc.conversion_rate = 1
        doc.sales_partner = None
        return doc

    def _component(self, group="BASE"):
        return {
            "attribution_id": "ID-" + group,
            "plan": "CP-A",
            "plan_version": "CPV-A",
            "plan_version_hash": "hA",
            "rule": "R-1",
            "stack_group": group,
            "earning_event": "On Invoice Submit",
            "beneficiary_type": "Sales Person",
            "contributors": [{"sales_person": "SP-1", "employee": "E1", "allocated_percentage": 100, "pool_code": "INTERNAL_SALES"}],
        }

    def _run_executor(self, components, existing_snapshot=None, raw_field=None, item_overrides=None, calc=None, rule_overrides=None):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._si()
        for key, value in (item_overrides or {}).items():
            setattr(doc.items[0], key, value)
        snapshot = {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {"ROW-1": {"item_code": "01111", "resolution_status": "Resolved", "components": components, "cost_snapshot": None}},
        }
        _rule = {"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "rate_percentage": 10, "calculation_method": "Percentage", "basis": "Net Total"}
        _rule.update(rule_overrides or {})
        config = _frozen_config("CP-A", rules=[_rule])
        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}
        default_calc = {"basis_name": "Net Total", "basis_company": 1000.0, "basis_txn": 1000.0, "source_qty": 1.0, "source_uom": "Nos", "cost_result": None, "item_commission": 100.0, "selected_slab_rate": 0.0, "prev_att": 0.0, "after_att": 0.0}
        inserts = []

        def fake_insert(*args, **kwargs):
            inserts.append(kwargs)
            return "CE"

        def fake_get_value(doctype, name, fieldname=None, **kw):
            if raw_field is not None and fieldname == "commission_attribution_snapshot":
                return raw_field
            return None

        with patch("sales_commission_management.sales_commission_management.item_attribution.build_item_attribution_snapshot", return_value=snapshot) as build, \
             patch("sales_commission_management.sales_commission_management.item_attribution.validate_item_attribution_snapshot", return_value=True), \
             patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch("sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot", return_value=existing_snapshot), \
             patch.object(ce, "_dn_group_state", return_value=state), \
             patch.object(ce, "_compute_component_amounts", return_value=calc or default_calc), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce.frappe.db, "set_value"), \
             patch.object(ce.frappe.db, "get_value", side_effect=fake_get_value), \
             patch.object(ce.frappe.db, "sql"), \
             patch.object(ce, "_insert_entry", side_effect=fake_insert):
            ce.generate_item_attribution_entries(doc)
        return inserts, build

    def test_grant_commission_zero_with_exclusion_earns_nothing(self):
        inserts, _ = self._run_executor([self._component()], item_overrides={"grant_commission": 0})
        self.assertEqual(inserts, [])

    def test_grant_commission_zero_without_exclusion_still_earns(self):
        # exclude_if_grant_commission_zero is a rule flag; when off the item earns.
        inserts, _ = self._run_executor(
            [self._component()],
            item_overrides={"grant_commission": 0},
            rule_overrides={"exclude_if_grant_commission_zero": 0},
        )
        self.assertEqual(len(inserts), 1)

    def test_free_item_excluded_when_not_included(self):
        inserts, _ = self._run_executor(
            [self._component()], item_overrides={"rate": 0, "net_amount": 0}
        )
        self.assertEqual(inserts, [])

    def test_free_item_included_when_rule_allows(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        # Directly pin the shared helper: include_free_items=1 means no skip.
        rule = SimpleNamespace(include_free_items=1, exclude_if_grant_commission_zero=1)
        item = SimpleNamespace(rate=0, price_list_rate=0, net_amount=0, grant_commission=1)
        self.assertFalse(ce._should_skip_item_for_rule(item, rule))
        rule0 = SimpleNamespace(include_free_items=0, exclude_if_grant_commission_zero=1)
        self.assertTrue(ce._should_skip_item_for_rule(item, rule0))

    def test_existing_valid_v7_snapshot_is_reused_not_rebuilt(self):
        existing = {"schema_version": 7, "invoice": {"doctype": "Sales Invoice", "name": "SI-1"}, "items": {"ROW-1": {"resolution_status": "Resolved", "components": [self._component()], "cost_snapshot": None}}}
        inserts, build = self._run_executor([self._component()], existing_snapshot=existing)
        build.assert_not_called()
        self.assertEqual(len(inserts), 1)

    def test_legacy_v6_snapshot_blocks_v7_generation(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        v6_raw = json.dumps({"schema_version": 6, "plan": "CP-A", "plan_version": "CPV-A", "earning_event": "On Payment"})
        with self.assertRaises(frappe.ValidationError):
            self._run_executor([self._component()], existing_snapshot=None, raw_field=v6_raw)

    def test_legacy_loader_rejects_v7_regardless_of_required(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        v7_raw = json.dumps({"schema_version": 7, "invoice": {"doctype": "Sales Invoice", "name": "SI-1"}, "items": {}})
        doc = SimpleNamespace(doctype="Sales Invoice", name="SI-1", posting_date="2026-12-14")
        for required in (False, True):
            with patch.object(ce.frappe.db, "has_column", return_value=True), \
                 patch.object(ce.frappe.db, "get_value", return_value=v7_raw):
                with self.assertRaises(frappe.ValidationError) as ctx:
                    ce._load_invoice_attribution(doc, required=required)
                self.assertIn("item-level", str(ctx.exception).lower())

    def test_target_contribution_counted_once_per_item(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_to_company_rate": 1.0}
        doc = self._si()
        item = doc.items[0]
        plan = _plan("CP-A", rules=[_rule("RA")])
        rule = SimpleNamespace(name="R-1", calculation_method="Percentage", rate_percentage=10, basis="Net Total", fixed_amount=0, allow_negative_basis=0, use_slabs=0)
        with patch.object(ce, "_calculate_basis", return_value=("Net Total", 1000.0, 1000.0, 1.0, "Nos", None)), \
             patch.object(ce, "_target_metric_current_delta", return_value=100.0), \
             patch.object(ce, "_apply_floor_cap", side_effect=lambda a, r: a):
            first = ce._compute_component_amounts(doc, item, plan, rule, state)
            second = ce._compute_component_amounts(doc, item, plan, rule, state)
        self.assertEqual(first["item_commission"], 100.0)
        self.assertEqual(second["item_commission"], 100.0)
        self.assertEqual(state["running"][0], 100.0)

    def test_excluded_historical_version_does_not_trigger_unversioned_guard(self):
        versions = [_version("CPV-V1", "CP-A", 1, ef="2026-01-01"), _version("CPV-V2", "CP-A", 2, ef="2026-06-01")]
        configs = {
            "CPV-V1": _frozen_config("CP-A", applies="Specific Customer", customer="OTHER"),
            "CPV-V2": _frozen_config("CP-A", applies="Specific Customer", customer="CUST-1"),
        }
        live = [_plan("CP-A", rules=[_rule("RA")])]
        res = ia.resolve_item_components(
            _doc([("ROW-1", "01111", "Products")], posting_date="2026-03-01"),
            version_rows=_fixed_versions(versions, configs),
            config_loader=lambda name, **kw: configs[name],
            live_plans=live,
            cutover_getter=lambda: "2026-01-01",
            group_path_resolver=lambda g: ["All Item Groups", g],
        )
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")


class TestPaymentV7Execution(unittest.TestCase):
    def _payment_entry(self):
        return frappe._dict(
            doctype="Payment Entry", name="PE-1", company="C1", posting_date="2026-12-14",
            payment_type="Receive", party_type="Customer", docstatus=1,
            references=[frappe._dict(reference_doctype="Sales Invoice", reference_name="SI-1", allocated_amount=1000)],
        )

    def _run_payment(self, v7_side_effect):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        inv = SimpleNamespace(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14", items=[])
        with patch.object(ce.frappe.db, "exists", return_value=True), \
             patch.object(ce.frappe, "get_single", return_value=SimpleNamespace(enabled=1, enable_payment_entry=1)), \
             patch.object(ce.frappe, "get_doc", return_value=inv), \
             patch("sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot", side_effect=v7_side_effect) as v7_load, \
             patch.object(ce, "_load_invoice_attribution") as legacy_load, \
             patch.object(ce, "_execute_frozen_components") as execute, \
             patch.object(ce, "generate_commission_entries") as legacy_gen:
            ce.generate_commission_on_payment(self._payment_entry())
        return v7_load, legacy_load, execute, legacy_gen

    def test_v7_snapshot_executes_on_payment_components(self):
        snap = {"schema_version": 7, "invoice": {"doctype": "Sales Invoice", "name": "SI-1"}, "items": {}}
        v7_load, legacy_load, execute, legacy_gen = self._run_payment(lambda doc: snap)
        execute.assert_called_once()
        args = execute.call_args.args
        self.assertEqual(args[1], snap)
        self.assertEqual(set(args[2]), {"On Payment"})
        legacy_load.assert_not_called()
        legacy_gen.assert_not_called()

    def test_legacy_path_used_when_no_v7_snapshot(self):
        v7_load, legacy_load, execute, legacy_gen = self._run_payment(lambda doc: None)
        legacy_load.assert_called_once()
        execute.assert_not_called()

    def test_corrupt_v7_snapshot_fails_closed_without_legacy_fallback(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        def corrupt(doc):
            raise frappe.ValidationError("corrupt v7")

        inv = SimpleNamespace(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14", items=[])
        with patch.object(ce.frappe.db, "exists", return_value=True), \
             patch.object(ce.frappe, "get_single", return_value=SimpleNamespace(enabled=1, enable_payment_entry=1)), \
             patch.object(ce.frappe, "get_doc", return_value=inv), \
             patch("sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot", side_effect=corrupt), \
             patch.object(ce, "_load_invoice_attribution") as legacy_load, \
             patch.object(ce, "_execute_frozen_components") as execute:
            with self.assertRaises(frappe.ValidationError):
                ce.generate_commission_on_payment(self._payment_entry())
        legacy_load.assert_not_called()
        execute.assert_not_called()


class TestExternalPartnerV7(unittest.TestCase):
    def _doc_with_partner(self):
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.items[0].qty = 1
        doc.items[0].net_amount = 1000
        doc.items[0].base_net_amount = 1000
        doc.items[0].uom = "Nos"
        doc.items[0].rate = 1000
        doc.items[0].grant_commission = 1
        doc.sales_partner = "PARTNER-1"
        doc.commission_rate = 5
        doc.currency = "YER"
        doc.conversion_rate = 1
        return doc

    def _partner_component(self):
        return {
            "attribution_id": "ID-PARTNER",
            "plan": "CP-A",
            "plan_version": "CPV-A",
            "plan_version_hash": "hA",
            "rule": "R-1",
            "stack_group": "EXTERNAL_PARTNER",
            "earning_event": "On Invoice Submit",
            "beneficiary_type": "Sales Partner",
            "contributors": [],
            "partner": "PARTNER-1",
            "partner_rate": 5.0,
            "partner_rate_source": "Sales Invoice",
            "partner_supplier": "SUP-1",
        }

    def _run_single_component(self, component, plan_beneficiary="Both"):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._doc_with_partner()
        config = _frozen_config("CP-A", rules=[{"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "rate_percentage": 10, "calculation_method": "Percentage", "basis": "Net Total"}])
        config["header"]["beneficiary_type"] = plan_beneficiary
        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}
        inserts = []

        def fake_insert(*args, **kwargs):
            inserts.append((args, kwargs))
            return "CE"

        with patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_dn_group_state", return_value=state), \
             patch.object(ce, "_insert_entry", side_effect=fake_insert):
            ce._execute_frozen_component(doc, doc.items[0], component, {}, {})
        return inserts

    def test_partner_component_creates_partner_entry(self):
        inserts = self._run_single_component(self._partner_component())
        self.assertEqual(len(inserts), 1)
        args, kwargs = inserts[0]
        self.assertEqual(args[4], "Sales Partner")
        self.assertEqual(args[5], "PARTNER-1")
        self.assertEqual(args[12], 50.0)  # 5% of 1000
        self.assertEqual(kwargs.get("supplier_override"), "SUP-1")
        self.assertEqual(kwargs.get("attribution_id"), "ID-PARTNER")

    def test_partner_component_skips_when_grant_commission_zero(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._doc_with_partner()
        doc.items[0].grant_commission = 0
        config = _frozen_config("CP-A", rules=[{"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}])
        inserts = []
        with patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_dn_group_state", return_value={"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}), \
             patch.object(ce, "_insert_entry", side_effect=lambda *a, **k: inserts.append(a)):
            ce._execute_frozen_component(doc, doc.items[0], self._partner_component(), {}, {})
        self.assertEqual(inserts, [])

    def test_resolver_emits_partner_component_for_external_beneficiary(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A", rules=[{"name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0}])}
        configs["CPV-A"]["header"]["beneficiary_type"] = "Both"
        doc = self._doc_with_partner()
        with patch.object(ia.frappe, "get_cached_value", side_effect=lambda dt, name, field: "SUP-1" if field == "supplier" else None):
            res = ia.resolve_item_components(
                doc,
                version_rows=_fixed_versions(versions, configs),
                config_loader=lambda name, **kw: configs[name],
                live_plans=[],
                cutover_getter=lambda: "2026-01-01",
                group_path_resolver=lambda g: ["All Item Groups", g],
            )
        groups = {c["stack_group"] for c in res["items"]["ROW-1"]["components"]}
        self.assertIn("EXTERNAL_PARTNER", groups)
        partner_comp = [c for c in res["items"]["ROW-1"]["components"] if c["stack_group"] == "EXTERNAL_PARTNER"][0]
        self.assertEqual(partner_comp["partner"], "PARTNER-1")
        self.assertEqual(partner_comp["partner_rate"], 5.0)
        # Identity must be re-derivable from the stored component fields.
        self.assertEqual(
            partner_comp["attribution_id"],
            ia.build_attribution_id(
                "Sales Invoice", "SI-1", "ROW-1", partner_comp["plan"],
                partner_comp["plan_version"], partner_comp["rule"], "EXTERNAL_PARTNER",
            ),
        )


class TestExternalPartnerHardening(unittest.TestCase):
    def _doc_with_partner(self, rate=5):
        doc = _doc([("ROW-1", "01111", "Products")])
        doc.items[0].qty = 1
        doc.items[0].net_amount = 1000
        doc.items[0].base_net_amount = 1000
        doc.items[0].uom = "Nos"
        doc.items[0].rate = 1000
        doc.items[0].grant_commission = 1
        doc.sales_partner = "PARTNER-1"
        doc.commission_rate = rate
        doc.currency = "YER"
        doc.conversion_rate = 1
        return doc

    def test_partner_uses_highest_precedence_external_eligible_plan(self):
        versions = [_version("CPV-A", "CP-A", 1), _version("CPV-B", "CP-B", 1)]
        configs = {
            # Higher precedence, internal-only.
            "CPV-A": _frozen_config("CP-A", priority=99, rules=[{"name": "R-A", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "stack_group": "BASE"}]),
            # Lower precedence, allows external.
            "CPV-B": _frozen_config("CP-B", priority=1, stack="Explicit Stack Groups", rules=[{"name": "R-B", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "stack_group": "BONUS"}]),
        }
        configs["CPV-A"]["header"]["beneficiary_type"] = "Sales Person"
        configs["CPV-B"]["header"]["beneficiary_type"] = "Both"
        doc = self._doc_with_partner()
        with patch.object(ia.frappe, "get_cached_value", side_effect=lambda dt, name, field: "SUP-1" if field == "supplier" else 0):
            res = ia.resolve_item_components(
                doc,
                version_rows=_fixed_versions(versions, configs),
                config_loader=lambda name, **kw: configs[name],
                live_plans=[],
                cutover_getter=lambda: "2026-01-01",
                group_path_resolver=lambda g: ["All Item Groups", g],
            )
        partner_comps = [c for c in res["items"]["ROW-1"]["components"] if c["stack_group"] == "EXTERNAL_PARTNER"]
        self.assertEqual(len(partner_comps), 1)
        self.assertEqual(partner_comps[0]["plan"], "CP-B")

    def test_partner_lookup_error_propagates(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A")}
        configs["CPV-A"]["header"]["beneficiary_type"] = "Both"
        doc = self._doc_with_partner()

        def boom(dt, name, field):
            raise RuntimeError("partner lookup down")

        with patch.object(ia.frappe, "get_cached_value", side_effect=boom):
            with self.assertRaises(RuntimeError):
                ia.resolve_item_components(
                    doc,
                    version_rows=_fixed_versions(versions, configs),
                    config_loader=lambda name, **kw: configs[name],
                    live_plans=[],
                    cutover_getter=lambda: "2026-01-01",
                    group_path_resolver=lambda g: ["All Item Groups", g],
                )

    def test_partner_rate_out_of_range_fails_closed(self):
        versions = [_version("CPV-A", "CP-A")]
        configs = {"CPV-A": _frozen_config("CP-A")}
        configs["CPV-A"]["header"]["beneficiary_type"] = "Both"
        doc = self._doc_with_partner(rate=150)
        with patch.object(ia.frappe, "get_cached_value", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                ia.resolve_item_components(
                    doc,
                    version_rows=_fixed_versions(versions, configs),
                    config_loader=lambda name, **kw: configs[name],
                    live_plans=[],
                    cutover_getter=lambda: "2026-01-01",
                    group_path_resolver=lambda g: ["All Item Groups", g],
                )

    def test_external_partner_stack_group_is_reserved(self):
        plan = _plan("CP-A", stack="Explicit Stack Groups")
        rule = _rule("RA", stack_group="EXTERNAL_PARTNER")
        with self.assertRaises(frappe.ValidationError):
            ia.resolve_stack_group(plan, rule)


class TestFixedIdentityAcrossDeliveryNotes(unittest.TestCase):
    def _dn(self, name):
        return SimpleNamespace(
            doctype="Delivery Note", name=name, company="C1",
            posting_date="2026-12-14", currency="YER", conversion_rate=1,
        )

    def _component(self):
        return {
            "attribution_id": "ID-FIXED",
            "plan": "CP-A",
            "plan_version": "CPV-A",
            "plan_version_hash": "hA",
            "rule": "R-FIXED",
            "stack_group": "BASE",
            "earning_event": "On Delivery",
            "beneficiary_type": "Sales Person",
            "contributors": [{"sales_person": "SP-1", "allocated_percentage": 100, "pool_code": "INTERNAL_SALES"}],
        }

    def test_fixed_per_invoice_not_repeated_across_two_delivery_notes(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        config = _frozen_config("CP-A", rules=[{"name": "R-FIXED", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "calculation_method": "Fixed Per Invoice", "fixed_amount": 70, "rate_percentage": 0, "basis": "Net Total"}])
        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}
        inserts = []
        item = SimpleNamespace(name="DNR-1", item_code="01111", item_group="Products", qty=1, rate=100, net_amount=100, grant_commission=1)
        with patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_insert_entry", side_effect=lambda *a, **k: inserts.append((a, k))):
            ce._execute_frozen_component(self._dn("DN-1"), item, self._component(), state, {}, None, fixed_key_base="SI-1", fixed_identity_doctype="Sales Invoice")
            ce._execute_frozen_component(self._dn("DN-2"), item, self._component(), state, {}, None, fixed_key_base="SI-1", fixed_identity_doctype="Sales Invoice")
        self.assertEqual(len(inserts), 1)
        self.assertEqual(inserts[0][0][4], "Sales Person")

    def test_two_invoices_each_earn_fixed_in_one_dn_run(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        config = _frozen_config("CP-A", rules=[{"name": "R-FIXED", "idx": 1, "enabled": 1, "match_type": "All Items", "priority": 0, "calculation_method": "Fixed Per Invoice", "fixed_amount": 70, "rate_percentage": 0, "basis": "Net Total"}])
        state = {"slabs": [], "slab_method": "Progressive", "target_value": 0, "db_cumulative": 0, "running": [0.0], "fixed_applied": set(), "quantity_uom": None, "commission_currency": "YER", "commission_to_company_rate": 1.0}
        inserts = []
        item = SimpleNamespace(name="DNR-1", item_code="01111", item_group="Products", qty=1, rate=100, net_amount=100, grant_commission=1)
        with patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_insert_entry", side_effect=lambda *a, **k: inserts.append((a, k))):
            ce._execute_frozen_component(self._dn("DN-1"), item, self._component(), state, {}, None, fixed_key_base="SI-1", fixed_identity_doctype="Sales Invoice")
            ce._execute_frozen_component(self._dn("DN-1"), item, self._component(), state, {}, None, fixed_key_base="SI-2", fixed_identity_doctype="Sales Invoice")
        self.assertEqual(len(inserts), 2)


class TestPaymentEntryContextThreading(unittest.TestCase):
    def test_payment_entry_passed_to_component_executor(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = SimpleNamespace(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14", items=[SimpleNamespace(name="ROW-1")])
        snapshot = {"items": {"ROW-1": {"resolution_status": "Resolved", "components": [{"earning_event": "On Payment", "plan_version": "CPV-A"}]}}}
        pe = SimpleNamespace(name="PE-1")
        with patch.object(ce, "_execute_frozen_component") as execute:
            ce._execute_frozen_components(doc, snapshot, {"On Payment"}, payment_entry=pe)
        self.assertEqual(execute.call_args.kwargs.get("payment_entry"), pe)


class TestPOSV7(unittest.TestCase):
    def _pos(self, posting="2026-12-14"):
        return SimpleNamespace(
            doctype="POS Invoice", name="POS-1", company="C1",
            posting_date=posting, currency="YER", conversion_rate=1, items=[],
        )

    def test_item_attribution_applies_to_pos_after_cutover(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "get_snapshot_required_from", return_value="2026-12-01"):
            self.assertTrue(ce._item_attribution_applies(self._pos()))

    def test_pos_before_cutover_uses_legacy(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "get_snapshot_required_from", return_value="2026-12-01"):
            self.assertFalse(ce._item_attribution_applies(self._pos(posting="2026-11-01")))

    def test_pos_routes_to_v7_with_both_earning_events(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._pos()
        with patch.object(ce, "_source_enabled", return_value=True), \
             patch.object(ce, "_native_overlap_guard"), \
             patch.object(ce, "get_snapshot_required_from", return_value="2026-12-01"), \
             patch.object(ce, "generate_item_attribution_entries") as v7, \
             patch.object(ce, "_update_pos_collection_eligibility") as pos_eligibility:
            ce.generate_commission_entries(doc)
        v7.assert_called_once()
        self.assertEqual(set(v7.call_args.kwargs.get("earning_events")), {"On Invoice Submit", "On Payment"})
        pos_eligibility.assert_called_once()

    def test_si_routes_with_on_invoice_submit_only(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = SimpleNamespace(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14", items=[])
        with patch.object(ce, "_source_enabled", return_value=True), \
             patch.object(ce, "_native_overlap_guard"), \
             patch.object(ce, "get_snapshot_required_from", return_value="2026-12-01"), \
             patch.object(ce, "generate_item_attribution_entries") as v7:
            ce.generate_commission_entries(doc)
        v7.assert_called_once_with(doc)

    def test_executor_filters_on_payment_only_when_requested(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = SimpleNamespace(doctype="Sales Invoice", name="SI-1", items=[SimpleNamespace(name="ROW-1")])
        snapshot = {"items": {"ROW-1": {"resolution_status": "Resolved", "components": [
            {"attribution_id": "ID-INV", "earning_event": "On Invoice Submit", "plan_version": "CPV-A"},
            {"attribution_id": "ID-PAY", "earning_event": "On Payment", "plan_version": "CPV-A"},
        ]}}}
        with patch.object(ce, "_execute_frozen_component") as execute:
            ce._execute_frozen_components(doc, snapshot, {"On Payment"})
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(execute.call_args.args[2]["attribution_id"], "ID-PAY")


class TestLegacyCrossPlanGuard(unittest.TestCase):
    def _doc(self):
        return SimpleNamespace(
            doctype="Sales Invoice", name="SI-1", company="C1",
            customer="CUST-1", customer_group="G1", territory="T1",
            posting_date="2026-12-14", items=[], sales_team=[],
        )

    def _item(self):
        return SimpleNamespace(name="ROW-2", item_code="S-C-1", item_group="Products")

    def test_detects_other_plan_matching_item(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._doc()
        winning = SimpleNamespace(name="CP-A", rules=[])
        other = SimpleNamespace(name="CP-B", rules=[SimpleNamespace(enabled=1, match_type="Item", item_code="S-C-1", priority=0)])
        with patch.object(ce, "get_applicable_commission_plans", return_value=[{"name": "CP-A"}, {"name": "CP-B"}]), \
             patch.object(ce.frappe, "get_doc", return_value=other):
            found = ce._plans_matching_item_other_than(doc, winning, self._item())
        self.assertEqual(found, ["CP-B"])

    def test_ignores_plans_without_matching_rule(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._doc()
        winning = SimpleNamespace(name="CP-A", rules=[])
        other = SimpleNamespace(name="CP-B", rules=[SimpleNamespace(enabled=1, match_type="Item", item_code="OTHER", priority=0)])
        with patch.object(ce, "get_applicable_commission_plans", return_value=[{"name": "CP-A"}, {"name": "CP-B"}]), \
             patch.object(ce.frappe, "get_doc", return_value=other):
            found = ce._plans_matching_item_other_than(doc, winning, self._item())
        self.assertEqual(found, [])

    def test_guard_throws_when_another_plan_owns_item(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_plans_matching_item_other_than", return_value=["CP-B"]):
            with self.assertRaises(frappe.ValidationError) as ctx:
                ce._assert_item_not_owned_by_other_plan(self._doc(), SimpleNamespace(name="CP-A"), self._item())
        self.assertIn("CP-B", str(ctx.exception))

    def test_guard_noop_when_no_other_plan(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_plans_matching_item_other_than", return_value=[]):
            ce._assert_item_not_owned_by_other_plan(self._doc(), SimpleNamespace(name="CP-A"), self._item())


class TestPerItemTargetResolution(unittest.TestCase):
    def _plan(self):
        return SimpleNamespace(
            name="CP-A",
            target_metric="Quantity",
            targets=[
                SimpleNamespace(name="T-ALL", item_code=None, item_group=None, target_metric="Quantity", target_value=9999, target_uom="Nos", period_type="Monthly"),
                SimpleNamespace(name="T-GRP", item_code=None, item_group="Products", target_metric="Quantity", target_value=500, target_uom="Box", period_type="Quarterly"),
                SimpleNamespace(name="T-ITEM", item_code="01111", item_group=None, target_metric="Quantity", target_value=100, target_uom="500 بذرة", period_type="Yearly"),
            ],
        )

    def _item(self, code="01111", group="Products"):
        return SimpleNamespace(name="ROW-1", item_code=code, item_group=group)

    def test_most_specific_target_wins(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]):
            target = ce._resolve_target_for_item(self._plan(), self._item())
        self.assertEqual(target.name, "T-ITEM")

    def test_item_group_target_used_when_no_item_target(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]):
            target = ce._resolve_target_for_item(self._plan(), self._item(code="S-C-1"))
        self.assertEqual(target.name, "T-GRP")

    def test_target_value_is_per_item(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]):
            self.assertEqual(ce._plan_target_value(self._plan(), item=self._item()), 100.0)
            self.assertEqual(ce._plan_target_value(self._plan(), item=self._item(code="S-C-1")), 500.0)
            # No item context keeps the legacy plan-wide aggregation.
            self.assertEqual(ce._plan_target_value(self._plan()), 10599.0)

    def test_quantity_uom_is_per_item(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]):
            self.assertEqual(ce._plan_quantity_target_uom(self._plan(), item=self._item()), "500 بذرة")
            self.assertEqual(ce._plan_quantity_target_uom(self._plan(), item=self._item(code="S-C-1")), "Box")

    def test_component_attainment_uses_item_target_value(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        plan = self._plan()
        item = self._item()
        rule = SimpleNamespace(
            name="R-1", calculation_method="Percentage", rate_percentage=10,
            basis="Net Total", fixed_amount=0, allow_negative_basis=0,
            use_slabs=1,
        )
        state = {
            "slabs": [SimpleNamespace(min_attainment=0, max_attainment=0, rate_percentage=10, enabled=1)],
            "slab_method": "Progressive", "target_value": 9999, "db_cumulative": 0,
            "running": [0.0], "fixed_applied": set(), "quantity_uom": "Nos",
            "commission_to_company_rate": 1.0,
        }
        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]), \
             patch.object(ce, "_calculate_basis", return_value=("Net Total", 100.0, 100.0, 1.0, "Nos", None)), \
             patch.object(ce, "_target_metric_current_delta", return_value=100.0), \
             patch.object(ce, "_calculate_slab_amount", return_value=10.0), \
             patch.object(ce, "_selected_slab_rate", return_value=10.0), \
             patch.object(ce, "_apply_floor_cap", side_effect=lambda a, r: a):
            calc = ce._compute_component_amounts(frappe._dict(doctype="Sales Invoice", name="SI-1"), item, plan, rule, state)
        # 100 target metric / 100 target value = 100% attainment, not 1%.
        self.assertAlmostEqual(calc["after_att"], 100.0, places=6)


class TestTargetStateIsolation(unittest.TestCase):
    def _plan(self):
        return SimpleNamespace(
            name="CP-A",
            target_metric="Quantity",
            targets=[
                SimpleNamespace(name="T-A", item_code="01111", item_group=None, target_metric="Quantity", target_value=100, target_uom="Box", period_type="Monthly"),
                SimpleNamespace(name="T-B", item_code="S-C-1", item_group=None, target_metric="Quantity", target_value=100, target_uom="Bag", period_type="Quarterly"),
            ],
        )

    def _item(self, code):
        return SimpleNamespace(name="ROW-" + code, item_code=code, item_group="Products")

    def test_running_metric_is_isolated_per_target(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        plan = self._plan()
        rule = SimpleNamespace(
            name="R-1", calculation_method="Percentage", rate_percentage=10,
            basis="Net Total", fixed_amount=0, allow_negative_basis=0, use_slabs=0,
        )
        state = {
            "slabs": [], "slab_method": "Progressive", "target_value": 9999,
            "db_cumulative": 0, "running": [0.0], "fixed_applied": set(),
            "quantity_uom": None, "commission_to_company_rate": 1.0,
        }
        doc = frappe._dict(doctype="Sales Invoice", name="SI-1", company="C1", posting_date="2026-12-14")
        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]), \
             patch.object(ce, "_calculate_basis", return_value=("Net Total", 100.0, 100.0, 1.0, "Nos", None)), \
             patch.object(ce, "_target_metric_current_delta", return_value=50.0), \
             patch.object(ce, "_plan_cumulative_metric", return_value=0.0) as cumulative, \
             patch.object(ce, "_apply_floor_cap", side_effect=lambda a, r: a):
            a = ce._compute_component_amounts(doc, self._item("01111"), plan, rule, state)
            b = ce._compute_component_amounts(doc, self._item("S-C-1"), plan, rule, state)
        # Each target accumulates only its own 50; the shared state must not
        # make the second item 100%.
        self.assertAlmostEqual(state["target_progress"]["T-A"]["running"][0], 50.0, places=6)
        self.assertAlmostEqual(state["target_progress"]["T-B"]["running"][0], 50.0, places=6)
        target_names = {kw.get("target").name for _a, kw in cumulative.call_args_list if kw.get("target")}
        self.assertEqual(target_names, {"T-A", "T-B"})


class TestTargetResolutionEdgeCases(unittest.TestCase):
    def test_nested_item_group_uses_deepest_match(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        plan = SimpleNamespace(
            name="CP-A", target_metric="Net Sales",
            targets=[
                SimpleNamespace(name="T-PROD", item_code=None, item_group="Products", target_metric="Net Sales", target_value=1, target_uom=None, period_type="Monthly"),
                SimpleNamespace(name="T-SEEDS", item_code=None, item_group="Seeds", target_metric="Net Sales", target_value=2, target_uom=None, period_type="Monthly"),
            ],
        )
        item = SimpleNamespace(name="ROW-1", item_code="01111", item_group="Seeds")
        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products", "Seeds"]):
            target = ce._resolve_target_for_item(plan, item)
        self.assertEqual(target.name, "T-SEEDS")

    def test_missing_uom_on_matched_target_does_not_borrow_another(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        plan = SimpleNamespace(
            name="CP-A", target_metric="Quantity",
            targets=[
                SimpleNamespace(name="T-A", item_code="01111", item_group=None, target_metric="Quantity", target_value=1, target_uom=None, period_type="Monthly"),
                SimpleNamespace(name="T-B", item_code="S-C-1", item_group=None, target_metric="Quantity", target_value=1, target_uom="Box", period_type="Monthly"),
            ],
        )
        item = SimpleNamespace(name="ROW-1", item_code="01111", item_group="Products")
        with patch.object(ce, "_item_group_path", return_value=["All Item Groups", "Products"]):
            self.assertIsNone(ce._plan_quantity_target_uom(plan, item=item))


class TestProductionDiscoverySchemaProjection(unittest.TestCase):
    def _run(self, rows, configs):
        rows = _fixed_versions(rows, configs)
        doc = _doc([("ROW-1", "01111", "Products")], posting_date="2026-12-14")
        captured = {}

        def fake_get_all(doctype, **kwargs):
            if doctype == "Commission Plan Version":
                captured.update(kwargs)
                return rows
            return []

        with patch.object(ia.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(ia, "get_plan_version_config", side_effect=lambda name, **kw: configs[name]), \
             patch.object(ia.frappe, "get_cached_value", return_value=None):
            return ia.resolve_item_components(
                doc,
                cutover_getter=lambda: "2026-12-01",
                group_path_resolver=lambda g: ["All Item Groups", g],
            ), captured

    def _cfg(self, enabled=1, applies="All"):
        return _frozen_config("CP-A", applies=applies, enabled=enabled)

    def test_production_query_projects_schema_version(self):
        _res, captured = self._run([_version("CPV-A", "CP-A", schema=7)], {"CPV-A": self._cfg()})
        self.assertIn("schema_version", captured.get("fields") or [])

    def test_applicable_schema6_rejected_in_production_discovery(self):
        with self.assertRaises(frappe.ValidationError):
            self._run([_version("CPV-A", "CP-A", schema=6)], {"CPV-A": self._cfg()})

    def test_applicable_missing_schema_rejected(self):
        row = _version("CPV-A", "CP-A", schema=7)
        row.schema_version = None
        with self.assertRaises(frappe.ValidationError):
            self._run([row], {"CPV-A": self._cfg()})

    def test_disabled_schema6_plan_does_not_block(self):
        res, _captured = self._run([_version("CPV-A", "CP-A", schema=6)], {"CPV-A": self._cfg(enabled=0)})
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")

    def test_out_of_scope_schema6_plan_does_not_block(self):
        res, _captured = self._run(
            [_version("CPV-A", "CP-A", schema=6)],
            {"CPV-A": self._cfg(applies="Specific Customer")},
        )
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")

    def test_old_schema_config_of_disabled_live_plan_is_skipped(self):
        # Schema-6 configs predate the frozen enabled flag; the live flag may
        # only skip a disabled plan, never grant eligibility.
        cfg = self._cfg()
        cfg["header"].pop("enabled", None)
        rows = _fixed_versions([_version("CPV-A", "CP-A", schema=6)], {"CPV-A": cfg})
        doc = _doc([("ROW-1", "01111", "Products")], posting_date="2026-12-14")
        captured = {}

        def fake_get_all(doctype, **kwargs):
            if doctype == "Commission Plan Version":
                captured.update(kwargs)
                return rows
            return []

        with patch.object(ia.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(ia, "get_plan_version_config", side_effect=lambda name, **kw: cfg), \
             patch.object(ia.frappe, "get_cached_value", return_value=None), \
             patch.object(ia.frappe.db, "get_value", return_value=0):
            res = ia.resolve_item_components(
                doc,
                cutover_getter=lambda: "2026-12-01",
                group_path_resolver=lambda g: ["All Item Groups", g],
            )
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "NO_MATCH")

    def test_applicable_schema7_resolves(self):
        res, _captured = self._run([_version("CPV-A", "CP-A", schema=7)], {"CPV-A": self._cfg()})
        self.assertEqual(res["items"]["ROW-1"]["resolution_status"], "Resolved")


class TestSharedEligibilityResolver(unittest.TestCase):
    def _check(self, item):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        rule = SimpleNamespace(name="R-1")
        with patch.object(ce, "_match_rule", return_value=rule):
            return ce._resolve_eligible_commission_rule(SimpleNamespace(), item)

    def test_matching_eligible_item_returns_rule(self):
        rule = self._check(SimpleNamespace(grant_commission=1, rate=100, net_amount=100))
        self.assertEqual(rule.name, "R-1")

    def test_grant_commission_zero_blocks(self):
        self.assertIsNone(self._check(SimpleNamespace(grant_commission=0, rate=100, net_amount=100)))

    def test_free_item_blocks(self):
        self.assertIsNone(self._check(SimpleNamespace(grant_commission=1, rate=0, price_list_rate=0, net_amount=0)))

    def test_no_rule_blocks(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        with patch.object(ce, "_match_rule", return_value=None):
            self.assertIsNone(ce._resolve_eligible_commission_rule(SimpleNamespace(), SimpleNamespace()))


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


class TestPlanContributorV7Execution(unittest.TestCase):
    """Frozen Plan Contributors of both types must each earn their split."""

    def _doc(self):
        doc = _doc([("ROW-1", "01111", "Products")])
        item = doc.items[0]
        item.qty = 1
        item.net_amount = 1000
        item.base_net_amount = 1000
        item.uom = "Nos"
        item.rate = 1000
        item.grant_commission = 1
        doc.currency = "YER"
        doc.conversion_rate = 1
        return doc

    def _component(self, beneficiary_type="Sales Person"):
        return {
            "attribution_id": "ID-MIX",
            "plan": "CP-A",
            "plan_version": "CPV-A",
            "plan_version_hash": "hA",
            "rule": "R-1",
            "stack_group": "BASE",
            "earning_event": "On Invoice Submit",
            "beneficiary_type": beneficiary_type,
            "contributors": [
                {"sales_person": "SP-1", "sales_partner": None, "contributor_type": "Sales Person", "allocated_percentage": 60},
                {"sales_person": None, "sales_partner": "PARTNER-1", "contributor_type": "Sales Partner", "allocated_percentage": 40},
            ],
        }

    def _run(self, plan_beneficiary="Both", component_beneficiary="Sales Person"):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        doc = self._doc()
        config = _frozen_config(
            "CP-A",
            rules=[{
                "name": "R-1", "idx": 1, "enabled": 1, "match_type": "All Items",
                "priority": 0, "rate_percentage": 10,
                "calculation_method": "Percentage", "basis": "Net Total",
            }],
        )
        config["header"]["beneficiary_type"] = plan_beneficiary
        state = {
            "slabs": [], "slab_method": "Progressive", "target_value": 0,
            "db_cumulative": 0, "running": [0.0], "fixed_applied": set(),
            "quantity_uom": None, "commission_currency": "YER",
            "commission_to_company_rate": 1.0,
        }
        inserts = []

        def fake_insert(*args, **kwargs):
            inserts.append((args, kwargs))
            return "CE"

        with patch("sales_commission_management.sales_commission_management.plan_versioning.get_plan_version_config", return_value=config), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_dn_group_state", return_value=state), \
             patch.object(ce, "_insert_entry", side_effect=fake_insert):
            ce._execute_frozen_component(doc, doc.items[0], self._component(component_beneficiary), {}, {})
        return inserts

    def test_both_contributor_types_earn_their_split(self):
        inserts = self._run()
        earned = [(a[4], a[5], a[12], a[13]) for a, _ in inserts]
        self.assertEqual(
            earned,
            [("Sales Person", "SP-1", 60.0, 0.6), ("Sales Partner", "PARTNER-1", 40.0, 0.4)],
        )

    def test_partner_contributor_gated_by_plan_beneficiary_type(self):
        inserts = self._run(plan_beneficiary="Sales Person")
        self.assertEqual([(a[4], a[5]) for a, _ in inserts], [("Sales Person", "SP-1")])

    def test_person_contributor_gated_by_plan_beneficiary_type(self):
        inserts = self._run(plan_beneficiary="Sales Partner")
        self.assertEqual([(a[4], a[5]) for a, _ in inserts], [("Sales Partner", "PARTNER-1")])

    def test_partner_plan_component_with_partner_header_executes_contributor(self):
        # A plan component carries the plan header's beneficiary_type and has
        # no partner key: it must not be mistaken for the external component.
        inserts = self._run(plan_beneficiary="Sales Partner", component_beneficiary="Sales Partner")
        self.assertEqual(
            [(a[4], a[5], a[12]) for a, _ in inserts],
            [("Sales Partner", "PARTNER-1", 40.0)],
        )


class TestMergeContributorAllocations(unittest.TestCase):
    """One beneficiary must not lose a share to a duplicate entry identity."""

    def _merge(self, rows):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        return ce._merge_contributor_allocations(rows)

    def test_same_partner_two_roles_merges_split(self):
        rows = self._merge([
            {"sales_partner": "P-1", "contributor_type": "Sales Partner", "allocated_percentage": 30, "pool_code": "EXTERNAL_PARTNER"},
            {"sales_partner": "P-1", "contributor_type": "Sales Partner", "allocated_percentage": 30, "pool_code": "EXTERNAL_PARTNER"},
            {"sales_person": "SP-1", "contributor_type": "Sales Person", "allocated_percentage": 40, "pool_code": "INTERNAL_SALES"},
        ])
        self.assertEqual([r["allocated_percentage"] for r in rows], [60.0, 40.0])
        self.assertEqual([r["sales_partner"] for r in rows], ["P-1", None])

    def test_different_pools_are_not_merged(self):
        rows = self._merge([
            {"sales_partner": "P-1", "contributor_type": "Sales Partner", "allocated_percentage": 30, "pool_code": "EXTERNAL_PARTNER"},
            {"sales_partner": "P-1", "contributor_type": "Sales Partner", "allocated_percentage": 30, "pool_code": "PARTNER_BONUS"},
        ])
        self.assertEqual(len(rows), 2)

    def test_partner_rate_is_weighted_by_split(self):
        rows = self._merge([
            {"sales_partner": "P-1", "contributor_type": "Sales Partner", "allocated_percentage": 30, "commission_rate": 5, "pool_code": "EXTERNAL_PARTNER"},
            {"sales_partner": "P-1", "contributor_type": "Sales Partner", "allocated_percentage": 30, "commission_rate": 10, "pool_code": "EXTERNAL_PARTNER"},
        ])
        self.assertEqual(rows[0]["allocated_percentage"], 60.0)
        self.assertEqual(rows[0]["commission_rate"], 7.5)

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import plan_versioning
from sales_commission_management.sales_commission_management.doctype.commission_entry import (
    commission_entry as ce,
)


def _config(plan_name="CP-A", earning_event="On Delivery", rate=10.0, beneficiary_type="Sales Person"):
    return {
        "plan": plan_name,
        "header": {
            "company": "C1",
            "valid_from": "2026-01-01",
            "valid_to": None,
            "applies_to": "All",
            "beneficiary_type": beneficiary_type,
            "commission_period": "Per Invoice",
            "slab_calculation_method": "Progressive",
            "earning_event": earning_event,
            "payout_basis": "Accrued",
            "hold_days": 0,
            "target_metric": "Net Sales",
            "stacking_policy": "No Stacking",
            "commission_currency_policy": "Company Currency",
        },
        "rules": [
            {
                "name": "RULE-1",
                "idx": 1,
                "enabled": 1,
                "match_type": "All Items",
                "item_code": None,
                "item_group": None,
                "priority": 0,
                "basis": "Net Total",
                "calculation_basis": "Net Total",
                "calculation_method": "Percentage",
                "rate_percentage": rate,
                "fixed_amount": 0,
                "use_slabs": 0,
            }
        ],
        "slabs": [],
        "contributors": [],
    }


class TestFrozenPlanNamespace(unittest.TestCase):
    def test_namespace_carries_header_and_rule_objects(self):
        ns = plan_versioning.plan_namespace_from_config(_config(rate=7.5))
        self.assertEqual(ns.name, "CP-A")
        self.assertEqual(ns.earning_event, "On Delivery")
        self.assertEqual(ns.beneficiary_type, "Sales Person")
        self.assertEqual(len(ns.rules), 1)
        self.assertEqual(ns.rules[0].rate_percentage, 7.5)
        self.assertEqual(ns.rules[0].match_type, "All Items")

    def test_get_plan_version_config_parses_snapshot(self):
        config = _config()
        row = {
            "config_snapshot": json.dumps(config),
            "config_hash": plan_versioning.compute_plan_config_hash(config),
        }
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=row):
            cfg = plan_versioning.get_plan_version_config("CPV-1")
        self.assertEqual(cfg["plan"], "CP-A")

    def test_get_plan_version_config_missing_returns_none(self):
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=None):
            self.assertIsNone(plan_versioning.get_plan_version_config("NOPE"))


class TestResolveDNItemOrigin(unittest.TestCase):
    def test_linked_item_resolves(self):
        item = SimpleNamespace(name="DNR-1", against_sales_invoice="SI-1", si_detail="SIROW-1")
        self.assertEqual(ce._resolve_dn_item_origin(item), ("SI-1", "SIROW-1"))

    def test_missing_invoice_link_throws(self):
        item = SimpleNamespace(name="DNR-1", against_sales_invoice=None, si_detail=None)
        with self.assertRaises(frappe.ValidationError):
            ce._resolve_dn_item_origin(item)

    def test_missing_si_detail_throws(self):
        item = SimpleNamespace(name="DNR-1", against_sales_invoice="SI-1", si_detail=None)
        with self.assertRaises(frappe.ValidationError):
            ce._resolve_dn_item_origin(item)


class TestProrateFrozenCost(unittest.TestCase):
    def _cost(self, amount=1000):
        return {
            "resolution_status": "Resolved",
            "amount_company": amount,
            "currency": "YER",
            "source": "frozen_snapshot",
            "inputs": {"row": "SIROW-1"},
        }

    def test_prorates_by_stock_qty(self):
        dn_item = SimpleNamespace(name="DNR-1", qty=4, stock_qty=4)
        with patch.object(frappe, "get_system_settings", return_value=None), patch.object(
            ce.frappe.db, "get_value", return_value={"qty": 10, "stock_qty": 10}
        ):
            out = ce._prorate_frozen_cost(self._cost(), dn_item, "SIROW-1", "YER")
        self.assertEqual(out["amount_company"], 400.0)
        self.assertEqual(out["resolution_status"], "Resolved")

    def test_falls_back_to_qty_when_stock_qty_missing(self):
        dn_item = SimpleNamespace(name="DNR-1", qty=2, stock_qty=None)
        with patch.object(frappe, "get_system_settings", return_value=None), patch.object(
            ce.frappe.db, "get_value", return_value={"qty": 10, "stock_qty": None}
        ):
            out = ce._prorate_frozen_cost(self._cost(500), dn_item, "SIROW-1", "YER")
        self.assertEqual(out["amount_company"], 100.0)

    def test_missing_si_row_throws(self):
        dn_item = SimpleNamespace(name="DNR-1", qty=2, stock_qty=2)
        with patch.object(ce.frappe.db, "get_value", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                ce._prorate_frozen_cost(self._cost(), dn_item, "SIROW-1", "YER")

    def test_missing_snapshot_throws(self):
        dn_item = SimpleNamespace(name="DNR-1", qty=2, stock_qty=2)
        with self.assertRaises(frappe.ValidationError):
            ce._prorate_frozen_cost(None, dn_item, "SIROW-1", "YER")

    def test_unresolved_snapshot_passes_through_unchanged(self):
        dn_item = SimpleNamespace(name="DNR-1", qty=2, stock_qty=2)
        cost = {"resolution_status": "Unresolved", "amount_company": None, "currency": "YER"}
        out = ce._prorate_frozen_cost(cost, dn_item, "SIROW-1", "YER")
        self.assertEqual(out["resolution_status"], "Unresolved")


class TestInsertEntryIdentityOverride(unittest.TestCase):
    def test_fixed_per_invoice_identity_uses_si_triple(self):
        captured = {}
        doc = SimpleNamespace(doctype="Delivery Note", name="DN-1", posting_date="2026-12-14", company="C1")
        plan = SimpleNamespace(name="CP-A", commission_currency_policy="Company Currency")
        rule = SimpleNamespace(name="RULE-1", rate_percentage=0, fixed_amount=50)
        item = SimpleNamespace(name="DNR-1", item_code="ITEM-A", item_group=None)

        def fake_get_value(doctype, filters=None, fieldname=None, **kw):
            captured["filters"] = filters
            return "CE-EXISTING"

        with patch.object(ce.frappe, "get_cached_value", return_value=None), \
             patch.object(ce.frappe.db, "get_value", side_effect=fake_get_value):
            result = ce._insert_entry(
                doc, plan, rule, item, "Sales Person", "SP-1", "INTERNAL_SALES",
                "Net Total", 1000, 1000, 2, "Nos", 50, 1.0, "YER", "YER", 1.0,
                event_identity={"doctype": "Sales Invoice", "name": "SI-1", "row": "FixedPerInvoice|RULE-1"},
                original_invoice_override="SI-1",
            )
        self.assertEqual(result, "CE-EXISTING")
        ev_key = captured["filters"]["event_key"]
        self.assertTrue(ev_key.startswith("Sales Invoice|SI-1|FixedPerInvoice|RULE-1|"), ev_key)


def _dn_item(name, si, si_detail, qty=2, amount=1000):
    return SimpleNamespace(
        name=name,
        against_sales_invoice=si,
        si_detail=si_detail,
        item_code="ITEM-A",
        item_group="All Item Groups",
        qty=qty,
        stock_qty=qty,
        uom="Nos",
        stock_uom="Nos",
        rate=500,
        net_amount=amount,
        base_net_amount=amount,
        grant_commission=1,
    )


def _snapshot(plan_name, earning_event="On Delivery", contributors=None):
    return {
        "schema_version": 6,
        "plan": plan_name,
        "plan_version": "CPV-" + plan_name,
        "plan_version_hash": "hash-" + plan_name,
        "earning_event": earning_event,
        "contributor_source": "Sales Invoice Sales Team",
        "contributors": contributors
        if contributors is not None
        else [
            {
                "sales_person": "SP-1",
                "sales_partner": None,
                "contributor_type": "Sales Person",
                "allocated_percentage": 100,
                "pool_code": "INTERNAL_SALES",
                "employee": None,
            }
        ],
        "invoice_partner": None,
        "invoice_partner_rate": 0,
        "invoice_partner_rate_source": "Sales Invoice",
        "cost_snapshots": {},
    }


class TestProcessDeliveryNoteRouting(unittest.TestCase):
    def _run_dn(self, items, resolver_side_effect, config_side_effect):
        doc = SimpleNamespace(
            doctype="Delivery Note",
            name="DN-1",
            company="C1",
            posting_date="2026-12-14",
            currency="YER",
            conversion_rate=1,
            items=items,
            customer="CUST-1",
            customer_group=None,
            territory=None,
        )
        inserts = []

        def fake_insert(*args, **kwargs):
            inserts.append((args, kwargs))
            return "CE-NEW"

        def fake_get_doc(doctype, name=None, **kw):
            return SimpleNamespace(
                doctype=doctype, name=name, company="C1", customer="CUST-1",
                customer_group=None, territory=None, posting_date="2026-12-01",
                sales_team=[], items=[],
            )

        patches = [
            # Bench run-tests quirk: get_system_settings returns a namespace
            # without .get, making flt(x, precision) silently 0. Stubbing to
            # None selects Frappe's legacy banker's rounding fallback.
            patch.object(frappe, "get_system_settings", return_value=None),
            patch.object(ce, "_insert_entry", side_effect=fake_insert),
            patch.object(ce, "resolve_frozen_attribution", side_effect=resolver_side_effect),
            patch.object(ce, "get_plan_version_config", side_effect=config_side_effect),
            patch.object(ce.frappe, "get_doc", side_effect=fake_get_doc),
            patch.object(ce, "_is_sales_person_group", return_value=False),
            patch.object(ce, "_company_currency", return_value="YER"),
            patch.object(ce, "_resolve_commission_currency", return_value=("YER", 1.0)),
            patch.object(ce, "_plan_target_value", return_value=0),
            patch.object(ce, "_plan_cumulative_metric", return_value=0),
            patch.object(ce, "_plan_quantity_target_uom", return_value=None),
            patch.object(ce, "_target_metric_current_delta", return_value=0.0),
        ]
        for p in patches:
            p.start()
        try:
            ce.process_delivery_note(doc)
        finally:
            for p in patches:
                p.stop()
        return inserts

    def test_mixed_plans_generate_per_item(self):
        configs = {"CPV-CP-A": _config("CP-A", rate=10.0), "CPV-CP-B": _config("CP-B", rate=20.0)}
        snaps = {"SI-1": _snapshot("CP-A"), "SI-2": _snapshot("CP-B")}

        def resolver(doctype, name, **kw):
            return {"status": "VALID", "plan": snaps[name]["plan"], "plan_version": snaps[name]["plan_version"], "snapshot": snaps[name], "message": ""}

        items = [_dn_item("DNR-1", "SI-1", "SIROW-1", amount=1000), _dn_item("DNR-2", "SI-2", "SIROW-2", amount=500)]
        inserts = self._run_dn(items, resolver, lambda v: configs[v])
        self.assertEqual(len(inserts), 2)
        amounts = {args[1].name: args[12] for args, _ in inserts}
        self.assertAlmostEqual(amounts["CP-A"], 100.0)
        self.assertAlmostEqual(amounts["CP-B"], 100.0)

    def test_on_payment_invoice_item_is_skipped(self):
        configs = {"CPV-CP-A": _config("CP-A", rate=10.0), "CPV-CP-B": _config("CP-B", earning_event="On Payment", rate=20.0)}
        snaps = {"SI-1": _snapshot("CP-A"), "SI-2": _snapshot("CP-B", earning_event="On Payment")}

        def resolver(doctype, name, **kw):
            return {"status": "VALID", "plan": snaps[name]["plan"], "plan_version": snaps[name]["plan_version"], "snapshot": snaps[name], "message": ""}

        items = [_dn_item("DNR-1", "SI-1", "SIROW-1", amount=1000), _dn_item("DNR-2", "SI-2", "SIROW-2", amount=500)]
        inserts = self._run_dn(items, resolver, lambda v: configs[v])
        self.assertEqual(len(inserts), 1)
        self.assertEqual(inserts[0][0][1].name, "CP-A")

    def test_fixed_per_invoice_earns_once_per_originating_invoice(self):
        # Two different invoices sharing one plan version and a Fixed Per
        # Invoice rule must EACH earn the fixed amount in the same DN.
        fixed_cfg = _config("CP-F", rate=0.0)
        fixed_cfg["rules"][0]["calculation_method"] = "Fixed Per Invoice"
        fixed_cfg["rules"][0]["fixed_amount"] = 70
        configs = {"CPV-CP-F": fixed_cfg}
        snaps = {"SI-1": _snapshot("CP-F"), "SI-2": _snapshot("CP-F")}

        def resolver(doctype, name, **kw):
            return {"status": "VALID", "plan": "CP-F", "plan_version": "CPV-CP-F", "snapshot": snaps[name], "message": ""}

        items = [_dn_item("DNR-1", "SI-1", "SIROW-1", amount=1000), _dn_item("DNR-2", "SI-2", "SIROW-2", amount=1000)]
        inserts = self._run_dn(items, resolver, lambda v: configs[v])
        self.assertEqual(len(inserts), 2)
        self.assertEqual({args[12] for args, _ in inserts}, {70.0})

    def test_unlinked_item_throws(self):
        items = [_dn_item("DNR-1", None, None, amount=1000)]
        with self.assertRaises(frappe.ValidationError):
            self._run_dn(items, lambda *a, **kw: {}, lambda v: None)

    def test_blocking_resolver_status_throws(self):
        def resolver(doctype, name, **kw):
            return {"status": "CORRUPT", "plan": "CP-A", "plan_version": "CPV-CP-A", "snapshot": _snapshot("CP-A"), "message": "hash mismatch"}

        items = [_dn_item("DNR-1", "SI-1", "SIROW-1", amount=1000)]
        with self.assertRaises(frappe.ValidationError):
            self._run_dn(items, resolver, lambda v: _config("CP-A"))

    def test_partner_contributor_uses_its_own_rate_in_legacy_dn_path(self):
        configs = {"CPV-CP-A": _config("CP-A", rate=10.0, beneficiary_type="Both")}
        snaps = {
            "SI-1": _snapshot(
                "CP-A",
                contributors=[
                    {"sales_person": None, "sales_partner": "PARTNER-1", "contributor_type": "Sales Partner", "allocated_percentage": 100, "pool_code": "EXTERNAL_PARTNER", "employee": None, "commission_rate": 5},
                ],
            )
        }

        def resolver(doctype, name, **kw):
            return {"status": "VALID", "plan": "CP-A", "plan_version": "CPV-CP-A", "snapshot": snaps[name], "message": ""}

        inserts = self._run_dn([_dn_item("DNR-1", "SI-1", "SIROW-1", amount=1000)], resolver, lambda v: configs[v])
        self.assertEqual(len(inserts), 1)
        # basis 1000 x partner 5% x 100%, not the rule's 10%.
        self.assertEqual(inserts[0][0][12], 50.0)

    def test_zero_commission_partner_contributor_does_not_crash(self):
        configs = {"CPV-CP-A": _config("CP-A", rate=10.0, beneficiary_type="Both")}
        snaps = {
            "SI-1": _snapshot(
                "CP-A",
                contributors=[
                    {"sales_person": None, "sales_partner": "PARTNER-1", "contributor_type": "Sales Partner", "allocated_percentage": 100, "pool_code": "EXTERNAL_PARTNER", "employee": None},
                ],
            )
        }

        def resolver(doctype, name, **kw):
            return {"status": "VALID", "plan": "CP-A", "plan_version": "CPV-CP-A", "snapshot": snaps[name], "message": ""}

        # Zero commission reaches the quantity-target flag; it must be defined.
        inserts = self._run_dn([_dn_item("DNR-1", "SI-1", "SIROW-1", amount=0)], resolver, lambda v: configs[v])
        self.assertEqual(inserts, [])

    def test_partner_plan_contributor_earns_in_legacy_dn_path(self):
        configs = {"CPV-CP-A": _config("CP-A", rate=10.0, beneficiary_type="Both")}
        snap = _snapshot(
            "CP-A",
            contributors=[
                {"sales_person": "SP-1", "sales_partner": None, "contributor_type": "Sales Person", "allocated_percentage": 60, "pool_code": "INTERNAL_SALES", "employee": None},
                {"sales_person": None, "sales_partner": "PARTNER-1", "contributor_type": "Sales Partner", "allocated_percentage": 40, "pool_code": "EXTERNAL_PARTNER", "employee": None},
            ],
        )
        # Same partner is also the invoice-level external partner: the
        # contributor entry must win and the external pass must not duplicate it.
        snap["invoice_partner"] = "PARTNER-1"
        snap["invoice_partner_rate"] = 5
        snaps = {"SI-1": snap}

        def resolver(doctype, name, **kw):
            return {"status": "VALID", "plan": "CP-A", "plan_version": "CPV-CP-A", "snapshot": snaps[name], "message": ""}

        inserts = self._run_dn([_dn_item("DNR-1", "SI-1", "SIROW-1", amount=1000)], resolver, lambda v: configs[v])
        self.assertEqual(
            [(a[4], a[5], a[12]) for a, _ in inserts],
            [("Sales Person", "SP-1", 60.0), ("Sales Partner", "PARTNER-1", 40.0)],
        )


class TestDeliveryNoteV7(unittest.TestCase):
    def _dn(self):
        return SimpleNamespace(
            doctype="Delivery Note", name="DN-1", company="C1",
            posting_date="2026-12-14", currency="YER", conversion_rate=1,
            items=[],
        )

    def _dn_item(self):
        return SimpleNamespace(
            name="DNR-1", against_sales_invoice="SI-1", si_detail="SIROW-1",
            item_code="01111", item_group="Products", qty=2, stock_qty=2,
            uom="Nos", stock_uom="Nos", rate=500, net_amount=1000,
            base_net_amount=1000, grant_commission=1,
        )

    def _snapshot(self):
        return {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {
                "SIROW-1": {
                    "item_code": "01111",
                    "resolution_status": "Resolved",
                    "components": [
                        {"attribution_id": "ID-DEL", "plan": "CP-A", "plan_version": "CPV-A", "plan_version_hash": "hA", "rule": "R-1", "stack_group": "BASE", "earning_event": "On Delivery", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-1", "allocated_percentage": 100, "pool_code": "INTERNAL_SALES"}]},
                        {"attribution_id": "ID-INV", "plan": "CP-A", "plan_version": "CPV-A", "plan_version_hash": "hA", "rule": "R-1", "stack_group": "BASE", "earning_event": "On Invoice Submit", "beneficiary_type": "Sales Person", "contributors": [{"sales_person": "SP-1", "allocated_percentage": 100, "pool_code": "INTERNAL_SALES"}]},
                    ],
                    "cost_snapshot": {"resolution_status": "Resolved", "amount_company": 100.0, "currency": "YER"},
                }
            },
        }

    def test_build_context_detects_v7_snapshot(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        snap = self._snapshot()
        fake_si = SimpleNamespace(doctype="Sales Invoice", name="SI-1")
        with patch.object(ce.frappe, "get_doc", return_value=fake_si), \
             patch.object(ce, "load_item_attribution_snapshot", return_value=snap), \
             patch.object(ce, "resolve_frozen_attribution") as legacy_resolver:
            ctx = ce._build_dn_item_context("SI-1", self._dn())
        self.assertIs(ctx.get("v7_snapshot"), snap)
        legacy_resolver.assert_not_called()

    def test_v7_dn_item_executes_only_on_delivery_components(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        dn = self._dn()
        dn_item = self._dn_item()
        ctx = {"si_name": "SI-1", "v7_snapshot": self._snapshot()}
        with patch.object(ce, "_execute_frozen_component") as execute, \
             patch.object(ce, "_match_rule") as legacy_match, \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_prorate_frozen_cost", side_effect=lambda c, *a: c):
            ce.process_delivery_note_item(dn, dn_item, "SI-1", ctx, None, _state={})
        execute.assert_called_once()
        args = execute.call_args.args
        self.assertEqual(args[2]["attribution_id"], "ID-DEL")
        self.assertEqual(args[5]["amount_company"], 100.0)
        legacy_match.assert_not_called()

    def test_v7_dn_item_prorates_frozen_cost_before_execution(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        snap = self._snapshot()
        snap["items"]["SIROW-1"]["cost_snapshot"] = {
            "resolution_status": "Resolved", "amount_company": 600.0, "currency": "YER",
        }
        ctx = {"si_name": "SI-1", "v7_snapshot": snap}
        prorated = {"resolution_status": "Resolved", "amount_company": 120.0, "currency": "YER"}
        with patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_prorate_frozen_cost", return_value=prorated) as prorate, \
             patch.object(ce, "_execute_frozen_component") as execute:
            ce.process_delivery_note_item(self._dn(), self._dn_item(), "SI-1", ctx, None, _state={})
        prorate.assert_called_once()
        self.assertEqual(prorate.call_args.args[0]["amount_company"], 600.0)
        self.assertEqual(execute.call_args.args[5], prorated)

    def test_v7_dn_item_no_match_row_does_nothing(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        snap = self._snapshot()
        snap["items"]["SIROW-1"]["resolution_status"] = "NO_MATCH"
        snap["items"]["SIROW-1"]["components"] = []
        ctx = {"si_name": "SI-1", "v7_snapshot": snap}
        with patch.object(ce, "_execute_frozen_component") as execute:
            ce.process_delivery_note_item(self._dn(), self._dn_item(), "SI-1", ctx, None, _state={})
        execute.assert_not_called()

    def test_v7_dn_item_missing_row_fails_closed(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        snap = self._snapshot()
        snap["items"] = {}
        ctx = {"si_name": "SI-1", "v7_snapshot": snap}
        with self.assertRaises(frappe.ValidationError):
            ce.process_delivery_note_item(self._dn(), self._dn_item(), "SI-1", ctx, None, _state={})


class TestDNReturnRouting(unittest.TestCase):
    def test_generate_routes_dn_return_to_dn_handler(self):
        doc = SimpleNamespace(
            doctype="Delivery Note", name="DN-R1", is_return=1, return_against="DN-1",
            items=[], company="C1", customer="CUST-1", posting_date="2026-12-14",
        )
        with patch.object(ce, "_source_enabled", return_value=True), \
             patch.object(ce, "handle_delivery_note_return") as dn_handler, \
             patch.object(ce, "handle_return_invoice") as si_handler:
            ce.generate_commission_entries(doc)
        dn_handler.assert_called_once()
        si_handler.assert_not_called()

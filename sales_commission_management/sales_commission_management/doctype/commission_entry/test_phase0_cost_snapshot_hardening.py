import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _load_invoice_attribution,
    _normalize_cost_snapshot,
    _resolve_cost_for_item,
    generate_commission_entries,
)


class TestPhase0CostSnapshotHardening(unittest.TestCase):
    def test_normalize_rejects_malformed_numeric_amount(self):
        snap = {"amount_company": "not-a-number", "currency": "USD", "resolution_status": "Resolved"}
        self.assertIsNone(_normalize_cost_snapshot(snap, expected_currency="USD"))

    def test_resolve_frozen_malformed_snapshot_fails_closed(self):
        item = SimpleNamespace(name="ROW-1", item_code="ITEM-1")
        doc = SimpleNamespace(name="SINV-1", posting_date="2026-01-01", company="C")
        res = _resolve_cost_for_item(
            item,
            doc,
            "USD",
            cost_snapshot={"amount_company": "not-a-number", "currency": "USD"},
            require_frozen=True,
            allow_live=False,
        )
        self.assertEqual(res["resolution_status"], "Error")
        self.assertEqual(res["reason_code"], "invalid_frozen_cost_snapshot")
        self.assertIsNone(res["amount_company"])

    def test_load_invoice_attribution_rejects_malformed_snapshot_when_required(self):
        doc = SimpleNamespace(doctype="Sales Invoice", name="SINV-1")
        raw = (
            '{"schema_version":5,"earning_event":"On Payment","contributor_source":"Sales Team",'
            '"contributors":[],"invoice_partner":null,"invoice_partner_rate":0,'
            '"cost_snapshots":{"ROW-1":{"amount_company":"not-a-number","currency":"USD"}}}'
        )

        def _has_column(dt, col):
            return col == "commission_attribution_snapshot"

        def _get_value(dt, name, field):
            return raw

        with patch.object(frappe.db, "has_column", side_effect=_has_column), patch.object(
            frappe.db, "get_value", side_effect=_get_value
        ):
            with self.assertRaises(Exception):
                _load_invoice_attribution(doc, required=True)

    def test_external_partner_pass_reuses_row_cost_cache(self):
        # Minimal smoke test via patching internals; proves no second resolver call for same row.
        doc = SimpleNamespace(
            doctype="Sales Invoice",
            name="SINV-1",
            company="C",
            currency="USD",
            conversion_rate=1,
            posting_date="2026-01-01",
            sales_team=[],
            sales_partner="P1",
            commission_rate=10,
            amount_eligible_for_commission=100,
            is_return=0,
            items=[SimpleNamespace(name="ROW-1", item_code="ITEM-1", item_group="G", qty=1, net_amount=100, amount=100, base_net_amount=100, grant_commission=1)],
        )
        plan = SimpleNamespace(
            name="PLAN-1",
            company="C",
            enabled=1,
            currency="USD",
            basis="Gross Profit",
            calculation_basis="Gross Profit",
            commission_rate=5,
            rate_percentage=5,
            target_metric="Gross Profit",
            frequency="Monthly",
            beneficiary_type="Both",
            rules=[],
            targets=[],
            contributors=[],
        )
        rule = SimpleNamespace(
            name="RULE-1",
            basis="Gross Profit",
            calculation_basis="Gross Profit",
            calculation_method="Percentage",
            rate_percentage=5,
            fixed_amount=0,
            exclude_if_grant_commission_zero=1,
            include_free_items=0,
        )

        calls = []

        def _fake_resolve(item, d, cc, cost_snapshot=None, require_frozen=False, allow_live=True):
            calls.append(getattr(item, "name", None))
            return {
                "amount_company": 40.0,
                "currency": "USD",
                "source": "test",
                "resolution_status": "Resolved",
                "reason_code": None,
                "posting_date": "2026-01-01",
                "inputs": {},
            }

        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_plan",
            return_value=plan,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._match_rule",
            return_value=rule,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_cost_for_item",
            side_effect=_fake_resolve,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._load_invoice_attribution",
            return_value={"cost_snapshots": {}, "contributors": [], "invoice_partner": "P1", "invoice_partner_rate": 10, "invoice_partner_rate_source": "Sales Invoice", "contributor_source": "Sales Team", "earning_event": "On Submit"},
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._insert_entry",
            return_value=None,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_cached_value",
            return_value="USD",
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.exists",
            return_value=False,
        ):
            generate_commission_entries(doc, on_payment_generation=False)

        self.assertEqual(calls, ["ROW-1"], "Expected exactly one cost resolution for the invoice row")


class TestPlanCumulativeMetricDedup(unittest.TestCase):
    def test_canonical_event_does_not_include_pool_code(self):
        # Static guard: target performance dedup key must not include pool_code.
        import inspect
        from sales_commission_management.sales_commission_management import target_performance

        src = inspect.getsource(target_performance)
        self.assertNotIn('e.get("pool_code"),\n        )\n        dedup_key', src)

class TestInternalSalesPersonCostResultPropagation(unittest.TestCase):
    def test_internal_sales_person_insert_entry_receives_cost_result(self):
        """Phase 0 regression: internal Sales Person entry must carry the same
        resolved cost_result/cost_snapshot as other beneficiaries for the row."""
        doc = SimpleNamespace(
            doctype="Sales Invoice",
            name="SINV-1",
            company="C",
            currency="USD",
            conversion_rate=1,
            posting_date="2026-01-01",
            sales_team=[SimpleNamespace(sales_person="SP-1", allocated_percentage=100, incentives=0, employee=None)],
            sales_partner=None,
            commission_rate=0,
            amount_eligible_for_commission=100,
            is_return=0,
            items=[
                SimpleNamespace(
                    name="ROW-1",
                    item_code="ITEM-1",
                    item_group="G",
                    qty=1,
                    stock_qty=1,
                    net_amount=100,
                    amount=100,
                    base_net_amount=100,
                    grant_commission=1,
                    conversion_factor=1,
                )
            ],
        )
        plan = SimpleNamespace(
            name="PLAN-1",
            company="C",
            enabled=1,
            currency="USD",
            basis="Gross Profit",
            calculation_basis="Gross Profit",
            commission_rate=5,
            rate_percentage=5,
            target_metric="Gross Profit",
            frequency="Monthly",
            beneficiary_type="Sales Person",
            rules=[],
            targets=[],
            contributors=[],
        )
        rule = SimpleNamespace(
            name="RULE-1",
            basis="Gross Profit",
            calculation_basis="Gross Profit",
            calculation_method="Percentage",
            rate_percentage=5,
            fixed_amount=0,
            exclude_if_grant_commission_zero=1,
            include_free_items=0,
        )

        expected_cost = {
            "amount_company": 40.0,
            "currency": "USD",
            "source": "test",
            "resolution_status": "Resolved",
            "reason_code": None,
            "posting_date": "2026-01-01",
            "inputs": {},
        }

        def _fake_resolve(item, d, cc, cost_snapshot=None, require_frozen=False, allow_live=True):
            return dict(expected_cost)

        captured = []

        def _fake_insert_entry(*args, **kwargs):
            captured.append(kwargs)

        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_plan",
            return_value=plan,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._match_rule",
            return_value=rule,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_cost_for_item",
            side_effect=_fake_resolve,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._load_invoice_attribution",
            return_value={"cost_snapshots": {}, "contributors": [{"sales_person": "SP-1", "allocated_percentage": 100, "employee": None}], "invoice_partner": None, "invoice_partner_rate": 0, "invoice_partner_rate_source": None, "contributor_source": "Sales Team", "earning_event": "On Submit"},
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._insert_entry",
            side_effect=_fake_insert_entry,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_cached_value",
            return_value=None,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.exists",
            return_value=False,
        ):
            generate_commission_entries(doc, on_payment_generation=False)

        self.assertTrue(captured, "expected at least one _insert_entry call")
        for kw in captured:
            self.assertIn("cost_result", kw)
            self.assertIsNotNone(kw.get("cost_result"), "cost_result must be propagated")
            self.assertEqual(kw["cost_result"].get("resolution_status"), "Resolved")
            self.assertEqual(kw["cost_result"].get("amount_company"), 40.0)
            self.assertTrue(kw.get("cost_snapshot") is None or isinstance(kw.get("cost_snapshot"), dict))

    def test_sales_person_insert_entry_call_includes_cost_result_source_guard(self):
        # Static guard for Phase 0 bug: internal Sales Person _insert_entry must pass cost_result.
        # Read the module file directly: inspect.getsource slices by the imported
        # code object's line numbers and mis-slices when the file has changed.
        import inspect
        from sales_commission_management.sales_commission_management.doctype.commission_entry import commission_entry

        with open(inspect.getsourcefile(commission_entry), encoding="utf-8") as handle:
            src = handle.read()
        # The Sales Person insert call should include cost_result=_cost_result.
        self.assertIn("employee_override_present=isinstance(rep, dict) and \"employee\" in rep,\n                cost_snapshot=_row_cost_snapshot,\n                cost_result=_cost_result,", src)


class TestDnBundlePackedItemLookup(unittest.TestCase):
    def test_dn_packed_item_lookup_uses_qty_warehouse_and_serial_batch_bundle(self):
        from sales_commission_management.sales_commission_management.target_performance import (
            resolve_posted_cost_result,
        )

        item = SimpleNamespace(
            name="SI-ROW-1",
            item_code="BUNDLE-ITEM",
            qty=2,
            stock_qty=2,
            dn_detail="DN-ROW-1",
            delivery_note="DN-1",
            parent="SINV-1",
            warehouse="WH-MAIN",
            is_product_bundle=1,
        )
        doc = SimpleNamespace(doctype="Sales Invoice", name="SINV-1", packed_items=[])

        get_all_calls = []
        captured_comp = {}

        def _fake_get_all(doctype, filters=None, fields=None, **kwargs):
            call = {
                "doctype": doctype,
                "filters": dict(filters or {}),
                "fields": list(fields or []),
            }
            get_all_calls.append(call)
            # SI Packed Item lookup (new fail-closed fallback) returns empty;
            # DN Packed Item lookup returns the delivered component row.
            if doctype == "Packed Item" and (filters or {}).get("parenttype") == "Sales Invoice":
                return []
            if doctype == "Packed Item" and (filters or {}).get("parenttype") == "Delivery Note":
                return [
                    {
                        "name": "PI-1",
                        "item_code": "COMP-1",
                        "warehouse": "WH-COMP",
                        "qty": 3,
                        "rate": 10,
                        "parent_detail_docname": "DN-ROW-1",
                        "serial_and_batch_bundle": "SBB-1",
                    }
                ]
            return []

        def _fake_get_value(doctype, name, fieldname=None, as_dict=False):
            if doctype == "Delivery Note Item" and name == "DN-ROW-1" and fieldname == "stock_qty":
                return 2
            if doctype == "Delivery Note Item" and name == "DN-ROW-1" and fieldname == "parent":
                return "DN-1"
            return None

        def _fake_get_cached_value(doctype, name, fieldname=None):
            if doctype == "Item" and fieldname == "is_stock_item":
                return 1
            return None

        def _fake_resolve_outgoing_sle_cost(**kwargs):
            captured_comp.update(kwargs)
            return {
                "resolution_status": "Resolved",
                "amount_company": 30.0,
                "source": "sle",
                "reason_code": None,
                "inputs": {},
            }

        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=_fake_get_all), \
             patch("sales_commission_management.sales_commission_management.cost_evidence.frappe.get_all", side_effect=_fake_get_all), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value", side_effect=_fake_get_value), \
             patch("sales_commission_management.sales_commission_management.cost_evidence.frappe.db.get_value", side_effect=_fake_get_value), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", side_effect=_fake_get_cached_value), \
             patch("sales_commission_management.sales_commission_management.cost_evidence.frappe.get_cached_value", side_effect=_fake_get_cached_value), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=True), \
             patch("sales_commission_management.sales_commission_management.cost_evidence.frappe.db.exists", return_value=True), \
             patch("sales_commission_management.sales_commission_management.target_performance._resolve_outgoing_sle_cost", side_effect=_fake_resolve_outgoing_sle_cost), \
             patch("sales_commission_management.sales_commission_management.cost_evidence._resolve_outgoing_sle_cost", side_effect=_fake_resolve_outgoing_sle_cost), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.log_error", return_value=None):
            res = resolve_posted_cost_result(item, "COMPANY", "USD", doc=doc)

        # First call: SI Packed Item lookup (empty). Second: DN Packed Item lookup (used).
        self.assertGreaterEqual(len(get_all_calls), 2)
        si_lookup = get_all_calls[0]
        dn_lookup = get_all_calls[1]
        self.assertEqual(si_lookup["doctype"], "Packed Item")
        self.assertEqual(si_lookup["filters"].get("parenttype"), "Sales Invoice")
        self.assertEqual(si_lookup["filters"].get("parent_detail_docname"), "SI-ROW-1")
        self.assertEqual(dn_lookup["doctype"], "Packed Item")
        self.assertEqual(dn_lookup["filters"].get("parenttype"), "Delivery Note")
        self.assertEqual(dn_lookup["filters"].get("docstatus"), 1)
        self.assertNotIn("total_qty", dn_lookup.get("fields", []))
        self.assertIn("qty", dn_lookup.get("fields", []))

        self.assertEqual(res.get("resolution_status"), "Resolved")
        # billed_share = stock_qty(2) / delivered_qty(2) = 1; comp qty = 3 * 1 = 3; cost = 30
        self.assertEqual(res.get("amount_company"), 30.0)
        comp_row = captured_comp.get("row")
        self.assertIsNotNone(comp_row)
        self.assertEqual(comp_row.get("warehouse"), "WH-COMP")
        self.assertEqual(comp_row.get("qty"), 3.0)
        self.assertEqual(comp_row.get("stock_qty"), 3.0)
        self.assertEqual(comp_row.get("serial_and_batch_bundle"), "SBB-1")

    def test_dn_packed_item_lookup_error_fails_closed(self):
        from sales_commission_management.sales_commission_management.target_performance import (
            resolve_posted_cost_result,
        )

        item = SimpleNamespace(
            name="SI-ROW-1",
            item_code="BUNDLE-ITEM",
            qty=2,
            stock_qty=2,
            dn_detail="DN-ROW-1",
            delivery_note="DN-1",
            parent="SINV-1",
            warehouse="WH-MAIN",
            is_product_bundle=1,
        )
        doc = SimpleNamespace(doctype="Sales Invoice", name="SINV-1", packed_items=[])

        captured_calls = []

        def _fake_get_all(doctype, *args, **kwargs):
            filters = kwargs.get("filters", {})
            captured_calls.append({"doctype": doctype, "filters": dict(filters)})
            # SI packed-item lookup (by SI parent row identity) returns empty so
            # resolver proceeds to DN-delivered bundle packed-item lookup.
            if doctype == "Packed Item" and filters.get("parenttype") == "Sales Invoice":
                return []
            # DN packed-item lookup fails (e.g. DB error) -> must fail closed.
            if doctype == "Packed Item" and filters.get("parenttype") == "Delivery Note":
                raise Exception("db down")
            # Frappe log_error() may trigger internal meta/permission lookups; ignore.
            return []

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
            side_effect=_fake_get_all,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value",
            return_value=1,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.db.exists",
            return_value=True,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._historical_valuation_cost"
        ) as _hist, patch(
            "sales_commission_management.sales_commission_management.target_performance._resolve_outgoing_sle_cost"
        ) as _sle:
            res = resolve_posted_cost_result(item, "C", "USD", doc=doc)

        self.assertEqual(res.get("resolution_status"), "Error")
        self.assertEqual(res.get("source"), "bundle")
        self.assertEqual(res.get("reason_code"), "bundle_dn_packed_items_error")
        packed_calls = [c for c in captured_calls if c["doctype"] == "Packed Item"]
        self.assertEqual(len(packed_calls), 2)
        self.assertEqual(packed_calls[0]["filters"].get("parenttype"), "Sales Invoice")
        self.assertEqual(packed_calls[1]["filters"].get("parenttype"), "Delivery Note")
        self.assertEqual(packed_calls[1]["filters"].get("parent"), "DN-1")
        _hist.assert_not_called()
        _sle.assert_not_called()


class TestBundleComponentIdentity(unittest.TestCase):
    def test_missing_component_identity_fails_closed_no_recursion(self):
        from sales_commission_management.sales_commission_management.target_performance import (
            resolve_posted_cost_result,
        )

        item = SimpleNamespace(
            name="SI-ROW-1",
            item_code="BUNDLE-ITEM",
            qty=1,
            stock_qty=1,
            parent="SINV-1",
            warehouse="WH-MAIN",
            is_product_bundle=1,
        )
        # Missing packed-item row name (identity) must fail closed; must not fallback to parent row.
        doc = SimpleNamespace(
            doctype="Sales Invoice",
            name="SINV-1",
            packed_items=[{"parent_detail_docname": "SI-ROW-1", "item_code": "COMP-1", "qty": 1, "warehouse": "WH-COMP"}],
        )

        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=1), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=True):
            res = resolve_posted_cost_result(item, "C", "USD", doc=doc)

        self.assertEqual(res.get("resolution_status"), "Unresolved")
        self.assertEqual(res.get("reason_code"), "bundle_component_missing_identity")

    def test_direct_si_component_uses_packed_item_row_identity(self):
        import sales_commission_management.sales_commission_management.target_performance as tp

        item = SimpleNamespace(
            name="SI-ROW-1",
            item_code="BUNDLE-ITEM",
            qty=1,
            stock_qty=1,
            parent="SINV-1",
            warehouse="WH-MAIN",
            update_stock=1,
            source_doctype="Sales Invoice",
            is_product_bundle=1,
        )
        doc = SimpleNamespace(
            doctype="Sales Invoice",
            name="SINV-1",
            packed_items=[{"name": "PI-ROW-1", "parent_detail_docname": "SI-ROW-1", "item_code": "COMP-1", "qty": 2, "warehouse": "WH-COMP"}],
        )

        seen = {}
        real = tp.resolve_posted_cost_result

        def _spy(comp, company, company_currency, doc=None, _skip_bundle_expansion=False):
            # Capture the synthetic component call, then return resolved without touching DB.
            if _skip_bundle_expansion:
                seen["name"] = comp.get("name")
                seen["skip"] = _skip_bundle_expansion
                seen["parent"] = comp.get("parent") or comp.get("_parent")
                return {"resolution_status": "Resolved", "amount_company": 5.0, "source": "test", "reason_code": None, "inputs": {}}
            return real(comp, company, company_currency, doc=doc, _skip_bundle_expansion=_skip_bundle_expansion)

        with patch("sales_commission_management.sales_commission_management.cost_evidence.resolve_posted_cost_result", side_effect=_spy), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=1), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=True):
            res = tp.resolve_posted_cost_result(item, "C", "USD", doc=doc)

        self.assertEqual(res.get("resolution_status"), "Resolved")
        self.assertEqual(seen.get("name"), "PI-ROW-1")
        self.assertTrue(seen.get("skip"))
        self.assertEqual(seen.get("parent"), "SINV-1")

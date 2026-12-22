"""Regression tests for Performance Measurement correctness fixes."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_performance import performance_measurement as pm


class _Target:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

    def get(self, key, default=None):
        return self.__dict__.get(key, default)


class TestGrossProfitCutoff(unittest.TestCase):
    def test_same_day_cutoff_uses_posting_time(self):
        target = SimpleNamespace(
            period_from="2026-12-01",
            period_to="2026-12-31",
            company="ACME",
            item_code=None,
            item_group=None,
            customer_group=None,
        )
        captured = {}

        def fake_sql(sql, params, as_dict=False):
            captured["sql"] = sql
            captured["params"] = params
            return []

        with patch.object(pm.frappe.db, "sql", side_effect=fake_sql):
            pm._invoice_rows_for_scope(target, as_of_cutoff="2026-12-22 01:58:04")

        self.assertIn("IFNULL(si.posting_time, '00:00:00') <=", captured["sql"])
        # cutoff date, cutoff date, cutoff time
        self.assertEqual(captured["params"][2].isoformat(), "2026-12-22")
        self.assertEqual(captured["params"][3].isoformat(), "2026-12-22")
        self.assertTrue(str(captured["params"][4]).startswith("01:58:04"))

    def test_date_only_cutoff_preserves_end_of_day(self):
        target = SimpleNamespace(
            period_from="2026-12-01",
            period_to="2026-12-31",
            company=None,
            item_code=None,
            item_group=None,
            customer_group=None,
        )
        captured = {}

        def fake_sql(sql, params, as_dict=False):
            captured["sql"] = sql
            captured["params"] = params
            return []

        with patch.object(pm.frappe.db, "sql", side_effect=fake_sql):
            pm._invoice_rows_for_scope(target, as_of_cutoff="2026-12-22")

        self.assertTrue(str(captured["params"][4]).startswith("23:59:59"))


class TestGrossProfitFacts(unittest.TestCase):
    def _target(self, **overrides):
        data = dict(
            name="PT-1",
            owner_type="Sales Person",
            target_owner="SP-1",
            measurement_basis="Gross Profit",
            company="ACME",
            currency="YER",
            region=None,
            channel=None,
        )
        data.update(overrides)
        return _Target(**data)

    def _row(self):
        return frappe._dict({
            "source_document": "SINV-1",
            "source_row": "SINV-1-ROW-1",
            "posting_date": "2026-12-01",
            "posting_time": "10:00:00",
            "company": "ACME",
            "customer": "CUST-1",
            "customer_group": None,
            "currency": "YER",
            "conversion_rate": 1,
            "update_stock": 0,
            "set_warehouse": "Stores - A",
            "item_code": "ITEM-1",
            "item_group": "All Item Groups",
            "qty": 10,
            "stock_qty": 10,
            "uom": "Nos",
            "stock_uom": "Nos",
            "base_net_amount": 1000,
            "net_amount": 1000,
            "income_account": None,
            "cost_center": None,
            "warehouse": "Stores - A",
            "delivered_by_supplier": 0,
            "dn_detail": None,
            "delivery_note": None,
            "so_detail": None,
            "sales_order": None,
        })

    def test_allocation_percentage_scales_gross_profit(self):
        target = self._target()
        rows = [self._row()]

        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 25}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}):
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(coverage, "Covered")
        self.assertEqual(len(facts), 1)
        self.assertAlmostEqual(facts[0]["amount"], (1000 - 200) * 0.25)
        self.assertAlmostEqual(facts[0]["quantity"], 10 * 0.25)
        self.assertTrue(any(d["reason_code"] == "coverage_limited_sales_invoice_only" for d in diagnostics))

    def test_currency_mismatch_fails_closed_when_rate_unavailable(self):
        target = self._target(currency="USD")
        rows = [self._row()]
        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 100}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}):
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31")

        self.assertEqual(facts, [])
        self.assertEqual(coverage, "Covered")
        self.assertTrue(any(d["reason_code"] == "currency_conversion_not_supported" for d in diagnostics))

    def test_unresolved_cost_marks_incomplete_diagnostic(self):
        target = self._target()
        rows = [self._row()]
        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 100}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Unresolved", "reason_code": "no_sle"}):
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(facts, [])
        self.assertEqual(coverage, "Covered")
        self.assertTrue(any(d["reason_code"] == "no_sle" and d["resolution_status"] == "Unresolved" for d in diagnostics))

    def test_uses_company_currency_for_cost_resolver(self):
        target = self._target(currency="YER")
        rows = [self._row()]
        seen = {}

        def fake_resolve(item_obj, company, company_currency, doc=None):
            seen["company_currency"] = company_currency
            return {"resolution_status": "Resolved", "amount_company": 100}

        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 100}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", side_effect=fake_resolve):
            pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(seen["company_currency"], "YER")


class TestRebuildEndpointSecurity(unittest.TestCase):
    def test_rebuild_requires_manager_role_and_target(self):
        with patch.object(pm.frappe, "only_for") as only_for, \
             patch.object(pm, "_rebuild_performance_achievement", return_value={"ok": True}) as rebuild:
            res = pm.rebuild_performance_achievement("PT-1", as_of_cutoff="2026-12-22 01:58:04")

        only_for.assert_called_once_with(("System Manager", "Sales Performance Manager"))
        rebuild.assert_called_once_with("PT-1", as_of_cutoff="2026-12-22 01:58:04")
        self.assertEqual(res, {"ok": True})

    def test_rebuild_rejects_missing_target(self):
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe, "throw", side_effect=Exception("target_name is required.")) as throw:
            with self.assertRaises(Exception):
                pm.rebuild_performance_achievement(None)
        throw.assert_called_once()

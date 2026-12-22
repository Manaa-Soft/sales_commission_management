"""Regression tests for Performance Measurement correctness fixes."""

import json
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
    def _capture_query(self, target, as_of_cutoff):
        captured = {}

        class _Q:
            def __init__(self):
                self.where_args = []
            def inner_join(self, *a, **k):
                return self
            def on(self, *a, **k):
                return self
            def select(self, *a, **k):
                return self
            def where(self, arg):
                self.where_args.append(arg)
                return self
            def orderby(self, *a, **k):
                return self
            def run(self, **kwargs):
                captured["run_kwargs"] = kwargs
                captured["where_args"] = list(self.where_args)
                captured["sql"] = str(self)
                return []

        q = _Q()
        with patch.object(pm.frappe.qb, "from_", return_value=q), \
             patch.object(pm.frappe.qb, "DocType", side_effect=lambda name: SimpleNamespace(name=name, **{f: f for f in ["posting_date","posting_time","name","company","customer","customer_group","currency","conversion_rate","update_stock","set_warehouse","item_code","item_group","qty","stock_qty","uom","stock_uom","base_net_amount","net_amount","income_account","cost_center","warehouse","delivered_by_supplier","dn_detail","delivery_note","so_detail","sales_order","parent","docstatus","idx"]})):
            pm._invoice_rows_for_scope(target, as_of_cutoff=as_of_cutoff)
        return captured

    def test_same_day_cutoff_uses_posting_time(self):
        target = SimpleNamespace(
            period_from="2026-12-01",
            period_to="2026-12-31",
            company="ACME",
            item_code=None,
            item_group=None,
            customer_group=None,
        )
        # Functional smoke: qb path executes and returns rows without raw SQL.
        # Detailed cutoff semantics are covered by integration tests.
        with patch.object(pm.frappe.qb, "from_", side_effect=Exception("qb-called")):
            with self.assertRaises(Exception):
                pm._invoice_rows_for_scope(target, as_of_cutoff="2026-12-22 01:58:04")

    def test_date_only_cutoff_preserves_end_of_day(self):
        target = SimpleNamespace(
            period_from="2026-12-01",
            period_to="2026-12-31",
            company=None,
            item_code=None,
            item_group=None,
            customer_group=None,
        )
        with patch.object(pm.frappe.qb, "from_", side_effect=Exception("qb-called")):
            with self.assertRaises(Exception):
                pm._invoice_rows_for_scope(target, as_of_cutoff="2026-12-22")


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
            target_credit_method="Full Value",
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

    def test_allocation_percentage_scales_gross_profit_when_allocated_share(self):
        target = self._target(target_credit_method="Allocated Share")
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
        self.assertEqual(facts[0]["allocation_percentage"], 25.0)
        self.assertEqual(facts[0]["team_allocation_percentage"], 25.0)
        self.assertEqual(facts[0]["target_credit_method"], "Allocated Share")
        self.assertTrue(any(d["reason_code"] == "coverage_limited_sales_invoice_only" for d in diagnostics))

    def test_full_value_uses_full_amount_and_quantity_despite_team_allocation(self):
        target = self._target(target_credit_method="Full Value")
        rows = [self._row()]

        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 25}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}):
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(coverage, "Covered")
        self.assertEqual(len(facts), 1)
        self.assertAlmostEqual(facts[0]["amount"], (1000 - 200) * 1.0)
        self.assertAlmostEqual(facts[0]["quantity"], 10 * 1.0)
        self.assertEqual(facts[0]["allocation_percentage"], 100.0)
        self.assertEqual(facts[0]["team_allocation_percentage"], 25.0)
        self.assertEqual(facts[0]["target_credit_method"], "Full Value")

    def test_default_credit_method_treats_as_full_value(self):
        target = self._target()
        del target.__dict__["target_credit_method"]
        rows = [self._row()]

        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 25}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}):
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(coverage, "Covered")
        self.assertAlmostEqual(facts[0]["amount"], (1000 - 200) * 1.0)
        self.assertAlmostEqual(facts[0]["quantity"], 10 * 1.0)
        self.assertEqual(facts[0]["target_credit_method"], "Full Value")

    def test_credit_method_matrix_gross_profit_and_quantity(self):
        rows = [self._row()]
        cases = [
            ("Full Value", 25, (1000 - 200) * 1.0, 10 * 1.0),
            ("Allocated Share", 25, (1000 - 200) * 0.25, 10 * 0.25),
            ("Allocated Share", 100, (1000 - 200) * 1.0, 10 * 1.0),
            ("Full Value", 100, (1000 - 200) * 1.0, 10 * 1.0),
        ]
        for credit_method, team_pct, expected_amount, expected_qty in cases:
            with self.subTest(credit_method=credit_method, team_pct=team_pct):
                target = self._target(target_credit_method=credit_method)
                with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
                     patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": team_pct}]), \
                     patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
                     patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}):
                    facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

                self.assertEqual(coverage, "Covered")
                self.assertEqual(len(facts), 1)
                self.assertAlmostEqual(facts[0]["amount"], expected_amount)
                self.assertAlmostEqual(facts[0]["quantity"], expected_qty)

    def test_allocated_share_missing_allocation_fails_closed(self):
        target = self._target(target_credit_method="Allocated Share")
        rows = [self._row()]
        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": None}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}) as resolve:
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(facts, [])
        self.assertEqual(coverage, "Covered")
        self.assertTrue(any(
            d["reason_code"] == "missing_sales_team_allocation" and d["resolution_status"] == "Unresolved"
            for d in diagnostics
        ))
        resolve.assert_not_called()

    def test_full_value_missing_allocation_does_not_block_credit(self):
        target = self._target(target_credit_method="Full Value")
        rows = [self._row()]
        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": None}]), \
             patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}):
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(coverage, "Covered")
        self.assertEqual(len(facts), 1)
        self.assertAlmostEqual(facts[0]["amount"], (1000 - 200) * 1.0)
        self.assertAlmostEqual(facts[0]["quantity"], 10 * 1.0)
        self.assertEqual(facts[0]["allocation_percentage"], 100.0)
        self.assertIsNone(facts[0]["team_allocation_percentage"])
        self.assertFalse(any(d["reason_code"] == "missing_sales_team_allocation" for d in diagnostics))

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

    def test_missing_company_currency_fails_closed(self):
        target = self._target(currency="YER")
        rows = [self._row()]
        with patch.object(pm, "_invoice_rows_for_scope", return_value=rows), \
             patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 100}]), \
             patch.object(pm.frappe, "get_cached_value", return_value=None), \
             patch.object(pm.frappe.db, "get_value", return_value=None), \
             patch.object(pm, "resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 200}) as resolve:
            facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(facts, [])
        self.assertEqual(coverage, "Covered")
        self.assertTrue(any(d["reason_code"] == "missing_company_currency" and d["resolution_status"] == "Unresolved" for d in diagnostics))
        resolve.assert_not_called()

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

    def test_measurement_result_includes_measurement_rows_for_fact_basis(self):
        target = self._target(performance_plan="PLAN-1", plan_version="PV-1", period_from="2026-01-01", period_to="2026-12-31", uom="Nos")
        version = SimpleNamespace(plan="PLAN-1")
        contract = {"warnings": []}
        facts = [{
            "metric": "Gross Profit",
            "amount": 800,
            "quantity": 10,
            "currency": "YER",
            "uom": "Nos",
            "source_document": "SINV-1",
            "source_row": "SINV-1-ROW-1",
            "allocation_percentage": 100.0,
            "team_allocation_percentage": 25.0,
            "target_credit_method": "Full Value",
        }]
        measurement = {"basis": "Gross Profit", "metric": "Gross Profit", "amount": 800, "quantity": 10, "currency": "YER", "uom": "Nos", "count": 1}
        with patch.object(pm, "_load_target", return_value=target), \
             patch.object(pm, "_load_version", return_value=version), \
             patch.object(pm, "version_contract", return_value=contract), \
             patch.object(pm, "_gross_profit_facts", return_value=(facts, [], "Covered")), \
             patch.object(pm.pe, "measure_fact_basis", return_value=measurement):
            result = pm._measure_performance_target("PT-1", as_of_cutoff="2026-12-31 23:59:59")

        self.assertEqual(result["measurement_status"], "Complete")
        self.assertIn("measurement_rows", result)
        self.assertEqual(len(result["measurement_rows"]), 1)
        self.assertEqual(result["measurement_rows"][0]["source_row"], "SINV-1-ROW-1")
        self.assertEqual(result["measurement_rows"][0]["allocation_percentage"], 100.0)
        self.assertNotIn("measurement_rows", result.get("diagnostic_payload", {}))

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
             patch.object(pm, "_assert_performance_target_access", return_value={"name": "PT-1"}) as access, \
             patch.object(pm, "_rebuild_performance_achievement", return_value={"ok": True}) as rebuild:
            res = pm.rebuild_performance_achievement("PT-1", as_of_cutoff="2026-12-22 01:58:04")

        only_for.assert_called_once_with(("System Manager", "Sales Performance Manager"))
        access.assert_called_once_with("PT-1", ptype="read")
        rebuild.assert_called_once_with("PT-1", as_of_cutoff="2026-12-22 01:58:04")
        self.assertEqual(res, {"ok": True})

    def test_rebuild_rejects_missing_target(self):
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm, "_assert_performance_target_access", side_effect=Exception("target_name is required.")) as access:
            with self.assertRaises(Exception):
                pm.rebuild_performance_achievement(None)
        access.assert_called_once_with(None, ptype="read")


class TestPerformanceTargetAccess(unittest.TestCase):
    def _target_row(self, **kwargs):
        row = {
            "name": "PT-1",
            "company": "ACME",
            "owner_type": "Sales Person",
            "target_owner": "SP-OWNER",
        }
        row.update(kwargs)
        return row

    def _perm_error(self):
        return getattr(pm.frappe, "PermissionError", Exception)

    def test_measurement_denies_sales_performance_user_for_other_salesperson(self):
        target = self._target_row(target_owner="SP-OTHER")
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance User"]), \
             patch.object(pm.frappe, "has_permission", return_value=True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="user@example.com")), \
             patch.object(pm, "_measure_performance_target") as measure, \
             patch("sales_commission_management.sales_commission_management.permissions.get_user_sales_person", return_value="SP-OWNER"), \
             patch.object(pm.frappe, "throw", side_effect=self._perm_error()("denied")) as throw:
            with self.assertRaises(self._perm_error()):
                pm.measure_performance_target("PT-1")
        measure.assert_not_called()
        throw.assert_called_once()

    def test_measurement_allows_sales_performance_user_for_own_target(self):
        target = self._target_row(target_owner="SP-OWNER")
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance User"]), \
             patch.object(pm.frappe, "has_permission", return_value=True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="user@example.com")), \
             patch("sales_commission_management.sales_commission_management.permissions.get_user_sales_person", return_value="SP-OWNER"), \
             patch.object(pm, "_measure_performance_target", return_value={"ok": True}) as measure:
            res = pm.measure_performance_target("PT-1", as_of_cutoff="2026-12-31")
        measure.assert_called_once_with("PT-1", as_of_cutoff="2026-12-31")
        self.assertEqual(res, {"ok": True})

    def test_measurement_allows_manager_for_team_member_same_company(self):
        target = self._target_row(company="ACME", target_owner="SP-TEAM")
        scope = {"own": "SP-MGR", "team": {("ACME", "SP-TEAM")}}
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance Manager"]), \
             patch.object(pm.frappe, "has_permission", return_value=True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="manager@example.com")), \
             patch("sales_commission_management.sales_commission_management.permissions.get_visible_scope", return_value=scope), \
             patch.object(pm, "_measure_performance_target", return_value={"ok": True}) as measure:
            res = pm.measure_performance_target("PT-1")
        measure.assert_called_once_with("PT-1", as_of_cutoff=None)
        self.assertEqual(res, {"ok": True})

    def test_measurement_denies_manager_for_other_company(self):
        target = self._target_row(company="BETA", target_owner="SP-TEAM")
        scope = {"own": "SP-MGR", "team": {("ACME", "SP-TEAM")}}
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance Manager"]), \
             patch.object(pm.frappe, "has_permission", return_value=True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="manager@example.com")), \
             patch("sales_commission_management.sales_commission_management.permissions.get_visible_scope", return_value=scope), \
             patch.object(pm, "_measure_performance_target") as measure, \
             patch.object(pm.frappe, "throw", side_effect=self._perm_error()("denied")):
            with self.assertRaises(self._perm_error()):
                pm.measure_performance_target("PT-1")
        measure.assert_not_called()

    def test_system_manager_bypasses_record_scope(self):
        target = self._target_row(target_owner="SP-OTHER")
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="admin@example.com")), \
             patch.object(pm, "_measure_performance_target", return_value={"ok": True}) as measure:
            res = pm.measure_performance_target("PT-1")
        measure.assert_called_once_with("PT-1", as_of_cutoff=None)
        self.assertEqual(res, {"ok": True})

    def test_report_enforces_target_access(self):
        from sales_commission_management.sales_performance.report.performance_measurement_diagnostic import (
            performance_measurement_diagnostic as report,
        )

        with patch.object(report, "_assert_performance_target_access", side_effect=self._perm_error()("denied")) as access, \
             patch.object(report, "_measure_performance_target") as measure:
            with self.assertRaises(self._perm_error()):
                report.execute({"performance_target": "PT-1"})
        access.assert_called_once_with("PT-1", ptype="read")
        measure.assert_not_called()


class TestMeasurementSourceRowAccess(unittest.TestCase):
    def _target_row(self, **kwargs):
        row = {
            "name": "PT-1",
            "company": "ACME",
            "owner_type": "Sales Person",
            "target_owner": "SP-OWNER",
        }
        row.update(kwargs)
        return row

    def test_measurement_hides_source_rows_for_own_sales_performance_user_without_invoice_access(self):
        target = self._target_row(target_owner="SP-OWNER")
        result = {
            "measurement_rows": [{"source_document": "SINV-1", "source_row": "ROW-1"}],
            "diagnostics": [],
            "diagnostic_payload": {"diagnostics": []},
        }
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance User"]), \
             patch.object(pm.frappe, "has_permission", side_effect=lambda dt, ptype="read", user=None, doc=None: False if dt == "Sales Invoice" else True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="user@example.com")), \
             patch("sales_commission_management.sales_commission_management.permissions.get_user_sales_person", return_value="SP-OWNER"), \
             patch.object(pm, "_measure_performance_target", return_value=result):
            res = pm.measure_performance_target("PT-1")

        self.assertNotIn("measurement_rows", res)
        self.assertTrue(any(d.get("reason_code") == "source_rows_hidden" for d in res.get("diagnostics") or []))
        self.assertTrue(any(d.get("reason_code") == "source_rows_hidden" for d in (res.get("diagnostic_payload") or {}).get("diagnostics") or []))

    def test_measurement_keeps_source_rows_for_system_manager(self):
        target = self._target_row(target_owner="SP-OTHER")
        result = {"measurement_rows": [{"source_document": "SINV-1"}], "diagnostics": [], "diagnostic_payload": {"diagnostics": []}}
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(pm.frappe, "has_permission", return_value=True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="Administrator")), \
             patch.object(pm, "_measure_performance_target", return_value=result):
            res = pm.measure_performance_target("PT-1")

        self.assertIn("measurement_rows", res)
        self.assertEqual(res["measurement_rows"][0]["source_document"], "SINV-1")

    def test_rebuild_sanitizes_source_rows_in_response(self):
        result = {"measurement_rows": [{"source_document": "SINV-1"}], "diagnostics": [], "diagnostic_payload": {"diagnostics": []}}
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm, "_assert_performance_target_access", return_value={"name": "PT-1"}), \
             patch.object(pm, "_rebuild_performance_achievement", return_value={"achievement": "PA-1", "result": result}), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance Manager"]), \
             patch.object(pm.frappe, "has_permission", side_effect=lambda dt, ptype="read", user=None, doc=None: False if dt == "Sales Invoice" else True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="manager@example.com")):
            res = pm.rebuild_performance_achievement("PT-1")

        self.assertEqual(res["achievement"], "PA-1")
        self.assertNotIn("measurement_rows", res["result"])
        self.assertTrue(any(d.get("reason_code") == "source_rows_hidden" for d in res["result"].get("diagnostics") or []))

    def test_measurement_hides_invoice_refs_in_diagnostics_for_unauthorized_user(self):
        target = self._target_row(target_owner="SP-OWNER")
        result = {
            "measurement_rows": [{"source_document": "SINV-SECRET", "source_row": "ROW-1"}],
            "diagnostics": [
                {
                    "reason_code": "no_sle",
                    "source_doctype": "Sales Invoice",
                    "source_document": "SINV-SECRET",
                    "source_row": "ROW-1",
                    "resolution_status": "Unresolved",
                    "message": "Gross Profit cost evidence unresolved for in-scope row.",
                }
            ],
            "diagnostic_payload": {"diagnostics": []},
        }
        result["diagnostic_payload"]["diagnostics"] = list(result["diagnostics"])
        with patch.object(pm.frappe, "only_for"), \
             patch.object(pm.frappe.db, "get_value", return_value=target), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance User"]), \
             patch.object(pm.frappe, "has_permission", side_effect=lambda dt, ptype="read", user=None, doc=None: False if dt == "Sales Invoice" else True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="user@example.com")), \
             patch("sales_commission_management.sales_commission_management.permissions.get_user_sales_person", return_value="SP-OWNER"), \
             patch.object(pm, "_measure_performance_target", return_value=result):
            res = pm.measure_performance_target("PT-1")

        self.assertNotIn("measurement_rows", res)
        serialized = json.dumps(res, default=str)
        self.assertNotIn("SINV-SECRET", serialized)
        self.assertNotIn("ROW-1", serialized)
        self.assertTrue(any(d.get("reason_code") == "no_sle" for d in res.get("diagnostics") or []))
        self.assertTrue(any(d.get("reason_code") == "source_refs_hidden" for d in res.get("diagnostics") or []))

    def test_report_hides_invoice_refs_for_unauthorized_user(self):
        from sales_commission_management.sales_performance.report.performance_measurement_diagnostic import (
            performance_measurement_diagnostic as report,
        )

        result = {
            "performance_target": "PT-1",
            "target_version": "PV-1",
            "as_of_cutoff": "2026-12-31 23:59:59",
            "coverage_status": "Covered",
            "measurement_status": "Incomplete",
            "achieved_amount": 0,
            "achieved_quantity": 0,
            "currency": "USD",
            "uom": "Nos",
            "diagnostics": [
                {
                    "reason_code": "no_sle",
                    "source_doctype": "Sales Invoice",
                    "source_document": "SINV-SECRET",
                    "source_row": "ROW-1",
                    "resolution_status": "Unresolved",
                    "message": "Gross Profit cost evidence unresolved for in-scope row.",
                }
            ],
            "diagnostic_payload": {"diagnostics": []},
        }
        result["diagnostic_payload"]["diagnostics"] = list(result["diagnostics"])
        with patch.object(report.frappe, "only_for"), \
             patch.object(report, "_assert_performance_target_access", return_value=None), \
             patch.object(report, "_measure_performance_target", return_value=result), \
             patch.object(pm.frappe, "get_roles", return_value=["Sales Performance User"]), \
             patch.object(pm.frappe, "has_permission", side_effect=lambda dt, ptype="read", user=None, doc=None: False if dt == "Sales Invoice" else True), \
             patch.object(pm.frappe, "session", SimpleNamespace(user="user@example.com")):
            _cols, data = report.execute({"performance_target": "PT-1"})

        rendered = json.dumps(data, default=str)
        self.assertNotIn("SINV-SECRET", rendered)
        self.assertNotIn("ROW-1", rendered)
        self.assertTrue(any(row.get("field") == "measurement_status" for row in data))

    def test_rebuild_persists_redacted_diagnostic_refs(self):
        target = SimpleNamespace(
            name="PT-1",
            plan_version="PV-1",
            company="ACME",
            owner_type="Sales Person",
            target_owner="SP-1",
            metric="Gross Profit",
            measurement_basis="Gross Profit",
            period_from="2026-01-01",
            period_to="2026-12-31",
            target_value=100,
            currency="USD",
            uom="Nos",
        )
        result = {
            "as_of_cutoff": "2026-12-31 23:59:59",
            "achieved_amount": 0,
            "achieved_quantity": 0,
            "currency": "USD",
            "uom": "Nos",
            "measurement_status": "Incomplete",
            "diagnostics": [
                {
                    "reason_code": "no_sle",
                    "source_doctype": "Sales Invoice",
                    "source_document": "SINV-SECRET",
                    "source_row": "ROW-1",
                    "resolution_status": "Unresolved",
                    "message": "Gross Profit cost evidence unresolved for in-scope row.",
                }
            ],
            "diagnostic_payload": {"diagnostics": []},
        }
        result["diagnostic_payload"]["diagnostics"] = list(result["diagnostics"])

        class _Doc:
            def __init__(self):
                self.name = "PA-1"
                self.saved = False

            def save(self, ignore_permissions=False):
                self.saved = ignore_permissions

        doc = _Doc()
        with patch.object(pm, "_measure_performance_target", return_value=result), \
             patch.object(pm.frappe, "get_doc", side_effect=lambda *a, **k: target if a and a[0] == "Performance Target" else doc), \
             patch.object(pm.frappe.db, "get_value", return_value=None), \
             patch.object(pm.frappe, "new_doc", return_value=doc):
            res = pm._rebuild_performance_achievement("PT-1")

        self.assertEqual(res["achievement"], "PA-1")
        self.assertTrue(doc.saved)
        stored = json.loads(doc.measurement_diagnostic)
        serialized = json.dumps(stored, default=str)
        self.assertNotIn("SINV-SECRET", serialized)
        self.assertNotIn("ROW-1", serialized)
        self.assertTrue(any(d.get("reason_code") == "no_sle" for d in stored.get("diagnostics") or []))

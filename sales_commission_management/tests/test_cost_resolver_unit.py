import importlib
import sys
import types
import unittest


def _install_frappe_stub():
    frappe = types.ModuleType("frappe")
    frappe._ = lambda x=None, *a, **k: x
    frappe.local = types.SimpleNamespace()
    class _Dict(dict):
        def __getattr__(self, k):
            try:
                return self[k]
            except KeyError:
                raise AttributeError(k)
        def __setattr__(self, k, v):
            self[k] = v
    def fdict(*a, **k):
        d = _Dict()
        if a and isinstance(a[0], dict):
            d.update(a[0])
        d.update(k)
        return d
    frappe._dict = fdict
    frappe.utils = types.ModuleType("frappe.utils")
    frappe.utils.flt = lambda v=None, precision=None: (round(float(v or 0), precision) if precision is not None else float(v or 0))
    frappe.utils.cint = lambda v=None: int(float(v or 0))
    frappe.utils.cstr = lambda v=None: "" if v is None else str(v)
    frappe.utils.getdate = lambda v=None: v
    frappe.utils.nowdate = lambda: "2026-01-01"
    frappe.get_all = lambda *a, **k: []
    frappe.db = types.SimpleNamespace(get_value=lambda *a, **k: None, exists=lambda *a, **k: False, sql=lambda *a, **k: [], savepoint=lambda *a, **k: None, rollback=lambda *a, **k: None)
    frappe.get_cached_value = lambda *a, **k: None
    frappe.log_error = lambda *a, **k: None
    frappe.get_traceback = lambda: "traceback"
    frappe.throw = lambda msg, *a, **k: (_ for _ in ()).throw(Exception(msg))
    def _whitelist(*a, **k):
        def deco(fn=None):
            if fn is None:
                return lambda f: f
            return fn
        if a and callable(a[0]):
            return a[0]
        return deco
    frappe.whitelist = _whitelist
    frappe.only_for = lambda *a, **k: None
    frappe.session = types.SimpleNamespace(user="Administrator")
    frappe.qb = types.ModuleType("frappe.qb")
    sys.modules["frappe"] = frappe
    sys.modules["frappe.utils"] = frappe.utils
    sys.modules["frappe.query_builder"] = types.ModuleType("frappe.query_builder")
    sys.modules["frappe.query_builder.functions"] = types.ModuleType("frappe.query_builder.functions")
    sys.modules["frappe.model"] = types.ModuleType("frappe.model")
    sys.modules["frappe.model.document"] = types.ModuleType("frappe.model.document")
    sys.modules["frappe.model.document"].Document = object
    return frappe


class TestCostResolverUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frappe = _install_frappe_stub()
        # ensure fresh import
        mod_name = "sales_commission_management.sales_commission_management.target_performance"
        sys.modules.pop(mod_name, None)
        # make package modules resolvable from workspace path
        root = r"C:\Users\lenovo\Downloads\Sales Commission Management for ERPNext\sales_commission_management"
        if root not in sys.path:
            sys.path.insert(0, root)
        cls.mod = importlib.import_module(mod_name)

    def setUp(self):
        # reset request cache
        self.frappe.local = types.SimpleNamespace()

    def test_policy_constants_fail_closed(self):
        self.assertTrue(self.mod.DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED)
        self.assertTrue(self.mod.NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED)

    def test_non_stock_zero_rate_unresolved(self):
        m = self.mod
        # stub last_purchase_rate to return 0
        orig = m._last_purchase_rate
        m._last_purchase_rate = lambda *a, **k: 0.0
        try:
            item = m.frappe._dict({"item_code": "SVC", "project": "P", "cost_center": "CC", "stock_qty": 1, "posting_date": "2026-01-01"})
            res = m._resolve_non_stock_cost(item, "SVC", "C", "USD", "SI-1", doc=None)
            self.assertEqual(res["resolution_status"], "Unresolved")
            self.assertEqual(res["reason_code"], "purchase_rate_zero")
        finally:
            m._last_purchase_rate = orig

    def test_drop_ship_missing_so_detail_fail_closed(self):
        m = self.mod
        item = m.frappe._dict({
            "item_code": "X", "name": "row1", "parent": "SI-1", "delivered_by_supplier": 1,
            "so_detail": None, "qty": 1, "stock_qty": 1,
        })
        res = m.resolve_posted_cost_result(item, "C", "USD", doc=None)
        self.assertEqual(res["resolution_status"], "Unresolved")
        self.assertIn("drop", res.get("reason_code", ""))

    def test_sle_stream_request_cache(self):
        m = self.mod
        calls = {"n": 0}
        def fake_get_all(*a, **k):
            calls["n"] += 1
            return []
        self.frappe.get_all = fake_get_all
        m._get_sle_stream("C", "ITEM", "WH")
        m._get_sle_stream("C", "ITEM", "WH")
        self.assertEqual(calls["n"], 1)

    def test_sle_stream_cache_isolated_by_key(self):
        m = self.mod
        calls = []
        def fake_get_all(doctype, *a, **k):
            calls.append((k.get("filters") or {}).get("warehouse"))
            return []
        self.frappe.get_all = fake_get_all
        m._get_sle_stream("C", "ITEM", "WH-A")
        m._get_sle_stream("C", "ITEM", "WH-B")
        m._get_sle_stream("C", "ITEM", "WH-A")
        self.assertEqual(calls, ["WH-A", "WH-B"])

    def test_bundle_component_missing_identity_fails_closed(self):
        m = self.mod
        # bundle row with packed item missing name
        doc = m.frappe._dict({
            "packed_items": [m.frappe._dict({"parent_detail_docname": "ROW1", "item_code": "COMP", "qty": 1, "warehouse": "WH", "name": None})]
        })
        item = m.frappe._dict({
            "item_code": "BUNDLE", "name": "ROW1", "parent": "SI-1", "qty": 1, "stock_qty": 1,
            "is_product_bundle": 1, "warehouse": "WH",
        })
        # ensure item is treated as stock/bundle path reaches component identity check
        self.frappe.get_cached_value = lambda doctype, name, field: 1 if (doctype == "Item" and field == "is_stock_item") else None
        res = m.resolve_posted_cost_result(item, "C", "USD", doc=doc)
        self.assertEqual(res["resolution_status"], "Unresolved")
        self.assertEqual(res["reason_code"], "bundle_component_missing_identity")

    def test_normalize_cost_snapshot_invalid_fails_closed(self):
        # import commission_entry helpers with stubs
        mname = "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry"
        sys.modules.pop(mname, None)
        # stub required module imports used by commission_entry
        # minimal stubs for frappe modules referenced
        try:
            ce = importlib.import_module(mname)
        except Exception as e:
            self.skipTest(f"commission_entry import not available in stub env: {e}")
        res = ce._normalize_cost_snapshot({"resolution_status": "Resolved", "amount_company": "x"}, expected_currency="USD")
        self.assertIsNone(res)


if __name__ == "__main__":
    unittest.main()

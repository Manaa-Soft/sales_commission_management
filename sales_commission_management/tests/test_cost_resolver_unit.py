import importlib
import os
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
    return frappe


class TestCostResolverUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_modules = {}
        for name in list(sys.modules):
            if name == "frappe" or name.startswith("frappe."):
                cls._orig_modules[name] = sys.modules[name]
        cls.frappe = _install_frappe_stub()
        for name, mod in {
            "frappe": cls.frappe,
            "frappe.utils": cls.frappe.utils,
            "frappe.query_builder": cls.frappe.qb,
            "frappe.query_builder.functions": types.ModuleType("frappe.query_builder.functions"),
            "frappe.model": types.ModuleType("frappe.model"),
            "frappe.model.document": types.ModuleType("frappe.model.document"),
        }.items():
            sys.modules[name] = mod
        sys.modules["frappe.model.document"].Document = object

        mod_name = "sales_commission_management.sales_commission_management.target_performance"
        cls._orig_target = sys.modules.get(mod_name)
        sys.modules.pop(mod_name, None)
        # Resolve app package root relative to this test file (works in any workspace).
        root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        if root not in sys.path:
            sys.path.insert(0, root)
        cls._added_path = root
        cls.mod = importlib.import_module(mod_name)

    @classmethod
    def tearDownClass(cls):
        mod_name = "sales_commission_management.sales_commission_management.target_performance"
        if cls._orig_target is None:
            sys.modules.pop(mod_name, None)
        else:
            sys.modules[mod_name] = cls._orig_target
        for name in list(sys.modules):
            if name == "frappe" or name.startswith("frappe."):
                if name not in cls._orig_modules:
                    del sys.modules[name]
        for name, mod in cls._orig_modules.items():
            sys.modules[name] = mod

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
        ce = importlib.import_module(mname)
        res = ce._normalize_cost_snapshot({"resolution_status": "Resolved", "amount_company": "x"}, expected_currency="USD")
        self.assertIsNone(res)

    def test_direct_si_bundle_uses_packed_item_row_identity_for_sle(self):
        m = self.mod
        # SI update_stock bundle component SLE is posted against the packed item row identity.
        doc = m.frappe._dict({
            "packed_items": [
                m.frappe._dict({
                    "name": "PACK-1",
                    "parent_detail_docname": "SI-ROW-1",
                    "item_code": "COMP",
                    "qty": 2,
                    "warehouse": "Stores",
                })
            ]
        })
        item = m.frappe._dict({
            "item_code": "BUNDLE",
            "name": "SI-ROW-1",
            "parent": "SI-1",
            "qty": 1,
            "stock_qty": 1,
            "is_product_bundle": 1,
            "warehouse": "Stores",
            "update_stock": 1,
            "source_doctype": "Sales Invoice",
        })
        self.frappe.get_cached_value = lambda doctype, name, field: 1 if (doctype == "Item" and field == "is_stock_item") else None

        def fake_get_all(doctype, *a, **k):
            if doctype == "Stock Ledger Entry":
                # Packed item row identity is the SLE voucher_detail_no.
                return [
                    m.frappe._dict({
                        "name": "SLE-1",
                        "stock_value": 0.0,
                        "actual_qty": -2,
                        "posting_datetime": "2026-01-02 00:00:00",
                        "creation": "2026-01-02 00:00:00",
                        "warehouse": "Stores",
                        "voucher_type": "Sales Invoice",
                        "voucher_no": "SI-1",
                        "voucher_detail_no": "PACK-1",
                        "item_code": "COMP",
                    }),
                    m.frappe._dict({
                        "name": "SLE-PREV",
                        "stock_value": 100.0,
                        "actual_qty": 2,
                        "posting_datetime": "2026-01-01 00:00:00",
                        "creation": "2026-01-01 00:00:00",
                        "warehouse": "Stores",
                        "voucher_type": "Purchase Receipt",
                        "voucher_no": "PR-1",
                        "voucher_detail_no": "PR-ROW-1",
                        "item_code": "COMP",
                    }),
                ]
            return []

        self.frappe.get_all = fake_get_all
        res = m.resolve_posted_cost_result(item, "C", "USD", doc=doc)
        self.assertEqual(res["resolution_status"], "Resolved")
        self.assertEqual(res["source"], "bundle")
        # amount = abs(previous_stock_value - current_stock_value) * row_qty / abs(sle_qty)
        self.assertEqual(res["amount_company"], 100.0)

    def test_si_linked_dn_bundle_uses_billed_share_one_per_delivery(self):
        m = self.mod
        # Two DN deliveries discovered via si_detail; each has delivered qty 5 but invoice row qty is 2.
        # si_detail discovery must NOT scale by invoice_row_qty/delivered_qty.
        item = m.frappe._dict({
            "item_code": "BUNDLE",
            "name": "SI-ROW-1",
            "parent": "SI-1",
            "qty": 2,
            "stock_qty": 2,
            "is_product_bundle": 1,
        })
        self.frappe.get_cached_value = lambda doctype, name, field: 1 if (doctype == "Item" and field == "is_stock_item") else None

        def fake_get_all(doctype, *a, **k):
            filters = k.get("filters") or {}
            if doctype == "Delivery Note Item":
                if filters.get("si_detail") == "SI-ROW-1" and filters.get("against_sales_invoice") == "SI-1":
                    return [
                        m.frappe._dict({"name": "DNI-1", "parent": "DN-1", "stock_qty": 5}),
                        m.frappe._dict({"name": "DNI-2", "parent": "DN-2", "stock_qty": 5}),
                    ]
                return []
            if doctype == "Packed Item":
                parent = filters.get("parent")
                if parent == "DN-1":
                    return [m.frappe._dict({"name": "P-1", "item_code": "COMP", "qty": 5, "warehouse": "WH", "parent_detail_docname": "DNI-1"})]
                if parent == "DN-2":
                    return [m.frappe._dict({"name": "P-2", "item_code": "COMP", "qty": 5, "warehouse": "WH", "parent_detail_docname": "DNI-2"})]
                return []
            if doctype == "Stock Ledger Entry":
                # Stream query is by company/item_code/warehouse; desc-ordered rows.
                # Each DN outgoing row is followed by its own previous inbound row.
                return [
                    m.frappe._dict({"name": "SLE-DN2", "stock_value": 0.0, "actual_qty": -5, "posting_datetime": "2026-01-02", "creation": "2026-01-02", "warehouse": "WH", "voucher_type": "Delivery Note", "voucher_no": "DN-2", "voucher_detail_no": "DNI-2", "item_code": "COMP"}),
                    m.frappe._dict({"name": "SLE-DN2-PREV", "stock_value": 70.0, "actual_qty": 5, "posting_datetime": "2026-01-01 12:00:00", "creation": "2026-01-01 12:00:00", "warehouse": "WH", "voucher_type": "Purchase Receipt", "voucher_no": "PR-2", "voucher_detail_no": "PRR-2", "item_code": "COMP"}),
                    m.frappe._dict({"name": "SLE-DN1", "stock_value": 0.0, "actual_qty": -5, "posting_datetime": "2026-01-01", "creation": "2026-01-01", "warehouse": "WH", "voucher_type": "Delivery Note", "voucher_no": "DN-1", "voucher_detail_no": "DNI-1", "item_code": "COMP"}),
                    m.frappe._dict({"name": "SLE-DN1-PREV", "stock_value": 50.0, "actual_qty": 5, "posting_datetime": "2025-12-31", "creation": "2025-12-31", "warehouse": "WH", "voucher_type": "Purchase Receipt", "voucher_no": "PR-1", "voucher_detail_no": "PRR-1", "item_code": "COMP"}),
                ]
            return []

        self.frappe.get_all = fake_get_all
        res = m.resolve_posted_cost_result(item, "C", "USD", doc=m.frappe._dict({"doctype": "Sales Invoice", "packed_items": []}))
        self.assertEqual(res["resolution_status"], "Resolved")
        # billed_share=1 per delivery: 50 + 70 = 120 (NOT scaled by 2/5)
        self.assertEqual(res["amount_company"], 120.0)

    def test_so_linked_dn_bundle_without_si_detail_fails_closed(self):
        m = self.mod
        # ERPNext Gross Profit load_bundle_deliveries() maps only by si_detail + against_sales_invoice.
        # SO-linked-only DN rows (no si_detail mapping) must NOT be guessed via packed-component expansion.
        item = m.frappe._dict({
            "item_code": "BUNDLE",
            "name": "SI-ROW-1",
            "parent": "SI-1",
            "qty": 3,
            "stock_qty": 3,
            "is_product_bundle": 1,
            "so_detail": "SO-ROW-1",
            "sales_order": "SO-1",
        })
        self.frappe.get_cached_value = lambda doctype, name, field: 1 if (doctype == "Item" and field == "is_stock_item") else None

        dn_queries = []

        def fake_get_all(doctype, *a, **k):
            filters = k.get("filters") or {}
            if doctype == "Delivery Note Item":
                dn_queries.append(dict(filters))
                # si_detail lookup returns none
                if filters.get("si_detail") == "SI-ROW-1":
                    return []
                # SO-linked rows exist but must not be used for speculative bundle component expansion.
                if filters.get("so_detail") == "SO-ROW-1" and filters.get("item_code") == "BUNDLE":
                    return [
                        m.frappe._dict({"name": "DNI-1", "parent": "DN-1", "stock_qty": 2, "against_sales_invoice": None}),
                    ]
                return []
            if doctype == "Packed Item":
                return []
            if doctype == "Stock Ledger Entry":
                return []
            return []

        self.frappe.get_all = fake_get_all
        res = m.resolve_posted_cost_result(item, "C", "USD", doc=m.frappe._dict({"doctype": "Sales Invoice", "packed_items": []}))
        self.assertEqual(res["resolution_status"], "Unresolved")
        self.assertEqual(res["reason_code"], "bundle_components_not_found_fail_closed")
        # Must not query SO-linked DN rows for speculative component expansion.
        self.assertFalse(any(f.get("so_detail") == "SO-ROW-1" and "si_detail" not in f for f in dn_queries))

    def test_sum_outgoing_sle_cost_legacy_dict_interface(self):
        m = self.mod
        orig = m._resolve_outgoing_sle_cost
        m._resolve_outgoing_sle_cost = lambda **kwargs: {
            "resolution_status": "Resolved",
            "amount_company": 123.456789,
            "source": "sle",
            "reason_code": None,
            "inputs": kwargs,
        }
        try:
            # legacy dict positional interface (must not raise TypeError)
            amount = m._sum_outgoing_sle_cost({
                "item_code": "ITEM",
                "warehouse": "WH",
                "company": "C",
                "voucher_type": "Delivery Note",
                "voucher_no": "DN-1",
                "voucher_detail_no": "DNI-1",
            })
            self.assertEqual(amount, 123.456789)
            # module-level alias uses same wrapper
            amount2 = m.sum_outgoing_sle_cost({
                "item_code": "ITEM",
                "warehouse": "WH",
                "company": "C",
                "voucher_type": "Delivery Note",
                "voucher_no": "DN-1",
                "voucher_detail_no": "DNI-1",
            })
            self.assertEqual(amount2, 123.456789)
        finally:
            m._resolve_outgoing_sle_cost = orig

    def test_dn_sle_valuation_fallback_preserves_original_invoice_context(self):
        m = self.mod
        # SLE matched on DN identity, but previous stock value is falsy -> valuation fallback.
        sle_rows = [
            m.frappe._dict({
                "name": "SLE-DN", "stock_value": 0.0, "actual_qty": -2,
                "posting_datetime": "2026-01-02", "creation": "2026-01-02",
                "warehouse": "WH", "voucher_type": "Delivery Note",
                "voucher_no": "DN-1", "voucher_detail_no": "DNI-1", "item_code": "ITEM",
            }),
            # previous row has falsy stock_value => triggers fallback
            m.frappe._dict({
                "name": "SLE-PREV", "stock_value": 0.0, "actual_qty": 2,
                "posting_datetime": "2026-01-01", "creation": "2026-01-01",
                "warehouse": "WH", "voucher_type": "Purchase Receipt",
                "voucher_no": "PR-1", "voucher_detail_no": "PRI-1", "item_code": "ITEM",
            }),
        ]
        self.frappe.get_all = lambda doctype, *a, **k: sle_rows if doctype == "Stock Ledger Entry" else []

        captured = {}
        orig = m._historical_valuation_cost

        def fake_hist(item, company, company_currency, voucher_no, source_doctype):
            captured["voucher_no"] = voucher_no
            captured["source_doctype"] = source_doctype
            captured["company"] = company
            return 77.0

        m._historical_valuation_cost = fake_hist
        try:
            res = m._resolve_outgoing_sle_cost(
                item_code="ITEM",
                warehouse="WH",
                company="C",
                voucher_type="Delivery Note",
                voucher_no="DN-1",
                voucher_detail_no="DNI-1",
                row_qty=2,
                row=m.frappe._dict({"item_code": "ITEM"}),
                source_doctype="Delivery Note",
                valuation_voucher_type="Sales Invoice",
                valuation_voucher_no="SI-1",
            )
        finally:
            m._historical_valuation_cost = orig

        self.assertEqual(res["resolution_status"], "Resolved")
        self.assertEqual(res["source"], "valuation_fallback")
        self.assertEqual(res["amount_company"], 77.0)
        # Critical: valuation must use original SI context, not DN context.
        self.assertEqual(captured["source_doctype"], "Sales Invoice")
        self.assertEqual(captured["voucher_no"], "SI-1")

    def test_resolve_posted_cost_public_wrapper_resolved_and_error(self):
        m = self.mod
        orig = m.resolve_posted_cost_result
        try:
            m.resolve_posted_cost_result = lambda *a, **k: {
                "resolution_status": "Resolved",
                "amount_company": 12.34567,
            }
            self.assertEqual(m.resolve_posted_cost("item", "C", "USD"), 12.34567)

            m.resolve_posted_cost_result = lambda *a, **k: {
                "resolution_status": "Error",
                "reason_code": "boom",
            }
            with self.assertRaises(RuntimeError) as ctx:
                m.resolve_posted_cost("item", "C", "USD")
            self.assertIn("boom", str(ctx.exception))
        finally:
            m.resolve_posted_cost_result = orig

    def test_missing_cached_stock_flag_falls_back_to_db_value(self):
        m = self.mod
        item = m.frappe._dict({
            "item_code": "IT-1",
            "parent": "SINV-1",
            "name": "ROW-1",
            "stock_qty": 1,
            "qty": 1,
            "posting_date": "2026-01-01",
        })
        orig_cached = m.frappe.get_cached_value
        orig_exists = m.frappe.db.exists
        orig_get_value = m.frappe.db.get_value
        orig_non_stock = m._resolve_non_stock_cost
        try:
            # Cached miss, item exists, DB says non-stock -> non-stock resolver path.
            calls = []

            def fake_get_value(*a, **k):
                calls.append((a, k))
                # return stock flag for Item lookup; anything else stays harmless
                if a[:2] == ("Item", "IT-1"):
                    return 0
                return None

            m.frappe.get_cached_value = lambda doctype, name, field: None
            m.frappe.db.exists = lambda doctype, name=None: True if (doctype == "Item" and name == "IT-1") else False
            m.frappe.db.get_value = fake_get_value
            m._resolve_non_stock_cost = lambda *a, **k: {
                "resolution_status": "Resolved",
                "amount_company": 55.0,
                "source": "test_non_stock",
            }
            res = m.resolve_posted_cost_result(item, "C", "USD", doc=m.frappe._dict({"doctype": "Sales Invoice"}))
            self.assertEqual(res["resolution_status"], "Resolved")
            self.assertEqual(res["amount_company"], 55.0)
            # Proves cache-miss fallback read the real Item stock flag.
            self.assertTrue(any(a[:3] == ("Item", "IT-1", "is_stock_item") for a, _ in calls))

            # DB failure while reading stock flag -> fail closed Error.
            def boom_get_value(*a, **k):
                raise Exception("db down")

            m.frappe.db.get_value = boom_get_value
            res = m.resolve_posted_cost_result(item, "C", "USD", doc=m.frappe._dict({"doctype": "Sales Invoice"}))
            self.assertEqual(res["resolution_status"], "Error")
            self.assertEqual(res["reason_code"], "item_stock_flag_lookup_error")

            # Missing/ambiguous stock flag value -> fail closed Unresolved.
            m.frappe.db.get_value = lambda *a, **k: None
            res = m.resolve_posted_cost_result(item, "C", "USD", doc=m.frappe._dict({"doctype": "Sales Invoice"}))
            self.assertEqual(res["resolution_status"], "Unresolved")
            self.assertEqual(res["reason_code"], "item_stock_flag_missing")
        finally:
            m.frappe.get_cached_value = orig_cached
            m.frappe.db.exists = orig_exists
            m.frappe.db.get_value = orig_get_value
            m._resolve_non_stock_cost = orig_non_stock

    def test_so_linked_dn_zero_incoming_amount_falls_back_to_valuation(self):
        m = self.mod
        item = m.frappe._dict({
            "item_code": "IT-1",
            "parent": "SINV-1",
            "name": "ROW-1",
            "stock_qty": 2,
            "qty": 2,
            "so_detail": "SO-ROW-1",
            "sales_order": "SO-1",
        })
        doc = m.frappe._dict({"doctype": "Sales Invoice"})
        orig_cached = m.frappe.get_cached_value
        orig_exists = m.frappe.db.exists
        orig_get_value = m.frappe.db.get_value
        orig_get_all = m.frappe.get_all
        orig_sle = m._resolve_outgoing_sle_cost
        orig_hist = m._historical_valuation_cost
        orig_qb = m.frappe.qb
        orig_qbf = sys.modules.get("frappe.query_builder.functions")

        class _Field:
            def __getattr__(self, name):
                return self

            def __eq__(self, other):
                return self

            def __ne__(self, other):
                return self

            def __and__(self, other):
                return self

            def __rand__(self, other):
                return self

            def __or__(self, other):
                return self

            def __mul__(self, other):
                return self

            def __rmul__(self, other):
                return self

            def __truediv__(self, other):
                return self

            def __rtruediv__(self, other):
                return self

            def isnotnull(self):
                return self

            def as_(self, name):
                return self

        class _Q:
            def select(self, *a, **k):
                return self

            def from_(self, *a, **k):
                return self

            def where(self, *a, **k):
                return self

            def groupby(self, *a, **k):
                return self

            def run(self, as_dict=False):
                return []

        def _qb_func(*a, **k):
            return _Field()

        try:
            m.frappe.get_cached_value = lambda doctype, name, field: 1 if (doctype == "Item" and field == "is_stock_item") else None
            m.frappe.db.exists = lambda *a, **k: True

            def fake_get_value(*a, **k):
                # Stock flag lookup
                if len(a) >= 3 and a[0] == "Item" and a[2] == "is_stock_item":
                    return 1
                # Sales Invoice Item row lookup (dn_detail, delivery_note) -> no DN link
                if a and a[0] == "Sales Invoice Item":
                    return None
                return None

            m.frappe.db.get_value = fake_get_value
            m.frappe.get_all = lambda *a, **k: []
            m._resolve_outgoing_sle_cost = lambda **kwargs: {
                "resolution_status": "Unresolved",
                "source": "sle",
                "reason_code": "stock_ledger_entry_not_found",
                "inputs": kwargs,
            }
            m._historical_valuation_cost = lambda *a, **k: 44.0

            # DN-SI aggregate query returns no rows; SO-DN aggregate returns zero incoming amount.
            calls = {"n": 0}

            class _QZero(_Q):
                def run(self, as_dict=False):
                    calls["n"] += 1
                    if calls["n"] == 1:
                        return []
                    return [(0,)]

            m.frappe.qb = types.SimpleNamespace(from_=lambda *a, **k: _QZero(), DocType=lambda *a, **k: _Field())
            sys.modules["frappe.query_builder.functions"] = types.SimpleNamespace(Sum=_qb_func, NullIf=_qb_func)

            res = m.resolve_posted_cost_result(item, "C", "USD", doc=doc)
            self.assertEqual(res["resolution_status"], "Resolved")
            self.assertEqual(res["source"], "valuation")
            self.assertEqual(res["amount_company"], 44.0)
        finally:
            m.frappe.get_cached_value = orig_cached
            m.frappe.db.exists = orig_exists
            m.frappe.db.get_value = orig_get_value
            m.frappe.get_all = orig_get_all
            m._resolve_outgoing_sle_cost = orig_sle
            m._historical_valuation_cost = orig_hist
            m.frappe.qb = orig_qb
            if orig_qbf is None:
                sys.modules.pop("frappe.query_builder.functions", None)
            else:
                sys.modules["frappe.query_builder.functions"] = orig_qbf


if __name__ == "__main__":
    unittest.main()

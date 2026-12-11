import unittest
from unittest.mock import patch

import frappe
from frappe.utils import flt

from sales_commission_management.sales_commission_management.target_performance import (
    resolve_posted_cost_result,
    _sum_outgoing_sle_cost,
)


class TestCostResolverFrappe(unittest.TestCase):
    """Frappe-environment tests for posted cost resolver (ERPNext-compatible behavior).

    Run in bench:
      bench --site <site> run-tests --app sales_commission_management --module sales_commission_management.sales_commission_management.doctype.commission_entry.test_cost_resolver_frappe
    """

    def test_resolve_missing_inputs_fails_closed(self):
        item = frappe._dict({"item_code": "X", "name": "ROW-1", "parent": "SINV-1"})
        res = resolve_posted_cost_result(item, company="", company_currency="USD", doc=frappe._dict({"doctype": "Sales Invoice"}))
        self.assertEqual(res.get("resolution_status"), "Unresolved")
        self.assertIn(res.get("reason_code"), {"missing_inputs", "missing_voucher_or_row", "missing_company", "missing_item_code"})

    def test_legacy_sum_outgoing_sle_cost_dict_interface(self):
        # legacy numeric wrapper must not raise TypeError for dict interface
        res = _sum_outgoing_sle_cost({"company": "", "item_code": "", "warehouse": ""})
        # unresolved is acceptable in empty context; contract is no TypeError and numeric/None result
        self.assertTrue(res is None or isinstance(res, (int, float)))

    def test_zero_qty_bundle_component_fails_closed(self):
        item = frappe._dict({
            "name": "SI-ROW-1",
            "item_code": "BUNDLE-ITEM",
            "qty": 1,
            "stock_qty": 1,
            "parent": "SINV-1",
            "is_product_bundle": 1,
        })
        doc = frappe._dict({
            "doctype": "Sales Invoice",
            "name": "SINV-1",
            "packed_items": [
                frappe._dict({"name": "PI-1", "parent_detail_docname": "SI-ROW-1", "item_code": "COMP-1", "qty": 0, "warehouse": "WH"}),
            ],
        })
        # Item-existence guard is fail-closed; mock item master lookup so this test exercises
        # the zero-qty bundle-component validation path.
        with patch("frappe.get_cached_value", return_value=1):
            res = resolve_posted_cost_result(item, "Test Company", "USD", doc=doc)
        self.assertEqual(res.get("resolution_status"), "Unresolved")
        self.assertEqual(res.get("reason_code"), "bundle_component_missing_inputs")

    def test_so_linked_bundle_without_si_detail_fails_closed(self):
        # ERPNext maps bundle deliveries by si_detail+against_sales_invoice; no speculative SO-only expansion.
        item = frappe._dict({
            "name": "SI-ROW-1",
            "item_code": "BUNDLE-ITEM",
            "qty": 2,
            "stock_qty": 2,
            "parent": "SINV-1",
            "is_product_bundle": 1,
            "so_detail": "SO-ITEM-1",
            "sales_order": "SO-1",
        })
        doc = frappe._dict({"doctype": "Sales Invoice", "name": "SINV-1", "packed_items": []})
        # Item-existence guard is fail-closed; mock item master lookup so this test exercises
        # SO-linked bundle discovery (no si_detail => fail closed, no speculative SO-only expansion).
        with patch("frappe.get_cached_value", return_value=1):
            res = resolve_posted_cost_result(item, "Test Company", "USD", doc=doc)
        self.assertEqual(res.get("resolution_status"), "Unresolved")
        self.assertIn(res.get("reason_code"), {"bundle_components_not_found_fail_closed", "bundle_packed_items_lookup_error", "bundle_dn_discovery_error"})

    def test_drop_ship_missing_so_detail_fails_closed(self):
        item = frappe._dict({
            "name": "SI-ROW-1",
            "item_code": "ITEM-1",
            "qty": 1,
            "stock_qty": 1,
            "parent": "SINV-1",
            "delivered_by_supplier": 1,
            "so_detail": None,
        })
        doc = frappe._dict({"doctype": "Sales Invoice", "name": "SINV-1"})
        res = resolve_posted_cost_result(item, "Test Company", "USD", doc=doc)
        self.assertEqual(res.get("resolution_status"), "Unresolved")
        self.assertIn(res.get("reason_code"), {"dropship_missing_so_detail", "dropship_missing_so_detail_fail_closed"})

    def test_return_signed_qty_does_not_crash(self):
        # negative qty (return row) must be handled without exception; result may be Unresolved/Error depending on env
        item = frappe._dict({
            "name": "SI-ROW-RET-1",
            "item_code": "ITEM-1",
            "qty": -2,
            "stock_qty": -2,
            "parent": "SINV-RET-1",
            "warehouse": "Stores - TC",
        })
        doc = frappe._dict({"doctype": "Sales Invoice", "name": "SINV-RET-1", "update_stock": 1})
        # Item-existence guard is fail-closed; mock item master lookup so this test exercises
        # the signed-qty return path rather than exiting early at item lookup.
        with patch("frappe.get_cached_value", return_value=1):
            res = resolve_posted_cost_result(item, "Test Company", "USD", doc=doc)
        self.assertIn(res.get("resolution_status"), {"Resolved", "Unresolved", "Error"})
        # must never silently resolve to positive wrong sign by crashing/guessing; just ensure structured response
        self.assertIsInstance(res, dict)

    def test_policy_constants_are_explicit(self):
        from sales_commission_management.sales_commission_management import target_performance as tp
        self.assertTrue(tp.DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED)
        self.assertTrue(tp.NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED)

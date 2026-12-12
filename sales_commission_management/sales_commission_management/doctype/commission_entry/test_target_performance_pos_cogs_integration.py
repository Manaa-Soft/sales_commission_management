import frappe
from frappe.utils import flt, nowdate

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.target_performance import resolve_posted_cost, resolve_posted_cost_result


class TestTargetPerformancePOSCOGSIntegration(IntegrationTestCase):
    """DB-backed integration checks for POS row-specific COGS resolution."""

    def _make_item(self, item_code):
        if frappe.db.exists("Item", item_code):
            return item_code
        doc = frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": item_code,
                "item_group": "All Item Groups",
                "stock_uom": "Nos",
                "is_stock_item": 1,
                "disabled": 0,
            }
        )
        doc.insert(ignore_permissions=True)
        return doc.name

    def test_positive_pos_cogs_mapping_uses_exact_sle_row(self):
        item_code = self._make_item("SCM-POS-COGS-ITEM")
        company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
        if not company:
            self.skipTest("No default company available")

        # Create a minimal POS Invoice Item row context via direct DB-backed objects.
        # We simulate the resolved item row and matching SLE; this verifies the
        # canonical resolver maps POS Invoice Item -> SLE voucher_detail_no.
        pos_name = "POS-TEST-0001"
        pos_row = "POS-ROW-0001"

        # Clean up any leftovers from prior failed runs in non-rollback envs.
        frappe.db.delete("Stock Ledger Entry", {"voucher_detail_no": pos_row, "voucher_no": pos_name})

        _wh = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name") or "Stores - " + frappe.db.get_value("Company", company, "abbr")
        # Prior incoming SLE so the outgoing row has a non-zero previous stock value.
        prior = frappe.get_doc(
            {
                "doctype": "Stock Ledger Entry",
                "item_code": item_code,
                "warehouse": _wh,
                "posting_date": nowdate(),
                "posting_time": "00:00:00",
                "voucher_type": "Stock Entry",
                "voucher_no": pos_name + "-IN",
                "voucher_detail_no": pos_row + "-IN",
                "actual_qty": 1,
                "stock_value_difference": 123.45,
                "stock_value": 123.45,
                "company": company,
                "is_cancelled": 0,
            }
        )
        prior.flags.ignore_permissions = True
        prior.flags.ignore_validate = True
        prior.flags.ignore_links = True
        prior.insert()
        sle = frappe.get_doc(
            {
                "doctype": "Stock Ledger Entry",
                "item_code": item_code,
                "warehouse": _wh,
                "posting_date": nowdate(),
                "posting_time": "00:00:00",
                "voucher_type": "POS Invoice",
                "voucher_no": pos_name,
                "voucher_detail_no": pos_row,
                "actual_qty": -1,
                "stock_value_difference": -123.45,
                "stock_value": 0,
                "company": company,
                "is_cancelled": 0,
            }
        )
        sle.flags.ignore_permissions = True
        sle.flags.ignore_validate = True
        sle.flags.ignore_links = True
        sle.insert()

        item = frappe._dict(
            {
                "name": pos_row,
                "parent": pos_name,
                "item_code": item_code,
                "source_doctype": "POS Invoice",
                "warehouse": _wh,
                "qty": 1,
            }
        )
        cost = resolve_posted_cost(item, company, frappe.get_cached_value("Company", company, "default_currency"))
        self.assertEqual(flt(cost, 2), 123.45)

    def test_duplicate_item_code_rows_resolve_by_voucher_detail_no(self):
        item_code = self._make_item("SCM-POS-DUP-ITEM")
        company = frappe.defaults.get_user_default("Company") or frappe.db.get_single_value("Global Defaults", "default_company")
        if not company:
            self.skipTest("No default company available")
        warehouse = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name") or "Stores - " + frappe.db.get_value("Company", company, "abbr")

        pos_name = "POS-TEST-0002"
        row_a = "POS-ROW-A"
        row_b = "POS-ROW-B"
        frappe.db.delete("Stock Ledger Entry", {"voucher_no": pos_name})

        _cumulative = 0
        _t = 0
        for row, cost in ((row_a, -100), (row_b, -250)):
            _cumulative += cost
            _t += 1
            sle = frappe.get_doc(
                {
                    "doctype": "Stock Ledger Entry",
                    "item_code": item_code,
                    "warehouse": warehouse,
                    "posting_date": nowdate(),
                    "posting_time": "00:00:%02d" % _t,
                    "voucher_type": "POS Invoice",
                    "voucher_no": pos_name,
                    "voucher_detail_no": row,
                    "actual_qty": -1,
                    "stock_value_difference": cost,
                    "stock_value": _cumulative,
                    "company": company,
                    "is_cancelled": 0,
                }
            )
            sle.flags.ignore_permissions = True
            sle.flags.ignore_validate = True
            sle.flags.ignore_links = True
            sle.insert()

        currency = frappe.get_cached_value("Company", company, "default_currency")
        _ra = resolve_posted_cost_result(frappe._dict({"name": row_a, "parent": pos_name, "item_code": item_code, "source_doctype": "POS Invoice", "warehouse": warehouse, "qty": 1}), company, currency)
        _rb = resolve_posted_cost_result(frappe._dict({"name": row_b, "parent": pos_name, "item_code": item_code, "source_doctype": "POS Invoice", "warehouse": warehouse, "qty": 1}), company, currency)
        cost_a = _ra.get("amount_company") if _ra.get("resolution_status") == "Resolved" else None
        cost_b = _rb.get("amount_company") if _rb.get("resolution_status") == "Resolved" else None
        import frappe as _f
        _f.log_error("DEBUG POS A: %s" % _ra, "dbg")
        _f.log_error("DEBUG POS B: %s" % _rb, "dbg")
        self.assertEqual(_ra.get("resolution_status"), "Resolved", msg="A=%s" % _ra)
        self.assertEqual(flt(cost_a, 2), 100.0)
        self.assertEqual(flt(cost_b, 2), 250.0)

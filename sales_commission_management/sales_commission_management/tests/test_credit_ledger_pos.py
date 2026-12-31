"""POS Invoice source support for the sales credit ledger.

Generation is source-agnostic (it reads the document's own items and frozen
snapshot); the POS-specific parts are the hook wiring and the return-row
mapping through ``pos_invoice_item`` with the original measure read from
``POS Invoice Item``. The lifecycle test submits a real POS Invoice and its
return on the site.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import flt

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import (
    credit_ledger as cl,
)
from sales_commission_management.sales_commission_management.tests.test_credit_ledger import (
    _LedgerFixture,
    _snapshot,
)


class TestPosSourceMapping(unittest.TestCase):
    def test_pos_return_row_maps_through_pos_invoice_item(self):
        item = SimpleNamespace(
            pos_invoice_item="POS-ROW-1", sales_invoice_item=None, si_detail=None
        )
        self.assertEqual(cl._original_invoice_row(item), "POS-ROW-1")

    def test_sales_return_row_prefers_sales_invoice_item(self):
        item = SimpleNamespace(
            pos_invoice_item="POS-ROW-1",
            sales_invoice_item="SI-ROW-1",
            si_detail="SI-ROW-0",
        )
        self.assertEqual(cl._original_invoice_row(item), "SI-ROW-1")

    def test_measure_reads_the_pos_invoice_item_for_pos_returns(self):
        captured = {}

        def fake_get_value(doctype, name, fields, as_dict=False):
            captured.update({"doctype": doctype, "name": name, "fields": fields})
            return frappe._dict(base_net_amount=500.0, stock_qty=5.0, qty=5.0)

        with patch.object(cl.frappe.db, "get_value", side_effect=fake_get_value):
            measure = cl._original_row_measure("POS-ROW-1", "POS Invoice")
        self.assertEqual(captured["doctype"], "POS Invoice Item")
        self.assertEqual(captured["name"], "POS-ROW-1")
        self.assertEqual(measure.base_net_amount, 500.0)

    def test_measure_reads_the_sales_invoice_item_by_default(self):
        captured = {}

        def fake_get_value(doctype, name, fields, as_dict=False):
            captured["doctype"] = doctype
            return frappe._dict(base_net_amount=1.0, stock_qty=1.0, qty=1.0)

        with patch.object(cl.frappe.db, "get_value", side_effect=fake_get_value):
            cl._original_row_measure("SI-ROW-1")
        self.assertEqual(captured["doctype"], "Sales Invoice Item")

    def test_pos_invoice_generates_credit_with_pos_source_identity(self):
        doc = SimpleNamespace(
            doctype="POS Invoice",
            name="POS-1",
            company="C1",
            customer="CUST-1",
            posting_date="2026-03-15",
            items=[
                SimpleNamespace(
                    name="ROW-1",
                    item_code="I-1",
                    item_group="Products",
                    base_net_amount=1000.0,
                    stock_qty=10.0,
                    stock_uom="Nos",
                )
            ],
        )
        events = cl.build_credit_events_for_invoice(
            doc, snapshot=_snapshot(), company_currency="YER", precision=2
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["source_doctype"], "POS Invoice")
        self.assertEqual(events[0]["source_document"], "POS-1")
        self.assertEqual(events[0]["source_row"], "ROW-1")


class TestPosCreditLifecycle(_LedgerFixture):
    """A real POS Invoice submit and return on the site."""

    def setUp(self):
        super().setUp()
        from sales_commission_management.sales_commission_management.plan_versioning import (
            freeze_commission_plan_version,
        )
        freeze_commission_plan_version(self.plan, effective_from="2020-01-01")
        settings = frappe.get_single("Commission Settings")
        settings.enabled = 0
        settings.enable_sales_credit_ledger = 1
        settings.save(ignore_permissions=True)
        frappe.clear_document_cache("Commission Settings", "Commission Settings")

    def _account(self, root_type=None, account_type=None):
        filters = {"company": self.company, "is_group": 0}
        if root_type:
            filters["root_type"] = root_type
        if account_type:
            filters["account_type"] = account_type
        return frappe.db.get_value("Account", filters, "name")

    def _ensure_pos_profile(self):
        existing = frappe.db.get_value(
            "POS Profile", {"company": self.company, "disabled": 0}, "name"
        )
        if existing:
            return existing
        cash_account = self._account(account_type="Cash") or self._account(
            root_type="Asset"
        )
        mode = "Cash"
        if not frappe.db.exists("Mode of Payment", mode):
            frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": mode}).insert(
                ignore_permissions=True
            )
        if not frappe.db.get_value(
            "Mode of Payment Account", {"parent": mode, "company": self.company}
        ):
            mode_doc = frappe.get_doc("Mode of Payment", mode)
            mode_doc.append(
                "accounts", {"company": self.company, "default_account": cash_account}
            )
            mode_doc.save(ignore_permissions=True)
        profile = frappe.get_doc(
            {
                "doctype": "POS Profile",
                "name": "Credit Test POS Profile " + frappe.generate_hash(length=6),
                "company": self.company,
                "currency": self.currency,
                "write_off_limit": 1000,
                "income_account": self._account(root_type="Income"),
                "expense_account": self._account(root_type="Expense"),
                "write_off_account": self._account(root_type="Expense"),
                "cost_center": frappe.db.get_value(
                    "Cost Center", {"company": self.company, "is_group": 0}, "name"
                ),
                "write_off_cost_center": frappe.db.get_value(
                    "Cost Center", {"company": self.company, "is_group": 0}, "name"
                ),
                "selling_price_list": "Standard Selling",
                "customer_group": frappe.db.get_value(
                    "Customer", self.customer, "customer_group"
                ),
                "warehouse": frappe.db.get_value(
                    "Warehouse", {"company": self.company, "is_group": 0}, "name"
                ),
                "payments": [{"mode_of_payment": mode, "default": 1}],
            }
        )
        profile.insert(ignore_permissions=True)
        return profile.name

    def _ensure_pos_opening_entry(self, pos_profile):
        if frappe.db.exists(
            "POS Opening Entry", {"pos_profile": pos_profile, "status": "Open"}
        ):
            return
        profile = frappe.get_doc("POS Profile", pos_profile)
        entry = frappe.new_doc("POS Opening Entry")
        entry.pos_profile = pos_profile
        entry.user = frappe.session.user
        entry.company = profile.company
        entry.period_start_date = frappe.utils.get_datetime()
        entry.set(
            "balance_details",
            [
                frappe._dict({"mode_of_payment": row.mode_of_payment})
                for row in profile.payments
            ],
        )
        entry.submit()

    def _ensure_pos_item(self):
        item_group = frappe.db.get_value("Item Group", {"is_group": 1}, "name")
        uom = frappe.db.get_value("UOM", {}, "name")
        item_code = "CREDIT-POS-ITEM-" + frappe.generate_hash(length=6)
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": item_code,
                "item_name": item_code,
                "item_group": item_group,
                "stock_uom": uom,
                "is_stock_item": 0,
            }
        ).insert(ignore_permissions=True)
        return item_code

    def _make_pos_invoice(self, pos_profile, qty=1):
        item_code = self._ensure_pos_item()
        doc = frappe.get_doc(
            {
                "doctype": "POS Invoice",
                "company": self.company,
                "customer": self.customer,
                "pos_profile": pos_profile,
                "posting_date": frappe.utils.nowdate(),
                "set_posting_time": 1,
                "currency": self.currency,
                "conversion_rate": 1,
                "selling_price_list": "Standard Selling",
                "price_list_currency": self.currency,
                "plc_conversion_rate": 1,
                "is_pos": 1,
                "update_stock": 0,
                "items": [
                    {
                        "item_code": item_code,
                        "qty": qty,
                        "rate": 100,
                        "warehouse": frappe.db.get_value(
                            "Warehouse", {"company": self.company, "is_group": 0}, "name"
                        ),
                        "income_account": self._account(root_type="Income"),
                        "expense_account": self._account(root_type="Expense"),
                        "cost_center": frappe.db.get_value(
                            "Cost Center", {"company": self.company, "is_group": 0}, "name"
                        ),
                    }
                ],
                "sales_team": [
                    {"sales_person": self.sales_person, "allocated_percentage": 100}
                ],
            }
        )
        doc.set_missing_values()
        doc.append(
            "payments", {"mode_of_payment": "Cash", "amount": doc.grand_total}
        )
        doc.paid_amount = doc.grand_total
        doc.insert(ignore_permissions=True)
        if (
            flt(doc.payments[0].amount) != flt(doc.grand_total)
            or flt(doc.paid_amount) != flt(doc.grand_total)
        ):
            doc.payments[0].amount = doc.grand_total
            doc.paid_amount = doc.grand_total
            doc.save(ignore_permissions=True)
        doc.submit()
        return doc

    def _build_pos_return(self, original, qty=-1):
        original_row = original.items[0]
        return_doc = frappe.get_doc(
            {
                "doctype": "POS Invoice",
                "company": original.company,
                "customer": original.customer,
                "pos_profile": original.pos_profile,
                "is_return": 1,
                "return_against": original.name,
                "posting_date": original.posting_date,
                "set_posting_time": 1,
                "currency": original.currency,
                "conversion_rate": 1,
                "selling_price_list": "Standard Selling",
                "price_list_currency": original.currency,
                "plc_conversion_rate": 1,
                "is_pos": 1,
                "update_stock": 0,
                "items": [
                    {
                        "item_code": original_row.item_code,
                        "qty": qty,
                        "rate": original_row.rate,
                        "pos_invoice_item": original_row.name,
                        "warehouse": original_row.warehouse,
                    }
                ],
            }
        )
        return_doc.set_missing_values()
        # Replace any profile-generated payment rows (ERPNext 15 recalculates
        # paid_amount from the payments table before checking full payment).
        return_doc.set("payments", [])
        # Calculate the actual return totals before constructing payment rows.
        return_doc.calculate_taxes_and_totals()
        invoice_total = flt(return_doc.rounded_total) or flt(return_doc.grand_total)
        self.assertLess(invoice_total, 0)
        return_doc.append(
            "payments", {"mode_of_payment": "Cash", "amount": invoice_total}
        )
        return_doc.paid_amount = invoice_total
        self.assertEqual(len(return_doc.payments), 1)
        self.assertAlmostEqual(
            sum(flt(row.amount) for row in return_doc.payments),
            invoice_total,
            places=2,
        )
        return_doc.insert(ignore_permissions=True)
        return return_doc

    def test_pos_invoice_submit_creates_credit_and_return_reverses_it(self):
        settings = frappe.get_single("Commission Settings")
        settings.enable_sales_credit_ledger = 1
        settings.snapshot_required_from = "2020-01-01"
        settings.save(ignore_permissions=True)
        frappe.clear_document_cache("Commission Settings", "Commission Settings")

        pos_profile = self._ensure_pos_profile()
        # The site may have a real open POS session, and POS Settings refuses
        # a guarded change then. This write lives in the test transaction and
        # rolls back with it, so the live session is not disturbed.
        frappe.db.set_single_value("POS Settings", "invoice_type", "POS Invoice")
        frappe.clear_document_cache("POS Settings", "POS Settings")
        self._ensure_pos_opening_entry(pos_profile)
        pos_invoice = self._make_pos_invoice(pos_profile)

        originals = frappe.get_all(
            "Sales Credit Event",
            filters={"source_doctype": "POS Invoice", "source_document": pos_invoice.name, "event_type": "Credit"},
            fields=["name", "event_key", "credited_amount"],
        )
        self.assertGreater(len(originals), 0)
        self.assertEqual(
            frappe.db.get_value("POS Invoice", pos_invoice.name, "docstatus"), 1
        )

        return_invoice = None
        # The legacy engine's return handler assumes a Sales Invoice original;
        # the credit-ledger return path is independent of it.
        settings = frappe.get_single("Commission Settings")
        settings.enabled = 0
        settings.save(ignore_permissions=True)
        frappe.clear_document_cache("Commission Settings", "Commission Settings")
        return_invoice = self._build_pos_return(pos_invoice)
        return_invoice.submit()
        reversals = frappe.get_all(
            "Sales Credit Event",
            filters={
                "event_type": "Reversal",
                "reverses_event": ["in", [original.event_key for original in originals]],
            },
            fields=["name", "credited_amount", "reverses_event"],
        )
        self.assertEqual(len(reversals), len(originals))
        originals = frappe.get_all(
            "Sales Credit Event",
            filters={"source_doctype": "POS Invoice", "source_document": pos_invoice.name, "event_type": "Credit"},
            fields=["event_key"],
        )
        original_keys = [o.event_key for o in originals]
        placeholders = ", ".join(["%s"] * len(original_keys)) if original_keys else "%s"
        params = (pos_invoice.name,) + tuple(original_keys) if original_keys else (pos_invoice.name,)
        query = (
            "select coalesce(sum(credited_amount), 0) from `tabSales Credit Event` "
            "where source_document = %s"
            + (" or reverses_event in (" + placeholders + ")" if original_keys else "")
        )
        net = frappe.db.sql(query, params)[0][0]
        self.assertAlmostEqual(flt(net), 0, places=2)

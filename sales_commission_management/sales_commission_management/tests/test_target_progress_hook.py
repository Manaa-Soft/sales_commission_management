"""Hook-level acceptance: create_invoice_target_progress_events really inserts.

The unit lifecycle tests mock insert_progress_event, so they prove the payload
identity but not that the hook persists an event before any Commission Entry
exists. This integration test keeps the real DB insert, the real plan/target
loading and the real credit calculation; only the invoice-side boundaries are
mocked. It runs in a rolled-back transaction and creates whatever fixtures a
fresh site lacks, so it executes rather than skipping in CI.
"""

from types import SimpleNamespace
from unittest.mock import patch

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import target_progress as tp


class TestInvoiceHookInsertsProgressEvent(_BaseTestCase):
    def _first(self, doctype, **filters):
        names = frappe.get_all(
            doctype,
            filters=filters or None,
            limit=1,
            pluck="name",
            order_by="name asc",
        )
        return names[0] if names else None

    def _ensure_company(self):
        company = self._first("Company")
        if company:
            return company
        return frappe.get_doc({
            "doctype": "Company",
            "company_name": "Hook Test Company",
            "abbr": "HTC",
            "default_currency": "USD",
            "country": "United States",
            "chart_of_accounts": "Standard",
        }).insert(ignore_permissions=True).name

    def _ensure_fiscal_year(self):
        today = frappe.utils.getdate(frappe.utils.nowdate())
        covering = frappe.get_all(
            "Fiscal Year",
            filters={"year_start_date": ["<=", today], "year_end_date": [">=", today]},
            limit=1,
        )
        if covering:
            return
        frappe.get_doc({
            "doctype": "Fiscal Year",
            "year": str(today.year),
            "year_start_date": "{0}-01-01".format(today.year),
            "year_end_date": "{0}-12-31".format(today.year),
        }).insert(ignore_permissions=True)

    def _ensure_sales_person(self):
        sales_person = self._first("Sales Person", is_group=0)
        if sales_person:
            return sales_person
        if not self._first("Sales Person", is_group=1):
            frappe.get_doc({
                "doctype": "Sales Person",
                "sales_person_name": "Hook Test Group",
                "is_group": 1,
            }).insert(ignore_permissions=True)
        return frappe.get_doc({
            "doctype": "Sales Person",
            "sales_person_name": "Hook Test SP",
        }).insert(ignore_permissions=True).name

    def _ensure_item(self):
        item = self._first("Item")
        if item:
            return item
        if not self._first("UOM"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"}).insert(
                ignore_permissions=True
            )
        uom = self._first("UOM")
        item_group = self._first("Item Group", is_group=1) or self._first("Item Group")
        if not item_group:
            item_group = frappe.get_doc({
                "doctype": "Item Group",
                "item_group_name": "All Item Groups",
                "is_group": 1,
                "parent_item_group": "",
            }).insert(ignore_permissions=True).name
        return frappe.get_doc({
            "doctype": "Item",
            "item_code": "HOOK-TEST-ITEM",
            "item_name": "Hook Test Item",
            "item_group": item_group,
            "stock_uom": uom,
            "is_stock_item": 0,
        }).insert(ignore_permissions=True).name

    def _ensure_customer(self):
        customer = self._first("Customer")
        if customer:
            return customer
        customer_group = self._first("Customer Group", is_group=0)
        if not customer_group:
            customer_group = frappe.get_doc({
                "doctype": "Customer Group",
                "customer_group_name": "Hook Test CG",
                "parent_customer_group": self._first("Customer Group", is_group=1),
                "is_group": 0,
            }).insert(ignore_permissions=True).name
        return frappe.get_doc({
            "doctype": "Customer",
            "customer_name": "Hook Test Customer",
            "customer_type": "Company",
            "customer_group": customer_group,
        }).insert(ignore_permissions=True).name

    def _ensure_invoice(self):
        invoice = self._first("Sales Invoice", docstatus=1)
        if invoice:
            return invoice
        for name, selling, buying in (
            ("Standard Selling", 1, 0),
            ("Standard Buying", 0, 1),
        ):
            if not frappe.db.exists("Price List", name):
                frappe.get_doc({
                    "doctype": "Price List",
                    "price_list_name": name,
                    "selling": selling,
                    "buying": buying,
                    "currency": self.currency,
                    "enabled": 1,
                }).insert(ignore_permissions=True)
        # Draft on purpose: the hook only needs an existing source document,
        # and a draft avoids firing submit hooks on the test invoice.
        return frappe.get_doc({
            "doctype": "Sales Invoice",
            "customer": self.customer,
            "company": self.company,
            "posting_date": frappe.utils.nowdate(),
            "set_posting_time": 1,
            "currency": self.currency,
            "conversion_rate": 1,
            "selling_price_list": "Standard Selling",
            "price_list_currency": self.currency,
            "plc_conversion_rate": 1,
            "items": [{"item_code": self.item, "qty": 1, "rate": 100}],
        }).insert(ignore_permissions=True).name

    def setUp(self):
        super().setUp()
        self.company = self._ensure_company()
        self.currency = frappe.get_cached_value(
            "Company", self.company, "default_currency"
        )
        self._ensure_fiscal_year()
        self.sales_person = self._ensure_sales_person()
        self.item = self._ensure_item()
        self.customer = self._ensure_customer()
        self.invoice = self._ensure_invoice()
        self.plan = frappe.get_doc(
            {
                "doctype": "Commission Plan",
                "plan_name": "_Test Hook Plan " + frappe.generate_hash(length=6),
                "company": self.company,
                "enabled": 1,
                "applies_to": "All",
                "earning_event": "On Payment",
                "targets": [
                    {
                        "beneficiary_type": "Sales Person",
                        "sales_person": self.sales_person,
                        "target_metric": "Net Sales",
                        "target_value": 1000,
                        "target_currency": self.currency,
                        "period_type": "Monthly",
                        "target_credit_method": "Full Value",
                        "target_qualification_basis": "Matched Commission Component",
                    }
                ],
            }
        ).insert(ignore_permissions=True)

    def _doc(self):
        return frappe._dict(
            doctype="Sales Invoice",
            name=self.invoice,
            docstatus=1,
            company=self.company,
            currency=self.currency,
            posting_date=frappe.utils.nowdate(),
            items=[
                SimpleNamespace(
                    name="ROW-HOOK", item_code=self.item, item_group=None,
                    grant_commission=1, qty=1, rate=100, net_amount=100, uom="Nos",
                )
            ],
        )

    def _run_hook(self, capture=None):
        real_insert = tp.insert_progress_event

        def _insert(payload):
            if capture is not None:
                capture.append(
                    tp._immutable_payload_for_compare(frappe._dict(payload))
                )
                return frappe._dict(payload)
            return real_insert(payload)

        with patch.object(tp, "_load_v7_item_snapshot", return_value=None), \
             patch.object(tp, "_resolve_active_plans_for_doc", return_value=[frappe._dict(name=self.plan.name)]), \
             patch.object(tp, "_resolve_source_attribution", return_value={"sales_person_allocations": {self.sales_person: 100}, "partner_info": None}), \
             patch.object(tp, "_throw_if_ambiguous_attribution"), \
             patch.object(tp, "insert_progress_event", side_effect=_insert), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_eligible_commission_rule", return_value=SimpleNamespace(name="R-HOOK")):
            tp.create_invoice_target_progress_events(self._doc())

    def test_hook_inserts_event_once_before_any_commission_entry(self):
        filters = {"source_document": self.invoice, "commission_plan": self.plan.name}
        entries_before = frappe.db.count("Commission Entry", {"source_name": self.invoice})
        self._run_hook()
        event_name = frappe.get_all(
            "Commission Target Progress Event", filters=filters, pluck="name"
        )[0]
        stored = tp._immutable_payload_for_compare(
            frappe.get_doc("Commission Target Progress Event", event_name)
        )
        replay = []
        self._run_hook(capture=replay)
        # A replay must rebuild the exact same immutable payload.
        diffs = {
            key: {"stored": stored.get(key), "replay": replay[0].get(key)}
            for key in replay[0]
            if key in stored and stored.get(key) != replay[0].get(key)
        }
        self.assertEqual(diffs, {})
        # Replaying the hook is idempotent, not a duplicate credit.
        self._run_hook()
        self.assertEqual(frappe.db.count("Commission Target Progress Event", filters), 1)
        # On Payment: the target event exists although no Commission Entry was created.
        self.assertEqual(
            frappe.db.count("Commission Entry", {"source_name": self.invoice}),
            entries_before,
        )

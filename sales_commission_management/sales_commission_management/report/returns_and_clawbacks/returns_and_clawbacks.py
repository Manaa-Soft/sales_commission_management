# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from sales_commission_management.sales_commission_management.report_utils import convert_to_company_currency
from frappe import _
from frappe.utils import flt


def execute(filters=None):
    filters = filters or {}
    _cols = get_columns()
    _data = get_data(filters)
    return _cols, _data


def get_columns():
    return [
        {
            "fieldname": "posting_date",
            "label": _("Date"),
            "fieldtype": "Date",
            "width": 100,
        },
        {
            "fieldname": "event_type",
            "label": _("Event Type"),
            "fieldtype": "Data",
            "width": 130,
        },
        {
            "fieldname": "original_invoice",
            "label": _("Original Invoice"),
            "fieldtype": "Link",
            "options": "Sales Invoice",
            "width": 140,
        },
        {
            "fieldname": "return_invoice",
            "label": _("Return Invoice"),
            "fieldtype": "Link",
            "options": "Sales Invoice",
            "width": 140,
        },
        {
            "fieldname": "beneficiary_type",
            "label": _("Beneficiary Type"),
            "fieldtype": "Data",
            "width": 120,
        },
        {
            "fieldname": "beneficiary",
            "label": _("Beneficiary"),
            "fieldtype": "Data",
            "width": 140,
        },
        {
            "fieldname": "item_code",
            "label": _("Item"),
            "fieldtype": "Link",
            "options": "Item",
            "width": 140,
        },
        {
            "fieldname": "original_commission",
            "label": _("Original Commission"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 130,
        },
        {
            "fieldname": "clawback_amount",
            "label": _("Clawback Amount"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 130,
        },
        {
            "fieldname": "ratio",
            "label": _("Ratio"),
            "fieldtype": "Percent",
            "width": 80,
        },
        {
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 130,
        },
        {
            "fieldname": "status",
            "label": _("Status"),
            "fieldtype": "Data",
            "width": 100,
        },
        {
            "fieldname": "company_currency",
            "label": _("Company Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },

    ]


def get_data(filters):
    flt_filters = {"event_type": ["in", ["Return Adjustment", "Cancellation Reversal"]], "docstatus": 1}
    if filters.get("company"):
        flt_filters["company"] = filters["company"]
    if filters.get("from_date"):
        flt_filters["posting_date"] = [">=", filters["from_date"]]
    if filters.get("to_date"):
        if "posting_date" in flt_filters and isinstance(
            flt_filters["posting_date"], list
        ):
            flt_filters["posting_date"] = [
                "between",
                [filters["from_date"], filters["to_date"]],
            ]
        else:
            flt_filters["posting_date"] = ["<=", filters["to_date"]]
    if filters.get("event_type"):
        flt_filters["event_type"] = filters["event_type"]

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "posting_date",
            "event_type",
            "original_invoice",
            "return_invoice",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "item_code",
            "commission_currency",
            "company_currency",
            "commission_to_company_rate",
            "earned_commission",
            "original_entry",
            "status",
        ],
        limit_page_length=0,
    )

    data = []
    for r in rows:
        # look up original commission amount
        orig_commission_company = None
        orig_currency = r.commission_currency
        orig_commission_company = None
        fx_complete = False
        if r.original_entry:
            try:
                orig = frappe.get_doc("Commission Entry", r.original_entry)
                orig_currency = orig.commission_currency or orig_currency
                orig_commission_company = convert_to_company_currency(
                    orig.earned_commission, orig.commission_to_company_rate,
                    orig_currency, r.company_currency
                )
            except Exception:
                # A missing original entry must not abort the whole report.
                # The ratio remains blank and the row is marked FX-incomplete.
                orig_commission_company = None
        clawback_company = convert_to_company_currency(
            r.earned_commission, r.commission_to_company_rate,
            r.commission_currency, r.company_currency
        )
        fx_complete = orig_commission_company is not None and clawback_company is not None
        ratio = (
            abs(clawback_company) / abs(orig_commission_company) * 100.0
            if fx_complete and orig_commission_company else 0.0
        )
        data.append(
            {
                "posting_date": r.posting_date,
                "event_type": r.event_type,
                "original_invoice": r.original_invoice,
                "return_invoice": r.return_invoice,
                "beneficiary_type": r.beneficiary_type,
                "beneficiary": r.sales_person or r.sales_partner or "(group)",
                "item_code": r.item_code,
                "commission_currency": r.commission_currency,
                "company_currency": r.company_currency,
                "currency": r.company_currency,
                "original_commission": flt(orig_commission_company) if orig_commission_company is not None else None,
                "clawback_amount": flt(clawback_company) if clawback_company is not None else None,
                "ratio": flt(ratio) if fx_complete else None,
                "fx_status": _("Complete") if fx_complete else _("Missing FX snapshot"),
                "status": r.status,
            }
        )
    return data

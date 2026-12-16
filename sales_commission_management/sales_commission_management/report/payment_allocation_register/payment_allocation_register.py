# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from sales_commission_management.sales_commission_management.report_utils import convert_to_company_currency
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _expand_sales_person,
)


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
            "fieldname": "sales_invoice",
            "label": _("Invoice"),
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
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 130,
        },
        {
            "fieldname": "earned_commission",
            "label": _("Earned"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "paid_amount",
            "label": _("Paid"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 100,
        },
        {
            "fieldname": "paid_delta",
            "label": _("Allocation"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 100,
        },
        {
            "fieldname": "outstanding_amount",
            "label": _("Outstanding"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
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
    flt_filters = {"docstatus": 1}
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
    if filters.get("sales_person"):
        expanded = _expand_sales_person(filters["sales_person"])
        if len(expanded) == 1:
            flt_filters["sales_person"] = expanded[0]
        else:
            flt_filters["sales_person"] = ["in", expanded]

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "posting_date",
            "sales_invoice",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "commission_currency",
            "company_currency",
            "commission_to_company_rate",
            "earned_commission",
            "paid_amount",
            "paid_delta",
            "outstanding_amount",
            "status",
        ],
        order_by="posting_date asc",
        limit_page_length=0,
    )

    data = []
    for r in rows:
        data.append(
            {
                "posting_date": r.posting_date,
                "sales_invoice": r.sales_invoice,
                "beneficiary_type": r.beneficiary_type,
                "beneficiary": r.sales_person or r.sales_partner,
                "commission_currency": r.commission_currency,
                "company_currency": r.company_currency,
                "currency": r.company_currency,
                "earned_commission": convert_to_company_currency(r.earned_commission, r.commission_to_company_rate, r.commission_currency, r.company_currency),
                "paid_amount": convert_to_company_currency(r.paid_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency),
                "paid_delta": convert_to_company_currency(r.paid_delta, r.commission_to_company_rate, r.commission_currency, r.company_currency),
                "outstanding_amount": convert_to_company_currency(r.outstanding_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency),
                "fx_status": _("Complete") if (r.commission_currency == r.company_currency or flt(r.commission_to_company_rate) > 0) else _("Missing FX snapshot"),
                "status": r.status,
            }
        )
    return data

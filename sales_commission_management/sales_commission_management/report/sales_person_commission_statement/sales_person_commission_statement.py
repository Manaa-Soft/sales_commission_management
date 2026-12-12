# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _expand_sales_person,
)


def execute(filters=None):
    filters = filters or {}
    columns = get_columns()
    data = get_data(filters)
    for _row in (data or []):
        if isinstance(_row, dict):
            _row['currency'] = (_row.get('commission_currency') or _row.get('company_currency') or _row.get('transaction_currency') or (frappe.get_cached_value('Company', _row.get('company') or (filters or {}).get('company'), 'default_currency') if (_row.get('company') or (filters or {}).get('company')) else None) or (filters or {}).get('currency') or 'USD')
    return columns, data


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
            "fieldname": "event_type",
            "label": _("Event"),
            "fieldtype": "Data",
            "width": 120,
        },
        {
            "fieldname": "item_code",
            "label": _("Item"),
            "fieldtype": "Link",
            "options": "Item",
            "width": 140,
        },
        {
            "fieldname": "commission_basis",
            "label": _("Basis"),
            "fieldtype": "Data",
            "width": 100,
        },
        {
            "fieldname": "earned_commission",
            "label": _("Earned"),
            "fieldtype": "Currency",
            "options": "currency",
            "width": 110,
        },
        {
            "fieldname": "paid_amount",
            "label": _("Paid"),
            "fieldtype": "Currency",
            "options": "currency",
            "width": 100,
        },
        {
            "fieldname": "outstanding_amount",
            "label": _("Outstanding"),
            "fieldtype": "Currency",
            "options": "currency",
            "width": 110,
        },
        {
            "fieldname": "status",
            "label": _("Status"),
            "fieldtype": "Data",
            "width": 100,
        },
        {
            "fieldname": "currency",
            "label": _("Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },

    ]


def get_data(filters):
    flt_filters = {"beneficiary_type": "Sales Person", "docstatus": 1}
    if filters.get("sales_person"):
        expanded = _expand_sales_person(filters["sales_person"])
        if len(expanded) == 1:
            flt_filters["sales_person"] = expanded[0]
        else:
            flt_filters["sales_person"] = ["in", expanded]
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

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "posting_date",
            "sales_invoice",
            "event_type",
            "item_code",
            "commission_basis",
            "earned_commission",
            "paid_amount",
            "outstanding_amount",
            "status",
        ],
        order_by="posting_date asc",
        limit_page_length=0,
    )
    return rows

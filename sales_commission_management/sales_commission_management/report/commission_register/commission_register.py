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
            "label": _("Posting Date"),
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
            "fieldname": "sales_invoice",
            "label": _("Sales Invoice"),
            "fieldtype": "Link",
            "options": "Sales Invoice",
            "width": 140,
        },
        {
            "fieldname": "original_entry",
            "label": _("Original Entry"),
            "fieldtype": "Link",
            "options": "Commission Entry",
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
            "fieldname": "item_group",
            "label": _("Item Group"),
            "fieldtype": "Link",
            "options": "Item Group",
            "width": 120,
        },
        {
            "fieldname": "commission_basis",
            "label": _("Basis"),
            "fieldtype": "Data",
            "width": 100,
        },
        {
            "fieldname": "commission_rate",
            "label": _("Rate %"),
            "fieldtype": "Percent",
            "width": 80,
        },
        {
            "fieldname": "transaction_basis_amount",
            "label": _("Basis Amount (Txn)"),
            "fieldtype": "Currency",
            "options": "transaction_currency",
            "width": 120,
        },
        {
            "fieldname": "company_basis_amount",
            "label": _("Basis Amount (Company)"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 130,
        },
        {
            "fieldname": "earned_commission",
            "label": _("Commission"),
            "fieldtype": "Currency",
            "options": "commission_currency",
            "width": 110,
        },
        {
            "fieldname": "status",
            "label": _("Status"),
            "fieldtype": "Data",
            "width": 100,
        },
        {
            "fieldname": "company",
            "label": _("Company"),
            "fieldtype": "Link",
            "options": "Company",
            "width": 120,
        },
        {
            "fieldname": "currency",
            "label": _("Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },
        {
            "fieldname": "transaction_currency",
            "label": _("Transaction Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },
        {
            "fieldname": "company_currency",
            "label": _("Company Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },
        {
            "fieldname": "commission_currency",
            "label": _("Commission Currency"),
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
        # combine with from_date if both present
        if (
            "posting_date" in flt_filters
            and isinstance(flt_filters["posting_date"], list)
            and flt_filters["posting_date"][0] == ">="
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
    if filters.get("sales_partner"):
        flt_filters["sales_partner"] = filters["sales_partner"]
    if filters.get("item_code"):
        flt_filters["item_code"] = filters["item_code"]
    if filters.get("item_group"):
        flt_filters["item_group"] = filters["item_group"]
    if filters.get("commission_plan"):
        flt_filters["plan"] = filters["commission_plan"]
    if filters.get("status"):
        flt_filters["status"] = filters["status"]
    if filters.get("event_type"):
        flt_filters["event_type"] = filters["event_type"]

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "posting_date",
            "event_type",
            "sales_invoice",
            "original_entry",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "item_code",
            "item_group",
            "commission_basis",
            "commission_rate",
            "transaction_basis_amount",
            "company_basis_amount",
            "earned_commission",
            "status",
            "company",
            "commission_currency",
            "company_currency",
            "transaction_currency",
        ],
        order_by="posting_date desc",
        limit_page_length=0,
    )

    data = []
    for r in rows:
        data.append(
            {
                "posting_date": r.posting_date,
                "event_type": r.event_type,
                "sales_invoice": r.sales_invoice,
                "original_entry": r.original_entry,
                "beneficiary_type": r.beneficiary_type,
                "beneficiary": r.sales_person or r.sales_partner or "(group)",
                "item_code": r.item_code,
                "item_group": r.item_group,
                "commission_basis": r.commission_basis,
                "commission_rate": r.commission_rate,
                "transaction_basis_amount": r.transaction_basis_amount,
                "company_basis_amount": r.company_basis_amount,
                "earned_commission": r.earned_commission,
                "status": r.status,
                "company": r.company,
                "transaction_currency": r.transaction_currency or r.commission_currency,
                "company_currency": r.company_currency,
                "commission_currency": r.commission_currency,
                "currency": r.company_currency or r.commission_currency,
            }
        )
    return data

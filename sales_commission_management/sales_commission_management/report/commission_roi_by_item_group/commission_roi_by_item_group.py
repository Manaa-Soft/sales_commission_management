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
            "fieldname": "item_group",
            "label": _("Item Group"),
            "fieldtype": "Link",
            "options": "Item Group",
            "width": 160,
        },
        {
            "fieldname": "company",
            "label": _("Company"),
            "fieldtype": "Link",
            "options": "Company",
            "width": 120,
        },
        {
            "fieldname": "sales",
            "label": _("Sales"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "gp",
            "label": _("Gross Profit"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "commission",
            "label": _("Commission"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "roi",
            "label": _("ROI (GP / Commission)"),
            "fieldtype": "Float",
            "width": 130,
        },
        {
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 150,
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
    if filters.get("item_group"):
        flt_filters["item_group"] = filters["item_group"]

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "item_group",
            "company",
            "company_currency",
            "commission_currency",
            "commission_to_company_rate",
            "source_name",
            "source_row",
            "event_type",
            "company_basis_amount",
            "earned_commission",
            "commission_basis",
        ],
        limit_page_length=0,
    )

    agg = {}
    for r in rows:
        key = (r.item_group or _("(none)"), r.company, r.company_currency)
        a = agg.setdefault(
            key,
            {
                "item_group": r.item_group,
                "company": r.company,
                "company_currency": r.company_currency,
                "sales": 0.0,
                "gp": 0.0,
                "commission": 0.0,
                "fx_complete": True,
                "seen_basis": set(),
            },
        )
        commission_company = convert_to_company_currency(
            r.earned_commission, r.commission_to_company_rate,
            r.commission_currency, r.company_currency
        )
        if commission_company is None:
            a["fx_complete"] = False
        else:
            a["commission"] += commission_company

        source_key = (r.company, r.source_name, r.source_row, r.event_type)
        if source_key not in a["seen_basis"]:
            a["seen_basis"].add(source_key)
            if r.commission_basis == "Gross Profit":
                a["gp"] += flt(r.company_basis_amount)
            elif r.commission_basis == "Net Total":
                a["sales"] += flt(r.company_basis_amount)

    data = []
    for a in agg.values():
        roi = (a["gp"] / a["commission"]) if a["commission"] else 0.0
        data.append(
            {
                "item_group": a["item_group"],
                "company": a["company"],
                "company_currency": a["company_currency"],
                "currency": a["company_currency"],
                "sales": flt(a["sales"]),
                "gp": flt(a["gp"]),
                "commission": flt(a["commission"]) if a["fx_complete"] else None,
                "roi": flt(roi) if a["fx_complete"] else None,
                "fx_status": _("Complete") if a["fx_complete"] else _("Missing FX snapshot"),
            }
        )
    data.sort(key=lambda d: -(d.get("roi") or 0.0))
    return data

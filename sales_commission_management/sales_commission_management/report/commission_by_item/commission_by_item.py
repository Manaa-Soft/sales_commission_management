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
            "fieldname": "item_code",
            "label": _("Item"),
            "fieldtype": "Link",
            "options": "Item",
            "width": 160,
        },
        {
            "fieldname": "item_group",
            "label": _("Item Group"),
            "fieldtype": "Link",
            "options": "Item Group",
            "width": 140,
        },
        {
            "fieldname": "company",
            "label": _("Company"),
            "fieldtype": "Link",
            "options": "Company",
            "width": 120,
        },
        {"fieldname": "qty", "label": _("Qty"), "fieldtype": "Float", "width": 80},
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
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 130,
        },
        {
            "fieldname": "total_basis",
            "label": _("Total Basis"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "total_commission",
            "label": _("Total Commission"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 130,
        },
        {
            "fieldname": "pct_of_total",
            "label": _("% of Total"),
            "fieldtype": "Percent",
            "width": 90,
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
    if filters.get("item_code"):
        flt_filters["item_code"] = filters["item_code"]
    if filters.get("item_group"):
        flt_filters["item_group"] = filters["item_group"]

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "item_code",
            "item_group",
            "source_name",
            "source_row",
            "event_type",
            "source_qty",
            "commission_basis",
            "commission_rate",
            "commission_currency",
            "company",
            "company_currency",
            "commission_to_company_rate",
            "company_basis_amount",
            "earned_commission",
        ],
        limit_page_length=0,
    )

    agg = {}
    # Sales quantity/basis must be counted once per invoice item row and event
    # (not once per beneficiary), while commission is summed across beneficiaries.
    seen_sales = set()
    for r in rows:
        key = (r.item_code, r.company, r.company_currency)
        a = agg.setdefault(
            key,
            {
                "item_code": r.item_code,
                "item_group": r.item_group,
                "qty": 0.0,
                "basis": r.commission_basis,
                "rate": flt(r.commission_rate),
                "total_basis": 0.0,
                "total_commission": 0.0,
                "company": r.company,
                "company_currency": r.company_currency,
                "fx_complete": True,
            },
        )
        sales_key = (r.company, r.source_name, r.source_row, r.event_type)
        if sales_key not in seen_sales:
            seen_sales.add(sales_key)
            a["qty"] += flt(r.source_qty)
            a["total_basis"] += flt(r.company_basis_amount)
        company_commission = convert_to_company_currency(
            r.earned_commission, r.commission_to_company_rate,
            r.commission_currency, r.company_currency
        )
        if company_commission is None:
            a["fx_complete"] = False
        else:
            a["total_commission"] += company_commission

    grand_by_company_currency = {}
    for a in agg.values():
        group_key = (a["company"], a["company_currency"])
        grand_by_company_currency[group_key] = grand_by_company_currency.get(group_key, 0.0) + a["total_commission"]
    data = []
    for a in agg.values():
        data.append(
            {
                "item_code": a["item_code"],
                "item_group": a["item_group"],
                "qty": flt(a["qty"]),
                "commission_basis": a["basis"],
                "commission_rate": a["rate"],
                "company": a.get("company"),
                "company_currency": a.get("company_currency"),
                "currency": a.get("company_currency"),
                "total_basis": flt(a["total_basis"]),
                "total_commission": flt(a["total_commission"]) if a["fx_complete"] else None,
                "fx_status": _("Complete") if a["fx_complete"] else _("Missing FX snapshot"),
                "pct_of_total": flt(a["total_commission"] / (grand_by_company_currency.get((a["company"], a["company_currency"])) or 1.0) * 100.0) if a["fx_complete"] else None,
            }
        )
    data.sort(key=lambda d: (d.get("company") or "", d.get("company_currency") or "", -(d.get("total_commission") or 0)))
    return data

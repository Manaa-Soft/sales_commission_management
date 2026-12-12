# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from sales_commission_management.sales_commission_management.report_utils import resolve_currency
from frappe import _
from frappe.utils import flt


def execute(filters=None):
    filters = filters or {}
    _cols = get_columns()
    _data = get_data(filters)
    for _row in (_data or []):
        if isinstance(_row, dict) and 'currency' not in _row:
            _row['currency'] = resolve_currency(filters, _row.get('company'))
    return _cols, _data


def get_columns():
    return [
        {
            "fieldname": "plan",
            "label": _("Commission Plan"),
            "fieldtype": "Link",
            "options": "Commission Plan",
            "width": 160,
        },
        {
            "fieldname": "invoices",
            "label": _("Invoices"),
            "fieldtype": "Int",
            "width": 80,
        },
        {
            "fieldname": "earned",
            "label": _("Earned"),
            "fieldtype": "Currency",
            "options": "currency",
            "width": 110,
        },
        {
            "fieldname": "paid",
            "label": _("Paid"),
            "fieldtype": "Currency",
            "options": "currency",
            "width": 100,
        },
        {
            "fieldname": "outstanding",
            "label": _("Outstanding"),
            "fieldtype": "Currency",
            "options": "currency",
            "width": 110,
        },
        {
            "fieldname": "pct_of_gp",
            "label": _("Commission % of GP"),
            "fieldtype": "Percent",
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

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "plan",
            "sales_invoice",
            "commission_currency",
            "earned_commission",
            "paid_amount",
            "outstanding_amount",
            "company_basis_amount",
            "commission_basis",
        ],
        limit_page_length=0,
    )

    agg = {}
    for r in rows:
        key = (r.plan, r.commission_currency)
        a = agg.setdefault(
            key,
            {
                "plan": r.plan,
                "commission_currency": r.commission_currency,
                "invoices": set(),
                "earned": 0.0,
                "paid": 0.0,
                "outstanding": 0.0,
                "basis": 0.0,
                "gp": 0.0,
            },
        )
        a["invoices"].add(r.sales_invoice)
        a["earned"] += flt(r.earned_commission)
        a["paid"] += flt(r.paid_amount)
        a["outstanding"] += flt(r.outstanding_amount)
        if r.commission_basis == "Gross Profit":
            a["basis"] += flt(r.company_basis_amount)

    data = []
    for a in agg.values():
        pct = (a["earned"] / a["basis"] * 100.0) if a["basis"] else 0.0
        data.append(
            {
                "plan": a["plan"],
                "invoices": len(a["invoices"]),
                "commission_currency": a.get("commission_currency"),
                "earned": flt(a["earned"], 2),
                "paid": flt(a["paid"], 2),
                "outstanding": flt(a["outstanding"], 2),
                "pct_of_gp": flt(pct, 2),
            }
        )
    data.sort(key=lambda d: d["earned"], reverse=True)
    return data

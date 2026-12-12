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
            "fieldname": "plan",
            "label": _("Commission Plan"),
            "fieldtype": "Link",
            "options": "Commission Plan",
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
            "fieldname": "invoices",
            "label": _("Invoices"),
            "fieldtype": "Int",
            "width": 80,
        },
        {
            "fieldname": "earned",
            "label": _("Earned"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "paid",
            "label": _("Paid"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 100,
        },
        {
            "fieldname": "outstanding",
            "label": _("Outstanding"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 130,
        },
        {
            "fieldname": "pct_of_gp",
            "label": _("Commission % of GP"),
            "fieldtype": "Percent",
            "width": 120,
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

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "plan",
            "sales_invoice",
            "source_name",
            "source_row",
            "event_type",
            "commission_currency",
            "company",
            "company_currency",
            "commission_to_company_rate",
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
        key = (r.plan, r.company, r.company_currency)
        a = agg.setdefault(
            key,
            {
                "plan": r.plan,
                "company": r.company,
                "company_currency": r.company_currency,
                "invoices": set(),
                "earned": 0.0,
                "paid": 0.0,
                "outstanding": 0.0,
                "basis": 0.0,
                "gp": 0.0,
                "fx_complete": True,
                "basis_sources": set(),
            },
        )
        a["invoices"].add(r.sales_invoice)
        earned = convert_to_company_currency(r.earned_commission, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        paid = convert_to_company_currency(r.paid_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        outstanding = convert_to_company_currency(r.outstanding_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        if any(value is None for value in (earned, paid, outstanding)):
            a["fx_complete"] = False
        else:
            a["earned"] += earned
            a["paid"] += paid
            a["outstanding"] += outstanding
        if r.commission_basis == "Gross Profit":
            basis_key = (r.source_name, r.source_row, r.event_type)
            if basis_key not in a["basis_sources"]:
                a["basis_sources"].add(basis_key)
                a["basis"] += flt(r.company_basis_amount)

    data = []
    for a in agg.values():
        pct = (a["earned"] / a["basis"] * 100.0) if a["basis"] else 0.0
        data.append(
            {
                "plan": a["plan"],
                "invoices": len(a["invoices"]),
                "company": a.get("company"),
                "company_currency": a.get("company_currency"),
                "currency": a.get("company_currency"),
                "earned": flt(a["earned"]) if a["fx_complete"] else None,
                "paid": flt(a["paid"]) if a["fx_complete"] else None,
                "outstanding": flt(a["outstanding"]) if a["fx_complete"] else None,
                "fx_status": _("Complete") if a["fx_complete"] else _("Missing FX snapshot"),
                "pct_of_gp": flt(pct) if a["fx_complete"] else None,
            }
        )
    data.sort(key=lambda d: -(d.get("earned") or 0.0))
    return data

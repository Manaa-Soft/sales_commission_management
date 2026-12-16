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
            "fieldname": "company",
            "label": _("Company"),
            "fieldtype": "Link",
            "options": "Company",
            "width": 120,
        },
        {
            "fieldname": "cost_center",
            "label": _("Cost Center"),
            "fieldtype": "Link",
            "options": "Cost Center",
            "width": 120,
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
            "company",
            "cost_center",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "commission_currency",
            "company_currency",
            "commission_to_company_rate",
            "earned_commission",
            "paid_amount",
            "outstanding_amount",
        ],
        limit_page_length=0,
    )

    agg = {}
    for r in rows:
        key = (
            r.company,
            r.cost_center,
            r.beneficiary_type,
            r.sales_person or r.sales_partner,
            r.company_currency,
        )
        a = agg.setdefault(
            key,
            {
                "company": r.company,
                "cost_center": r.cost_center,
                "beneficiary_type": r.beneficiary_type,
                "beneficiary": r.sales_person or r.sales_partner,
                "company_currency": r.company_currency,
                "earned": 0.0,
                "paid": 0.0,
                "outstanding": 0.0,
                "fx_complete": True,
            },
        )
        earned = convert_to_company_currency(r.earned_commission, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        paid = convert_to_company_currency(r.paid_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        outstanding = convert_to_company_currency(r.outstanding_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        if any(value is None for value in (earned, paid, outstanding)):
            a["fx_complete"] = False
        else:
            a["earned"] += earned
            a["paid"] += paid
            a["outstanding"] += outstanding

    data = []
    for a in agg.values():
        data.append(
            {
                "company": a["company"],
                "cost_center": a["cost_center"],
                "beneficiary_type": a["beneficiary_type"],
                "beneficiary": a["beneficiary"],
                "company_currency": a.get("company_currency"),
                "currency": a.get("company_currency"),
                "earned": flt(a["earned"]) if a["fx_complete"] else None,
                "paid": flt(a["paid"]) if a["fx_complete"] else None,
                "outstanding": flt(a["outstanding"]) if a["fx_complete"] else None,
                "fx_status": _("Complete") if a["fx_complete"] else _("Missing FX snapshot"),
            }
        )
    data.sort(key=lambda d: -(d.get("earned") or 0.0))
    return data

# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from sales_commission_management.sales_commission_management.report_utils import convert_to_company_currency
from frappe import _
from frappe.utils import flt, getdate, nowdate

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _expand_sales_person,
)


def execute(filters=None):
    filters = filters or {}
    columns = get_columns()
    data = get_data(filters)
    return columns, data


def get_columns():
    return [
        {
            "fieldname": "beneficiary_type",
            "label": _("Type"),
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
            "fieldname": "company",
            "label": _("Company"),
            "fieldtype": "Link",
            "options": "Company",
            "width": 120,
        },
        {
            "fieldname": "earned",
            "label": _("Earned"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "payable_eligible",
            "label": _("Payable Eligible"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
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
            "fieldname": "bucket_0_30",
            "label": _("0-30 Days"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 100,
        },
        {
            "fieldname": "bucket_31_60",
            "label": _("31-60 Days"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 100,
        },
        {
            "fieldname": "bucket_61_90",
            "label": _("61-90 Days"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 100,
        },
        {
            "fieldname": "bucket_90_plus",
            "label": _("90+ Days"),
            "fieldtype": "Currency",
            "options": "company_currency",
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
    flt_filters = {
        "docstatus": 1,
        "status": ["in", ["Accrued", "Payable", "Partially Paid"]],
    }
    if filters.get("company"):
        flt_filters["company"] = filters["company"]
    if filters.get("sales_person"):
        expanded = _expand_sales_person(filters["sales_person"])
        if len(expanded) == 1:
            flt_filters["sales_person"] = expanded[0]
        else:
            flt_filters["sales_person"] = ["in", expanded]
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
            "beneficiary_type",
            "company",
            "company_currency",
            "commission_to_company_rate",
            "sales_person",
            "sales_partner",
            "commission_currency",
            "earned_commission",
            "payable_amount",
            "paid_amount",
            "outstanding_amount",
            "posting_date",
        ],
        limit_page_length=0,
    )

    today = getdate(nowdate())
    agg = {}
    for r in rows:
        bt = r.beneficiary_type
        ben = r.sales_person if bt == "Sales Person" else r.sales_partner
        if not ben:
            ben = "(group)"
        key = (r.company, r.company_currency, bt, ben)
        a = agg.setdefault(
            key,
            {
                "company": r.company,
                "company_currency": r.company_currency,
                "earned": 0.0,
                "fx_complete": True,
                "payable": 0.0,
                "paid": 0.0,
                "outstanding": 0.0,
                "b0": 0.0,
                "b1": 0.0,
                "b2": 0.0,
                "b3": 0.0,
            },
        )
        earned = convert_to_company_currency(r.earned_commission, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        payable = convert_to_company_currency(r.payable_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        paid = convert_to_company_currency(r.paid_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        outstanding = convert_to_company_currency(r.outstanding_amount, r.commission_to_company_rate, r.commission_currency, r.company_currency)
        if any(value is None for value in (earned, payable, paid, outstanding)):
            a["fx_complete"] = False
            continue
        a["earned"] += earned
        # Preserve a legitimate zero payable; do not substitute earned commission.
        a["payable"] += payable
        a["paid"] += paid
        a["outstanding"] += outstanding
        age = (today - getdate(r.posting_date)).days if r.posting_date else 0
        if age <= 30:
            a["b0"] += outstanding
        elif age <= 60:
            a["b1"] += outstanding
        elif age <= 90:
            a["b2"] += outstanding
        else:
            a["b3"] += outstanding

    data = []
    for (company, company_currency, bt, ben), a in agg.items():
        data.append(
            {
                "beneficiary_type": bt,
                "beneficiary": ben,
                "company": company,
                "company_currency": company_currency,
                "currency": company_currency,
                "earned": flt(a["earned"]) if a["fx_complete"] else None,
                "payable_eligible": flt(a["payable"]) if a["fx_complete"] else None,
                "paid": flt(a["paid"]) if a["fx_complete"] else None,
                "outstanding": flt(a["outstanding"]) if a["fx_complete"] else None,
                "bucket_0_30": flt(a["b0"]) if a["fx_complete"] else None,
                "bucket_31_60": flt(a["b1"]) if a["fx_complete"] else None,
                "bucket_61_90": flt(a["b2"]) if a["fx_complete"] else None,
                "bucket_90_plus": flt(a["b3"]) if a["fx_complete"] else None,
                "fx_status": _("Complete") if a["fx_complete"] else _("Missing FX snapshot"),
            }
        )
    data.sort(key=lambda d: -(d.get("outstanding") or 0.0))
    return data

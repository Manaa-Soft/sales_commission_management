# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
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
            "fieldname": "settlement",
            "label": _("Settlement"),
            "fieldtype": "Link",
            "options": "Commission Settlement",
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
            "fieldname": "beneficiary",
            "label": _("Beneficiary"),
            "fieldtype": "Data",
            "width": 140,
        },
        {
            "fieldname": "payable",
            "label": _("Payable"),
            "fieldtype": "Currency",
            "options": "commission_currency",
            "width": 110,
        },
        {
            "fieldname": "settled",
            "label": _("Settled"),
            "fieldtype": "Currency",
            "options": "commission_currency",
            "width": 110,
        },
        {
            "fieldname": "variance",
            "label": _("Variance"),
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

    ]


def get_data(filters):
    flt_filters = {"docstatus": 1, "status": ["!=", "Cancelled"]}
    if filters.get("company"):
        flt_filters["company"] = filters["company"]

    rows = frappe.get_list(
        "Commission Settlement",
        filters=flt_filters,
        fields=[
            "name",
            "sales_person",
            "sales_partner",
            "beneficiary_type",
            "company",
            "commission_currency",
            "total_payable",
            "total_paid",
            "outstanding",
            "status",
        ],
        order_by="creation desc",
        limit_page_length=0,
    )

    data = []
    for r in rows:
        payable = flt(r.total_payable)
        settled = flt(r.total_paid)
        variance = payable - settled
        data.append(
            {
                "settlement": r.name,
                "company": r.company,
                "beneficiary": r.sales_person or r.sales_partner,
                "commission_currency": r.commission_currency,
                "payable": flt(payable),
                "settled": flt(settled),
                "variance": flt(variance),
                "status": r.status,
            }
        )
    return data

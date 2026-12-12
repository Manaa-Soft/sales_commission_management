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
            "fieldname": "sales_person",
            "label": _("Sales Person"),
            "fieldtype": "Link",
            "options": "Sales Person",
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
            "fieldname": "total_sales",
            "label": _("Total Sales"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "total_gp",
            "label": _("Gross Profit"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "total_commission",
            "label": _("Commission"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "commission_pct_gp",
            "label": _("Commission % of GP"),
            "fieldtype": "Percent",
            "width": 130,
        },
        {
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 150,
        },
        {
            "fieldname": "target",
            "label": _("Target"),
            "fieldtype": "Currency",
            "options": "target_currency",
            "width": 110,
        },
        {
            "fieldname": "achievement_pct",
            "label": _("Achievement %"),
            "fieldtype": "Percent",
            "width": 110,
        },
        {
            "fieldname": "target_currency",
            "label": _("Target Currency"),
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

    ]


def get_data(filters):
    flt_filters = {"beneficiary_type": "Sales Person", "docstatus": 1}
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
            "sales_person",
            "company",
            "company_currency",
            "source_name",
            "source_row",
            "event_type",
            "company_basis_amount",
            "commission_basis",
            "earned_commission",
            "commission_currency",
            "commission_to_company_rate",
        ],
        limit_page_length=0,
    )

    # Aggregate commission per sales person
    agg = {}
    import sys as _dbg_sys
    print("DEBUG rows:", len(rows), file=_dbg_sys.stderr)
    for r in rows:
        sp = r.sales_person
        if not sp:
            print("DEBUG sp is None/empty", file=__import__("sys").stderr)
            continue
        print("DEBUG processing:", sp, r.commission_currency, r.commission_to_company_rate, r.earned_commission, file=__import__("sys").stderr)
        key = (r.company, r.company_currency, sp)
        a = agg.setdefault(
            key,
            {
                "sales_person": sp,
                "company": r.company,
                "company_currency": r.company_currency,
                "total_sales": 0.0,
                "total_gp": 0.0,
                "total_commission_company": 0.0,
                "fx_complete": True,
                "basis_sources": set(),
            },
        )
        commission_company = convert_to_company_currency(
            r.earned_commission, r.commission_to_company_rate,
            r.commission_currency, r.company_currency
        )
        if commission_company is None:
            a["fx_complete"] = False
        else:
            a["total_commission_company"] += commission_company
        basis_key = (r.company, r.source_name, r.source_row, r.event_type)
        if basis_key not in a["basis_sources"]:
            a["basis_sources"].add(basis_key)
            if r.commission_basis == "Net Total":
                a["total_sales"] += flt(r.company_basis_amount)
            elif r.commission_basis == "Gross Profit":
                a["total_gp"] += flt(r.company_basis_amount)

    # Look up targets
    for group_key, a in agg.items():
        sp = a["sales_person"]
        try:
            targets = frappe.get_list(
                "Commission Target",
                filters={
                    "beneficiary_type": "Sales Person",
                    "sales_person": sp,
                    "docstatus": 1,
                },
                fields=["target_value", "target_metric", "target_currency"],
                order_by="modified desc",
                limit_page_length=1,
            )
            if targets:
                a["target"] = flt(targets[0].target_value)
                a["target_currency"] = targets[0].get("target_currency")
                metric = (targets[0].get("target_metric") or "").lower()
                base = a["total_gp"] if "gross" in metric else a["total_sales"]
                # Commission Target stores no conversion-rate snapshot. Only
                # compare when target and company currency are identical.
                a["achievement_pct"] = (
                    (base / a["target"] * 100.0)
                    if a["target"] and a["target_currency"] == a["company_currency"]
                    else None
                )
            else:
                a["target"] = 0.0
                a["target_currency"] = None
                a["achievement_pct"] = None
        except Exception:
            a["target"] = 0.0
            a["target_currency"] = None
            a["achievement_pct"] = None

    data = []
    for a in agg.values():
        print("DEBUG agg:", a, file=__import__("sys").stderr)
        _tc = a["total_commission_company"]
        _tg = a["total_gp"]
        print("DEBUG tc:", _tc, "tg:", _tg, file=__import__("sys").stderr)
        pct = (_tc / _tg * 100.0) if _tg else 0.0
        print("DEBUG flt module:", flt.__module__, flt.__name__, file=__import__("sys").stderr)
        _tc_flt = flt(_tc)
        _tg_flt = flt(_tg)
        print("DEBUG tc_flt:", _tc_flt, "tg_flt:", _tg_flt, file=__import__("sys").stderr)
        print("DEBUG type tc:", type(_tc), "val:", _tc, file=__import__("sys").stderr)
        # Try flt without precision
        print("DEBUG flt no prec:", flt(_tc), file=__import__("sys").stderr)
        try:
            print("DEBUG flt(28112):", flt(28112.0), file=__import__("sys").stderr)
        except Exception as e:
            print("DEBUG flt exc:", repr(e), file=__import__("sys").stderr)
        try:
            from frappe.utils import rounded
            print("DEBUG rounded(28112, 2):", rounded(28112.0, 2), file=__import__("sys").stderr)
        except Exception as e:
            print("DEBUG rounded exc:", repr(e), file=__import__("sys").stderr)
        # Try direct
        from frappe.utils import rounded
        print("DEBUG rounded:", rounded(_tc, 2), file=__import__("sys").stderr)
        print("DEBUG system rounding:", frappe.get_system_settings("rounding_method"), file=__import__("sys").stderr)
        data.append(
            {
                "sales_person": a["sales_person"],
                "company": a.get("company"),
                "company_currency": a.get("company_currency"),
                "currency": a.get("company_currency"),
                "total_sales": flt(a["total_sales"]),
                "total_gp": _tg_flt,
                "total_commission": _tc_flt if a["fx_complete"] else None,
                "commission_pct_gp": flt(pct) if a["fx_complete"] else None,
                "target": flt(a.get("target", 0)) if a.get("target_currency") else None,
                "target_currency": a.get("target_currency"),
                "achievement_pct": flt(a["achievement_pct"]) if a.get("achievement_pct") is not None and a["fx_complete"] else None,
                "fx_status": _("Missing FX snapshot") if not a["fx_complete"] else (_("Target currency differs from company currency") if a.get("target_currency") and a.get("target_currency") != a.get("company_currency") else _("Complete")),
            }
        )
    print("DEBUG final data:", data, file=__import__("sys").stderr)
    import sys as _dbg_sys2
    print("DEBUG final data:", data, file=_dbg_sys2.stderr)
    data.sort(key=lambda d: -(d.get("total_commission") or 0.0))
    return data

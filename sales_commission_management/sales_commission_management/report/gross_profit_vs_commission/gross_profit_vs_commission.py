# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt


def execute(filters=None):
    filters = filters or {}
    return get_columns(), get_data(filters)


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
            "fieldname": "sales",
            "label": _("Sales"),
            "fieldtype": "Currency",
            "width": 120,
        },
        {
            "fieldname": "cogs",
            "label": _("COGS"),
            "fieldtype": "Currency",
            "width": 120,
        },
        {
            "fieldname": "gp",
            "label": _("Gross Profit"),
            "fieldtype": "Currency",
            "width": 120,
        },
        {
            "fieldname": "gp_pct",
            "label": _("GP %"),
            "fieldtype": "Percent",
            "width": 90,
        },
        {
            "fieldname": "commission",
            "label": _("Commission"),
            "fieldtype": "Currency",
            "width": 120,
        },
        {
            "fieldname": "commission_pct_gp",
            "label": _("Commission % of GP"),
            "fieldtype": "Percent",
            "width": 130,
        },
    ]


def get_data(filters):
    flt_filters = {"docstatus": 1, "commission_basis": "Gross Profit"}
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
            "source_row",
            "company_basis_amount",
            "earned_commission",
        ],
        limit_page_length=0,
    )

    # Derive sales (and COGS) from the source Sales Invoice item so the GP %
    # is meaningful. company_basis_amount is GP for Gross Profit basis. Dedupe
    # by source_row so multi-beneficiary splits do not repeat the invoice value.
    seen_rows = set()
    source_sales = {}
    for r in rows:
        sr = r.source_row
        if sr and sr not in seen_rows:
            seen_rows.add(sr)
            try:
                base_net = frappe.get_cached_value(
                    "Sales Invoice Item", sr, "base_net_amount"
                )
            except Exception:
                base_net = None
            source_sales[sr] = flt(base_net) if base_net is not None else 0.0

    agg = {}
    seen_sales_keys = set()
    for r in rows:
        key = r.item_group or _("(none)")
        a = agg.setdefault(
            key,
            {
                "item_group": r.item_group,
                "sales": 0.0,
                "cogs": 0.0,
                "gp": 0.0,
                "commission": 0.0,
                "sales_rows": set(),
            },
        )
        a["gp"] += flt(r.company_basis_amount)
        a["commission"] += flt(r.earned_commission)
        sr = r.source_row
        if sr and sr not in a["sales_rows"]:
            a["sales_rows"].add(sr)
            a["sales"] += source_sales.get(sr, 0.0)

    data = []
    for a in agg.values():
        sales = flt(a["sales"])
        gp = flt(a["gp"])
        cogs = sales - gp
        if cogs < 0:
            cogs = 0.0
        gp_pct = (gp / sales * 100.0) if sales else 0.0
        comm_pct = (a["commission"] / gp * 100.0) if gp else 0.0
        data.append(
            {
                "item_group": a["item_group"],
                "sales": flt(sales, 2),
                "cogs": flt(cogs, 2),
                "gp": flt(gp, 2),
                "gp_pct": flt(gp_pct, 2),
                "commission": flt(a["commission"], 2),
                "commission_pct_gp": flt(comm_pct, 2),
            }
        )
    data.sort(key=lambda d: d["gp"], reverse=True)
    return data

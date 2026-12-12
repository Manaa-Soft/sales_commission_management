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
            "fieldname": "cogs",
            "label": _("COGS"),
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
            "fieldname": "gp_pct",
            "label": _("GP %"),
            "fieldtype": "Percent",
            "width": 90,
        },
        {
            "fieldname": "commission",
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
            "fieldname": "cost_source",
            "label": _("Cost Source"),
            "fieldtype": "Data",
            "width": 140,
        },
        {
            "fieldname": "cost_status",
            "label": _("Cost Status"),
            "fieldtype": "Data",
            "width": 110,
        },
        {
            "fieldname": "cost_reason",
            "label": _("Cost Reason"),
            "fieldtype": "Data",
            "width": 180,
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
            "company",
            "company_currency",
            "source_row",
            "source_doctype",
            "source_name",
            "company_basis_amount",
            "earned_commission",
            "commission_currency",
            "commission_to_company_rate",
            "calculation_snapshot",
        ],
        limit_page_length=0,
    )

    # Derive sales (and COGS) from the source invoice item so GP % is meaningful.
    # Dedupe by source identity so multi-beneficiary splits do not repeat values.
    source_sales = {}
    source_cost_meta = {}
    for r in rows:
        sr = r.source_row
        sdt = r.source_doctype or "Sales Invoice"
        sn = r.source_name
        key = (r.company, sdt, sn, sr)
        if sr and key not in source_sales:
            base_net = None
            item_dt = "POS Invoice Item" if sdt == "POS Invoice" else "Sales Invoice Item"
            try:
                base_net = frappe.get_cached_value(item_dt, sr, "base_net_amount")
            except Exception:
                base_net = None
            source_sales[key] = flt(base_net) if base_net is not None else 0.0
        if key not in source_cost_meta:
            meta = {"cost_source": None, "cost_status": None, "cost_reason": None}
            snap = getattr(r, "calculation_snapshot", None)
            if snap:
                try:
                    parsed = frappe.parse_json(snap)
                    cr = (parsed or {}).get("cost_resolution") or {}
                    meta["cost_source"] = cr.get("source")
                    meta["cost_status"] = cr.get("resolution_status")
                    meta["cost_reason"] = cr.get("reason_code")
                except Exception:
                    pass
            source_cost_meta[key] = meta

    agg = {}
    seen_gp_keys = set()
    for r in rows:
        key = (r.item_group or _("(none)"), r.company, r.company_currency)
        a = agg.setdefault(
            key,
            {
                "item_group": r.item_group,
                "company": r.company,
                "company_currency": r.company_currency,
                "sales": 0.0,
                "cogs": 0.0,
                "gp": 0.0,
                "commission_company": 0.0,
                "fx_complete": True,
                "sales_keys": set(),
                "gp_keys": set(),
                "cost_sources": set(),
                "cost_statuses": set(),
                "cost_reasons": set(),
            },
        )
        # Commission is summed across all beneficiaries after conversion into
        # the same company currency used by the gross-profit amounts.
        commission_company = convert_to_company_currency(
            r.earned_commission, r.commission_to_company_rate,
            r.commission_currency, r.company_currency
        )
        if commission_company is None:
            a["fx_complete"] = False
        else:
            a["commission_company"] += commission_company
        src_key = (
            getattr(r, "company", None),
            getattr(r, "source_doctype", None) or "Sales Invoice",
            getattr(r, "source_name", None),
            r.source_row,
        )
        if src_key not in seen_gp_keys:
            seen_gp_keys.add(src_key)
            a["gp"] += flt(r.company_basis_amount)
            a["gp_keys"].add(src_key)
            meta = source_cost_meta.get(src_key) or {}
            if meta.get("cost_source"):
                a["cost_sources"].add(meta.get("cost_source"))
            if meta.get("cost_status"):
                a["cost_statuses"].add(meta.get("cost_status"))
            if meta.get("cost_reason"):
                a["cost_reasons"].add(meta.get("cost_reason"))
        if src_key not in a["sales_keys"]:
            a["sales_keys"].add(src_key)
            a["sales"] += source_sales.get(src_key, 0.0)

    data = []
    for a in agg.values():
        sales = flt(a["sales"])
        gp = flt(a["gp"])
        cogs = sales - gp
        # Do not auto-clamp negative COGS to zero: returns/credits and
        # negative-cost cases must be visible and handled by reporting policy.
        gp_pct = (gp / sales * 100.0) if sales else 0.0
        comm_pct = (a["commission_company"] / gp * 100.0) if gp else 0.0
        data.append(
            {
                "item_group": a["item_group"],
                "sales": flt(sales),
                "cogs": flt(cogs),
                "gp": flt(gp),
                "gp_pct": flt(gp_pct),
                "company": a.get("company"),
                "company_currency": a.get("company_currency"),
                "currency": a.get("company_currency"),
                "commission": flt(a["commission_company"]) if a["fx_complete"] else None,
                "fx_status": _("Complete") if a["fx_complete"] else _("Missing FX snapshot"),
                "commission_pct_gp": flt(comm_pct) if a["fx_complete"] else None,
                "cost_source": ", ".join(sorted(a.get("cost_sources") or [])) or None,
                "cost_status": ", ".join(sorted(a.get("cost_statuses") or [])) or None,
                "cost_reason": ", ".join(sorted(a.get("cost_reasons") or [])) or None,
            }
        )
    data.sort(key=lambda d: (d.get("company") or "", d.get("company_currency") or "", -(d.get("gp") or 0.0)))
    return data

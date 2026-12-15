"""Commission Payable Aging.

Ages the outstanding balance of submitted Commission Entries as of a date,
grouped by beneficiary, plan and commission currency. Read-only.

Buckets are based on the entry posting date: Current (not yet 1 day), 1-30,
31-60, 61-90 and Over 90 days. Only entries with a positive outstanding
amount and docstatus = 1 (submitted) are included: drafts are not payables.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate


_ENTRY_FIELDS = [
    "name",
    "posting_date",
    "company",
    "plan",
    "beneficiary_type",
    "sales_person",
    "sales_partner",
    "commission_currency",
    "outstanding_amount",
]

_BUCKETS = ("current", "days_1_30", "days_31_60", "days_61_90", "over_90")


def _parse_filters(filters):
    filters = filters or {}
    company = filters.get("company")
    if not company:
        frappe.throw(_("Company is required."))
    as_on = filters.get("as_on_date") or nowdate()
    try:
        as_on_date = getdate(as_on)
    except Exception:
        frappe.throw(_("Invalid As On Date: {0}").format(as_on))
    query = {"company": company, "docstatus": 1, "outstanding_amount": [">", 0]}
    for key in ("plan", "beneficiary_type"):
        value = filters.get(key)
        if value:
            query[key] = value
    return query, as_on_date


def _aging_bucket(days):
    """Return the bucket key for an outstanding age in days."""
    days = int(days)
    if days <= 0:
        return "current"
    if days <= 30:
        return "days_1_30"
    if days <= 60:
        return "days_31_60"
    if days <= 90:
        return "days_61_90"
    return "over_90"


def _beneficiary(row):
    if (row.get("beneficiary_type") or "") == "Sales Partner":
        return row.get("sales_partner") or ""
    return row.get("sales_person") or ""


def aggregate_aging(rows, as_on_date):
    """Group entry rows into aging buckets (pure, order-independent)."""
    grouped = {}
    for row in rows or []:
        outstanding = flt(row.get("outstanding_amount"))
        if outstanding <= 0:
            continue
        posting_date = row.get("posting_date")
        if not posting_date:
            frappe.throw(
                _("Commission Entry {0} has no posting date; cannot age it.").format(
                    row.get("name")
                )
            )
        days = (getdate(as_on_date) - getdate(posting_date)).days
        key = (
            row.get("beneficiary_type") or "Sales Person",
            _beneficiary(row),
            row.get("plan") or "",
            row.get("commission_currency") or "",
        )
        entry = grouped.setdefault(
            key,
            {
                "beneficiary_type": key[0],
                "beneficiary": key[1],
                "plan": key[2],
                "currency": key[3],
                "current": 0.0,
                "days_1_30": 0.0,
                "days_31_60": 0.0,
                "days_61_90": 0.0,
                "over_90": 0.0,
                "total_outstanding": 0.0,
                "entries": 0,
            },
        )
        bucket = _aging_bucket(days)
        entry[bucket] = flt(entry[bucket] + outstanding, 2)
        entry["total_outstanding"] = flt(entry["total_outstanding"] + outstanding, 2)
        entry["entries"] += 1
    return [grouped[k] for k in sorted(grouped)]


def get_columns():
    return [
        {"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "beneficiary", "label": _("Beneficiary"), "fieldtype": "Data", "width": 150},
        {"fieldname": "plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
        {"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "width": 90},
        {"fieldname": "current", "label": _("Current"), "fieldtype": "Currency", "options": "currency", "width": 120},
        {"fieldname": "days_1_30", "label": _("1-30 Days"), "fieldtype": "Currency", "options": "currency", "width": 120},
        {"fieldname": "days_31_60", "label": _("31-60 Days"), "fieldtype": "Currency", "options": "currency", "width": 120},
        {"fieldname": "days_61_90", "label": _("61-90 Days"), "fieldtype": "Currency", "options": "currency", "width": 120},
        {"fieldname": "over_90", "label": _("Over 90 Days"), "fieldtype": "Currency", "options": "currency", "width": 120},
        {"fieldname": "total_outstanding", "label": _("Total Outstanding"), "fieldtype": "Currency", "options": "currency", "width": 140},
        {"fieldname": "entries", "label": _("Entries"), "fieldtype": "Int", "width": 80},
    ]


def get_data(filters):
    query, as_on_date = _parse_filters(filters)
    # get_list applies document and User Permission checks.
    rows = frappe.get_list(
        "Commission Entry",
        filters=query,
        fields=_ENTRY_FIELDS,
        order_by="posting_date asc, name asc",
        limit_page_length=0,
    )
    return aggregate_aging(rows, as_on_date)


def execute(filters=None):
    return get_columns(), get_data(filters)

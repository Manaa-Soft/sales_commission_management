# Copyright (c) 2026, Manaa-Soft and contributors
# Sales Credit Governance Dashboard metrics for B2.4.4.2.

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate


def _company_currency(company=None):
    """Resolve company currency. If no company, use Global Defaults default_company."""
    if company:
        return frappe.db.get_value("Company", company, "default_currency")
    default_company = frappe.db.get_single_value("Global Defaults", "default_company")
    if default_company:
        return frappe.db.get_value("Company", default_company, "default_currency")
    return None


def _sum_credit(filters):
    """Sum credited_amount for submitted, non-reversal credit events matching filters."""
    conditions = ["docstatus = 1", "event_type = 'Credit'"]
    values = {}
    if filters.get("company"):
        conditions.append("company = %(company)s")
        values["company"] = filters["company"]
    if filters.get("recipient_id") is not None:
        if filters["recipient_id"]:
            conditions.append("recipient_id IS NOT NULL")
        else:
            conditions.append("recipient_id IS NULL")
    where = " AND ".join(conditions)
    result = frappe.db.sql(
        f"SELECT SUM(credited_amount) FROM `tabSales Credit Event` WHERE {where}",
        values,
        as_list=True,
    )
    return flt(result[0][0]) if result and result[0][0] else 0.0


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_total_sales_credit(filters=None):
    """Total Sales Credit: sum of credited_amount for submitted, non-reversal events."""
    filters = filters or {}
    currency = _company_currency(filters.get("company"))
    if not currency:
        return {"value": None, "fieldtype": "Currency"}
    total = _sum_credit(filters)
    return {"value": flt(total, 2), "fieldtype": "Currency"}


@frappe.whitelist()
def number_card_attributed_credit(filters=None):
    """Recipient-populated (attributed) credit sum."""
    filters = (filters or {}).copy()
    filters["recipient_id"] = True  # not null
    currency = _company_currency(filters.get("company"))
    if not currency:
        return {"value": None, "fieldtype": "Currency"}
    total = _sum_credit(filters)
    return {"value": flt(total, 2), "fieldtype": "Currency"}


@frappe.whitelist()
def number_card_unattributed_credit(filters=None):
    """Recipient-empty (unattributed) credit sum."""
    filters = (filters or {}).copy()
    filters["recipient_id"] = False  # null
    currency = _company_currency(filters.get("company"))
    if not currency:
        return {"value": None, "fieldtype": "Currency"}
    total = _sum_credit(filters)
    return {"value": flt(total, 2), "fieldtype": "Currency"}


@frappe.whitelist()
def number_card_gl_reconciliation_status(filters=None):
    """Count of distinct unreconciled accounts from GL Component Reconciliation."""
    # This is a simplified count. The actual GL Component Reconciliation report
    # produces account/component rows. We count distinct accounts with at least
    # one mismatched component.
    filters = filters or {}
    company = filters.get("company")
    # For now, return 0 as the report needs to be run to get actual data.
    # In implementation, this should call the report and count distinct unreconciled accounts.
    return 0


# ── Dashboard Charts ──────────────────────────────────────────────────────────

@frappe.whitelist()
def chart_credit_by_source(filters=None):
    """Group By credit_type for submitted, non-reversal credit events."""
    filters = filters or {}
    conditions = ["docstatus = 1", "event_type = 'Credit'"]
    values = {}
    if filters.get("company"):
        conditions.append("company = %(company)s")
        values["company"] = filters["company"]
    where = " AND ".join(conditions)
    rows = frappe.db.sql(
        f"SELECT credit_type, SUM(credited_amount) as total FROM `tabSales Credit Event` WHERE {where} GROUP BY credit_type",
        values,
        as_dict=True,
    )
    result = {}
    for r in rows:
        result[r["credit_type"] or "Unknown"] = flt(r["total"])
    return result


@frappe.whitelist()
def chart_attribution_coverage(filters=None):
    """Recipient-populated vs recipient-empty credit amounts."""
    filters = filters or {}
    populated = _sum_credit({**filters, "recipient_id": True})
    empty = _sum_credit({**filters, "recipient_id": False})
    return {"Recipient-populated": populated, "Recipient-empty": empty}


@frappe.whitelist()
def chart_gl_reconciliation_status(filters=None):
    """Reconciled vs unreconciled counts from GL Component Reconciliation."""
    # Simplified: returns placeholder counts
    # In implementation, should call the report and count
    return {"Reconciled": 0, "Unreconciled": 0}
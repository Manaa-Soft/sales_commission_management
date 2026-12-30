# Copyright (c) 2026, Manaa-Soft and contributors
# Sales Credit Governance Dashboard metrics for B2.4.4.2.

import frappe
from frappe import _
from frappe.utils import flt

CREDIT_ROLES = ("System Manager", "Commission Manager", "Accounts Manager")


def _require_credit_access():
    """Server-side authorization for Credit Governance dashboard endpoints."""
    if not set(frappe.get_roles()) & set(CREDIT_ROLES):
        frappe.throw(
            "You are not permitted to view Credit Governance dashboard metrics.",
            frappe.PermissionError,
        )


def _effective_company(filters):
    """Resolve the effective company for currency and filtering.

    Returns None when no company is selected.
    Raises PermissionError when an explicitly selected company is unauthorized.
    """
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    explicitly_selected = bool(company)

    if not company:
        return None

    if not frappe.has_permission("Company", "read", company):
        if explicitly_selected:
            frappe.throw(
                "You are not permitted to access company: " + str(company),
                frappe.PermissionError,
            )
        return None
    return company


def _company_currency(company):
    """Resolve company currency from the given company."""
    if not company:
        return None
    return frappe.db.get_value("Company", company, "default_currency")


def _sum_credit(filters):
    """Sum credited_amount for submitted, non-reversal credit events.

    Applies company filter, currency filter, and reversal exclusion.
    Returns (total, currency) tuple.
    """
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    if not company:
        return 0.0, None

    currency = _company_currency(company)
    if not currency:
        return 0.0, None

    conditions = [
        "docstatus = 1",
        "event_type = 'Credit'",
        "reverses_event IS NULL",
        "company = %(company)s",
        "currency = %(currency)s",
    ]
    values = {"company": company, "currency": currency}

    recipient_filter = filters.get("recipient_id")
    if recipient_filter is True:
        conditions.append("recipient_id IS NOT NULL")
    elif recipient_filter is False:
        conditions.append("recipient_id IS NULL")

    where = " AND ".join(conditions)
    result = frappe.db.sql(
        f"SELECT SUM(credited_amount) FROM `tabSales Credit Event` WHERE {where}",
        values,
        as_list=True,
    )
    total = flt(result[0][0]) if result and result[0][0] else 0.0
    return total, currency


def _currency_precision(currency):
    """Resolve decimal precision from the currency's fraction_units.

    fraction_units represents the number of smallest units in one major unit.
    For example, 100 (cents) -> 2 decimals, 1000 (fils) -> 3 decimals,
    0 (no sub-units) -> 0 decimals. Falls back to system precision for
    non-standard fraction units.
    """
    fraction_units = frappe.db.get_value("Currency", currency, "fraction_units", cache=True)
    if fraction_units is None:
        configured = frappe.db.get_single_value("System Settings", "currency_precision")
        return int(configured) if configured not in (None, "") else 2
    if fraction_units <= 1:
        return 0
    precision = len(str(fraction_units)) - 1
    if 10 ** precision != fraction_units:
        configured = frappe.db.get_single_value("System Settings", "currency_precision")
        return int(configured) if configured not in (None, "") else 2
    return precision


def _format_currency(total, currency):
    """Return a formatted currency string using Frappe's currency-aware formatter.

    Resolves precision from the currency's fraction_units, not the global
    system default. Returns a safe string even when currency is None.
    """
    from frappe.utils import fmt_money
    if not currency:
        return "N/A"
    precision = _currency_precision(currency)
    return fmt_money(total, precision=precision, currency=currency)


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_total_sales_credit(filters=None):
    """Total Sales Credit: sum of credited_amount for submitted, non-reversal events."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    total, currency = _sum_credit(filters)
    if not currency:
        return "N/A"
    # Return formatted string to ensure correct currency display
    return _format_currency(total, currency)


@frappe.whitelist()
def number_card_attributed_credit(filters=None):
    """Recipient-populated credit sum."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    if not isinstance(filters, dict):
        filters = {}
    filters = filters.copy()
    filters["recipient_id"] = True
    total, currency = _sum_credit(filters)
    if not currency:
        return "N/A"
    return _format_currency(total, currency)


@frappe.whitelist()
def number_card_unattributed_credit(filters=None):
    """Recipient-empty credit sum."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    if not isinstance(filters, dict):
        filters = {}
    filters = filters.copy()
    filters["recipient_id"] = False
    total, currency = _sum_credit(filters)
    if not currency:
        return "N/A"
    return _format_currency(total, currency)


@frappe.whitelist()
def number_card_gl_reconciliation_status(filters=None):
    """Count of distinct unreconciled accounts from GL Component Reconciliation report."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    if not company:
        return 0
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    from sales_commission_management.sales_credit_governance.report.gl_component_reconciliation.gl_component_reconciliation import get_data
    rows = get_data({"company": company, "from_date": from_date, "to_date": to_date})
    unreconciled_accounts = set()
    for row in rows:
        if row.get("indent", 0) == 0 and row.get("status") == "Unattributed difference":
            unreconciled_accounts.add(row.get("account"))
    return len(unreconciled_accounts)


# ── Dashboard Charts ──────────────────────────────────────────────────────────

@frappe.whitelist()
def chart_credit_by_source(filters=None):
    """Group By credit_type for submitted, non-reversal credit events."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    if not company:
        return {"labels": [], "datasets": []}
    currency = _company_currency(company)
    if not currency:
        return {"labels": [], "datasets": []}
    conditions = ["docstatus = 1", "event_type = 'Credit'", "reverses_event IS NULL", "company = %(company)s", "currency = %(currency)s"]
    values = {"company": company, "currency": currency}
    where = " AND ".join(conditions)
    rows = frappe.db.sql(
        f"SELECT credit_type, SUM(credited_amount) as total FROM `tabSales Credit Event` WHERE {where} GROUP BY credit_type",
        values,
        as_dict=True,
    )
    result = {}
    for r in rows:
        result[r["credit_type"] or "Unknown"] = flt(r["total"])
    labels = list(result.keys())
    values = list(result.values())
    return {
        "labels": labels,
        "datasets": [{"name": _("Credit"), "values": values}],
    }


@frappe.whitelist()
def chart_attribution_coverage(filters=None):
    """Recipient-populated vs recipient-empty credit amounts."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    if not company:
        return {"labels": [_("Recipient-populated"), _("Recipient-empty")], "datasets": [{"name": _("Credit"), "values": [0, 0]}]}
    populated = _sum_credit({**filters, "recipient_id": True})[0]
    empty = _sum_credit({**filters, "recipient_id": False})[0]
    return {
        "labels": [_("Recipient-populated"), _("Recipient-empty")],
        "datasets": [{"name": _("Credit"), "values": [populated, empty]}],
    }


@frappe.whitelist()
def chart_gl_reconciliation_status(filters=None):
    """Reconciled vs unreconciled counts from GL Component Reconciliation."""
    _require_credit_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    if not company:
        return {"labels": [_("Reconciled"), _("Unreconciled")], "datasets": [{"name": _("Accounts"), "values": [0, 0]}]}
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    from sales_commission_management.sales_credit_governance.report.gl_component_reconciliation.gl_component_reconciliation import get_data
    rows = get_data({"company": company, "from_date": from_date, "to_date": to_date})
    reconciled = set()
    unreconciled = set()
    for row in rows:
        if row.get("indent", 0) == 0:
            account = row.get("account")
            if row.get("status") == "Reconciled":
                reconciled.add(account)
            elif row.get("status") == "Unattributed difference":
                unreconciled.add(account)
    return {
        "labels": [_("Reconciled"), _("Unreconciled")],
        "datasets": [{"name": _("Accounts"), "values": [len(reconciled), len(unreconciled)]}],
    }
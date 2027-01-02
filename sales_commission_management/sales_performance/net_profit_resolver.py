"""Period-level Net Profit resolver (company P&L).

Net Profit is defined as ERPNext does for a Profit and Loss Statement:

    Net Profit = Total Income - Total Expense

for the given company and accounting period. It is a company-level metric and
is never attributed to an individual invoice line.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate


def _company_currency(company):
    try:
        return frappe.get_cached_value("Company", company, "default_currency")
    except Exception:
        return frappe.db.get_value("Company", company, "default_currency")


def resolve_net_profit(
    company,
    from_date,
    to_date,
    finance_book=None,
    dimensions=None,
    as_of_cutoff=None,
):
    """Resolve the Net Profit for a company and period.

    Returns a structured result with amount, currency, resolver version and
    an evidence hash. Company currency only in v1.
    """
    if not company:
        frappe.throw(_("Company is required to resolve Net Profit."))
    if not from_date or not to_date:
        frappe.throw(_("From Date and To Date are required to resolve Net Profit."))

    from_date = getdate(from_date)
    to_date = getdate(to_date)
    if as_of_cutoff:
        cutoff = getdate(as_of_cutoff)
        if cutoff < to_date:
            to_date = cutoff
    if to_date < from_date:
        frappe.throw(_("Invalid Net Profit period: From Date is after To Date."))

    if dimensions:
        return {
            "metric": "Net Profit",
            "company": company,
            "period_from": str(from_date),
            "period_to": str(to_date),
            "amount": 0.0,
            "currency": _company_currency(company),
            "resolution_status": "Unresolved",
            "resolver_version": "net-profit-v1",
            "evidence_hash": None,
            "reason_code": "unsupported_dimensions",
            "message": "Accounting dimensions are not supported by the Net Profit resolver in v1.",
            "filters": {
                "company": company,
                "from_date": str(from_date),
                "to_date": str(to_date),
                "finance_book": finance_book,
                "dimensions": dimensions or {},
            },
        }
    currency = _company_currency(company)
    if not currency:
        return {
            "metric": "Net Profit",
            "company": company,
            "period_from": str(from_date),
            "period_to": str(to_date),
            "amount": 0.0,
            "currency": None,
            "resolution_status": "Unresolved",
            "resolver_version": "net-profit-v1",
            "evidence_hash": None,
            "reason_code": "missing_company_currency",
            "filters": {
                "finance_book": finance_book,
                "dimensions": dimensions or {},
            },
        }

    # Effective accounting filters (kept explicit for cache/evidence identity).
    filters = {
        "company": company,
        "from_date": str(from_date),
        "to_date": str(to_date),
        "finance_book": finance_book,
        "dimensions": dimensions or {},
    }

    # Income and expense totals from posted GL entries, excluding closing entries.
    # Income is credited; Expense is debited.
    conditions = ["ge.company = %(company)s", "ge.posting_date between %(from_date)s and %(to_date)s", "ge.is_cancelled = 0"]
    if finance_book:
        conditions.append("finance_book = %(finance_book)s")
    where = " and ".join(conditions)

    sql = """
        select
            a.root_type as root_type,
            sum(ge.debit) as debit,
            sum(ge.credit) as credit
        from `tabGL Entry` ge
        join `tabAccount` a on a.name = ge.account
        where {where}
          and a.root_type in ('Income', 'Expense')
          and (ge.voucher_type is null or ge.voucher_type != 'Period Closing Voucher')
        group by a.root_type
    """.format(where=where)

    params = {
        "company": company,
        "from_date": from_date,
        "to_date": to_date,
        "finance_book": finance_book,
    }
    try:
        rows = frappe.db.sql(sql, params, as_dict=True) or []
    except Exception as e:
        return {
            "metric": "Net Profit",
            "company": company,
            "period_from": str(from_date),
            "period_to": str(to_date),
            "amount": 0.0,
            "currency": currency,
            "resolution_status": "Error",
            "resolver_version": "net-profit-v1",
            "evidence_hash": None,
            "reason_code": "gl_query_error",
            "message": str(e),
            "filters": filters,
        }

    income = 0.0
    expense = 0.0
    for r in rows:
        root = (r.get("root_type") or "").strip()
        debit = flt(r.get("debit"))
        credit = flt(r.get("credit"))
        if root == "Income":
            income += credit - debit
        elif root == "Expense":
            expense += debit - credit

    amount = flt(income - expense, 6)
    evidence_payload = {
        "metric": "Net Profit",
        "company": company,
        "period_from": str(from_date),
        "period_to": str(to_date),
        "income": flt(income, 6),
        "expense": flt(expense, 6),
        "amount": amount,
        "currency": currency,
        "finance_book": finance_book,
        "dimensions": dimensions or {},
        "resolver_version": "net-profit-v1",
    }
    evidence_hash = hashlib.sha256(
        json.dumps(evidence_payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()

    return {
        "metric": "Net Profit",
        "company": company,
        "period_from": str(from_date),
        "period_to": str(to_date),
        "amount": amount,
        "currency": currency,
        "resolution_status": "Resolved",
        "resolver_version": "net-profit-v1",
        "evidence_hash": evidence_hash,
        "reason_code": None,
        "filters": filters,
        "income": flt(income, 6),
        "expense": flt(expense, 6),
    }
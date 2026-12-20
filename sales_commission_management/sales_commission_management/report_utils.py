"""Shared helpers for report multi-currency support."""

import frappe
from frappe.utils import flt


def resolve_currency(filters=None, company=None, default=None):
    """Resolve a company's presentation currency without relabelling values.

    A report filter named currency must not override the currency that
    belongs to a stored amount. Callers should bind each amount column to its
    own currency field (for example, commission_currency or company_currency).
    """
    company = company or (filters or {}).get("company")
    if company:
        currency = frappe.get_cached_value("Company", company, "default_currency")
        if currency:
            return currency
    return default


def convert_to_company_currency(amount, rate, source_currency=None, company_currency=None):
    """Convert using a saved source-to-company rate.

    rate means company-currency units per one source-currency unit.
    Same-currency amounts are identity conversions. A missing/invalid rate for
    unlike currencies returns None so reports can mark the FX snapshot
    incomplete instead of silently assuming parity.
    """
    if source_currency and company_currency and source_currency == company_currency:
        return flt(amount)

    rate = flt(rate)
    if rate <= 0 or not source_currency or not company_currency:
        return None
    return flt(flt(amount) * rate)


def convert_between_company_rates(
    amount,
    source_to_company_rate,
    target_to_company_rate,
    source_currency=None,
    target_currency=None,
):
    """Convert between two currencies using their saved company rates.

    Both rates use the same direction: company-currency units per one unit of
    the named currency. No current exchange-rate lookup or parity fallback is
    performed.
    """
    if source_currency and target_currency and source_currency == target_currency:
        return flt(amount)

    source_rate = flt(source_to_company_rate)
    target_rate = flt(target_to_company_rate)
    if (
        source_rate <= 0
        or target_rate <= 0
        or not source_currency
        or not target_currency
    ):
        return None
    return flt(flt(amount) * source_rate / target_rate)


def add_currency_to_rows(data, currency):
    """Ensure every row dict has a 'currency' key."""
    if not data:
        return data
    for row in data:
        if isinstance(row, dict) and "currency" not in row:
            row["currency"] = currency
    return data


def resolve_commission_accounts(settings, company):
    """Resolve (accrued liability, payable) commission accounts for a company.

    Applies the company-specific mapping row first, then per-field defaults
    from Commission Settings. Never mixes accounts across companies.
    """
    accrued = None
    payable = None
    if settings:
        for row in getattr(settings, "account_mappings", None) or []:
            if getattr(row, "company", None) == company and _cint_safe(
                getattr(row, "enabled", 1)
            ):
                accrued = (
                    getattr(row, "accrued_commission_payable_account", None) or accrued
                )
                payable = getattr(row, "commission_payable_account", None) or payable
                break
        if not accrued:
            accrued = getattr(settings, "default_accrued_liability_account", None)
        if not payable:
            payable = getattr(settings, "default_commission_payable_account", None)
    return accrued, payable


def _cint_safe(value):
    try:
        return frappe.utils.cint(value)
    except Exception:
        return 1 if value else 0

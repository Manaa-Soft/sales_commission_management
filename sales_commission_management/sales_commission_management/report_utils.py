"""Shared helpers for report multi-currency support."""


import frappe


def resolve_currency(filters=None, company=None, default=None):
    """Resolve the display currency for a report row/company.

    Returns the company's default currency when no explicit currency is
    provided.  Never silently falls back to USD -- a missing currency is a
    data-integrity problem that should surface, not be guessed.
    """
    c = company or (filters.get("company") if filters else None)
    if c:
        cur = frappe.get_cached_value("Company", c, "default_currency")
        if cur:
            return cur
    return default


def add_currency_to_rows(data, currency):
    """Ensure every row dict has a 'currency' key."""
    if not data:
        return data
    for row in data:
        if isinstance(row, dict) and "currency" not in row:
            row["currency"] = currency
    return data


def convert_to_company_currency(amount, rate):
    """Convert an amount to company currency using a stored historical rate.

    Returns None if the rate is missing or invalid (fail-closed).
    """
    import math

    if rate is None:
        return None
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(rate) or rate <= 0:
        return None
    try:
        return float(amount) * rate
    except (TypeError, ValueError):
        return None
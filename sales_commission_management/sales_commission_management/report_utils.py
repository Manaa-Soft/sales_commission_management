"""Shared helpers for report multi-currency support."""


import frappe


def resolve_currency(filters=None, company=None, default="USD"):
    """Resolve the display currency for a report row/company."""
    if filters and filters.get("currency"):
        return filters["currency"]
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

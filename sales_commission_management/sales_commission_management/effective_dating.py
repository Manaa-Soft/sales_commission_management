"""Effective-dated date windows shared by organization and plan records.

Windows are inclusive: a record is effective from ``valid_from`` through
``valid_to``; an empty ``valid_to`` is open-ended. History is read as of a
date - never from today's live settings - so a change in July never rewrites
January.
"""

import frappe
from frappe import _
from frappe.utils import getdate

OPEN_END_DATE = "9999-12-31"


def normalize_window(valid_from, valid_to, doctype=None, name=None):
    """Validate one window and return its inclusive (start, end) dates.

    ``end`` is OPEN_END_DATE when the window is open-ended.
    """
    if not valid_from:
        frappe.throw(_("Valid From is required."))
    start = getdate(valid_from)
    end = getdate(valid_to) if valid_to else getdate(OPEN_END_DATE)
    if end < start:
        frappe.throw(
            _("{0} {1}: Valid To ({2}) cannot be before Valid From ({3}).").format(
                _(doctype or "Record"), name or "", valid_to, valid_from
            )
        )
    return start, end


def effective_filters(on_date, match=None):
    """Return ``(filters, or_filters)`` selecting rows effective on a date."""
    on_date = getdate(on_date)
    filters = dict(match or {})
    filters["valid_from"] = ["<=", on_date]
    return filters, [["valid_to", ">=", on_date], ["valid_to", "is", "not set"]]


def is_effective(row, on_date):
    """True when ``row``'s window covers ``on_date``."""
    on_date = getdate(on_date)
    start = row.get("valid_from")
    end = row.get("valid_to")
    if not start or getdate(start) > on_date:
        return False
    return not end or getdate(end) >= on_date


def find_overlapping(
    doctype,
    match,
    valid_from,
    valid_to,
    exclude_name=None,
    fields=("name",),
    limit=1,
):
    """Rows matching ``match`` whose effective window overlaps the given one."""
    start, end = normalize_window(valid_from, valid_to)
    filters = dict(match or {})
    filters["valid_from"] = ["<=", end]
    if exclude_name:
        filters["name"] = ["!=", exclude_name]
    return frappe.get_all(
        doctype,
        filters=filters,
        or_filters=[["valid_to", ">=", start], ["valid_to", "is", "not set"]],
        fields=list(fields),
        limit=limit,
    )

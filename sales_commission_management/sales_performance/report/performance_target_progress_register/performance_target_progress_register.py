"""Performance Target Progress Register — lineage-aware report (B2.4.3.1)."""

from __future__ import annotations

import frappe
from frappe import _

from sales_commission_management.sales_performance.performance_authorization import (
    assert_read,
    authorized_targets,
)


def execute(filters=None):
    filters = frappe._dict(filters or {})
    assert_read()
    columns = get_columns()
    data, truncated = get_data(filters)
    # report_summary must be a list of dicts (Frappe contract).
    summary = [{"label": _("Truncated"), "value": truncated, "indicator": "orange" if truncated else "green"}]
    message = _("Results truncated; use pagination to view more.") if truncated else None
    return columns, data, message, None, summary


def get_columns():
    return [
        {"fieldname": "name", "label": _("Event ID"), "fieldtype": "Link", "options": "Performance Target Progress Event", "width": 180},
        {"fieldname": "performance_target", "label": _("Performance Target"), "fieldtype": "Link", "options": "Performance Target", "width": 160},
        {"fieldname": "target_owner", "label": _("Target Owner"), "fieldtype": "Data", "width": 140},
        {"fieldname": "logical_key", "label": _("Logical Key"), "fieldtype": "Data", "width": 180},
        {"fieldname": "event_key", "label": _("Event Key"), "fieldtype": "Data", "width": 180},
        {"fieldname": "event_type", "label": _("Event Type"), "fieldtype": "Data", "width": 90},
        {"fieldname": "supersedes_event", "label": _("Supersedes"), "fieldtype": "Link", "options": "Performance Target Progress Event", "width": 160},
        {"fieldname": "reverses_event", "label": _("Reverses"), "fieldtype": "Link", "options": "Performance Target Progress Event", "width": 160},
        {"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
        {"fieldname": "effective_at", "label": _("Effective At"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "recorded_at", "label": _("Recorded At"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "source_doctype", "label": _("Source DocType"), "fieldtype": "Data", "width": 110, "hidden": 1},
        {"fieldname": "source_document", "label": _("Source Document"), "fieldtype": "Dynamic Link", "options": "source_doctype", "width": 150},
        {"fieldname": "source_row", "label": _("Source Row"), "fieldtype": "Data", "width": 150},
        {"fieldname": "attribution_reference", "label": _("Attribution Ref"), "fieldtype": "Data", "width": 160},
        {"fieldname": "source_revision", "label": _("Source Revision"), "fieldtype": "Data", "width": 120},
        {"fieldname": "item_code", "label": _("Item Code"), "fieldtype": "Link", "options": "Item", "width": 120},
        {"fieldname": "metric", "label": _("Metric"), "fieldtype": "Data", "width": 100},
        {"fieldname": "metric_amount", "label": _("Metric Amount"), "fieldtype": "Float", "width": 120},
        {"fieldname": "currency", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 100},
        {"fieldname": "calculation_status", "label": _("Calculation Status"), "fieldtype": "Data", "width": 110},
        {"fieldname": "measurement_run", "label": _("Measurement Run"), "fieldtype": "Link", "options": "Performance Measurement Run", "width": 170},
        {"fieldname": "reason_code", "label": _("Reason Code"), "fieldtype": "Data", "width": 140},
        {"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
        {"fieldname": "owner_type", "label": _("Owner Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "plan_version", "label": _("Plan Version"), "fieldtype": "Link", "options": "Performance Plan Version", "width": 120},
        {"fieldname": "config_hash", "label": _("Config Hash"), "fieldtype": "Data", "width": 120, "hidden": 1},
    ]


def get_data(filters):
    filters = frappe._dict(filters or {})
    user = frappe.session.user

    # Fail-closed: empty authorized scope returns no records.
    allowed = set(authorized_targets(user))
    if not allowed:
        return [], False

    # Build conditions.
    conditions = []
    values = {}
    for key in ("company", "performance_target", "owner_type", "target_owner",
                "source_document", "item_code", "event_type", "calculation_status",
                "source_doctype"):
        if filters.get(key):
            conditions.append(f"{key} = %({key})s")
            values[key] = filters[key]

    # Enforce authorized target scope — never widen.
    if filters.get("performance_target"):
        if filters["performance_target"] not in allowed:
            return [], False
    else:
        conditions.append("performance_target IN %(allowed_targets)s")
        values["allowed_targets"] = tuple(allowed)

    if filters.get("from_date"):
        conditions.append("posting_date >= %(from_date)s")
        values["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("posting_date <= %(to_date)s")
        values["to_date"] = filters.to_date

    where = ("where " + " and ".join(conditions)) if conditions else ""

    # Pagination: bounded limit and offset.
    _raw_limit = filters.get("limit")
    if _raw_limit is None:
        limit = 1000
    else:
        limit = int(_raw_limit)
    if limit < 1:
        limit = 1
    if limit > 5000:
        limit = 5000
    offset = int(filters.get("offset") or 0)
    if offset < 0:
        offset = 0

    query = """
        select
            name,
            performance_target,
            target_owner,
            logical_key,
            event_key,
            event_type,
            supersedes_event,
            reverses_event,
            posting_date,
            effective_at,
            recorded_at,
            source_doctype,
            source_document,
            source_row,
            attribution_reference,
            source_revision,
            item_code,
            metric,
            metric_amount,
            coalesce(currency, uom) as currency,
            calculation_status,
            measurement_run,
            reason_code,
            company,
            owner_type,
            plan_version,
            config_hash
        from `tabPerformance Target Progress Event`
        """ + where + """
        order by posting_date desc, creation desc, name desc
        limit %(limit)s offset %(offset)s
    """
    rows = frappe.db.sql(
        query,
        {**values, "limit": limit + 1, "offset": offset},
        as_dict=True,
    )

    truncated = len(rows) > limit
    if truncated:
        rows = rows[:limit]

    return rows, truncated

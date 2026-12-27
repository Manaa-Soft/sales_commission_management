"""Performance Achievement Snapshot History — lineage-aware report (B2.4.3.2.2)."""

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
    summary = [{"label": _("Truncated"), "value": truncated, "indicator": "orange" if truncated else "green"}]
    message = _("Results truncated; use pagination to view more.") if truncated else None
    return columns, data, message, None, summary


def get_columns():
    return [
        {"fieldname": "name", "label": _("Snapshot ID"), "fieldtype": "Link", "options": "Performance Achievement Snapshot", "width": 180},
        {"fieldname": "performance_target", "label": _("Performance Target"), "fieldtype": "Link", "options": "Performance Target", "width": 160},
        {"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
        {"fieldname": "owner_type", "label": _("Owner Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "target_owner", "label": _("Target Owner"), "fieldtype": "Dynamic Link", "options": "owner_type", "width": 140},
        {"fieldname": "metric", "label": _("Metric"), "fieldtype": "Data", "width": 100},
        {"fieldname": "measurement_basis", "label": _("Measurement Basis"), "fieldtype": "Data", "width": 120},
        {"fieldname": "period_from", "label": _("Period From"), "fieldtype": "Date", "width": 100},
        {"fieldname": "period_to", "label": _("Period To"), "fieldtype": "Date", "width": 100},
        {"fieldname": "revision_no", "label": _("Revision No"), "fieldtype": "Int", "width": 80},
        {"fieldname": "revision_key", "label": _("Revision Key"), "fieldtype": "Data", "width": 180},
        {"fieldname": "supersedes_snapshot", "label": _("Supersedes"), "fieldtype": "Link", "options": "Performance Achievement Snapshot", "width": 180},
        {"fieldname": "docstatus", "label": _("Docstatus"), "fieldtype": "Select", "width": 90, "options": "Draft\nSubmitted\nCancelled"},
        {"fieldname": "reviewed_by", "label": _("Reviewer"), "fieldtype": "Link", "options": "User", "width": 140},
        {"fieldname": "reviewed_on", "label": _("Reviewed On"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "review_notes", "label": _("Review Notes"), "fieldtype": "Small Text", "width": 200},
        {"fieldname": "approved_by", "label": _("Approved By"), "fieldtype": "Link", "options": "User", "width": 140},
        {"fieldname": "approved_on", "label": _("Approved On"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "cancelled_by", "label": _("Cancelled By"), "fieldtype": "Link", "options": "User", "width": 140},
        {"fieldname": "cancelled_on", "label": _("Cancelled On"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "cancellation_reason", "label": _("Cancellation Reason"), "fieldtype": "Small Text", "width": 200},
        {"fieldname": "performance_achievement", "label": _("Source Projection"), "fieldtype": "Link", "options": "Performance Achievement", "width": 180},
        {"fieldname": "plan_version", "label": _("Plan Version"), "fieldtype": "Link", "options": "Performance Plan Version", "width": 120},
        {"fieldname": "target_value", "label": _("Target Value"), "fieldtype": "Float", "width": 120},
        {"fieldname": "achieved_amount", "label": _("Achieved Amount"), "fieldtype": "Float", "width": 120},
        {"fieldname": "achieved_quantity", "label": _("Achieved Quantity"), "fieldtype": "Float", "width": 120},
        {"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "width": 100},
        {"fieldname": "uom", "label": _("UOM"), "fieldtype": "Link", "options": "UOM", "width": 80},
        {"fieldname": "attainment_raw_pct", "label": _("Attainment (unrounded)"), "fieldtype": "Float", "width": 100},
        {"fieldname": "attainment_pct", "label": _("Attainment %"), "fieldtype": "Percent", "width": 100},
        {"fieldname": "measurement_status", "label": _("Measurement Status"), "fieldtype": "Select", "width": 110},
        {"fieldname": "coverage_status", "label": _("Coverage Status"), "fieldtype": "Select", "width": 110},
        {"fieldname": "active_event_count", "label": _("Active Events"), "fieldtype": "Int", "width": 80},
        {"fieldname": "complete_event_count", "label": _("Complete Events"), "fieldtype": "Int", "width": 80},
        {"fieldname": "incomplete_event_count", "label": _("Incomplete Events"), "fieldtype": "Int", "width": 80},
        {"fieldname": "error_event_count", "label": _("Error Events"), "fieldtype": "Int", "width": 80},
        {"fieldname": "measurement_diagnostic", "label": _("Measurement Diagnostic"), "fieldtype": "Code", "width": 120},
        {"fieldname": "effective_cutoff", "label": _("Effective Cutoff"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "knowledge_cutoff", "label": _("Knowledge Cutoff"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "event_set_hash", "label": _("Event Set Hash"), "fieldtype": "Data", "width": 200},
        {"fieldname": "measurement_evidence_hash", "label": _("Measurement Evidence Hash"), "fieldtype": "Data", "width": 200},
        {"fieldname": "reviewed_snapshot_hash", "label": _("Reviewed Snapshot Hash"), "fieldtype": "Data", "width": 200},
        {"fieldname": "approved_evidence_hash", "label": _("Approved Evidence Hash"), "fieldtype": "Data", "width": 200},
        {"fieldname": "config_hash", "label": _("Config Hash"), "fieldtype": "Data", "width": 120},
        {"fieldname": "aggregation_version", "label": _("Aggregation Version"), "fieldtype": "Data", "width": 120},
        {"fieldname": "coverage_run", "label": _("Coverage Run"), "fieldtype": "Link", "options": "Performance Measurement Run", "width": 140},
        {"fieldname": "coverage_established_on", "label": _("Coverage Established On"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "legacy_achievement", "label": _("Legacy Achievement"), "fieldtype": "Link", "options": "Performance Achievement", "width": 160},
        {"fieldname": "legacy_approval_status", "label": _("Legacy Approval Status"), "fieldtype": "Data", "width": 120},
        {"fieldname": "legacy_approved_by", "label": _("Legacy Approved By"), "fieldtype": "Link", "options": "User", "width": 140},
        {"fieldname": "legacy_approved_on", "label": _("Legacy Approved On"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "legacy_approved_evidence_hash", "label": _("Legacy Approved Evidence Hash"), "fieldtype": "Data", "width": 200},
        {"fieldname": "migration_status", "label": _("Migration Status"), "fieldtype": "Select", "width": 110},
        {"fieldname": "reversed_by", "label": _("Reversed By"), "fieldtype": "Link", "options": "User", "width": 140},
        {"fieldname": "reversed_on", "label": _("Reversed On"), "fieldtype": "Datetime", "width": 140},
        {"fieldname": "reversal_reason", "label": _("Reversal Reason"), "fieldtype": "Small Text", "width": 200},
        {"fieldname": "rollback_run", "label": _("Rollback Run"), "fieldtype": "Link", "options": "Performance Achievement Migration Run", "width": 140},
        {"fieldname": "migration_run", "label": _("Migration Run"), "fieldtype": "Link", "options": "Performance Achievement Migration Run", "width": 140},
        {"fieldname": "creation", "label": _("Created"), "fieldtype": "Datetime", "width": 140},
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
    for key in ("company", "performance_target", "target_owner", "owner_type"):
        if filters.get(key):
            conditions.append(f"{key} = %({key})s")
            values[key] = filters[key]

    # Status filter (docstatus).
    if filters.get("status"):
        _status_map = {"Draft": 0, "Submitted": 1, "Cancelled": 2}
        if filters["status"] in _status_map:
            conditions.append("docstatus = %(_docstatus)s")
            values["_docstatus"] = _status_map[filters["status"]]

    # Enforce authorized target scope — never widen.
    if filters.get("performance_target"):
        if filters["performance_target"] not in allowed:
            return [], False
    else:
        conditions.append("performance_target IN %(allowed_targets)s")
        values["allowed_targets"] = tuple(allowed)

    if filters.get("from_date"):
        conditions.append("period_from >= %(from_date)s")
        values["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("period_to <= %(to_date)s")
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
            company,
            owner_type,
            target_owner,
            metric,
            measurement_basis,
            period_from,
            period_to,
            revision_no,
            revision_key,
            supersedes_snapshot,
            docstatus,
            reviewed_by,
            reviewed_on,
            review_notes,
            approved_by,
            approved_on,
            cancelled_by,
            cancelled_on,
            cancellation_reason,
            performance_achievement,
            plan_version,
            target_value,
            achieved_amount,
            achieved_quantity,
            currency,
            uom,
            attainment_raw_pct,
            attainment_pct,
            measurement_status,
            coverage_status,
            active_event_count,
            complete_event_count,
            incomplete_event_count,
            error_event_count,
            measurement_diagnostic,
            effective_cutoff,
            knowledge_cutoff,
            event_set_hash,
            measurement_evidence_hash,
            reviewed_snapshot_hash,
            approved_evidence_hash,
            config_hash,
            aggregation_version,
            coverage_run,
            coverage_established_on,
            legacy_achievement,
            legacy_approval_status,
            legacy_approved_by,
            legacy_approved_on,
            legacy_approved_evidence_hash,
            migration_status,
            reversed_by,
            reversed_on,
            reversal_reason,
            rollback_run,
            migration_run,
            creation
        from `tabPerformance Achievement Snapshot`
    """ + where + """
        order by creation desc, name desc
        limit %(limit)s offset %(offset)s
    """
    rows = frappe.db.sql(
        query,
        {**values, "limit": limit + 1, "offset": offset},
        as_dict=True,
    )

    # Map native docstatus (0/1/2) to display labels.
    _docstatus_labels = {0: "Draft", 1: "Submitted", 2: "Cancelled"}
    for r in rows:
        r["docstatus"] = _docstatus_labels.get(int(r.get("docstatus") or 0), "Draft")

    truncated = len(rows) > limit
    if truncated:
        rows = rows[:limit]

    return rows, truncated

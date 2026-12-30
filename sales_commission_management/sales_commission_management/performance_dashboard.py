# Copyright (c) 2026, Manaa-Soft and contributors
# Performance Dashboard metrics for B2.4.4.2.

import frappe
from frappe.utils import flt, getdate, nowdate


def _authorized_target_names(company=None):
    """Return the set of Performance Target names authorized for the current user."""
    if company and not frappe.has_permission("Company", "read", company):
        return set()
    try:
        from sales_commission_management.sales_performance import performance_authorization as pa
        return set(pa.authorized_targets(company=company))
    except Exception:
        return set()


def _current_projection_for_target(target_name):
    """Retrieve the current projection for a single target.

    Matches _current_projection() in performance_achievement_snapshot_service.py.
    """
    rows = frappe.get_all(
        "Performance Achievement",
        filters={
            "performance_target": target_name,
            "is_projection": 1,
        },
        fields=["name", "active_projection_key", "attainment_pct", "measurement_status",
                "coverage_status", "modified"],
        order_by="modified desc",
        limit_page_length=1,
    )
    if not rows:
        return None
    if not rows[0].get("active_projection_key"):
        return None
    return rows[0]


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_active_targets(filters=None):
    """Count of Active Performance Targets within effective period and authorization scope."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    if not authorized:
        return 0
    today = getdate(nowdate())
    count = 0
    targets = frappe.get_all(
        "Performance Target",
        filters={
            "name": ["in", list(authorized)],
            "status": "Active",
        },
        fields=["name", "effective_from", "effective_to"],
    )
    for t in targets:
        ef = t.get("effective_from")
        et = t.get("effective_to")
        if ef and getdate(ef) > today:
            continue
        if et and getdate(et) < today:
            continue
        count += 1
    return count


@frappe.whitelist()
def number_card_targets_met(filters=None):
    """Count of Performance Targets with attainment >= 100% (Complete measurement)."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    if not authorized:
        return 0
    targets = frappe.get_all(
        "Performance Target",
        filters={
            "name": ["in", list(authorized)],
            "status": "Active",
        },
        fields=["name"],
    )
    count = 0
    for t in targets:
        proj = _current_projection_for_target(t["name"])
        if proj and flt(proj.get("attainment_pct")) >= 100 and proj.get("measurement_status") == "Complete":
            count += 1
    return count


@frappe.whitelist()
def number_card_average_attainment(filters=None):
    """Simple average attainment_pct across authorized Active targets with Complete measurement."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    if not authorized:
        return {"value": None, "fieldtype": "Percent"}
    targets = frappe.get_all(
        "Performance Target",
        filters={
            "name": ["in", list(authorized)],
            "status": "Active",
        },
        fields=["name"],
    )
    values = []
    for t in targets:
        proj = _current_projection_for_target(t["name"])
        if proj and proj.get("measurement_status") == "Complete":
            values.append(flt(proj.get("attainment_pct")))
    if not values:
        return {"value": None, "fieldtype": "Percent"}
    avg = sum(values) / len(values)
    return {"value": flt(avg, 2), "fieldtype": "Percent"}


@frappe.whitelist()
def number_card_pending_reviews(filters=None):
    """Count of Draft snapshots pending review, for authorized targets."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    if not authorized:
        return 0
    count = frappe.db.count(
        "Performance Achievement Snapshot",
        filters={
            "performance_target": ["in", list(authorized)],
            "docstatus": 0,
            "reviewed_by": ["is", "not set"],
        },
    )
    return count


@frappe.whitelist()
def number_card_pending_approvals(filters=None):
    """Count of Draft snapshots pending approval, for authorized targets."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    if not authorized:
        return 0
    count = frappe.db.count(
        "Performance Achievement Snapshot",
        filters={
            "performance_target": ["in", list(authorized)],
            "docstatus": 0,
            "reviewed_by": ["is", "set"],
            "approved_by": ["is", "not set"],
        },
    )
    return count


# ── Dashboard Charts ──────────────────────────────────────────────────────────

@frappe.whitelist()
def chart_attainment_by_target(filters=None):
    """Distribution of attainment_pct across authorized Active targets."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    buckets = {"0-25%": 0, "26-50%": 0, "51-75%": 0, "76-100%": 0, ">100%": 0}
    if not authorized:
        return buckets
    targets = frappe.get_all(
        "Performance Target",
        filters={
            "name": ["in", list(authorized)],
            "status": "Active",
        },
        fields=["name"],
    )
    for t in targets:
        proj = _current_projection_for_target(t["name"])
        if proj:
            pct = flt(proj.get("attainment_pct"))
            if pct <= 25:
                buckets["0-25%"] += 1
            elif pct <= 50:
                buckets["26-50%"] += 1
            elif pct <= 75:
                buckets["51-75%"] += 1
            elif pct <= 100:
                buckets["76-100%"] += 1
            else:
                buckets[">100%"] += 1
    return buckets


@frappe.whitelist()
def chart_measurement_status(filters=None):
    """Group By measurement_status for authorized Active targets."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    result = {"No Evidence": 0, "Complete": 0, "Incomplete": 0}
    if not authorized:
        return result
    targets = frappe.get_all(
        "Performance Target",
        filters={
            "name": ["in", list(authorized)],
            "status": "Active",
        },
        fields=["name"],
    )
    for t in targets:
        proj = _current_projection_for_target(t["name"])
        if proj:
            status = proj.get("measurement_status") or "No Evidence"
            if status in result:
                result[status] += 1
    return result


@frappe.whitelist()
def chart_coverage_status(filters=None):
    """Group By coverage_status for authorized Active targets."""
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    authorized = _authorized_target_names(company=company)
    result = {"Covered": 0, "Uncovered": 0, "Unknown": 0}
    if not authorized:
        return result
    targets = frappe.get_all(
        "Performance Target",
        filters={
            "name": ["in", list(authorized)],
            "status": "Active",
        },
        fields=["name"],
    )
    for t in targets:
        proj = _current_projection_for_target(t["name"])
        if proj:
            status = proj.get("coverage_status") or "Unknown"
            if status in result:
                result[status] += 1
    return result
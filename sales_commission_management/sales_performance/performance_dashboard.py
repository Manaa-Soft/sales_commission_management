"""Dashboard chart helpers for the Sales Performance module.

These are whitelisted methods consumed by Dashboard Chart Source JS files.
"""
from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_performance.performance_authorization import (
    authorized_targets,
)


def _current_projection_rows(target_names):
    """Return current-projection rows for the given authorized targets.

    Matches _current_projection() in performance_achievement_snapshot_service.py:
    is_projection=1, active_projection_key populated.
    """
    if not target_names:
        return []
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, attainment_pct from `tabPerformance Achievement`"
        " where is_projection = 1 and active_projection_key is not null"
        " and active_projection_key != ''"
        " and performance_target in (%s)"
        " order by modified desc" % placeholders,
        tuple(target_names),
        as_dict=True,
    )
    seen = set()
    result = []
    for r in rows:
        pt = r.get("performance_target")
        if pt in seen:
            continue
        seen.add(pt)
        result.append(r)
    return result


@frappe.whitelist()
def chart_performance_attainment_distribution(filters=None, **kwargs):
    """Dashboard chart: count of targets in attainment buckets (0-25%, 26-50%, 51-75%, 76-100%, >100%)."""
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)
    filters = filters or {}
    filters.update({k: v for k, v in (kwargs or {}).items() if v})

    company = filters.get("company")
    targets = authorized_targets(company=company)
    if not targets:
        return None

    rows = _current_projection_rows(targets)

    buckets = {
        "0-25%": 0,
        "26-50%": 0,
        "51-75%": 0,
        "76-100%": 0,
        ">100%": 0,
    }
    for r in rows:
        pct = flt(r.get("attainment_pct"))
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

    labels = [k for k in buckets if buckets[k]]
    values = [buckets[k] for k in labels]
    if not labels:
        return None
    return {
        "labels": labels,
        "datasets": [{"name": _("Targets"), "values": values}],
        "type": "bar",
        "colors": ["#cb2929", "#ffa00a", "#5e64ff", "#28a745", "#17a2b8"],
    }


@frappe.whitelist()
def chart_performance_top_attainment(filters=None, **kwargs):
    """Dashboard chart: top 10 targets by attainment percentage."""
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)
    filters = filters or {}
    filters.update({k: v for k, v in (kwargs or {}).items() if v})

    company = filters.get("company")
    targets = authorized_targets(company=company)
    if not targets:
        return None

    rows = _current_projection_rows(targets)
    data = sorted(rows, key=lambda r: flt(r.get("attainment_pct")), reverse=True)[:10]
    labels = [str(r.get("performance_target")) for r in data]
    values = [flt(r.get("attainment_pct")) for r in data]
    if not labels:
        return None
    return {
        "labels": labels,
        "datasets": [{"name": _("Attainment %"), "values": values}],
        "type": "bar",
        "colors": ["#5e64ff"],
    }

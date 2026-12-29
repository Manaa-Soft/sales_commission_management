"""Performance Target Achievement — summary report for Sales Performance targets."""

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
    data = get_data(filters)
    chart = get_chart_data(data)
    summary = get_report_summary(data)
    message = None
    incomplete = sum(1 for r in data if r.get("measurement_status") == "Incomplete")
    if incomplete:
        message = _("{0} target(s) have incomplete measurement due to missing/unverifiable evidence.").format(incomplete)
    return columns, data, message, chart, summary


def get_columns():
    return [
        {"fieldname": "performance_target", "label": _("Performance Target"), "fieldtype": "Link", "options": "Performance Target", "width": 180},
        {"fieldname": "performance_plan", "label": _("Performance Plan"), "fieldtype": "Link", "options": "Performance Plan", "width": 160},
        {"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
        {"fieldname": "owner_type", "label": _("Owner Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "target_owner", "label": _("Target Owner"), "fieldtype": "Data", "width": 140},
        {"fieldname": "metric", "label": _("Metric"), "fieldtype": "Data", "width": 100},
        {"fieldname": "target_value", "label": _("Target Value"), "fieldtype": "Float", "width": 120},
        {"fieldname": "currency", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 100},
        {"fieldname": "period_from", "label": _("Period From"), "fieldtype": "Date", "width": 100},
        {"fieldname": "period_to", "label": _("Period To"), "fieldtype": "Date", "width": 100},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
        {"fieldname": "attainment_pct", "label": _("Attainment %"), "fieldtype": "Percent", "width": 110},
        {"fieldname": "measurement_status", "label": _("Measurement Status"), "fieldtype": "Data", "width": 130},
        {"fieldname": "coverage_status", "label": _("Coverage Status"), "fieldtype": "Data", "width": 120},
        {"fieldname": "achievement_name", "label": _("Achievement"), "fieldtype": "Link", "options": "Performance Achievement", "width": 160},
    ]


def get_data(filters):
    filters = frappe._dict(filters or {})
    user = frappe.session.user

    allowed = set(authorized_targets(user))
    if not allowed:
        return []

    conditions = []
    values = {}
    for key in ("company", "owner_type", "target_owner", "metric", "status"):
        if filters.get(key):
            conditions.append(f"pt.{key} = %({key})s")
            values[key] = filters[key]

    if filters.get("performance_target"):
        if filters["performance_target"] not in allowed:
            return []
        conditions.append("pt.name = %(performance_target)s")
        values["performance_target"] = filters["performance_target"]
    else:
        conditions.append("pt.name IN %(allowed_targets)s")
        values["allowed_targets"] = tuple(allowed)

    if filters.get("from_date"):
        conditions.append("pt.period_from >= %(from_date)s")
        values["from_date"] = filters.from_date
    if filters.get("to_date"):
        conditions.append("pt.period_to <= %(to_date)s")
        values["to_date"] = filters.to_date

    where = ("where " + " and ".join(conditions)) if conditions else ""

    query = """
        select
            pt.name as performance_target,
            pt.performance_plan,
            pt.company,
            pt.owner_type,
            pt.target_owner,
            pt.metric,
            pt.target_value,
            coalesce(pt.currency, pt.uom) as currency,
            pt.period_from,
            pt.period_to,
            pt.status,
            pa.attainment_pct,
            pa.measurement_status,
            pa.coverage_status,
            pa.name as achievement_name
        from `tabPerformance Target` pt
        left join `tabPerformance Achievement` pa
            on pa.performance_target = pt.name and pa.is_projection = 1
        """ + where + """
        order by pt.period_from desc, pt.name asc
    """
    rows = frappe.db.sql(query, values, as_dict=True)
    return rows


def get_chart_data(rows):
    if not rows:
        return None
    buckets = {"0-25%": 0, "26-50%": 0, "51-75%": 0, "76-100%": 0, ">100%": 0}
    for r in rows:
        pct = float(r.get("attainment_pct") or 0)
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
    return {
        "data": {
            "labels": list(buckets.keys()),
            "datasets": [{"name": _("Targets"), "values": list(buckets.values())}],
        },
        "type": "bar",
        "height": 280,
        "colors": ["#e74c3c", "#e67e22", "#f1c40f", "#2ecc71", "#3498db"],
    }


def get_report_summary(rows):
    total = len(rows)
    achieved = sum(1 for r in rows if (r.get("attainment_pct") or 0) >= 100)
    avg = (sum(float(r.get("attainment_pct") or 0) for r in rows) / total) if total else 0
    return [
        {"label": _("Total Targets"), "value": total, "indicator": "blue"},
        {"label": _("Achieved (>=100%)"), "value": achieved, "indicator": "green"},
        {"label": _("Avg Attainment %"), "value": round(avg, 1), "indicator": "orange"},
    ]
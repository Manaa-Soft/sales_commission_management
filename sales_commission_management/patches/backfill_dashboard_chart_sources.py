"""Data patch: backfill blank ``source`` on the two Custom dashboard charts.

The two app-owned Custom charts ("Target Status Distribution" and
"Target Performance by Commission Plan") reference a Dashboard Chart Source
via their ``source`` field. On sites upgraded from the earlier method-based
version the field can be blank, which makes Frappe's dashboard JavaScript
call ``get_config`` without a name and raise "missing Dashboard Chart Source
name".

Idempotent: only fills ``source`` when it is blank and the corresponding
Dashboard Chart Source record exists. Never overwrites a non-blank source.
Runs after fixture sync so the Dashboard Chart Source records are present.
"""

import frappe

CHARTS = [
    "Target Status Distribution",
    "Target Performance by Commission Plan",
]


def execute():
    if not frappe.db.exists("DocType", "Dashboard Chart"):
        print("backfill_dashboard_chart_sources: Dashboard Chart doctype missing, skip")
        return

    updated = 0
    for label in CHARTS:
        chart_name = frappe.db.get_value(
            "Dashboard Chart", {"chart_name": label, "chart_type": "Custom"}, "name"
        )
        if not chart_name:
            continue
        if not frappe.db.exists("Dashboard Chart Source", label):
            continue
        current_source = frappe.db.get_value("Dashboard Chart", chart_name, "source")
        if current_source:
            continue
        frappe.db.set_value(
            "Dashboard Chart", chart_name, "source", label
        )
        updated += 1

    print(f"backfill_dashboard_chart_sources: updated {updated} chart(s)")

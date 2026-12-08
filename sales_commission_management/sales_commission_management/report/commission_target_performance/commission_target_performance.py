# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from sales_commission_management.sales_commission_management.target_performance import (
    get_columns as _get_columns,
    compute_rows,
    get_chart_data as _get_chart_data,
    get_report_summary as _get_report_summary,
    _normalize_report_filters,
    _assert_target_performance_read_access,
)


def execute(filters=None):
    _assert_target_performance_read_access()
    filters = _normalize_report_filters(filters)
    columns = _get_columns(filters)
    rows = compute_rows(filters)
    chart = _get_chart_data(filters, rows=rows)
    report_summary = _get_report_summary(filters, rows=rows)
    message = None
    incomplete = sum(1 for r in rows if r.get("incomplete"))
    if incomplete:
        message = _("{0} row(s) are marked Incomplete due to missing/unverifiable evidence (FX, COGS, mapping, or config mismatch). Incomplete rows are excluded from confident achievement totals.").format(incomplete)
    return columns, rows, message, chart, report_summary


def get_columns(filters=None):
    return _get_columns(filters)


def get_data(filters=None):
    return compute_rows(_normalize_report_filters(filters))


@frappe.whitelist(methods=["GET", "POST"])
def get_report_chart(filters: str | dict | None = None):
    """Return chart data for the report (read-only)."""
    return _get_chart_data(_normalize_report_filters(filters))

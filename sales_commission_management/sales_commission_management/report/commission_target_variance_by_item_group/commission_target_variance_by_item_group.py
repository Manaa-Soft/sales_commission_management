import frappe
from frappe import _
from sales_commission_management.sales_commission_management.target_performance import (
    compute_target_variance_rows,
    _normalize_report_filters,
    _assert_target_performance_read_access,
)

def execute(filters=None):
    _assert_target_performance_read_access()
    filters = _normalize_report_filters(filters)
    columns, data, message, chart, report_summary = compute_target_variance_rows(filters, dimension="item_group")
    return columns, data, message, chart, report_summary

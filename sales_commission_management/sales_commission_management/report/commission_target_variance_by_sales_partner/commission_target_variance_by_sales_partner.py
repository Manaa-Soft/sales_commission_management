import frappe
from frappe import _
from sales_commission_management.sales_commission_management.target_performance import (
    compute_target_variance_rows, _normalize_report_filters
)

def execute(filters=None):
    filters = _normalize_report_filters(filters)
    filters["beneficiary_type"] = "Sales Partner"
    columns, data, message, chart, report_summary = compute_target_variance_rows(filters, dimension="sales_partner")
    return columns, data, message, chart, report_summary

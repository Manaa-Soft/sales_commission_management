# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from sales_commission_management.sales_commission_management.target_performance import (
    get_columns as _get_columns,
    compute_rows,
    _normalize_report_filters,
)


def execute(filters=None):
    """Computed target-achievement view (engine-derived).

    For persisted achievement records and their rebuild status, use
    "Target Achievement Register".
    """
    filters = _normalize_report_filters(filters)
    return _get_columns(filters), compute_rows(filters)


def get_columns(filters=None):
    return _get_columns(_normalize_report_filters(filters))


def get_data(filters):
    return compute_rows(_normalize_report_filters(filters))

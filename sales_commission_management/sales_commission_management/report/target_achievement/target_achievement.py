# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from sales_commission_management.sales_commission_management.target_performance import (
    get_columns as _get_columns,
    compute_rows,
)


def execute(filters=None):
    filters = filters or {}
    return _get_columns(), compute_rows(filters)


def get_columns():
    return _get_columns()


def get_data(filters):
    return compute_rows(filters)
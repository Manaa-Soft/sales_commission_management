# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_commission_management.payout.recovery import (
    get_commission_recovery_position,
)
from sales_commission_management.sales_commission_management.utils import (
    currency_precision as _cp,
)


def execute(filters=None):
    filters = filters or {}
    _cols = get_columns()
    _data = get_data(filters)
    for _row in (_data or []):
        if isinstance(_row, dict):
            _row['currency'] = (_row.get('commission_currency') or _row.get('company_currency') or _row.get('transaction_currency') or (frappe.get_cached_value('Company', _row.get('company') or (filters or {}).get('company'), 'default_currency') if (_row.get('company') or (filters or {}).get('company')) else None) or (filters or {}).get('currency') or 'USD')

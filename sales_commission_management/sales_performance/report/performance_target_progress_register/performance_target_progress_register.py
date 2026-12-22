# Copyright (c) 2026, LogiSoft and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		{"fieldname": "name", "label": _("Event ID"), "fieldtype": "Link", "options": "Performance Target Progress Event", "width": 180},
		{"fieldname": "performance_target", "label": _("Performance Target"), "fieldtype": "Link", "options": "Performance Target", "width": 160},
		{"fieldname": "target_owner", "label": _("Target Owner"), "fieldtype": "Data", "width": 140},
		{"fieldname": "event_type", "label": _("Event Type"), "fieldtype": "Data", "width": 90},
		{"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "source_document", "label": _("Source Document"), "fieldtype": "Dynamic Link", "options": "source_doctype", "width": 150},
		{"fieldname": "source_row", "label": _("Source Row"), "fieldtype": "Data", "width": 150},
		{"fieldname": "item_code", "label": _("Item Code"), "fieldtype": "Link", "options": "Item", "width": 120},
		{"fieldname": "metric", "label": _("Metric"), "fieldtype": "Data", "width": 100},
		{"fieldname": "metric_amount", "label": _("Metric Amount"), "fieldtype": "Float", "width": 120},
		{"fieldname": "currency", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 100},
		{"fieldname": "calculation_status", "label": _("Calculation Status"), "fieldtype": "Data", "width": 110},
		{"fieldname": "measurement_run", "label": _("Measurement Run"), "fieldtype": "Link", "options": "Performance Measurement Run", "width": 170},
		{"fieldname": "reason_code", "label": _("Reason Code"), "fieldtype": "Data", "width": 140},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
		{"fieldname": "owner_type", "label": _("Owner Type"), "fieldtype": "Data", "width": 110},
		{"fieldname": "source_doctype", "label": _("Source DocType"), "fieldtype": "Data", "width": 110, "hidden": 1},
	]


def get_data(filters):
	conditions = []
	values = {}
	for key in ("company", "performance_target", "owner_type", "target_owner", "source_document", "item_code", "event_type", "calculation_status"):
		if filters.get(key):
			conditions.append(f"{key} = %({key})s")
			values[key] = filters[key]
	if filters.get("from_date"):
		conditions.append("posting_date >= %(from_date)s")
		values["from_date"] = filters.from_date
	if filters.get("to_date"):
		conditions.append("posting_date <= %(to_date)s")
		values["to_date"] = filters.to_date

	where = ("where " + " and ".join(conditions)) if conditions else ""
	rows = frappe.db.sql(
		f"""
		select
			name,
			performance_target,
			target_owner,
			event_type,
			posting_date,
			source_doctype,
			source_document,
			source_row,
			item_code,
			metric,
			metric_amount,
			coalesce(currency, uom) as currency,
			calculation_status,
			measurement_run,
			reason_code,
			company,
			owner_type
		from `tabPerformance Target Progress Event`
		{where}
		order by posting_date desc, creation desc
		limit 5000
		""",
		values,
		as_dict=True,
	)
	return rows

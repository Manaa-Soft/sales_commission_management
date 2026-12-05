import frappe
from frappe import _
from frappe.utils import cint


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not frappe.has_permission("Commission Target Achievement", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	query_filters = _build_filters(filters)
	fields = [
		"name",
		"company",
		"commission_plan",
		"commission_target",
		"beneficiary_type",
		"beneficiary",
		"target_metric",
		"period_from",
		"period_to",
		"fiscal_year",
		"target_value",
		"actual_value",
		"variance",
		"achievement_pct",
		"expected_progress_pct",
		"pacing_variance_pct",
		"status",
		"currency_or_uom",
		"data_source",
		"incomplete",
		"modified",
	]
	# Permission-aware: frappe.get_list applies User Permissions / record-level access.
	# Fetch one extra row so we can tell the user when results are truncated.
	limit = 5000
	rows = frappe.get_list(
		"Commission Target Achievement",
		filters=query_filters,
		fields=fields,
		order_by="period_from desc, beneficiary asc, commission_plan asc, name asc",
		limit_page_length=limit + 1,
	)
	message = None
	if len(rows) > limit:
		rows = rows[:limit]
		message = _(
			"More than 5,000 records match the selected filters. Only the first 5,000 are displayed. This report is incomplete; narrow the filters to retrieve a complete result."
		)

	columns = [
		{"fieldname": "name", "label": _("Target Achievement"), "fieldtype": "Link", "options": "Commission Target Achievement", "width": 170},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
		{"fieldname": "commission_plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
		{"fieldname": "commission_target", "label": _("Commission Target Row ID"), "fieldtype": "Data", "width": 150},
		{"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
		{"fieldname": "beneficiary", "label": _("Beneficiary"), "fieldtype": "Dynamic Link", "options": "beneficiary_type", "width": 150},
		{"fieldname": "target_metric", "label": _("Target Metric"), "fieldtype": "Data", "width": 120},
		{"fieldname": "period_from", "label": _("Period From"), "fieldtype": "Date", "width": 100},
		{"fieldname": "period_to", "label": _("Period To"), "fieldtype": "Date", "width": 100},
		{"fieldname": "fiscal_year", "label": _("Fiscal Year"), "fieldtype": "Link", "options": "Fiscal Year", "width": 100},
		{"fieldname": "target_value", "label": _("Target"), "fieldtype": "Float", "width": 110},
		{"fieldname": "actual_value", "label": _("Actual"), "fieldtype": "Float", "width": 110},
		{"fieldname": "variance", "label": _("Variance"), "fieldtype": "Float", "width": 110},
		{"fieldname": "achievement_pct", "label": _("Achievement %"), "fieldtype": "Percent", "width": 110},
		{"fieldname": "expected_progress_pct", "label": _("Expected Progress %"), "fieldtype": "Percent", "width": 130},
		{"fieldname": "pacing_variance_pct", "label": _("Pacing Variance %"), "fieldtype": "Percent", "width": 130},
		{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		{"fieldname": "currency_or_uom", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 110},
		{"fieldname": "data_source", "label": _("Data Source"), "fieldtype": "Data", "width": 130},
		{"fieldname": "incomplete", "label": _("Incomplete"), "fieldtype": "Check", "width": 90},
		{"fieldname": "modified", "label": _("Last Updated"), "fieldtype": "Datetime", "width": 140},
	]
	if message:
		return columns, rows, message
	return columns, rows


def _build_filters(filters):
	query_filters = {"docstatus": ["<", 2]}

	for key in (
		"company",
		"commission_plan",
		"beneficiary_type",
		"beneficiary",
		"target_metric",
		"status",
		"fiscal_year",
	):
		if filters.get(key):
			query_filters[key] = filters[key]

	if filters.get("from_date"):
		query_filters["period_from"] = [">=", filters["from_date"]]
	if filters.get("to_date"):
		query_filters["period_to"] = ["<=", filters["to_date"]]
	# "Incomplete Only" filter: restrict only when explicitly enabled.
	if cint(filters.get("incomplete")):
		query_filters["incomplete"] = 1

	return query_filters


import frappe
from frappe import _
from frappe.utils import cint


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not frappe.has_permission("Commission Target Progress Event", "read"):
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	query_filters = _build_filters(filters)
	fields = [
		"name",
		"posting_date",
		"company",
		"commission_plan",
		"commission_target_row_id",
		"beneficiary_type",
		"sales_person",
		"sales_partner",
		"target_metric",
		"credited_amount",
		"target_currency",
		"credited_quantity",
		"target_uom",
		"target_item_group",
		"target_item_code",
		"source_doctype",
		"source_document",
		"source_row",
		"event_key",
		"is_reversal",
		"reverses_event",
	]
	# Permission-aware: frappe.get_list applies User Permissions / record-level access.
	# Fetch one extra row so we can tell the user when results are truncated.
	limit = 5000
	rows = frappe.get_list(
		"Commission Target Progress Event",
		filters=query_filters,
		fields=fields,
		order_by="posting_date desc, creation desc, name desc",
		limit_page_length=limit + 1,
	)
	message = None
	if len(rows) > limit:
		rows = rows[:limit]
		message = _(
			"More than 5,000 records match the selected filters. Only the first 5,000 are displayed. This report is incomplete; narrow the filters to retrieve a complete result."
		)

	for row in rows:
		# Beneficiary is stored as type + Sales Person/Sales Partner field on the DocType.
		row["beneficiary"] = row.get("sales_person") or row.get("sales_partner")
		# Keep report-facing aliases stable for column fieldnames.
		row["commission_target"] = row.get("commission_target_row_id")
		row["metric_amount"] = row.get("credited_amount")
		row["metric_currency"] = row.get("target_currency")
		row["metric_quantity"] = row.get("credited_quantity")
		row["metric_uom"] = row.get("target_uom")
		row["item_group"] = row.get("target_item_group")
		row["item_code"] = row.get("target_item_code")
		row["source_name"] = row.get("source_document")
		row["source_row_name"] = row.get("source_row")
		row["reverses_event_key"] = row.get("reverses_event")

	columns = [
		{"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
		{"fieldname": "name", "label": _("Progress Event"), "fieldtype": "Link", "options": "Commission Target Progress Event", "width": 170},
		{"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
		{"fieldname": "commission_plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
		{"fieldname": "commission_target", "label": _("Commission Target Row"), "fieldtype": "Data", "width": 170},
		{"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
		{"fieldname": "beneficiary", "label": _("Beneficiary"), "fieldtype": "Dynamic Link", "options": "beneficiary_type", "width": 150},
		{"fieldname": "target_metric", "label": _("Target Metric"), "fieldtype": "Data", "width": 120},
		{"fieldname": "metric_amount", "label": _("Credited Amount"), "fieldtype": "Currency", "options": "metric_currency", "width": 120},
		{"fieldname": "metric_currency", "label": _("Target Currency"), "fieldtype": "Link", "options": "Currency", "width": 90},
		{"fieldname": "metric_quantity", "label": _("Credited Quantity"), "fieldtype": "Float", "width": 110},
		{"fieldname": "metric_uom", "label": _("Target UOM"), "fieldtype": "Link", "options": "UOM", "width": 80},
		{"fieldname": "item_group", "label": _("Target Item Group"), "fieldtype": "Link", "options": "Item Group", "width": 130},
		{"fieldname": "item_code", "label": _("Target Item"), "fieldtype": "Link", "options": "Item", "width": 130},
		{"fieldname": "source_doctype", "label": _("Source DocType"), "fieldtype": "Data", "width": 130},
		{"fieldname": "source_name", "label": _("Source Name"), "fieldtype": "Dynamic Link", "options": "source_doctype", "width": 150},
		{"fieldname": "is_reversal", "label": _("Is Reversal"), "fieldtype": "Check", "width": 90},
		{"fieldname": "reverses_event_key", "label": _("Reverses Event"), "fieldtype": "Link", "options": "Commission Target Progress Event", "width": 180},
		{"fieldname": "event_key", "label": _("Event Key"), "fieldtype": "Data", "width": 220},
	]
	if message:
		return columns, rows, message
	return columns, rows


def _build_filters(filters):
	query_filters = {"docstatus": ["<", 2]}

	if filters.get("company"):
		query_filters["company"] = filters["company"]
	if filters.get("commission_plan"):
		query_filters["commission_plan"] = filters["commission_plan"]
	if filters.get("beneficiary_type"):
		query_filters["beneficiary_type"] = filters["beneficiary_type"]
	if filters.get("sales_person"):
		query_filters["beneficiary_type"] = "Sales Person"
		query_filters["sales_person"] = filters["sales_person"]
	if filters.get("sales_partner"):
		query_filters["beneficiary_type"] = "Sales Partner"
		query_filters["sales_partner"] = filters["sales_partner"]
	if filters.get("target_metric"):
		query_filters["target_metric"] = filters["target_metric"]
	if filters.get("item_group"):
		query_filters["target_item_group"] = filters["item_group"]
	if filters.get("item_code"):
		query_filters["target_item_code"] = filters["item_code"]
	if filters.get("is_reversal") not in (None, ""):
		query_filters["is_reversal"] = cint(filters.get("is_reversal"))

	from_date = filters.get("from_date")
	to_date = filters.get("to_date")
	if from_date and to_date:
		query_filters["posting_date"] = ["between", [from_date, to_date]]
	elif from_date:
		query_filters["posting_date"] = [">=", from_date]
	elif to_date:
		query_filters["posting_date"] = ["<=", to_date]

	return query_filters


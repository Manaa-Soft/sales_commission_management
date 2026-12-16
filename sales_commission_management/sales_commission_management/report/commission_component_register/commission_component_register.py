"""Component-level Commission Register.

Lists every Commission Entry with its frozen component identity (plan,
Plan Version, stack group, attribution id), beneficiary, source document and
financial position. Read-only: no document is created or modified.

Query policy: uses ``frappe.get_list`` so the session user's document and
User Permission checks apply (never ``get_all`` on financial data). Includes
Draft and Submitted entries (``docstatus != 2``) by design for operational
review; cancelled entries are excluded. A submitted-only variant can be added
as a filter if finance wants a strictly finalized register.
"""

import frappe
from frappe import _
from frappe.utils import getdate


_FIELDS = [
    "name",
    "posting_date",
    "company",
    "plan",
    "plan_version",
    "stack_group",
    "attribution_id",
    "beneficiary_type",
    "sales_person",
    "sales_partner",
    "employee",
    "item_code",
    "source_doctype",
    "source_name",
    "source_row",
    "commission_currency",
    "company_currency",
    "earned_commission",
    "payable_amount",
    "settled_amount",
    "paid_amount",
    "outstanding_amount",
    "status",
    "docstatus",
]


def _build_filters(filters):
    """Validate and map report filters to a Commission Entry query."""
    filters = filters or {}
    company = filters.get("company")
    if not company:
        frappe.throw(_("Company is required."))
    query = {"company": company, "docstatus": ["!=", 2]}
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    if from_date and to_date and getdate(from_date) > getdate(to_date):
        frappe.throw(_("From Date cannot be after To Date."))
    if from_date and to_date:
        query["posting_date"] = ["between", [from_date, to_date]]
    elif from_date:
        query["posting_date"] = [">=", from_date]
    elif to_date:
        query["posting_date"] = ["<=", to_date]
    for key in ("plan", "plan_version", "stack_group", "beneficiary_type", "sales_person", "sales_partner", "status"):
        value = filters.get(key)
        if value:
            query[key] = value
    return query


def get_columns():
    return [
        {"fieldname": "name", "label": _("Commission Entry"), "fieldtype": "Link", "options": "Commission Entry", "width": 170},
        {"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
        {"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
        {"fieldname": "plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
        {"fieldname": "plan_version", "label": _("Plan Version"), "fieldtype": "Link", "options": "Commission Plan Version", "width": 150},
        {"fieldname": "stack_group", "label": _("Stack Group"), "fieldtype": "Data", "width": 120},
        {"fieldname": "attribution_id", "label": _("Attribution ID"), "fieldtype": "Data", "width": 220},
        {"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "sales_person", "label": _("Sales Person"), "fieldtype": "Link", "options": "Sales Person", "width": 130},
        {"fieldname": "sales_partner", "label": _("Sales Partner"), "fieldtype": "Link", "options": "Sales Partner", "width": 130},
        {"fieldname": "employee", "label": _("Employee"), "fieldtype": "Link", "options": "Employee", "width": 120},
        {"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 140},
        {"fieldname": "source_doctype", "label": _("Source DocType"), "fieldtype": "Data", "width": 110},
        {"fieldname": "source_name", "label": _("Source Document"), "fieldtype": "Dynamic Link", "options": "source_doctype", "width": 160},
        {"fieldname": "commission_currency", "label": _("Commission Currency"), "fieldtype": "Link", "options": "Currency", "width": 120},
        {"fieldname": "earned_commission", "label": _("Earned"), "fieldtype": "Currency", "options": "commission_currency", "width": 120},
        {"fieldname": "payable_amount", "label": _("Payable"), "fieldtype": "Currency", "options": "commission_currency", "width": 120},
        {"fieldname": "settled_amount", "label": _("Settled"), "fieldtype": "Currency", "options": "commission_currency", "width": 120},
        {"fieldname": "paid_amount", "label": _("Paid"), "fieldtype": "Currency", "options": "commission_currency", "width": 120},
        {"fieldname": "outstanding_amount", "label": _("Outstanding"), "fieldtype": "Currency", "options": "commission_currency", "width": 120},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 110},
        # Draft and Submitted rows are both listed by design; the document
        # status must be visible so a draft is never mistaken for a finalized
        # financial entry.
        {"fieldname": "docstatus", "label": _("DocStatus"), "fieldtype": "Data", "width": 90},
    ]


_DOCSTATUS_LABELS = {0: "Draft", 1: "Submitted", 2: "Cancelled"}


def get_data(filters):
    query = _build_filters(filters)
    # get_list (not get_all) so Frappe applies document and User Permission
    # checks: the report exposes financial data and must not leak entries of a
    # company the session user cannot access.
    rows = frappe.get_list(
        "Commission Entry",
        filters=query,
        fields=_FIELDS,
        order_by="posting_date desc, creation desc",
        # get_list paginates by default while get_all did not: 0 keeps the
        # register complete instead of silently truncating it.
        limit_page_length=0,
    )
    out = []
    for row in rows or []:
        row = dict(row)
        if "docstatus" in row and row["docstatus"] is not None:
            row["docstatus"] = _DOCSTATUS_LABELS.get(
                int(row["docstatus"]), str(row["docstatus"])
            )
        out.append(row)
    return out


def execute(filters=None):
    return get_columns(), get_data(filters)

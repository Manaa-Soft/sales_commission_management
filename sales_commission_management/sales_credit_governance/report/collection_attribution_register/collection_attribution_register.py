"""Collection Attribution Register.

Every Commission Collection Allocation Event with the collection it was
attributed to: payment entry and reference row, allocation delta in party and
company currency, collection ratio before/after, and the reversal chain.
Read-only: no document is created or modified.

Query policy: uses ``frappe.get_list`` so the session user's document and
User Permission checks apply (never ``get_all`` on financial data). The
register is complete (``limit_page_length=0``) and gated to finance and
governance roles.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

READ_ROLES = ("System Manager", "Commission Manager", "Accounts Manager")

_FIELDS = [
    "name",
    "posting_date",
    "company",
    "reference_doctype",
    "reference_name",
    "payment_entry",
    "payment_reference",
    "operation_type",
    "party_account_currency",
    "allocation_delta",
    "company_currency_allocation_delta",
    "previous_collection_ratio",
    "new_collection_ratio",
    "collection_ratio_delta",
    "is_reversal",
    "reverses_event",
]


def execute(filters=None):
    _require_read_access()
    filters = filters or {}
    return get_columns(), get_data(filters)


def _require_read_access():
    """Collection attribution is administrative: finance and governance roles only."""
    if not set(frappe.get_roles()) & set(READ_ROLES):
        frappe.throw(
            _("You are not permitted to view collection attribution."),
            frappe.PermissionError,
        )


def _build_filters(filters):
    """Validate and map report filters to an allocation-event query."""
    filters = filters or {}
    company = filters.get("company")
    if not company:
        frappe.throw(_("Company is required."))
    query = {"company": company}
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
    for key in ("payment_entry", "reference_name", "operation_type"):
        value = filters.get(key)
        if value:
            query[key] = value
    return query


def get_columns():
    return [
        {"fieldname": "name", "label": _("Event"), "fieldtype": "Data", "width": 120},
        {"fieldname": "posting_date", "label": _("Posting Date"), "fieldtype": "Date", "width": 100},
        {"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 130},
        {"fieldname": "reference_doctype", "label": _("Reference DocType"), "fieldtype": "Data", "width": 110},
        {"fieldname": "reference_name", "label": _("Reference Document"), "fieldtype": "Dynamic Link", "options": "reference_doctype", "width": 160},
        {"fieldname": "payment_entry", "label": _("Payment Entry"), "fieldtype": "Link", "options": "Payment Entry", "width": 150},
        {"fieldname": "payment_reference", "label": _("Payment Reference Row"), "fieldtype": "Data", "width": 150},
        {"fieldname": "operation_type", "label": _("Operation"), "fieldtype": "Data", "width": 100},
        {"fieldname": "party_account_currency", "label": _("Party Currency"), "fieldtype": "Link", "options": "Currency", "width": 100},
        {"fieldname": "allocation_delta", "label": _("Allocation Delta"), "fieldtype": "Currency", "options": "party_account_currency", "width": 130},
        {"fieldname": "company_currency_allocation_delta", "label": _("Company Currency Delta"), "fieldtype": "Currency", "options": "company_currency", "width": 150},
        {"fieldname": "previous_collection_ratio", "label": _("Previous Ratio"), "fieldtype": "Float", "width": 110},
        {"fieldname": "new_collection_ratio", "label": _("New Ratio"), "fieldtype": "Float", "width": 110},
        {"fieldname": "collection_ratio_delta", "label": _("Ratio Delta"), "fieldtype": "Float", "width": 100},
        {"fieldname": "is_reversal", "label": _("Reversal"), "fieldtype": "Check", "width": 80},
        {"fieldname": "reverses_event", "label": _("Reverses Event"), "fieldtype": "Link", "options": "Commission Collection Allocation Event", "width": 150},
    ]


def get_data(filters):
    query = _build_filters(filters)
    # get_list (not get_all) so Frappe applies document and User Permission
    # checks: the register exposes financial data and must not leak rows of a
    # company the session user cannot access.
    rows = frappe.get_list(
        "Commission Collection Allocation Event",
        filters=query,
        fields=_FIELDS,
        order_by="posting_date desc, creation desc",
        # get_list paginates by default: 0 keeps the register complete.
        limit_page_length=0,
    )
    out = []
    for row in rows or []:
        row = dict(row)
        for field in (
            "allocation_delta",
            "company_currency_allocation_delta",
            "previous_collection_ratio",
            "new_collection_ratio",
            "collection_ratio_delta",
        ):
            row[field] = flt(row.get(field))
        out.append(row)
    return out

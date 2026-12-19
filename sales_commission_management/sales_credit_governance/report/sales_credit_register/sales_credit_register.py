# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt, getdate

READ_ROLES = ("System Manager", "Commission Manager", "Accounts Manager")


def execute(filters=None):
    _require_read_access()
    filters = filters or {}
    return get_columns(), get_data(filters)


def _require_read_access():
    """The credit register is administrative: finance and governance roles only.

    DocType read permissions are the first gate. This check keeps the register
    itself out of seller-facing workspaces.
    """
    if not set(frappe.get_roles()) & set(READ_ROLES):
        frappe.throw(
            _("You are not permitted to view the sales credit ledger."),
            frappe.PermissionError,
        )


def get_columns():
    return [
        {"fieldname": "event_key", "label": _("Event"), "fieldtype": "Data", "width": 120},
        {"fieldname": "source_document", "label": _("Source Document"), "fieldtype": "Data", "width": 170},
        {"fieldname": "source_row", "label": _("Source Row"), "fieldtype": "Data", "width": 120},
        {"fieldname": "recipient_type", "label": _("Recipient Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "recipient_id", "label": _("Recipient"), "fieldtype": "Data", "width": 150},
        {"fieldname": "credit_type", "label": _("Credit Type"), "fieldtype": "Data", "width": 130},
        {"fieldname": "credit_pool", "label": _("Pool"), "fieldtype": "Data", "width": 120},
        {"fieldname": "event_type", "label": _("Event Type"), "fieldtype": "Data", "width": 100},
        {"fieldname": "credited_amount", "label": _("Credited Amount"), "fieldtype": "Currency", "options": "currency", "width": 130},
        {"fieldname": "credited_quantity", "label": _("Credited Qty"), "fieldtype": "Float", "width": 110},
        {"fieldname": "currency", "label": _("Currency"), "fieldtype": "Link", "options": "Currency", "width": 90},
        {"fieldname": "credit_rule_version", "label": _("Rule Version"), "fieldtype": "Data", "width": 140},
        {"fieldname": "company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 130},
        {"fieldname": "creation", "label": _("Created"), "fieldtype": "Datetime", "width": 160},
    ]


def get_data(filters):
    conditions = {}
    if filters.get("company"):
        conditions["company"] = filters["company"]
    if filters.get("recipient"):
        conditions["recipient_id"] = filters["recipient"]
    if filters.get("event_type"):
        conditions["event_type"] = filters["event_type"]
    if filters.get("credit_pool"):
        conditions["credit_pool"] = filters["credit_pool"]
    if filters.get("source_document"):
        conditions["source_document"] = filters["source_document"]

    # Events carry source identity, not a posting date: date filters apply to
    # the ledger creation time.
    from_date = getdate(filters["from_date"]) if filters.get("from_date") else None
    to_date = getdate(filters["to_date"]) if filters.get("to_date") else None

    rows = frappe.get_list(
        "Sales Credit Event",
        filters=conditions,
        fields=[
            "event_key",
            "source_document",
            "source_row",
            "recipient_type",
            "recipient_id",
            "credit_type",
            "credit_pool",
            "event_type",
            "credited_amount",
            "credited_quantity",
            "currency",
            "credit_rule_version",
            "company",
            "creation",
        ],
        order_by="creation desc",
        limit_page_length=0,
    )

    data = []
    for row in rows:
        created = getdate(row.creation) if row.creation else None
        if from_date and (not created or created < from_date):
            continue
        if to_date and (not created or created > to_date):
            continue
        data.append(
            {
                "event_key": row.event_key,
                "source_document": row.source_document,
                "source_row": row.source_row,
                "recipient_type": row.recipient_type,
                "recipient_id": row.recipient_id,
                "credit_type": row.credit_type,
                "credit_pool": row.credit_pool,
                "event_type": row.event_type,
                "credited_amount": flt(row.credited_amount),
                "credited_quantity": flt(row.credited_quantity),
                "currency": row.currency,
                "credit_rule_version": row.credit_rule_version,
                "company": row.company,
                "creation": row.creation,
            }
        )
    return data

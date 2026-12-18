"""Record-level access rules for commission documents (Phase 3).

Owner, recipient and viewer are different concepts:

- the document owner is whoever created the record (Frappe ``owner``);
- the commission recipient is the Sales Person or Sales Partner the entry
  belongs to (``sales_person`` / ``sales_partner``);
- an authorized viewer is a user allowed to read it, either because they are
  the recipient or because their role grants portfolio access.

A user holding only ``Sales Person`` or ``Sales Performance User`` roles reads
only entries addressed to their own linked Sales Person. Every other permitted
role keeps the DocType-level access it already has.
"""

import frappe

from sales_commission_management.sales_commission_management.utils import (
    is_commission_privileged,
)

RESTRICTED_ROLES = ("Sales Person", "Sales Performance User")


def has_restricted_role(user=None):
    """Whether the user must be limited to their own Sales Person records."""
    user = user or frappe.session.user
    if is_commission_privileged(user):
        return False
    return bool(set(frappe.get_roles(user)) & set(RESTRICTED_ROLES))


def get_user_sales_person(user=None):
    """The Sales Person linked to the user through Employee, or None."""
    user = user or frappe.session.user
    user_name = frappe.db.get_value("User", {"email": user}, "name") or user
    employee = frappe.db.get_value("Employee", {"user_id": user_name}, "name")
    if not employee:
        employee = frappe.db.get_value("Employee", {"user_id": user}, "name")
    if not employee:
        return None
    return frappe.db.get_value("Sales Person", {"employee": employee}, "name")


def commission_entry_has_permission(doc, ptype="read", user=None):
    """Document-level check for one Commission Entry."""
    if not has_restricted_role(user):
        return True
    sales_person = get_user_sales_person(user)
    if not sales_person:
        return False
    return (doc.get("sales_person") or "") == sales_person


def commission_entry_query_conditions(user=None):
    """List/report SQL condition; empty means no restriction."""
    if not has_restricted_role(user):
        return ""
    sales_person = get_user_sales_person(user)
    if not sales_person:
        # No linked Sales Person: deny rather than widen.
        return "1=0"
    return "`tabCommission Entry`.`sales_person` = {0}".format(
        frappe.db.escape(sales_person)
    )

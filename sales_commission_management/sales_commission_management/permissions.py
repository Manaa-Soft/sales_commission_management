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
from frappe.utils import nowdate

RESTRICTED_ROLES = ("Sales Person", "Sales Performance User")

# Roles that already hold portfolio-level Commission Entry read access through
# the DocType permissions. This policy is local to the Commission Entry
# permission layer on purpose: the shared is_commission_privileged() helper
# also governs other commission operations and must not be widened without
# auditing its callers. Accounts User is included because its DocType
# permission grants portfolio read.
PORTFOLIO_ROLES = (
    "System Manager",
    "Commission Manager",
    "Accounts Manager",
    "Accounts User",
    "Sales Manager",
)


def has_restricted_role(user=None):
    """Whether the user must be limited to their own Sales Person records."""
    user = user or frappe.session.user
    roles = set(frappe.get_roles(user))
    if roles & set(PORTFOLIO_ROLES):
        return False
    return bool(roles & set(RESTRICTED_ROLES))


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


# Visibility follows the HR reporting line (who a manager oversees), never the
# compensation roll-up (who earns override credit).
VISIBILITY_RELATIONSHIP_TYPE = "Reporting"


def _descendant_positions(position, on_date):
    from sales_commission_management.sales_commission_management import organization

    seen = set()
    stack = list(
        organization.get_child_positions(
            position, on_date, relationship_type=VISIBILITY_RELATIONSHIP_TYPE
        )
        or []
    )
    while stack:
        current = stack.pop()
        if not current or current in seen:
            continue
        seen.add(current)
        stack.extend(
            organization.get_child_positions(
                current, on_date, relationship_type=VISIBILITY_RELATIONSHIP_TYPE
            )
            or []
        )
    return seen


def get_visible_sales_persons(user=None, on_date=None):
    """Sales Persons whose Commission Entries the user may read.

    The user's own recipient, plus holders of descendant seats over the
    Reporting line, plus holders of seats in the units those seats belong to,
    all as of ``on_date``. Effective-dated: a relationship that ended grants
    nothing today, and no hierarchy grants access to a Sales Person outside it.
    """
    from sales_commission_management.sales_commission_management import organization

    user = user or frappe.session.user
    on_date = on_date or nowdate()
    own = get_user_sales_person(user)
    if not own:
        return set()
    visible = {own}
    for position in organization.get_active_positions(own, on_date) or []:
        seats = _descendant_positions(position, on_date)
        for unit in organization.get_position_units(position, on_date) or []:
            for member in organization.get_unit_members(unit, on_date) or []:
                member_position = (
                    member.get("position") if hasattr(member, "get") else None
                )
                if member_position:
                    seats.add(member_position)
        for seat in seats:
            holder = organization.get_position_holder(seat, on_date)
            if holder and holder[0] == "Sales Person" and holder[1]:
                visible.add(holder[1])
    return visible


def commission_entry_has_permission(doc, ptype="read", user=None):
    """Document-level check for one Commission Entry."""
    if not has_restricted_role(user):
        return True
    visible = get_visible_sales_persons(user)
    if not visible:
        return False
    return (doc.get("sales_person") or "") in visible


def commission_entry_query_conditions(user=None):
    """List/report SQL condition; empty means no restriction."""
    if not has_restricted_role(user):
        return ""
    visible = get_visible_sales_persons(user)
    if not visible:
        # No linked Sales Person: deny rather than widen.
        return "1=0"
    return "`tabCommission Entry`.`sales_person` in ({0})".format(
        ", ".join(frappe.db.escape(name) for name in sorted(visible))
    )

"""Effective-dated organization resolution (Stage 2).

Answers organizational questions as of a date - who holds a seat, which
seats a unit contained, how seats roll up, and what scope a seat or unit
covered - from the effective-dated organization doctypes. Historical
questions never read today's rows.
"""

import frappe
from frappe import _

from sales_commission_management.sales_commission_management.effective_dating import (
    effective_filters,
    is_effective,
)

__all__ = [
    "find_aligned_owners",
    "get_active_assignment",
    "get_active_positions",
    "get_alignments",
    "get_child_positions",
    "get_parent_positions",
    "get_position_holder",
    "get_position_units",
    "get_unit_leader",
    "get_unit_members",
    "is_effective",
]


def _effective_rows(doctype, on_date, match=None, fields=("name",), order_by=None, limit=None):
    filters, or_filters = effective_filters(on_date, match)
    return frappe.get_all(
        doctype,
        filters=filters,
        or_filters=or_filters,
        fields=list(fields),
        order_by=order_by,
        limit_page_length=limit,
    )


def get_active_assignment(position, on_date):
    """The assignment holding ``position`` on ``on_date``, or None.

    Overlapping rows are corrupt data (the doctype rejects them) and fail
    explicitly instead of picking an arbitrary holder.
    """
    rows = _effective_rows(
        "Sales Position Assignment",
        on_date,
        {"position": position},
        fields=[
            "name",
            "position",
            "participant_type",
            "participant",
            "valid_from",
            "valid_to",
        ],
        order_by="valid_from desc",
        limit=2,
    )
    if len(rows) > 1:
        frappe.throw(
            _(
                "Sales Position {0} has overlapping assignments on {1}: {2}. "
                "Resolve the overlap before resolving attribution."
            ).format(position, on_date, ", ".join(row.get("name") for row in rows))
        )
    return rows[0] if rows else None


def get_active_positions(participant, on_date, participant_type="Sales Person"):
    """Seats held by a participant on a date (a person may hold several)."""
    filters, or_filters = effective_filters(
        on_date, {"participant": participant, "participant_type": participant_type}
    )
    return frappe.get_all(
        "Sales Position Assignment",
        filters=filters,
        or_filters=or_filters,
        pluck="position",
        order_by="valid_from asc",
    )


def get_position_units(position, on_date):
    """Organization units containing the seat on a date."""
    filters, or_filters = effective_filters(on_date, {"position": position})
    return frappe.get_all(
        "Sales Organization Unit Membership",
        filters=filters,
        or_filters=or_filters,
        pluck="organization_unit",
        order_by="valid_from asc",
    )


def get_position_holder(position, on_date):
    """Participant identity ``(type, name)`` holding the seat, or None.

    The type is part of the identity: a Sales Person and a Sales Partner can
    share a name, so the name alone cannot attribute work to the right party.
    """
    row = get_active_assignment(position, on_date)
    if not row:
        return None
    return (row.get("participant_type"), row.get("participant"))


def get_unit_members(organization_unit, on_date):
    """Seat membership rows of ``organization_unit`` on ``on_date``."""
    return _effective_rows(
        "Sales Organization Unit Membership",
        on_date,
        {"organization_unit": organization_unit},
        fields=["name", "position", "is_leader", "valid_from", "valid_to"],
        order_by="valid_from asc",
    )


def get_unit_leader(organization_unit, on_date):
    """Position leading the unit on ``on_date``, or None."""
    for row in get_unit_members(organization_unit, on_date):
        if row.get("is_leader"):
            return row.get("position")
    return None


def get_parent_positions(position, on_date, relationship_type=None):
    """Seats that ``position`` rolls up into on ``on_date``."""
    match = {"child_position": position}
    if relationship_type:
        match["relationship_type"] = relationship_type
    rows = _effective_rows(
        "Sales Position Relationship", on_date, match, fields=["parent_position"]
    )
    return [row.get("parent_position") for row in rows]


def get_child_positions(position, on_date, relationship_type=None):
    """Seats rolling up into ``position`` on ``on_date``."""
    match = {"parent_position": position}
    if relationship_type:
        match["relationship_type"] = relationship_type
    rows = _effective_rows(
        "Sales Position Relationship", on_date, match, fields=["child_position"]
    )
    return [row.get("child_position") for row in rows]


def get_alignments(on_date, position=None, organization_unit=None):
    """Effective alignment rows for exactly one owner on ``on_date``."""
    if bool(position) == bool(organization_unit):
        frappe.throw(
            _("Pass exactly one of position or organization_unit to get_alignments.")
        )
    match = {"position": position} if position else {"organization_unit": organization_unit}
    return _effective_rows(
        "Sales Territory Alignment",
        on_date,
        match,
        fields=[
            "name",
            "position",
            "organization_unit",
            "territory",
            "item_group",
            "customer_group",
            "channel",
            "valid_from",
            "valid_to",
        ],
        order_by="valid_from asc",
    )


def find_aligned_owners(
    territory,
    on_date,
    item_group=None,
    customer_group=None,
    channel=None,
    company=None,
):
    """Seats and units whose alignment covers the scope on ``on_date``.

    An alignment dimension that is set must equal the requested value; an
    unset dimension matches anything. Each owner is returned once, from its
    most specific matching alignment, most specific first. When ``company``
    is given, only owners belonging to that company are returned. Owners are
    returned by identity only - expanding a unit to its member seats is the
    caller's choice via get_unit_members.
    """
    rows = _effective_rows(
        "Sales Territory Alignment",
        on_date,
        {"territory": territory},
        fields=[
            "name",
            "position",
            "organization_unit",
            "territory",
            "item_group",
            "customer_group",
            "channel",
        ],
    )
    requested = {
        "item_group": item_group,
        "customer_group": customer_group,
        "channel": channel,
    }
    best = {}
    for row in rows:
        specificity = 0
        matches = True
        for dimension, value in requested.items():
            row_value = row.get(dimension)
            if not row_value:
                continue
            specificity += 1
            if row_value != value:
                matches = False
                break
        if not matches:
            continue
        owner_type = "Position" if row.get("position") else "Organization Unit"
        owner = row.get("position") or row.get("organization_unit")
        key = (owner_type, owner)
        if key not in best or specificity > best[key].specificity:
            best[key] = frappe._dict(
                name=row.get("name"),
                owner_type=owner_type,
                owner=owner,
                territory=row.get("territory"),
                item_group=row.get("item_group"),
                customer_group=row.get("customer_group"),
                channel=row.get("channel"),
                specificity=specificity,
            )
    owners = list(best.values())
    if company:
        owners = [
            owner
            for owner in owners
            if owner.owner
            in _owners_of_company(
                company, [o.owner for o in owners if o.owner_type == "Position"],
                [o.owner for o in owners if o.owner_type == "Organization Unit"],
            )
        ]
    return sorted(owners, key=lambda owner: owner.specificity, reverse=True)


def _owners_of_company(company, position_names, unit_names):
    """Owner identities (both types) of ``company`` among the given names."""
    allowed = set()
    if position_names:
        allowed |= set(
            frappe.get_all(
                "Sales Position",
                filters={"name": ["in", position_names], "company": company},
                pluck="name",
            )
        )
    if unit_names:
        allowed |= set(
            frappe.get_all(
                "Sales Organization Unit",
                filters={"name": ["in", unit_names], "company": company},
                pluck="name",
            )
        )
    return allowed


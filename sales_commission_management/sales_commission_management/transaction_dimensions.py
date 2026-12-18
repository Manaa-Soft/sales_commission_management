"""Effective-dated transaction dimensions (Stage 3).

Resolves what a transaction line belongs to - commercial region, item group,
customer group, channel - from the effective-dated organization model as of
the transaction date, so later processing never reads today's alignment.
The result is frozen into the item attribution snapshot.

The region policy: the most specific effective Sales Territory Alignment of
the line's seller seats (or their units) whose territory equals or contains the
customer territory and whose item / customer group / channel scope matches.
With no match the customer territory is the region and the source says so;
when the most specific alignments disagree on the region, resolution fails
closed instead of freezing an arbitrary territory.
"""

import frappe
from frappe import _

REGION_SOURCE_ALIGNMENT = "Sales Territory Alignment"
REGION_SOURCE_CUSTOMER_TERRITORY = "Customer Territory"

# Policy version of the mapping resolver, frozen with the evidence so a later
# resolver change never reinterprets an old transaction. It identifies the
# resolver's *semantics* only - the inclusive effective-date window, company
# scoping of seats and units, and tie handling - and is bumped only when one of
# those rules changes. It is not the application version, and it does not
# change when organization data changes.
ORGANIZATION_RESOLVER_VERSION = "1"

DIMENSION_KEYS = (
    "customer_territory",
    "item_group",
    "customer_group",
    "channel",
    "seller_positions",
    "region",
    "region_source",
    "region_alignment",
    "region_candidates",
    "region_ambiguous",
)

# Snapshot v8 adds the participant-to-position evidence. v7 blocks stay valid
# without it (unknown, never fabricated).
V8_DIMENSION_KEYS = DIMENSION_KEYS + (
    "seller_position_assignments",
    "organization_policy_version",
)

_SCOPE_DIMENSIONS = ("item_group", "customer_group", "channel")


def _get(obj, fieldname, default=None):
    if obj is None:
        return default
    getter = getattr(obj, "get", None)
    if callable(getter):
        try:
            return getter(fieldname, default)
        except TypeError:
            value = getter(fieldname)
            return default if value is None else value
    return getattr(obj, fieldname, default)


def _default_assignment_resolver(sales_person, on_date):
    from sales_commission_management.sales_commission_management import organization

    return organization.get_active_positions(sales_person, on_date)


def _default_membership_resolver(position, on_date):
    from sales_commission_management.sales_commission_management import organization

    return organization.get_position_units(position, on_date)


def _default_position_company_resolver(position):
    return frappe.db.get_value("Sales Position", position, "company")


def _default_unit_company_resolver(unit):
    return frappe.db.get_value("Sales Organization Unit", unit, "company")


def _default_assignment_row_resolver(position, on_date):
    from sales_commission_management.sales_commission_management import organization

    return organization.get_active_assignment(position, on_date)


def _default_alignment_resolver(owner_type, owner, on_date):
    from sales_commission_management.sales_commission_management import organization

    if owner_type == "unit":
        return organization.get_alignments(on_date, organization_unit=owner)
    return organization.get_alignments(on_date, position=owner)


def _default_territory_covers(ancestor, descendant):
    """True when ``ancestor`` is ``descendant`` or a Territory-tree ancestor."""
    if not ancestor or not descendant:
        return False
    if ancestor == descendant:
        return True
    bounds = frappe.db.get_value(
        "Territory", ancestor, ["lft", "rgt"], as_dict=True
    )
    inner = frappe.db.get_value(
        "Territory", descendant, ["lft", "rgt"], as_dict=True
    )
    if not bounds or not inner:
        return False
    return bounds.lft <= inner.lft and bounds.rgt >= inner.rgt


def _default_item_group_resolver(item):
    group = _get(item, "item_group")
    if group:
        return group
    item_code = _get(item, "item_code")
    if item_code and frappe.db.exists("Item", item_code):
        return frappe.db.get_value("Item", item_code, "item_group")
    return None


def _default_customer_group_resolver(doc):
    group = _get(doc, "customer_group")
    if group:
        return group
    customer = _get(doc, "customer")
    if customer and frappe.db.exists("Customer", customer):
        return frappe.db.get_value("Customer", customer, "customer_group")
    return None


def _scope_specificity(alignment):
    return sum(1 for dim in _SCOPE_DIMENSIONS if _get(alignment, dim))


def _scope_matches(
    alignment, territory, item_group, customer_group, channel, territory_covers
):
    alignment_territory = _get(alignment, "territory")
    if not territory_covers(alignment_territory, territory):
        return False
    for dimension, value in (
        ("item_group", item_group),
        ("customer_group", customer_group),
        ("channel", channel),
    ):
        alignment_value = _get(alignment, dimension)
        if alignment_value and alignment_value != value:
            return False
    return True


def resolve_transaction_dimensions(
    doc,
    item,
    on_date=None,
    assignment_resolver=None,
    membership_resolver=None,
    alignment_resolver=None,
    territory_covers=None,
    item_group_resolver=None,
    customer_group_resolver=None,
    position_company_resolver=None,
    unit_company_resolver=None,
    assignment_row_resolver=None,
):
    """Frozen transaction dimensions for one invoice item line.

    Every dependency is injectable so the policy is testable without a
    database; the defaults read the effective-dated organization doctypes.
    ``channel`` has no ERPNext source field yet: an alignment that sets a
    channel never matches a line without one.
    """
    assignment_resolver = assignment_resolver or _default_assignment_resolver
    membership_resolver = membership_resolver or _default_membership_resolver
    alignment_resolver = alignment_resolver or _default_alignment_resolver
    territory_covers = territory_covers or _default_territory_covers
    item_group_resolver = item_group_resolver or _default_item_group_resolver
    customer_group_resolver = customer_group_resolver or _default_customer_group_resolver
    position_company_resolver = (
        position_company_resolver or _default_position_company_resolver
    )
    unit_company_resolver = unit_company_resolver or _default_unit_company_resolver
    assignment_row_resolver = assignment_row_resolver or _default_assignment_row_resolver
    on_date = on_date or _get(doc, "posting_date")

    territory = _get(doc, "territory")
    item_group = item_group_resolver(item)
    customer_group = customer_group_resolver(doc)
    channel = None
    doc_company = _get(doc, "company")

    positions = set()
    seats = {}
    for team_row in _get(doc, "sales_team") or []:
        sales_person = (_get(team_row, "sales_person") or "").strip()
        if not sales_person:
            continue
        for position in assignment_resolver(sales_person, on_date) or []:
            # A seller can hold seats in several companies; a seat of another
            # company must never set this invoice's region.
            if doc_company and position_company_resolver(position) != doc_company:
                continue
            positions.add(position)
            assignment = assignment_row_resolver(position, on_date) or {}
            if not _get(assignment, "name"):
                frappe.throw(
                    _("Sales Position {0} has no active assignment on {1}.").format(
                        position, on_date
                    )
                )
            assignment_identity = (
                _get(assignment, "participant_type"),
                _get(assignment, "participant"),
            )
            if assignment_identity != ("Sales Person", sales_person):
                # The participant is a dynamic link: the complete identity
                # matters, not just the name.
                frappe.throw(
                    _(
                        "Sales Position {0} is held by {1} {2}, not Sales Person "
                        "{3}, on {4}."
                    ).format(
                        position,
                        assignment_identity[0] or "-",
                        assignment_identity[1] or "-",
                        sales_person,
                        on_date,
                    )
                )
            seat = {
                "participant_type": "Sales Person",
                "participant": sales_person,
                "position": position,
                "position_assignment": _get(assignment, "name"),
                "valid_from": str(_get(assignment, "valid_from") or ""),
                "valid_to": str(_get(assignment, "valid_to") or ""),
                "company": position_company_resolver(position),
            }
            seats[(sales_person, position, seat["position_assignment"] or "")] = seat
    units = set()
    for position in positions:
        for unit in membership_resolver(position, on_date) or []:
            # The same company boundary applies to the seat's units.
            if doc_company and unit_company_resolver(unit) != doc_company:
                continue
            units.add(unit)

    candidates = {}
    owners = [("position", name) for name in positions]
    owners += [("unit", name) for name in units]
    for owner_type, owner in owners:
        for alignment in alignment_resolver(owner_type, owner, on_date) or []:
            if not _scope_matches(
                alignment, territory, item_group, customer_group, channel,
                territory_covers,
            ):
                continue
            name = _get(alignment, "name")
            if name not in candidates:
                candidates[name] = alignment

    ranked = sorted(
        candidates.values(),
        key=lambda alignment: (-_scope_specificity(alignment), _get(alignment, "name") or ""),
    )
    top_specificity = _scope_specificity(ranked[0]) if ranked else None
    top_alignments = [
        alignment
        for alignment in ranked
        if _scope_specificity(alignment) == top_specificity
    ]
    top_regions = {_get(alignment, "territory") for alignment in top_alignments}
    if len(top_regions) > 1:
        # Never freeze an arbitrary region: an ambiguous alignment must be
        # resolved by a human before historical evidence is written.
        frappe.throw(
            _(
                "Sales region is ambiguous: alignments {0} map to regions {1}. "
                "Resolve the overlapping Sales Territory Alignments."
            ).format(
                ", ".join(_get(alignment, "name") for alignment in top_alignments),
                ", ".join(sorted(top_regions)),
            )
        )
    regions = []
    for alignment in ranked:
        region = _get(alignment, "territory")
        if region and region not in regions:
            regions.append(region)

    return {
        "customer_territory": territory,
        "item_group": item_group,
        "customer_group": customer_group,
        "channel": channel,
        "seller_positions": sorted(positions),
        "region": regions[0] if regions else territory,
        "region_source": (
            REGION_SOURCE_ALIGNMENT if regions else REGION_SOURCE_CUSTOMER_TERRITORY
        ),
        "region_alignment": _get(ranked[0], "name") if ranked else None,
        "region_candidates": regions,
        "region_ambiguous": 0,
        "seller_position_assignments": [
            seats[key] for key in sorted(seats)
        ],
        "organization_policy_version": ORGANIZATION_RESOLVER_VERSION,
    }


def validate_dimensions_block(dimensions, schema_version=7):
    """Structural and consistency validation of a frozen dimensions block."""
    if not isinstance(dimensions, dict):
        frappe.throw(_("Frozen transaction dimensions must be an object."))
    required = (
        V8_DIMENSION_KEYS if int(schema_version or 7) >= 8 else DIMENSION_KEYS
    )
    for key in required:
        if key not in dimensions:
            frappe.throw(
                _("Frozen transaction dimensions are missing {0}.").format(key)
            )
    for key in ("seller_positions", "region_candidates"):
        value = dimensions.get(key)
        if not isinstance(value, list):
            frappe.throw(
                _("Frozen transaction dimensions field {0} must be a list.").format(key)
            )
    if dimensions.get("region_ambiguous") not in (0, 1, True, False, None):
        frappe.throw(_("Frozen transaction dimensions region_ambiguous must be a flag."))
    candidates = dimensions.get("region_candidates") or []
    region = dimensions.get("region")
    source = dimensions.get("region_source")
    if source not in (REGION_SOURCE_ALIGNMENT, REGION_SOURCE_CUSTOMER_TERRITORY):
        frappe.throw(
            _("Frozen transaction dimensions region_source {0} is invalid.").format(source)
        )
    if bool(candidates) != (source == REGION_SOURCE_ALIGNMENT):
        frappe.throw(
            _(
                "Frozen transaction dimensions region_source {0} contradicts its "
                "region candidates."
            ).format(source)
        )
    # The chosen region is always the first ranked candidate, or the customer
    # territory when no alignment matched.
    expected_region = candidates[0] if candidates else dimensions.get("customer_territory")
    if region != expected_region:
        frappe.throw(
            _(
                "Frozen transaction dimensions region {0} is not the top "
                "candidate {1}."
            ).format(region, expected_region)
        )
    if int(schema_version or 7) >= 8:
        seats = dimensions.get("seller_position_assignments")
        if not isinstance(seats, list):
            frappe.throw(_("Frozen seller position assignments must be a list."))
        for seat in seats:
            # valid_to may stay empty for an open-ended assignment; the rest
            # is required evidence.
            for field in (
                "participant_type",
                "participant",
                "position",
                "position_assignment",
                "valid_from",
                "company",
            ):
                if not _get(seat, field):
                    frappe.throw(
                        _(
                            "A frozen seller position assignment is missing {0}."
                        ).format(field)
                    )
            if _get(seat, "participant_type") not in ("Sales Person", "Sales Partner"):
                frappe.throw(
                    _("Frozen seller position assignment has invalid participant type {0}.").format(
                        _get(seat, "participant_type")
                    )
                )
        if not dimensions.get("organization_policy_version"):
            frappe.throw(
                _("Frozen dimensions are missing the organization policy version.")
            )
    return True

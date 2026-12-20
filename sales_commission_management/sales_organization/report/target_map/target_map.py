# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt
"""Target Map: read-only diagnostic of the organization chain.

Shows ``Sales Person -> Position Assignment -> Sales Position -> Organization
Unit -> Territory Alignment`` as of one date and exposes missing, expired,
overlapping or conflicting evidence. It never corrects a record: every finding
is reported for an operator to resolve.
"""

import frappe
from frappe import _
from frappe.utils import cint, getdate, today

from sales_commission_management.sales_commission_management.effective_dating import (
    is_effective,
)

PRIMARY_DOCTYPE = "Sales Position Assignment"

ASSIGNMENT_FIELDS = (
    "name",
    "position",
    "participant_type",
    "participant",
    "valid_from",
    "valid_to",
)

POSITION_FIELDS = ("name", "position_name", "company", "enabled")
UNIT_FIELDS = ("name", "unit_name", "company", "enabled")
MEMBERSHIP_FIELDS = (
    "name",
    "organization_unit",
    "position",
    "is_leader",
    "valid_from",
    "valid_to",
)
ALIGNMENT_FIELDS = (
    "name",
    "position",
    "organization_unit",
    "territory",
    "item_group",
    "customer_group",
    "channel",
    "valid_from",
    "valid_to",
)

ISSUE_MISSING_ASSIGNMENT = "Missing Assignment"
ISSUE_EXPIRED_ASSIGNMENT = "Expired Assignment"
ISSUE_FUTURE_ASSIGNMENT = "Future Assignment"
ISSUE_OVERLAPPING_ASSIGNMENT = "Overlapping Assignment"
ISSUE_MISSING_POSITION = "Missing Position"
ISSUE_DISABLED_POSITION = "Disabled Position"
ISSUE_MISSING_UNIT = "No Organization Unit"
ISSUE_MISSING_ALIGNMENT = "No Territory Alignment"
ISSUE_MULTIPLE_LEADERS = "Multiple Unit Leaders"
ISSUE_CONFLICTING_ALIGNMENT = "Conflicting Territory Alignment"


def execute(filters=None):
    if not frappe.has_permission(PRIMARY_DOCTYPE, "read"):
        frappe.throw(_("Not permitted to read {0}.").format(_(PRIMARY_DOCTYPE)), frappe.PermissionError)
    filters = frappe._dict(filters or {})
    on_date = getdate(filters.get("as_of_date") or today())
    columns = get_columns()
    data = get_data(filters, on_date)
    if cint(filters.get("only_issues")):
        data = [row for row in data if row.get("issue_type")]
    return columns, data


def get_columns():
    return [
        {"fieldname": "sales_person", "label": _("Sales Person"), "fieldtype": "Link", "options": "Sales Person", "width": 150},
        {"fieldname": "assignment", "label": _("Assignment"), "fieldtype": "Link", "options": "Sales Position Assignment", "width": 150},
        {"fieldname": "position", "label": _("Sales Position"), "fieldtype": "Link", "options": "Sales Position", "width": 140},
        {"fieldname": "position_company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
        {"fieldname": "assignment_from", "label": _("Assignment From"), "fieldtype": "Date", "width": 100},
        {"fieldname": "assignment_to", "label": _("Assignment To"), "fieldtype": "Date", "width": 100},
        {"fieldname": "organization_units", "label": _("Organization Units"), "fieldtype": "Data", "width": 200},
        {"fieldname": "territory_alignments", "label": _("Territory Alignments"), "fieldtype": "Data", "width": 240},
        {"fieldname": "issue_type", "label": _("Issue"), "fieldtype": "Data", "width": 170},
        {"fieldname": "issue_detail", "label": _("Issue Detail"), "fieldtype": "Data", "width": 320},
    ]


def get_data(filters, on_date):
    assignments = _get_assignments()
    positions = _by_name(_get_all("Sales Position", POSITION_FIELDS))
    units = _by_name(_get_all("Sales Organization Unit", UNIT_FIELDS))
    memberships = _get_all("Sales Organization Unit Membership", MEMBERSHIP_FIELDS)
    alignments = _get_all("Sales Territory Alignment", ALIGNMENT_FIELDS)

    # Seat evidence is always read unscoped; the sales-person filter only
    # narrows the rows shown, never the overlap or coverage check.
    effective_all = [
        row
        for row in assignments
        if is_effective(row, on_date) and _in_company(row.position, positions, filters.get("company"))
    ]
    effective_assignments = [
        row
        for row in effective_all
        if not filters.get("sales_person")
        or (row.participant == filters.sales_person and row.participant_type == "Sales Person")
    ]
    assignments_by_position = _group(effective_all, "position")
    memberships_by_position = _group(
        [row for row in memberships if is_effective(row, on_date)], "position"
    )
    alignments_by_owner = _alignments_by_owner(
        [row for row in alignments if is_effective(row, on_date)]
    )

    rows = []
    for assignment in sorted(effective_assignments, key=lambda row: (row.position, row.valid_from)):
        position = positions.get(assignment.position)
        position_units = memberships_by_position.get(assignment.position, [])
        unit_names = _unique(
            units[unit.organization_unit].unit_name
            if unit.organization_unit in units
            else unit.organization_unit
            for unit in position_units
        )
        owner_alignments = list(alignments_by_owner.get(("Position", assignment.position), []))
        for unit in position_units:
            owner_alignments.extend(
                alignments_by_owner.get(("Organization Unit", unit.organization_unit), [])
            )

        issues, details = [], []
        if not position:
            issues.append(ISSUE_MISSING_POSITION)
            details.append(_("Assignment {0} points at a missing Sales Position.").format(assignment.name))
        elif not cint(position.enabled):
            issues.append(ISSUE_DISABLED_POSITION)
            details.append(_("Sales Position {0} is disabled.").format(assignment.position))

        if len(assignments_by_position.get(assignment.position, [])) > 1:
            issues.append(ISSUE_OVERLAPPING_ASSIGNMENT)
            details.append(
                _("Sales Position {0} has {1} overlapping assignments on {2}: {3}.").format(
                    assignment.position,
                    len(assignments_by_position[assignment.position]),
                    on_date,
                    ", ".join(row.name for row in assignments_by_position[assignment.position]),
                )
            )

        if not position_units:
            issues.append(ISSUE_MISSING_UNIT)
            details.append(_("Sales Position {0} belongs to no Organization Unit on {1}.").format(assignment.position, on_date))
        else:
            leaders = _group(position_units, "organization_unit")
            for unit, leader_rows in leaders.items():
                if len([row for row in leader_rows if cint(row.is_leader)]) > 1:
                    issues.append(ISSUE_MULTIPLE_LEADERS)
                    details.append(_("Organization Unit {0} has more than one effective leader.").format(unit))

        if not owner_alignments:
            issues.append(ISSUE_MISSING_ALIGNMENT)
            details.append(_("Sales Position {0} and its units have no effective Territory Alignment.").format(assignment.position))
        conflicts = _alignment_conflicts(owner_alignments)
        if conflicts:
            issues.append(ISSUE_CONFLICTING_ALIGNMENT)
            details.extend(conflicts)

        rows.append(
            {
                "sales_person": assignment.participant if assignment.participant_type == "Sales Person" else None,
                "assignment": assignment.name,
                "position": assignment.position,
                "position_company": position.company if position else None,
                "assignment_from": assignment.valid_from,
                "assignment_to": assignment.valid_to,
                "organization_units": ", ".join(unit_names),
                "territory_alignments": ", ".join(_alignment_label(row) for row in owner_alignments),
                "issue_type": "; ".join(_unique(issues)),
                "issue_detail": " ".join(details),
            }
        )

    rows.extend(_seat_gaps(positions, assignments, on_date, filters.get("company")))
    rows.extend(_participant_gaps(assignments, effective_all, filters, on_date))
    return rows


def _in_company(position_name, positions, company):
    if not company:
        return True
    position = positions.get(position_name)
    return bool(position and position.company == company)


def _seat_gaps(positions, assignments, on_date, company=None):
    """Enabled seats with no holder on the date, split into never vs expired."""
    rows = []
    held = {row.position for row in assignments if is_effective(row, on_date)}
    for name, position in sorted(positions.items()):
        if name in held or not cint(position.enabled):
            continue
        if company and position.company != company:
            continue
        history = [row for row in assignments if row.position == name]
        expired = history and all(row.valid_to and getdate(row.valid_to) < on_date for row in history)
        rows.append(
            {
                "position": name,
                "position_company": position.company,
                "issue_type": ISSUE_EXPIRED_ASSIGNMENT if expired else ISSUE_MISSING_ASSIGNMENT,
                "issue_detail": _(
                    "{0} has no holder on {1}{2}."
                ).format(
                    name,
                    on_date,
                    _("; the last assignment ended on {0}").format(
                        max(getdate(row.valid_to) for row in history if row.valid_to)
                    )
                    if expired
                    else "",
                ),
            }
        )
    return rows


def _participant_gaps(assignments, effective_assignments, filters, on_date):
    """Participants with history but no effective seat (or the requested one)."""
    if filters.get("sales_person"):
        participants = {filters.sales_person}
    else:
        participants = {row.participant for row in assignments if row.participant_type == "Sales Person"}
    covered = {row.participant for row in effective_assignments}
    rows = []
    for participant in sorted(participants - covered):
        history = [row for row in assignments if row.participant == participant]
        if history:
            ended = [getdate(row.valid_to) for row in history if row.valid_to]
            upcoming = [getdate(row.valid_from) for row in history if getdate(row.valid_from) > on_date]
            if ended and not upcoming and max(ended) < on_date:
                issue = ISSUE_EXPIRED_ASSIGNMENT
                detail = _("No effective assignment on {0}; last ended {1}.").format(on_date, max(ended))
            elif upcoming:
                issue = ISSUE_FUTURE_ASSIGNMENT
                detail = _("No effective assignment on {0}; next starts {1}.").format(on_date, min(upcoming))
            else:
                issue = ISSUE_OVERLAPPING_ASSIGNMENT
                detail = _("No unambiguous effective assignment on {0}.").format(on_date)
        else:
            detail = _("No Sales Position Assignment exists for {0}.").format(participant)
            issue = ISSUE_MISSING_ASSIGNMENT
        rows.append({"sales_person": participant, "issue_type": issue, "issue_detail": detail})
    return rows


def _get_assignments():
    return frappe.get_list(
        PRIMARY_DOCTYPE,
        fields=list(ASSIGNMENT_FIELDS),
        order_by="valid_from desc",
        limit_page_length=0,
    )


def _get_all(doctype, fields, filter_field=None, filter_value=None):
    filters = {filter_field: filter_value} if filter_field and filter_value else {}
    return frappe.get_list(
        doctype,
        filters=filters,
        fields=list(fields),
        limit_page_length=0,
    )


def _alignments_by_owner(alignments):
    grouped = {}
    for row in alignments:
        if row.position:
            grouped.setdefault(("Position", row.position), []).append(row)
        elif row.organization_unit:
            grouped.setdefault(("Organization Unit", row.organization_unit), []).append(row)
    return grouped


def _alignment_conflicts(alignments):
    """Same owner and scope, different territory: the region cannot be resolved."""
    conflicts = []
    by_scope = {}
    for row in alignments:
        key = (
            row.position or row.organization_unit,
            row.item_group or "",
            row.customer_group or "",
            row.channel or "",
        )
        by_scope.setdefault(key, set()).add(row.territory)
    for (owner, item_group, customer_group, channel), territories in by_scope.items():
        if len(territories) > 1:
            conflicts.append(
                _("Owner {0} scope ({1}/{2}/{3}) names several territories: {4}.").format(
                    owner,
                    item_group or _("any"),
                    customer_group or _("any"),
                    channel or _("any"),
                    ", ".join(sorted(territories)),
                )
            )
    return conflicts


def _alignment_label(row):
    scope = "/".join(value for value in (row.item_group, row.customer_group, row.channel) if value)
    owner = row.position or row.organization_unit
    return "{0}: {1}{2}".format(owner, row.territory, " [{}]".format(scope) if scope else "")


def _by_name(rows):
    return {row.name: row for row in rows}


def _group(rows, fieldname):
    grouped = {}
    for row in rows:
        grouped.setdefault(row.get(fieldname), []).append(row)
    return grouped


def _unique(values):
    seen, result = set(), []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result

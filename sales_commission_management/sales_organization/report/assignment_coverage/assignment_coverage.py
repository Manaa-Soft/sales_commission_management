# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt
"""Assignment Coverage: read-only period diagnostic for seat coverage.

Answers "which salespeople have valid assignments for this period?" and the
inverse: unassigned participants, unassigned seats and overlapping effective
periods. It reports; it never edits an assignment.
"""

import frappe
from frappe import _
from frappe.utils import cint, date_diff, getdate, today

PRIMARY_DOCTYPE = "Sales Position Assignment"
MAX_PARTICIPANTS = 5000

ASSIGNMENT_FIELDS = (
    "name",
    "position",
    "participant_type",
    "participant",
    "valid_from",
    "valid_to",
)

ISSUE_UNASSIGNED_SEAT = "Unassigned Seat"
ISSUE_UNASSIGNED_PARTICIPANT = "Unassigned Participant"
ISSUE_OVERLAP = "Overlapping Periods"
ISSUE_MISSING_POSITION = "Missing Position"
ISSUE_MISSING_UNIT = "No Organization Unit"


def execute(filters=None):
    if not frappe.has_permission(PRIMARY_DOCTYPE, "read"):
        frappe.throw(_("Not permitted to read {0}.").format(_(PRIMARY_DOCTYPE)), frappe.PermissionError)
    filters = frappe._dict(filters or {})
    period_start, period_end = _period(filters)
    data, message = get_data(filters, period_start, period_end)
    if cint(filters.get("only_gaps")):
        data = [row for row in data if row.get("issue_type")]
    columns = get_columns()
    if message:
        return columns, data, message
    return columns, data


def _period(filters):
    period_start = getdate(filters.get("from_date") or today())
    period_end = getdate(filters.get("to_date") or period_start)
    if period_end < period_start:
        frappe.throw(_("To Date cannot be before From Date."))
    return period_start, period_end


def get_columns():
    return [
        {"fieldname": "sales_person", "label": _("Sales Person"), "fieldtype": "Link", "options": "Sales Person", "width": 150},
        {"fieldname": "position", "label": _("Sales Position"), "fieldtype": "Link", "options": "Sales Position", "width": 140},
        {"fieldname": "position_company", "label": _("Company"), "fieldtype": "Link", "options": "Company", "width": 120},
        {"fieldname": "assignment", "label": _("Assignment"), "fieldtype": "Link", "options": "Sales Position Assignment", "width": 150},
        {"fieldname": "valid_from", "label": _("Valid From"), "fieldtype": "Date", "width": 100},
        {"fieldname": "valid_to", "label": _("Valid To"), "fieldtype": "Date", "width": 100},
        {"fieldname": "covered_from", "label": _("Covered From"), "fieldtype": "Date", "width": 100},
        {"fieldname": "covered_to", "label": _("Covered To"), "fieldtype": "Date", "width": 100},
        {"fieldname": "coverage_days", "label": _("Coverage Days"), "fieldtype": "Int", "width": 100},
        {"fieldname": "coverage_status", "label": _("Coverage Status"), "fieldtype": "Data", "width": 130},
        {"fieldname": "organization_units", "label": _("Organization Units"), "fieldtype": "Data", "width": 180},
        {"fieldname": "issue_type", "label": _("Issue"), "fieldtype": "Data", "width": 160},
        {"fieldname": "issue_detail", "label": _("Issue Detail"), "fieldtype": "Data", "width": 320},
    ]


def get_data(filters, period_start, period_end):
    period_days = date_diff(period_end, period_start) + 1
    assignments = _get_assignments()
    positions = {row.name: row for row in _get_all("Sales Position", ("name", "position_name", "company", "enabled"))}
    units = {row.name: row for row in _get_all("Sales Organization Unit", ("name", "unit_name", "company", "enabled"))}
    memberships = _get_all(
        "Sales Organization Unit Membership",
        ("name", "organization_unit", "position", "is_leader", "valid_from", "valid_to"),
    )

    # Seat coverage is always read unscoped; the sales-person filter only
    # narrows the rows shown.
    overlapping_all = [
        row
        for row in assignments
        if _overlaps(row, period_start, period_end) and _in_company(row.position, positions, filters.get("company"))
    ]
    overlapping = [
        row
        for row in overlapping_all
        if not filters.get("sales_person")
        or (row.participant == filters.sales_person and row.participant_type == "Sales Person")
    ]
    overlap_pairs = _overlap_pairs(overlapping_all)

    rows = []
    for assignment in sorted(overlapping, key=lambda row: (row.position, row.valid_from)):
        position = positions.get(assignment.position)
        covered_from, covered_to = _clip(assignment, period_start, period_end)
        covered_days = date_diff(covered_to, covered_from) + 1
        position_units = _units_for_position(memberships, assignment.position, period_start, period_end, units)

        issues, details = [], []
        if not position:
            issues.append(ISSUE_MISSING_POSITION)
            details.append(_("Sales Position {0} does not exist.").format(assignment.position))
        if not position_units:
            issues.append(ISSUE_MISSING_UNIT)
            details.append(_("Sales Position {0} has no Organization Unit in this period.").format(assignment.position))
        for other in overlap_pairs.get(assignment.name, []):
            issues.append(ISSUE_OVERLAP)
            details.append(_("Effective period overlaps assignment {0}.").format(other))

        rows.append(
            {
                "sales_person": assignment.participant if assignment.participant_type == "Sales Person" else None,
                "position": assignment.position,
                "position_company": position.company if position else None,
                "assignment": assignment.name,
                "valid_from": assignment.valid_from,
                "valid_to": assignment.valid_to,
                "covered_from": covered_from,
                "covered_to": covered_to,
                "coverage_days": covered_days,
                "coverage_status": _("Fully Covered") if covered_days == period_days else _("Partially Covered"),
                "organization_units": ", ".join(position_units),
                "issue_type": "; ".join(_unique(issues)),
                "issue_detail": " ".join(details),
            }
        )

    rows.extend(_seat_gaps(positions, assignments, period_start, period_end, filters.get("company")))
    participant_rows, message = _participant_gaps(overlapping_all, filters, period_start, period_end)
    rows.extend(participant_rows)
    return rows, message


def _in_company(position_name, positions, company):
    if not company:
        return True
    position = positions.get(position_name)
    return bool(position and position.company == company)


def _seat_gaps(positions, assignments, period_start, period_end, company=None):
    rows = []
    covered = {row.position for row in assignments if _overlaps(row, period_start, period_end)}
    for name, position in sorted(positions.items()):
        if name in covered or not cint(position.enabled):
            continue
        if company and position.company != company:
            continue
        history = [row for row in assignments if row.position == name]
        rows.append(
            {
                "position": name,
                "position_company": position.company,
                "coverage_status": _("Not Covered"),
                "issue_type": ISSUE_UNASSIGNED_SEAT,
                "issue_detail": _("Sales Position {0} has no holder between {1} and {2}{3}.").format(
                    name,
                    period_start,
                    period_end,
                    _("; its assignments ended before the period") if history and _all_before(history, period_start) else "",
                ),
            }
        )
    return rows


def _participant_gaps(overlapping, filters, period_start, period_end):
    query_filters = {"enabled": 1}
    if filters.get("sales_person"):
        query_filters["name"] = filters.sales_person
    participants = frappe.get_list(
        "Sales Person",
        filters=query_filters,
        fields=["name", "sales_person_name"],
        limit_page_length=MAX_PARTICIPANTS + 1,
    )
    message = None
    if len(participants) > MAX_PARTICIPANTS:
        participants = participants[:MAX_PARTICIPANTS]
        message = _(
            "More than {0} Sales Persons match. Only the first {0} are checked; narrow the filters for a complete result."
        ).format(MAX_PARTICIPANTS)
    covered = {row.participant for row in overlapping if row.participant_type == "Sales Person"}
    rows = []
    for participant in participants:
        if participant.name in covered:
            continue
        rows.append(
            {
                "sales_person": participant.name,
                "coverage_status": _("Not Covered"),
                "issue_type": ISSUE_UNASSIGNED_PARTICIPANT,
                "issue_detail": _("{0} has no assignment between {1} and {2}.").format(
                    participant.name,
                    period_start,
                    period_end,
                ),
            }
        )
    return rows, message


def _overlap_pairs(assignments):
    """Map assignment name -> names it overlaps, per position. Reported, not resolved."""
    by_position = {}
    for row in assignments:
        by_position.setdefault(row.position, []).append(row)
    pairs = {}
    for rows in by_position.values():
        rows = sorted(rows, key=lambda row: getdate(row.valid_from))
        for index, current in enumerate(rows):
            for other in rows[index + 1:]:
                if _overlaps(current, getdate(other.valid_from), getdate(other.valid_to) if other.valid_to else None):
                    pairs.setdefault(current.name, []).append(other.name)
                    pairs.setdefault(other.name, []).append(current.name)
    return pairs


def _overlaps(row, period_start, period_end):
    """Inclusive window overlap; a missing Valid To or period end is open-ended."""
    start = getdate(row.valid_from)
    end = getdate(row.valid_to) if row.valid_to else None
    if period_end and start > period_end:
        return False
    if period_start and end and period_start > end:
        return False
    return True


def _clip(row, period_start, period_end):
    start = max(getdate(row.valid_from), period_start)
    end = min(getdate(row.valid_to), period_end) if row.valid_to else period_end
    return start, end


def _all_before(rows, period_start):
    return all(row.valid_to and getdate(row.valid_to) < period_start for row in rows)


def _units_for_position(memberships, position, period_start, period_end, units):
    names = []
    for row in memberships:
        if row.position != position or not _overlaps(row, period_start, period_end):
            continue
        names.append(units[row.organization_unit].unit_name if row.organization_unit in units else row.organization_unit)
    return _unique(names)


def _get_assignments():
    return frappe.get_list(
        PRIMARY_DOCTYPE,
        fields=list(ASSIGNMENT_FIELDS),
        order_by="valid_from desc",
        limit_page_length=0,
    )


def _get_all(doctype, fields, filter_field=None, filter_value=None):
    filters = {filter_field: filter_value} if filter_field and filter_value else {}
    return frappe.get_list(doctype, filters=filters, fields=list(fields), limit_page_length=0)


def _unique(values):
    seen, result = set(), []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result

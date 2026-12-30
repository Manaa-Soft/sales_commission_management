# Copyright (c) 2026, Manaa-Soft and contributors
# Sales Organization Dashboard metrics for B2.4.4.2.

import frappe
from frappe import _
from frappe.utils import getdate, nowdate

ORG_ROLES = ("System Manager", "Commission Manager", "Accounts Manager")


def _require_org_access():
    """Server-side authorization for Organization dashboard endpoints."""
    if not set(frappe.get_roles()) & set(ORG_ROLES):
        frappe.throw(
            "You are not permitted to view Organization dashboard metrics.",
            frappe.PermissionError,
        )


def _today():
    return getdate(nowdate())


def _effective_company(filters):
    """Resolve and validate the effective company.

    Returns None when no company is selected.
    Raises PermissionError when an explicitly selected company is unauthorized.
    """
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = filters.get("company")
    if not company:
        return None
    if not frappe.has_permission("Company", "read", company):
        frappe.throw(
            "You are not permitted to access company: " + str(company),
            frappe.PermissionError,
        )
    return company


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_active_positions(filters=None):
    """Count of enabled Sales Positions, scoped by company."""
    _require_org_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    flt = {"enabled": 1}
    if company:
        flt["company"] = company
    positions = frappe.get_list("Sales Position", filters=flt, fields=["name"], ignore_permissions=False)
    return len(positions)


@frappe.whitelist()
def number_card_filled_positions(filters=None):
    """Count of enabled positions with an active assignment."""
    _require_org_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    today = _today()
    flt = {"enabled": 1}
    if company:
        flt["company"] = company
    positions = frappe.get_list("Sales Position", filters=flt, fields=["name"], ignore_permissions=False)
    count = 0
    for pos in positions:
        pname = pos.get("name") if isinstance(pos, dict) else getattr(pos, "name", None)
        assignments = frappe.get_list(
            "Sales Position Assignment",
            filters={
                "position": pname,
                "valid_from": ["<=", str(today)],
            },
            fields=["valid_to"],
            ignore_permissions=False,
        )
        for a in assignments:
            vt = a.get("valid_to") if isinstance(a, dict) else getattr(a, "valid_to", None)
            if vt is None or getdate(vt) >= today:
                count += 1
                break
    return count


@frappe.whitelist()
def number_card_open_positions(filters=None):
    """Count of enabled positions without an active assignment."""
    _require_org_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    today = _today()
    flt = {"enabled": 1}
    if company:
        flt["company"] = company
    positions = frappe.get_list("Sales Position", filters=flt, fields=["name"], ignore_permissions=False)
    count = 0
    for pos in positions:
        pname = pos.get("name") if isinstance(pos, dict) else getattr(pos, "name", None)
        assignments = frappe.get_list(
            "Sales Position Assignment",
            filters={
                "position": pname,
                "valid_from": ["<=", str(today)],
            },
            fields=["valid_to"],
            ignore_permissions=False,
        )
        has_active = False
        for a in assignments:
            vt = a.get("valid_to") if isinstance(a, dict) else getattr(a, "valid_to", None)
            if vt is None or getdate(vt) >= today:
                has_active = True
                break
        if not has_active:
            count += 1
    return count


@frappe.whitelist()
def number_card_coverage_gaps(filters=None):
    """Count of territories with no active Sales Territory Alignment.

    Alignment records are scoped through positions belonging to the authorized
    company. If a company filter is provided, only positions for that company
    are considered.
    """
    _require_org_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    today = _today()

    pos_filters = {"enabled": 1}
    if company:
        pos_filters["company"] = company
    positions = frappe.get_list("Sales Position", filters=pos_filters, fields=["name"], ignore_permissions=False)
    authorized_position_names = {p.get("name") if isinstance(p, dict) else getattr(p, "name", None) for p in positions}

    aligned = set()
    all_alignments = frappe.get_list(
        "Sales Territory Alignment",
        filters={"valid_from": ["<=", str(today)]},
        fields=["territory", "valid_to", "position"],
        ignore_permissions=False,
    )
    for a in all_alignments:
        pos = a.get("position") if isinstance(a, dict) else getattr(a, "position", None)
        if pos not in authorized_position_names:
            continue
        vt = a.get("valid_to") if isinstance(a, dict) else getattr(a, "valid_to", None)
        if vt is None or getdate(vt) >= today:
            aligned.add(a.get("territory") if isinstance(a, dict) else getattr(a, "territory", None))

    territories = frappe.get_list("Territory", fields=["name"], ignore_permissions=False)
    count = 0
    for t in territories:
        name = t.get("name") if isinstance(t, dict) else getattr(t, "name", None)
        if name not in aligned:
            count += 1
    return count


# ── Dashboard Charts ──────────────────────────────────────────────────────────

@frappe.whitelist()
def chart_position_coverage_by_territory(filters=None):
    """Distribution of enabled positions across territories."""
    _require_org_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    today = _today()
    pos_filters = {"enabled": 1}
    if company:
        pos_filters["company"] = company
    positions = frappe.get_list("Sales Position", filters=pos_filters, fields=["name"], ignore_permissions=False)
    result = {}
    for pos in positions:
        pname = pos.get("name") if isinstance(pos, dict) else getattr(pos, "name", None)
        alignments = frappe.get_list(
            "Sales Territory Alignment",
            filters={
                "position": pname,
                "valid_from": ["<=", str(today)],
            },
            fields=["territory", "valid_to"],
            ignore_permissions=False,
        )
        for a in alignments:
            t = a.get("territory") if isinstance(a, dict) else getattr(a, "territory", None)
            vt = a.get("valid_to") if isinstance(a, dict) else getattr(a, "valid_to", None)
            if vt is None or getdate(vt) >= today:
                result[t] = result.get(t, 0) + 1
    labels = list(result.keys())
    values = list(result.values())
    return {
        "labels": labels,
        "datasets": [{"name": _("Positions"), "values": values}],
    }


@frappe.whitelist()
def chart_assignment_status(filters=None):
    """Count of enabled positions by filled/open status."""
    _require_org_access()
    filters = frappe.parse_json(filters) if isinstance(filters, str) else filters
    if not isinstance(filters, dict):
        filters = {}
    company = _effective_company(filters)
    filled = number_card_filled_positions(filters)
    open_pos = number_card_open_positions(filters)
    return {
        "labels": [_("Filled"), _("Open")],
        "datasets": [{"name": _("Positions"), "values": [filled, open_pos]}],
    }
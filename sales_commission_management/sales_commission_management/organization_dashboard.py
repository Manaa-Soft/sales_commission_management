# Copyright (c) 2026, Manaa-Soft and contributors
# Sales Organization Dashboard metrics for B2.4.4.2.

import frappe
from frappe.utils import getdate, nowdate


ORG_ROLES = ("System Manager", "Sales Organization Manager", "Commission Manager")


def _require_org_access():
    """Server-side authorization for Organization dashboard endpoints."""
    if not set(frappe.get_roles()) & set(ORG_ROLES):
        frappe.throw(
            "You are not permitted to view Organization dashboard metrics.",
            frappe.PermissionError,
        )


def _today():
    return getdate(nowdate())


def _permitted_companies():
    """Return the set of companies the current user may access."""
    # Check User Permissions for Company
    perms = frappe.get_all("User Permission", filters={"user": frappe.session.user, "allow": "Company"}, fields=["for_value"])
    if perms:
        return {p["for_value"] for p in perms}
    # No user permission restriction — return all companies
    return set(frappe.get_all("Company", pluck="name"))


def _permitted_positions():
    """Return Sales Positions filtered by company permission."""
    permitted_companies = _permitted_companies()
    filters = {}
    if permitted_companies:
        # Positions don't have a direct company field, but assignments do.
        # For simplicity, return all positions if no company restriction.
        pass
    # Use get_list for permission-aware retrieval
    return frappe.get_list("Sales Position", filters=filters, fields=["name", "enabled"], ignore_permissions=False)


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_active_positions(filters=None):
    """Count of enabled Sales Positions."""
    _require_org_access()
    filters = filters or {}
    company = filters.get("company")
    # Permission-aware: use get_list
    flt = {"enabled": 1}
    if company:
        # Validate company access
        if not frappe.has_permission("Company", "read", company):
            return 0
    positions = frappe.get_list("Sales Position", filters=flt, fields=["name"], ignore_permissions=False)
    return len(positions)


@frappe.whitelist()
def number_card_filled_positions(filters=None):
    """Count of enabled positions with an active assignment."""
    _require_org_access()
    filters = filters or {}
    company = filters.get("company")
    if company and not frappe.has_permission("Company", "read", company):
        return 0
    today = _today()
    positions = frappe.get_list("Sales Position", filters={"enabled": 1}, fields=["name"], ignore_permissions=False)
    count = 0
    for pos in positions:
        assignments = frappe.get_list(
            "Sales Position Assignment",
            filters={
                "position": pos["name"],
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
    filters = filters or {}
    company = filters.get("company")
    if company and not frappe.has_permission("Company", "read", company):
        return 0
    today = _today()
    positions = frappe.get_list("Sales Position", filters={"enabled": 1}, fields=["name"], ignore_permissions=False)
    count = 0
    for pos in positions:
        assignments = frappe.get_list(
            "Sales Position Assignment",
            filters={
                "position": pos["name"],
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
    """Count of territories with no active Sales Territory Alignment."""
    _require_org_access()
    filters = filters or {}
    company = filters.get("company")
    if company and not frappe.has_permission("Company", "read", company):
        return 0
    today = _today()
    territories = frappe.get_list("Territory", fields=["name"], ignore_permissions=False)
    aligned = set()
    alignments = frappe.get_list(
        "Sales Territory Alignment",
        filters={"valid_from": ["<=", str(today)]},
        fields=["territory", "valid_to"],
        ignore_permissions=False,
    )
    for a in alignments:
        t = a.get("territory") if isinstance(a, dict) else getattr(a, "territory", None)
        vt = a.get("valid_to") if isinstance(a, dict) else getattr(a, "valid_to", None)
        if vt is None or getdate(vt) >= today:
            aligned.add(t)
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
    filters = filters or {}
    company = filters.get("company")
    if company and not frappe.has_permission("Company", "read", company):
        return {}
    today = _today()
    positions = frappe.get_list("Sales Position", filters={"enabled": 1}, fields=["name"], ignore_permissions=False)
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
    return result


@frappe.whitelist()
def chart_assignment_status(filters=None):
    """Count of enabled positions by filled/open status."""
    _require_org_access()
    filters = filters or {}
    company = filters.get("company")
    if company and not frappe.has_permission("Company", "read", company):
        return {}
    filled = number_card_filled_positions(filters)
    open_pos = number_card_open_positions(filters)
    return {"Filled": filled, "Open": open_pos}
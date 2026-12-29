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


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_active_positions(filters=None):
    """Count of enabled Sales Positions."""
    _require_org_access()
    return frappe.db.count("Sales Position", filters={"enabled": 1})


@frappe.whitelist()
def number_card_filled_positions(filters=None):
    """Count of enabled positions with an active assignment."""
    _require_org_access()
    today = _today()
    positions = frappe.get_all("Sales Position", filters={"enabled": 1}, fields=["name"])
    count = 0
    for pos in positions:
        assignments = frappe.get_all(
            "Sales Position Assignment",
            filters={
                "position": pos["name"],
                "valid_from": ["<=", str(today)],
            },
            fields=["valid_to"],
        )
        for a in assignments:
            vt = a.get("valid_to")
            if vt is None or getdate(vt) >= today:
                count += 1
                break
    return count


@frappe.whitelist()
def number_card_open_positions(filters=None):
    """Count of enabled positions without an active assignment."""
    _require_org_access()
    today = _today()
    positions = frappe.get_all("Sales Position", filters={"enabled": 1}, fields=["name"])
    count = 0
    for pos in positions:
        assignments = frappe.get_all(
            "Sales Position Assignment",
            filters={
                "position": pos["name"],
                "valid_from": ["<=", str(today)],
            },
            fields=["valid_to"],
        )
        has_active = False
        for a in assignments:
            vt = a.get("valid_to")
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
    today = _today()
    territories = frappe.get_all("Territory", fields=["name"])
    aligned = set()
    alignments = frappe.get_all(
        "Sales Territory Alignment",
        filters={"valid_from": ["<=", str(today)]},
        fields=["territory", "valid_to"],
    )
    for a in alignments:
        vt = a.get("valid_to")
        if vt is None or getdate(vt) >= today:
            aligned.add(a["territory"])
    count = 0
    for t in territories:
        if t["name"] not in aligned:
            count += 1
    return count


# ── Dashboard Charts ──────────────────────────────────────────────────────────

@frappe.whitelist()
def chart_position_coverage_by_territory(filters=None):
    """Distribution of enabled positions across territories."""
    _require_org_access()
    today = _today()
    positions = frappe.get_all("Sales Position", filters={"enabled": 1}, fields=["name"])
    result = {}
    for pos in positions:
        alignments = frappe.get_all(
            "Sales Territory Alignment",
            filters={
                "position": pos["name"],
                "valid_from": ["<=", str(today)],
            },
            fields=["territory", "valid_to"],
        )
        for a in alignments:
            vt = a.get("valid_to")
            if vt is None or getdate(vt) >= today:
                t = a["territory"]
                result[t] = result.get(t, 0) + 1
    return result


@frappe.whitelist()
def chart_assignment_status(filters=None):
    """Count of enabled positions by filled/open status."""
    _require_org_access()
    filled = number_card_filled_positions(filters)
    open_pos = number_card_open_positions(filters)
    return {"Filled": filled, "Open": open_pos}
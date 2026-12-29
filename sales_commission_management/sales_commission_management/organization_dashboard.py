# Copyright (c) 2026, Manaa-Soft and contributors
# Sales Organization Dashboard metrics for B2.4.4.2.

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate
from datetime import date


def _today():
    return getdate(nowdate())


# ── Number Cards ──────────────────────────────────────────────────────────────

@frappe.whitelist()
def number_card_active_positions(filters=None):
    """Count of enabled Sales Positions."""
    return frappe.db.count("Sales Position", filters={"enabled": 1})


@frappe.whitelist()
def number_card_filled_positions(filters=None):
    """Count of enabled positions with an active assignment (valid_from <= today <= valid_to)."""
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
    filled = number_card_filled_positions(filters)
    open_pos = number_card_open_positions(filters)
    return {"Filled": filled, "Open": open_pos}
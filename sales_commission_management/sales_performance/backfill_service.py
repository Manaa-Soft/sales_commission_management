"""Controlled historical backfill for Performance Target Progress Events (WP-G).

Dry-run-first, append-only, idempotent. Never modifies existing events.
"""

from __future__ import annotations

import frappe
from frappe import _


def backfill_preview(filters=None):
    """Dry-run: return what would be created without writing anything.

    Returns dict: {to_create: [...], to_skip: [...], to_reject: [...], to_fail: [...]}
    Each entry is a dict with at minimum {source_doctype, source_name, reason}.
    Performs no writes, no cache side effects.
    """
    filters = frappe._dict(filters or {})
    to_create = []
    to_skip = []
    to_reject = []
    to_fail = []

    if not frappe.db.table_exists("Performance Target"):
        return {"to_create": to_create, "to_skip": to_skip, "to_reject": to_reject, "to_fail": to_fail}

    targets = frappe.get_all(
        "Performance Target",
        filters={"docstatus": 1},
        fields=["name", "measurement_basis", "company", "period_from", "period_to"],
        limit_page_length=0,
    )
    for t in targets:
        # Check if events already exist (skip if so).
        existing = frappe.db.count(
            "Performance Target Progress Event",
            filters={"performance_target": t.name},
        )
        if existing:
            to_skip.append({"performance_target": t.name, "reason": "events_already_exist"})
            continue
        # For credit basis, check if sales credit events exist.
        if t.get("measurement_basis", "").endswith("Sales Credit") or "Credit" in (t.get("measurement_basis") or ""):
            sce_count = frappe.db.count("Sales Credit Event", filters={"company": t.get("company")}) if frappe.db.table_exists("Sales Credit Event") else 0
            if sce_count == 0:
                to_reject.append({"performance_target": t.name, "reason": "no_source_credit_events"})
                continue
        to_create.append({"performance_target": t.name, "reason": "eligible"})

    return {"to_create": to_create, "to_skip": to_skip, "to_reject": to_reject, "to_fail": to_fail}


def backfill_execute(filters=None, approved_by=None):
    """Authorized execution: append-only, idempotent.

    Requires approved_by. Returns audit record dict.
    """
    if not approved_by:
        frappe.throw(_("approved_by is required for backfill execution."))

    # Permission check.
    if not frappe.has_permission("Performance Target", "write"):
        frappe.throw(_("Not permitted to run backfill."))

    preview = backfill_preview(filters)
    audit = {
        "approved_by": approved_by,
        "created": [],
        "skipped": [e.get("performance_target") for e in preview["to_skip"]],
        "rejected": [e.get("performance_target") for e in preview["to_reject"]],
        "failed": [],
    }

    for entry in preview["to_create"]:
        pt_name = entry.get("performance_target")
        try:
            # Idempotency: skip if events already exist (race safety).
            existing = frappe.db.count(
                "Performance Target Progress Event",
                filters={"performance_target": pt_name},
            )
            if existing:
                audit["skipped"].append(pt_name)
                continue
            # Trigger the standard measurement path to create progress events.
            from sales_commission_management.sales_performance import performance_refresh as pr
            pr.refresh_for_target(pt_name)
            # Verify events were created.
            after = frappe.db.count(
                "Performance Target Progress Event",
                filters={"performance_target": pt_name},
            )
            if after > existing:
                audit["created"].append(pt_name)
            else:
                audit["skipped"].append(pt_name)
        except Exception as e:
            audit["failed"].append({"target": pt_name, "error": str(e)})
            frappe.log_error(frappe.get_traceback(), f"Backfill failed for {pt_name}")

    frappe.db.commit()
    return audit
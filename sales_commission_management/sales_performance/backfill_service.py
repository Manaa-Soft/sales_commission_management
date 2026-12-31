"""Controlled historical backfill for Performance Target Progress Events (WP-G).

Dry-run-first, append-only, idempotent. Never modifies existing events.
"""

from __future__ import annotations

import json

import frappe
from frappe import _


def _permission_aware_targets(filters):
    """Return submitted Performance Targets within scope, applying filters."""
    filters = frappe._dict(filters or {})
    query_filters = {"docstatus": 1}
    if filters.get("company"):
        query_filters["company"] = filters.get("company")
    if filters.get("performance_target"):
        query_filters["name"] = filters.get("performance_target")

    from sales_commission_management.sales_performance.performance_authorization import (
        user_roles, _portfolio_companies, PORTFOLIO_ROLES,
    )
    roles = user_roles()
    if "System Manager" not in roles and "Administrator" != frappe.session.user:
        if roles & PORTFOLIO_ROLES:
            companies = _portfolio_companies()
            if not companies:
                return []
            if "company" in query_filters:
                if query_filters["company"] not in companies:
                    return []
            else:
                query_filters["company"] = ["in", list(companies)]
        elif "Sales Performance Manager" in roles:
            from sales_commission_management.sales_performance.performance_authorization import _manager_scope
            scope = _manager_scope()
            if not scope:
                return []
            owners = {s[1] for s in scope if s[1]}
            if owners:
                query_filters["target_owner"] = ["in", list(owners)]
        elif "Sales Performance User" in roles:
            from sales_commission_management.sales_commission_management.permissions import get_user_sales_person
            own = get_user_sales_person()
            if not own:
                return []
            query_filters["target_owner"] = own
        else:
            return []

    targets = frappe.get_list(
        "Performance Target",
        filters=query_filters,
        fields=["name", "measurement_basis", "company", "period_from", "period_to"],
        limit_page_length=0,
    )
    return targets


def _verify_approval(approved_by, filters=None):
    """Verify approved_by identifies a real, authorized approver with scope."""
    if not approved_by:
        frappe.throw(_("approved_by is required for backfill execution."))
    if not frappe.db.exists("User", approved_by):
        frappe.throw(_("approved_by {0} is not a valid user.").format(approved_by))
    roles = frappe.get_roles(approved_by)
    if not (set(roles) & {"System Manager", "Sales Performance Manager", "Commission Manager", "Accounts Manager"}):
        frappe.throw(_("User {0} is not authorized to approve backfill.").format(approved_by))
    # Must differ from the executing user (maker-checker).
    if approved_by == frappe.session.user:
        frappe.throw(_("The approver must differ from the executing user."))
    # Scope check: if filters specify a company, the approver must have access.
    filters = frappe._dict(filters or {})
    if filters.get("company"):
        from sales_commission_management.sales_performance.performance_authorization import _portfolio_companies
        if "System Manager" not in roles:
            companies = _portfolio_companies(approved_by)
            if filters.get("company") not in companies and "Sales Performance Manager" not in roles:
                # Sales Performance Manager scope is checked separately; for
                # portfolio roles, enforce company membership.
                if roles & {"Commission Manager", "Accounts Manager"}:
                    if filters.get("company") not in companies:
                        frappe.throw(
                            _("Approver {0} is not authorized for company {1}.").format(
                                approved_by, filters.get("company")
                            )
                        )


def _has_completed_measurement(target_name):
    """Check if a target has completed measurement (not just any events).

    A target is considered fully measured when it has at least one Complete
    event and no events in Error or Incomplete status.
    """
    complete = frappe.db.count(
        "Performance Target Progress Event",
        filters={"performance_target": target_name, "calculation_status": "Complete"},
    )
    if complete == 0:
        return False
    incomplete = frappe.db.count(
        "Performance Target Progress Event",
        filters={"performance_target": target_name, "calculation_status": ["in", ["Incomplete", "Error"]]},
    )
    return incomplete == 0


def backfill_preview(filters=None):
    """Dry-run: return what would be created without writing anything.

    Returns dict: {to_create: [...], to_skip: [...], to_reject: [...], to_fail: [...]}
    Each entry is a dict with at minimum {performance_target, reason}.
    Performs no writes, no cache side effects.
    """
    filters = frappe._dict(filters or {})
    to_create = []
    to_skip = []
    to_reject = []
    to_fail = []

    if not frappe.db.table_exists("Performance Target"):
        return {"to_create": to_create, "to_skip": to_skip, "to_reject": to_reject, "to_fail": to_fail}

    targets = _permission_aware_targets(filters)
    for t in targets:
        pt_name = t.name if hasattr(t, "name") else t.get("name")
        # Check if completed measurement already exists (skip if so).
        if _has_completed_measurement(pt_name):
            to_skip.append({"performance_target": pt_name, "reason": "measurement_already_complete"})
            continue
        # For credit basis, check if sales credit events exist.
        basis = t.measurement_basis if hasattr(t, "measurement_basis") else t.get("measurement_basis")
        company = t.company if hasattr(t, "company") else t.get("company")
        if basis and ("Credit" in basis):
            sce_count = frappe.db.count("Sales Credit Event", filters={"company": company}) if frappe.db.table_exists("Sales Credit Event") else 0
            if sce_count == 0:
                to_reject.append({"performance_target": pt_name, "reason": "no_source_credit_events"})
                continue
        to_create.append({"performance_target": pt_name, "reason": "eligible"})

    return {"to_create": to_create, "to_skip": to_skip, "to_reject": to_reject, "to_fail": to_fail}


def backfill_execute(filters=None, approved_by=None):
    """Authorized execution: append-only, idempotent.

    Requires approved_by (verified approver). Returns audit record dict.
    Persists a durable audit record.
    """
    _verify_approval(approved_by, filters)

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
        savepoint = "backfill_" + (pt_name or "target")[:20]
        frappe.db.savepoint(savepoint)
        try:
            # Idempotency: skip if completed measurement already exists.
            if _has_completed_measurement(pt_name):
                audit["skipped"].append(pt_name)
                continue
            # Trigger the standard measurement path.
            from sales_commission_management.sales_performance import performance_refresh as pr
            pr.refresh_for_target(pt_name)
            after = frappe.db.count(
                "Performance Target Progress Event",
                filters={"performance_target": pt_name, "calculation_status": "Complete"},
            )
            if after > 0:
                audit["created"].append(pt_name)
            else:
                audit["skipped"].append(pt_name)
        except Exception as e:
            audit["failed"].append({"target": pt_name, "error": str(e)})
            frappe.log_error(frappe.get_traceback(), f"Backfill failed for {pt_name}")
            # Rollback only this target's writes.
            frappe.db.rollback(savepoint=savepoint)

    # Durable audit record — fail explicitly if persistence fails.
    try:
        frappe.get_doc({
            "doctype": "Error Log",
            "method": "backfill_execute",
            "error": json.dumps(audit, default=str),
        }).insert(ignore_permissions=True)
    except Exception as e:
        frappe.throw(_("Failed to persist backfill audit record: {0}").format(str(e)))

    frappe.db.commit()
    return audit
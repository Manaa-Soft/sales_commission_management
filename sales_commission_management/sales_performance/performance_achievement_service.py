"""Performance Achievement projection service (B2.1).

A Progress Event records what happened.  Achievement projects what the
events prove.  A Snapshot records what the organization officially approved.

This module is the ONLY writer of the current Achievement projection.  It
derives every displayed amount exclusively from the authoritative active
Progress Event population.  It never measures a source, never reads Sales
Invoice facts, and never touches other engines.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from sales_commission_management.sales_performance import performance_ledger as ledger
from sales_commission_management.sales_performance.performance_constants import ScopeMode


aggregate_target_from_events = ledger.aggregate_target_from_events

PROJECTION_VERSION = "proj-v1"
AGGREGATION_VERSION_FALLBACK = "agg-v1"


def _target_identity(target_name):
    try:
        doc = frappe.get_doc("Performance Target", target_name)
    except Exception:
        frappe.throw(_("Performance Target {0} not found.").format(target_name))
        return None
    return doc


def _full_period(request):
    if request is None:
        return False
    scope_mode = getattr(request, "scope_mode", None)
    if scope_mode is not None:
        try:
            return str(scope_mode).lower() in ("full", str(ScopeMode.FULL).lower())
        except Exception:
            return str(scope_mode).lower() == "full"
    trigger = getattr(request, "trigger", None)
    if trigger is not None:
        return str(trigger).upper() in ("REBUILD", "BACKFILL", "MANUAL")
    return False


def rebuild_current_achievement(target_name, *, effective_cutoff=None, knowledge_cutoff=None, request=None, coverage_status=None, coverage_run=None):
    """Rebuild the single current projection for *target_name* from events.

    Returns a dict with ``achievement`` (doc name) and ``result`` (a
    measurement-shaped summary for callers).
    """
    target = _target_identity(target_name)

    if effective_cutoff is None:
        effective_cutoff = now_datetime()
    if knowledge_cutoff is None:
        knowledge_cutoff = effective_cutoff

    agg = aggregate_target_from_events(
        target_name,
        plan_version=target.plan_version,
        config_hash=target.config_hash,
        knowledge_cutoff=knowledge_cutoff,
        effective_cutoff=effective_cutoff,
        period_from=target.period_from,
        period_to=target.period_to,
    )

    # Deterministic, per-target active projection key.
    active_key = str(target_name)

    # Serialize per target.
    frappe.db.sql(
        "select name from `tabPerformance Target` where name=%s for update",
        (target_name,),
    )

    existing_name = frappe.db.get_value(
        "Performance Achievement",
        {"active_projection_key": active_key},
        "name",
    )

    if existing_name:
        doc = frappe.get_doc("Performance Achievement", existing_name)
    else:
        doc = frappe.new_doc("Performance Achievement")
        doc.performance_target = target_name
        doc.active_projection_key = active_key

    doc.is_projection = 1

    # Identity / target fields.
    doc.target_version = target.plan_version
    doc.company = target.company
    doc.owner_type = target.owner_type
    doc.target_owner = target.target_owner
    doc.metric = target.metric
    doc.measurement_basis = target.measurement_basis
    doc.period_from = target.period_from
    doc.period_to = target.period_to
    doc.target_amount = target.target_value
    doc.currency = target.currency
    doc.uom = target.uom

    # Event-derived amounts (NEVER direct measurement).
    doc.achieved_amount = flt(agg.get("achieved_amount"))
    doc.achieved_quantity = flt(agg.get("achieved_quantity"))
    doc.measurement_status = agg.get("measurement_status") or "No Evidence"
    doc.event_count = int(agg.get("event_count") or 0)
    doc.active_event_count = int(agg.get("active_count") or 0)
    doc.complete_event_count = int(agg.get("complete_count") or agg.get("complete") or 0)
    doc.incomplete_event_count = int(agg.get("incomplete") or 0)
    doc.error_event_count = int(agg.get("error_count") or 0)
    doc.unresolved_event_count = int(agg.get("unresolved_count") or 0)

    # Evidence identity.
    doc.event_set_hash = agg.get("event_set_hash")
    doc.aggregation_version = agg.get("aggregation_version") or AGGREGATION_VERSION_FALLBACK
    doc.projection_version = PROJECTION_VERSION
    doc.knowledge_cutoff = knowledge_cutoff
    doc.as_of_cutoff = effective_cutoff

    # Coverage: only a full-period operation may establish/refresh coverage proof.
    # Incremental runs keep the last established proof.
    full_period = _full_period(request)
    if coverage_status is None and request is not None:
        coverage_status = getattr(request, "coverage_status", None)
    if coverage_run is None and request is not None:
        coverage_run = getattr(request, "coverage_run", None)
    if full_period:
        if coverage_status is None:
            # Derive a conservative coverage status from the aggregate.
            coverage_status = "Covered" if (agg.get("measurement_status") == "Complete" and int(agg.get("unresolved_count") or 0) == 0 and int(agg.get("active_count") or 0) >= 0) else (doc.coverage_status or "Unknown")
            # Empty population with no unresolved evidence and a full-period run
            # that genuinely covered the period counts as Covered (zero is real).
            if agg.get("measurement_status") == "No Evidence":
                # No evidence events at all -> coverage cannot be proven here;
                # keep prior coverage proof if any, else Unknown.
                coverage_status = doc.coverage_status or "Unknown"
        if coverage_status is not None:
            doc.coverage_status = coverage_status
            if coverage_status == "Covered":
                doc.coverage_established_on = effective_cutoff
            else:
                doc.coverage_established_on = doc.coverage_established_on
        if coverage_run is not None and hasattr(doc, "coverage_run"):
            doc.coverage_run = coverage_run
    # else: leave coverage_status / coverage_established_on / coverage_run untouched.

    # Diagnostic payload (redacted-ish; same shape as before).
    diagnostic = {
        "measurement_status": doc.measurement_status,
        "coverage_status": doc.coverage_status,
        "diagnostics": [],
        "event_aggregate": agg,
    }
    doc.measurement_diagnostic = json.dumps(diagnostic, sort_keys=True, separators=(",", ":"), default=str)

    # Preserve legacy approval fields: do not touch them.

    doc.flags.from_measurement_rebuild = True
    doc.save(ignore_permissions=True)

    result = {
        "performance_target": target_name,
        "target_version": target.plan_version,
        "as_of_cutoff": str(effective_cutoff),
        "coverage_status": doc.coverage_status,
        "measurement_status": doc.measurement_status,
        "achieved_amount": doc.achieved_amount,
        "achieved_quantity": doc.achieved_quantity,
        "currency": doc.currency,
        "uom": doc.uom,
        "diagnostics": [],
        "diagnostic_payload": {
            "measurement_status": doc.measurement_status,
            "coverage_status": doc.coverage_status,
            "diagnostics": [],
            "event_aggregate": agg,
        },
        "scope_mode": getattr(request, "scope_mode", None) if request is not None else None,
        "event_aggregate": agg,
    }

    return {"achievement": doc.name, "result": result}


# Backwards-compatible alias used by older callers / tests.
def _rebuild_performance_achievement_compat(target_name, as_of_cutoff=None, *, refresh_draft_name=None, result=None, **kwargs):
    return rebuild_current_achievement(
        target_name,
        effective_cutoff=as_of_cutoff,
        knowledge_cutoff=as_of_cutoff,
        request=kwargs.get("request"),
    )


# Expose aggregate for tests / introspection.
aggregate_target_from_events = ledger.aggregate_target_from_events

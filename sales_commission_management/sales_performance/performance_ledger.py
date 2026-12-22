"""Performance Target Progress Event writer (Phase 2).

Immutable ledger: append-only revisions. Never updates/deletes events.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe.utils import flt, now_datetime


def _hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_logical_key(*, target_name, plan_version, config_hash, owner_type, target_owner, source_doctype, source_document, source_row, metric, measurement_basis):
    return _hash({
        "performance_target": target_name,
        "plan_version": plan_version,
        "config_hash": config_hash,
        "owner_type": owner_type,
        "target_owner": target_owner,
        "source_doctype": source_doctype,
        "source_document": source_document,
        "source_row": source_row or "",
        "metric": metric,
        "measurement_basis": measurement_basis,
    })


def make_event_key(*, logical_key, event_type, reverses_event=None, supersedes_event=None, run_id=None):
    return _hash({
        "logical_key": logical_key,
        "event_type": event_type,
        "reverses_event": reverses_event or "",
        "supersedes_event": supersedes_event or "",
        "run_id": run_id or "",
    })


def _event_exists(event_key: str) -> bool:
    return bool(frappe.db.exists("Performance Target Progress Event", event_key))


def create_progress_event(values: dict, *, ignore_permissions: bool = True):
    """Insert immutable event. Idempotent by event_key."""
    event_key = values.get("event_key")
    if not event_key:
        raise ValueError("event_key is required")
    if _event_exists(event_key):
        return event_key
    doc = frappe.get_doc({"doctype": "Performance Target Progress Event", **values})
    doc.insert(ignore_permissions=ignore_permissions)
    return doc.name


def record_target_measurement(target, result, *, measurement_run=None, source_doctype=None, source_name=None):
    """Record measurement facts as immutable progress events.

    For each resolved fact row in result.measurement_rows, create a Credit event.
    Rows with unresolved diagnostics are recorded as Incomplete Credit events with reason.
    Idempotent by event_key (logical key + credit + run=None => stable per fact).
    """
    rows = result.get("measurement_rows") or []
    diagnostics = result.get("diagnostics") or []
    created = 0

    # If we have no fact rows, record a synthetic summary event for traceability.
    if not rows:
        logical_key = make_logical_key(
            target_name=target.name,
            plan_version=target.plan_version,
            config_hash=getattr(target, "config_hash", "") or "",
            owner_type=target.owner_type,
            target_owner=target.target_owner,
            source_doctype=source_doctype or "Manual",
            source_document=source_name or target.name,
            source_row="__summary__",
            metric=target.metric,
            measurement_basis=target.measurement_basis,
        )
        event_key = make_event_key(logical_key=logical_key, event_type="Credit", run_id=(measurement_run or ""))
        status = "Incomplete" if result.get("measurement_status") != "Complete" else "Complete"
        reason = (diagnostics[0].get("reason_code") if diagnostics else "") or ("" if status == "Complete" else "no_fact_rows")
        create_progress_event({
            "name": event_key,
            "event_key": event_key,
            "logical_key": logical_key,
            "event_type": "Credit",
            "company": target.company,
            "performance_target": target.name,
            "plan_version": target.plan_version,
            "target_config_hash": getattr(target, "config_hash", None),
            "owner_type": target.owner_type,
            "target_owner": target.target_owner,
            "source_doctype": source_doctype or "Manual",
            "source_document": source_name or target.name,
            "source_row": "__summary__",
            "posting_date": str(result.get("as_of_cutoff") or now_datetime())[:10],
            "metric": target.metric,
            "measurement_basis": target.measurement_basis,
            "period_from": target.period_from,
            "period_to": target.period_to,
            "calculation_status": status,
            "reason_code": reason,
            "credited_amount": result.get("achieved_amount") if target.metric != "Quantity" else None,
            "credited_quantity": result.get("achieved_quantity") if target.metric == "Quantity" else None,
            "metric_amount": result.get("achieved_amount") if target.metric != "Quantity" else result.get("achieved_quantity"),
            "currency": result.get("currency"),
            "uom": result.get("uom"),
            "measurement_run": measurement_run,
            "evidence_json": json.dumps(result.get("diagnostic_payload") or {}, sort_keys=True, default=str),
        })
        return 1

    for row in rows:
        source_doctype_row = row.get("source_doctype") or source_doctype or "Sales Invoice"
        source_document_row = row.get("source_document") or source_name or ""
        source_row_name = row.get("source_row") or ""
        logical_key = make_logical_key(
            target_name=target.name,
            plan_version=target.plan_version,
            config_hash=getattr(target, "config_hash", "") or "",
            owner_type=target.owner_type,
            target_owner=target.target_owner,
            source_doctype=source_doctype_row,
            source_document=source_document_row,
            source_row=source_row_name,
            metric=target.metric,
            measurement_basis=target.measurement_basis,
        )
        event_key = make_event_key(logical_key=logical_key, event_type="Credit", run_id=(measurement_run or ""))
        amount = row.get("amount")
        qty = row.get("quantity")
        create_progress_event({
            "name": event_key,
            "event_key": event_key,
            "logical_key": logical_key,
            "event_type": "Credit",
            "company": target.company,
            "performance_target": target.name,
            "plan_version": target.plan_version,
            "target_config_hash": getattr(target, "config_hash", None),
            "owner_type": target.owner_type,
            "target_owner": target.target_owner,
            "source_doctype": source_doctype_row,
            "source_document": source_document_row,
            "source_row": source_row_name,
            "posting_date": str(row.get("posting_date") or result.get("as_of_cutoff") or now_datetime())[:10],
            "metric": target.metric,
            "measurement_basis": target.measurement_basis,
            "period_from": target.period_from,
            "period_to": target.period_to,
            "calculation_status": "Complete" if row.get("resolution_status", "Resolved") == "Resolved" else "Incomplete",
            "reason_code": row.get("reason_code") or "",
            "base_net_amount": row.get("base_net_amount"),
            "resolved_cost_company": row.get("resolved_cost_company"),
            "gross_profit_company": row.get("gross_profit_company") if target.metric == "Gross Profit" else None,
            "metric_amount": amount,
            "credited_amount": amount if target.metric != "Quantity" else None,
            "credited_quantity": qty if target.metric == "Quantity" else None,
            "quantity": qty,
            "currency": row.get("currency") or result.get("currency"),
            "uom": row.get("uom") or result.get("uom"),
            "allocation_percentage": row.get("allocation_percentage"),
            "team_allocation_percentage": row.get("team_allocation_percentage"),
            "item_code": row.get("item_code"),
            "item_group": row.get("item_group"),
            "customer": row.get("customer"),
            "measurement_run": measurement_run,
            "evidence_json": json.dumps(row, sort_keys=True, default=str),
        })
        created += 1
    return created

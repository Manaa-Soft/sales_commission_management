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


def make_event_key(*, logical_key, event_type, evidence_hash=None, reverses_event=None, supersedes_event=None, run_id=None):
    return _hash({
        "logical_key": logical_key,
        "event_type": event_type,
        "evidence_hash": evidence_hash or "",
        "reverses_event": reverses_event or "",
        "supersedes_event": supersedes_event or "",
        "run_id": run_id or "",
    })


def _evidence_hash(payload: dict) -> str:
    keep = {
        "calculation_status": payload.get("calculation_status"),
        "reason_code": payload.get("reason_code"),
        "metric_amount": payload.get("metric_amount"),
        "credited_amount": payload.get("credited_amount"),
        "credited_quantity": payload.get("credited_quantity"),
        "qty": payload.get("qty"),
        "base_net_amount": payload.get("base_net_amount"),
        "resolved_cost_company": payload.get("resolved_cost_company"),
        "currency": payload.get("currency"),
        "uom": payload.get("uom"),
        "allocation_pct": payload.get("allocation_pct"),
        "source_modified": payload.get("source_modified"),
        "posting_date": payload.get("posting_date"),
    }
    return _hash(keep)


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


def start_measurement_run(*, source_doctype: str, source_name: str, source_docstatus=None, source_modified=None, company=None, cutoff=None, trigger="Invoice Submit", idempotency_key=None):
    if not idempotency_key:
        idempotency_key = _hash({
            "source_doctype": source_doctype,
            "source_name": source_name,
            "trigger": trigger,
            "cutoff": str(cutoff or ""),
        })
    existing = frappe.db.exists("Performance Measurement Run", {"idempotency_key": idempotency_key})
    if existing:
        return existing
    doc = frappe.get_doc({
        "doctype": "Performance Measurement Run",
        "idempotency_key": idempotency_key,
        "trigger": trigger,
        "status": "Running",
        "source_doctype": source_doctype,
        "source_name": source_name,
        "source_docstatus": source_docstatus,
        "source_modified": source_modified,
        "company": company,
        "cutoff": cutoff,
        "started_at": now_datetime(),
    })
    doc.insert(ignore_permissions=True)
    return doc.name


def finish_measurement_run(run_name: str, *, status: str, measurement_outcome: str | None = None, error_message: str | None = None, totals: dict | None = None):
    if not run_name or not frappe.db.exists("Performance Measurement Run", run_name):
        return
    doc = frappe.get_doc("Performance Measurement Run", run_name)
    if doc.status in {"Completed", "Failed"}:
        return
    doc.status = status
    if status == "Completed":
        doc.measurement_outcome = measurement_outcome or "Incomplete"
    if error_message:
        doc.error_message = error_message[:1000]
    totals = totals or {}
    for k in ("targets_selected", "targets_measured", "events_created", "events_reversed", "events_superseded"):
        if k in totals:
            doc.set(k, totals[k])
    doc.ended_at = now_datetime()
    doc.save(ignore_permissions=True)


def _signed_value(target, row_or_result):
    if target.metric == "Quantity":
        v = row_or_result.get("credited_quantity")
        if v is None:
            v = row_or_result.get("metric_amount")
        if v is None:
            v = row_or_result.get("quantity")
        return flt(v)
    v = row_or_result.get("credited_amount")
    if v is None:
        v = row_or_result.get("metric_amount")
    if v is None:
        v = row_or_result.get("amount")
    return flt(v)


def _find_latest_credit(logical_key: str):
    rows = frappe.get_all(
        "Performance Target Progress Event",
        filters={"logical_key": logical_key, "event_type": "Credit"},
        fields=[
            "name", "event_key", "logical_key", "calculation_status", "credited_amount",
            "credited_quantity", "metric_amount", "qty", "base_net_amount", "resolved_cost_company",
            "currency", "uom", "allocation_pct", "posting_date", "reason_code", "evidence_json",
            "company", "performance_target", "plan_version", "config_hash", "owner_type",
            "target_owner", "source_doctype", "source_document", "source_row", "measurement_basis",
            "period_from", "period_to", "metric",
        ],
        order_by="creation desc",
        limit_page_length=1,
    )
    return rows[0] if rows else None


def _is_reversed(event_name: str) -> bool:
    return bool(frappe.db.exists("Performance Target Progress Event", {"reverses_event": event_name, "event_type": "Reversal"}))


def _record_credit_for_row(target, result, row, *, measurement_run=None, source_doctype=None, source_name=None):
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
    amount = row.get("amount")
    qty = row.get("quantity")
    payload = {
        "logical_key": logical_key,
        "event_type": "Credit",
        "company": target.company,
        "performance_target": target.name,
        "plan_version": target.plan_version,
        "config_hash": getattr(target, "config_hash", None),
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
        "metric_amount": amount,
        "credited_amount": amount if target.metric != "Quantity" else None,
        "credited_quantity": qty if target.metric == "Quantity" else None,
        "qty": qty,
        "currency": row.get("currency") or result.get("currency"),
        "uom": row.get("uom") or result.get("uom"),
        "allocation_pct": row.get("allocation_percentage"),
        "item_code": row.get("item_code"),
        "item_group": row.get("item_group"),
        "customer": row.get("customer"),
        "source_modified": row.get("source_modified"),
        "measurement_run": measurement_run,
        "evidence_json": json.dumps(row, sort_keys=True, default=str),
    }
    ev_hash = _evidence_hash(payload)
    event_key = make_event_key(logical_key=logical_key, event_type="Credit", evidence_hash=ev_hash)
    payload["name"] = event_key
    payload["event_key"] = event_key

    latest = _find_latest_credit(logical_key)
    if latest and latest.name != event_key and not _is_reversed(latest.name):
        # Evidence changed: reverse only this logical contribution, then insert new revision.
        _reverse_event_row(
            latest,
            reason_code="evidence_changed",
            measurement_run=measurement_run,
        )
    create_progress_event(payload)
    return event_key


def record_target_measurement(target, result, *, measurement_run=None, source_doctype=None, source_name=None):
    """Record measurement facts as immutable progress events. Idempotent."""
    rows = result.get("measurement_rows") or []
    diagnostics = result.get("diagnostics") or []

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
        event_key = make_event_key(logical_key=logical_key, event_type="Credit")
        status = "Complete" if result.get("measurement_status") == "Complete" else "Incomplete"
        reason = (diagnostics[0].get("reason_code") if diagnostics else "") or ("" if status == "Complete" else "no_fact_rows")
        create_progress_event({
            "name": event_key,
            "event_key": event_key,
            "logical_key": logical_key,
            "event_type": "Credit",
            "company": target.company,
            "performance_target": target.name,
            "plan_version": target.plan_version,
            "config_hash": getattr(target, "config_hash", None),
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
        _record_credit_for_row(target, result, row, measurement_run=measurement_run, source_doctype=source_doctype, source_name=source_name)
    return len(rows)


def _reverse_event_row(row, *, measurement_run=None, reason_code="source_cancelled"):
    """Append a reversal for one credit event row. Idempotent by reversal event key."""
    row_name = row.get("name") if isinstance(row, dict) else getattr(row, "name", None)
    logical_key = row.get("logical_key") if isinstance(row, dict) else getattr(row, "logical_key", None)
    if not row_name or not logical_key:
        raise ValueError("credit event row must include name and logical_key")
    reversal_key = make_event_key(logical_key=logical_key, event_type="Reversal", reverses_event=row_name)
    if _event_exists(reversal_key):
        return None

    def _get(field):
        return row.get(field) if isinstance(row, dict) else getattr(row, field, None)

    metric = _get("metric")
    signed = _get("credited_amount") if metric != "Quantity" else _get("credited_quantity")
    if signed is None:
        signed = _get("metric_amount")
    signed = -abs(flt(signed))

    create_progress_event({
        "name": reversal_key,
        "event_key": reversal_key,
        "logical_key": logical_key,
        "event_type": "Reversal",
        "reverses_event": row_name,
        "company": _get("company"),
        "performance_target": _get("performance_target"),
        "plan_version": _get("plan_version"),
        "config_hash": _get("config_hash"),
        "owner_type": _get("owner_type"),
        "target_owner": _get("target_owner"),
        "source_doctype": _get("source_doctype"),
        "source_document": _get("source_document"),
        "source_row": _get("source_row"),
        "posting_date": str(_get("posting_date") or now_datetime())[:10],
        "metric": metric,
        "measurement_basis": _get("measurement_basis"),
        "period_from": _get("period_from"),
        "period_to": _get("period_to"),
        "calculation_status": "Complete",
        "reason_code": reason_code,
        "credited_amount": signed if metric != "Quantity" else None,
        "credited_quantity": signed if metric == "Quantity" else None,
        "metric_amount": signed,
        "currency": _get("currency"),
        "uom": _get("uom"),
        "measurement_run": measurement_run,
        "evidence_json": json.dumps({"reverses_event": row_name, "reason": reason_code}, sort_keys=True),
    })
    return reversal_key


def reverse_source_events_for_target(*, target_name: str, source_doctype: str, source_name: str, measurement_run: str | None = None):
    """Append reversal events for existing credit events of a source doc (cancel)."""
    if not frappe.db.table_exists("Performance Target Progress Event"):
        return 0
    rows = frappe.get_all(
        "Performance Target Progress Event",
        filters={
            "performance_target": target_name,
            "source_doctype": source_doctype,
            "source_document": source_name,
            "event_type": "Credit",
        },
        fields=[
            "name", "event_key", "logical_key", "credited_amount", "credited_quantity",
            "metric_amount", "metric", "company", "plan_version", "config_hash", "owner_type",
            "target_owner", "source_doctype", "source_document", "source_row", "posting_date",
            "measurement_basis", "period_from", "period_to", "currency", "uom",
        ],
    )
    created = 0
    for row in rows:
        if _reverse_event_row(row, measurement_run=measurement_run, reason_code="source_cancelled"):
            created += 1
    return created


def aggregate_target_from_events(target_name: str) -> dict:
    """Aggregate achievement from immutable progress events.

    Reversals negate prior credits. Incomplete/error events are excluded from
    achieved totals but reported.
    """
    if not frappe.db.table_exists("Performance Target Progress Event"):
        return {"achieved_amount": 0, "achieved_quantity": 0, "complete": 0, "incomplete": 0, "count": 0, "measurement_status": "No Evidence"}
    rows = frappe.get_all(
        "Performance Target Progress Event",
        filters={"performance_target": target_name},
        fields=["event_type", "calculation_status", "credited_amount", "credited_quantity", "metric_amount", "metric"],
    )
    achieved_amount = 0.0
    achieved_quantity = 0.0
    complete = 0
    incomplete = 0
    for row in rows:
        status = row.get("calculation_status") if isinstance(row, dict) else getattr(row, "calculation_status", None)
        metric = row.get("metric") if isinstance(row, dict) else getattr(row, "metric", None)
        credited_amount = row.get("credited_amount") if isinstance(row, dict) else getattr(row, "credited_amount", None)
        credited_quantity = row.get("credited_quantity") if isinstance(row, dict) else getattr(row, "credited_quantity", None)
        metric_amount = row.get("metric_amount") if isinstance(row, dict) else getattr(row, "metric_amount", None)
        if status != "Complete":
            incomplete += 1
            continue
        complete += 1
        if metric == "Quantity":
            val = credited_quantity if credited_quantity is not None else metric_amount
            achieved_quantity += flt(val)
        else:
            val = credited_amount if credited_amount is not None else metric_amount
            achieved_amount += flt(val)
    return {
        "achieved_amount": achieved_amount,
        "achieved_quantity": achieved_quantity,
        "complete": complete,
        "incomplete": incomplete,
        "count": len(rows),
        "measurement_status": "Complete" if incomplete == 0 else "Incomplete",
    }

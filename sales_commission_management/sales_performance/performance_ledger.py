"""Performance Target Progress Event writer (Phase 2).

Immutable ledger: append-only revisions. Never updates/deletes events.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket

import frappe
from frappe.utils import add_to_date, flt, now_datetime

from sales_commission_management.sales_performance.performance_constants import (
	CalculationStatus,
	EventType,
	MeasurementStatus,
	Metric,
	RunStatus,
	Trigger,
)

DEFAULT_LEASE_SECONDS = 1800


def _current_worker_id() -> str:
	return f"{socket.gethostname()}:{os.getpid()}"


def _hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def make_logical_key(*, target_name, plan_version, config_hash, owner_type, target_owner, source_doctype, source_document, source_row, metric, measurement_basis, attribution_reference=""):
    payload = {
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
    }
    # Stable attribution component only. Mutable evidence (for example the
    # allocation percentage) must never fork the logical contribution.
    if attribution_reference:
        payload["attribution_reference"] = attribution_reference
    return _hash(payload)


EVIDENCE_SCHEMA_VERSION = "v2"
AGGREGATION_VERSION = "agg-v1"

# Canonical source-row business facts frozen into source_snapshot_hash.
SOURCE_SNAPSHOT_FIELDS = (
    "source_doctype", "source_document", "source_row", "source_modified", "source_revision",
    "posting_date", "item_code", "item_group", "customer", "customer_group", "region", "channel",
    "qty", "stock_qty", "uom", "stock_uom", "base_net_amount", "net_amount",
    "currency", "exchange_rate", "allocation_percentage",
)

# Fields that describe how or when an event was processed, never what it means.
OPERATIONAL_EVENT_FIELDS = frozenset({
    "name", "event_key", "measurement_run", "recorded_at", "creation", "modified",
    "owner", "modified_by", "worker_id", "job_id",
})


def make_source_snapshot_hash(row: dict) -> str:
    """Frozen business facts of one source row.

    Distinct from the Run `source_hash` (document-level request evidence), from
    the logical key (stable contribution identity) and from the event evidence
    hash (complete contribution payload).
    """
    row = row or {}
    return _hash({key: row.get(key) for key in SOURCE_SNAPSHOT_FIELDS if row.get(key) not in (None, "")})


def make_cost_evidence_hash(cost: dict) -> str:
    """Frozen cost-resolution evidence.

    An unresolved cost hashes its unresolved evidence (status and reason); it is
    never represented as a resolved zero-cost result.
    """
    cost = cost or {}
    return _hash({
        "resolver_version": cost.get("resolver_version") or "",
        "resolution_status": cost.get("resolution_status") or "Unresolved",
        "reason_code": cost.get("reason_code") or "",
        "amount_company": cost.get("amount_company"),
        "currency": cost.get("currency") or cost.get("company_currency") or "",
        "source": cost.get("source") or "",
        "inputs": cost.get("inputs") or {},
        "valuation_evidence": cost.get("valuation_evidence") or cost.get("evidence") or {},
    })


def make_evidence_hash(payload: dict) -> str:
    """Hash of the complete semantic contribution payload.

    Operational fields (run, recorded time, Frappe bookkeeping, worker) never
    participate, so a retry through another run cannot mint a new contribution.
    """
    payload = payload or {}
    return _hash({key: value for key, value in payload.items() if key not in OPERATIONAL_EVENT_FIELDS})


def make_event_key_v2(*, logical_key, event_type, evidence_hash, reverses_event=None, supersedes_event=None, adjustment_reference=None, evidence_schema_version=EVIDENCE_SCHEMA_VERSION):
    """Deterministic immutable event revision identity.

    Independent of Run ID and recorded timestamp. `adjustment_reference` is a
    stable caller-supplied identity so equal-valued legitimate adjustments stay
    distinct while retries of the same adjustment stay idempotent.
    """
    return _hash({
        "evidence_schema_version": evidence_schema_version,
        "logical_key": logical_key,
        "event_type": event_type,
        "evidence_hash": evidence_hash or "",
        "reverses_event": reverses_event or "",
        "supersedes_event": supersedes_event or "",
        "adjustment_reference": adjustment_reference or "",
    })


def make_event_set_hash(*, aggregation_version, target, plan_version, config_hash, period_from, period_to, effective_cutoff, knowledge_cutoff, active_event_keys=None, active_events=None):
    """Identity of the exact active event population behind one aggregation.

    The population includes event type and calculation status when available,
    so active Incomplete evidence is provably part of the identity. Coverage
    proof is a separate concept and never part of this hash.
    """
    if active_events is not None:
        population = sorted(
            [
                str(event.get("event_key") or ""),
                str(event.get("event_type") or ""),
                str(event.get("calculation_status") or ""),
            ]
            for event in active_events
        )
    else:
        population = sorted(str(key) for key in (active_event_keys or []))
    return _hash({
        "aggregation_version": aggregation_version or AGGREGATION_VERSION,
        "performance_target": target,
        "plan_version": plan_version or "",
        "config_hash": config_hash or "",
        "period_from": str(period_from or ""),
        "period_to": str(period_to or ""),
        "effective_cutoff": str(effective_cutoff or ""),
        "knowledge_cutoff": str(knowledge_cutoff or ""),
        "active_population": population,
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


def _existing_event_identity(event_key):
    return frappe.db.get_value(
        "Performance Target Progress Event",
        event_key,
        ["name", "logical_key", "event_type", "evidence_hash", "evidence_schema_version", "reverses_event", "supersedes_event", "adjustment_reference"],
        as_dict=True,
    )


def _same_operation(existing, values) -> bool:
    """True only when an existing event represents the same immutable operation.

    A V2 incoming event requires an existing V2 record with matching evidence.
    Legacy compatibility is a distinct, explicit path: both sides must be
    legacy (no schema version, no evidence hash) with matching lineage.
    """
    if not existing:
        return False
    for field in ("logical_key", "event_type", "reverses_event", "supersedes_event", "adjustment_reference"):
        if (existing.get(field) or "") != (values.get(field) or ""):
            return False
    stored_evidence = existing.get("evidence_hash") or ""
    expected_evidence = values.get("evidence_hash") or ""
    stored_version = existing.get("evidence_schema_version") or ""
    expected_version = values.get("evidence_schema_version") or ""
    if expected_version:
        return (
            stored_version == expected_version
            and bool(expected_evidence)
            and stored_evidence == expected_evidence
        )
    # Legacy incoming event: only a legacy existing record can be identical.
    return not stored_version and not stored_evidence


def create_progress_event(values: dict, *, ignore_permissions: bool = True):
    """Insert one immutable event. Idempotent by event_key.

    Returns the created event name, or None when an identical event already
    exists. A key collision is treated as success only when the existing record
    represents the same immutable operation; otherwise an integrity error is
    raised instead of silently accepting conflicting evidence.
    """
    event_key = values.get("event_key")
    if not event_key:
        raise ValueError("event_key is required")
    if _event_exists(event_key):
        if not _same_operation(_existing_event_identity(event_key), values):
            raise frappe.ValidationError(
                f"Event {event_key} already exists with different immutable evidence."
            )
        return None
    doc = frappe.get_doc({"doctype": "Performance Target Progress Event", **values})
    try:
        doc.insert(ignore_permissions=ignore_permissions)
    except frappe.DuplicateEntryError:
        if not _same_operation(_existing_event_identity(event_key), values):
            raise
        return None
    return doc.name


def make_run_idempotency_key(*, source_doctype=None, source_name=None, source_event_type=None, source_revision=None, target=None, trigger=None, cutoff=None):
    """Canonical measurement-run identity.

    Source-triggered runs are identified by source identity + event type +
    revision. Manual, rebuild and backfill runs have no source event and are
    identified by target/scope + trigger + cutoff.
    """
    if source_doctype and source_name and source_event_type:
        payload = {
            "kind": "source",
            "source_doctype": source_doctype,
            "source_name": source_name,
            "source_event_type": source_event_type,
            "source_revision": str(source_revision or ""),
        }
    else:
        payload = {
            "kind": "manual",
            "target": target or source_name or "",
            "trigger": trigger or "",
            "cutoff": str(cutoff or ""),
        }
    return _hash(payload)


def make_source_hash(*, source_doctype, source_name, source_event_type, source_revision, facts=None):
    """Hash of canonical source identity, revision and selected business facts."""
    return _hash({
        "source_doctype": source_doctype,
        "source_name": source_name,
        "source_event_type": source_event_type,
        "source_revision": str(source_revision or ""),
        "facts": facts or {},
    })


def start_measurement_run(*, source_doctype: str, source_name: str, source_docstatus=None, source_modified=None, source_event_type=None, source_hash=None, company=None, cutoff=None, trigger: str = Trigger.MANUAL, idempotency_key=None, status: str = RunStatus.RUNNING, job_id=None, worker_id=None, lease_seconds: int = DEFAULT_LEASE_SECONDS, target=None):
    """Create or claim a measurement run.

    Durable visibility: callers may create a Pending run before enqueueing work,
    then claim it as Running when the worker starts. Idempotent by the canonical
    identity (see make_run_idempotency_key). A claim records worker identity and
    a lease so an abandoned claim is recoverable.
    """
    if not idempotency_key:
        idempotency_key = make_run_idempotency_key(
            source_doctype=source_doctype,
            source_name=source_name,
            source_event_type=source_event_type,
            source_revision=source_modified,
            target=target,
            trigger=trigger,
            cutoff=cutoff,
        )
    existing = frappe.db.get_value(
        "Performance Measurement Run",
        {"idempotency_key": idempotency_key},
        ["name", "status"],
        as_dict=True,
    )
    if existing:
        # Claim a pending run when worker starts.
        if status == RunStatus.RUNNING and existing.get("status") == RunStatus.PENDING:
            return _claim_run_doc(
                existing.get("name"), job_id=job_id, worker_id=worker_id, lease_seconds=lease_seconds
            )
        # If caller asked for Pending but run already exists (any state), keep it.
        return existing.get("name")

    if status == RunStatus.RUNNING:
        # Cutoff can differ between the dispatcher and the worker (e.g. missing
        # source_modified). Claim the source's pending run instead of creating a
        # second run for the same logical event.
        pending = frappe.db.get_value(
            "Performance Measurement Run",
            {
                "source_doctype": source_doctype,
                "source_name": source_name,
                "trigger": trigger,
                "status": RunStatus.PENDING,
            },
            "name",
            order_by="creation desc",
        )
        if pending:
            return _claim_run_doc(
                pending, job_id=job_id, worker_id=worker_id, lease_seconds=lease_seconds
            )

    values = {
        "doctype": "Performance Measurement Run",
        "idempotency_key": idempotency_key,
        "trigger": trigger,
        "status": status,
        "source_doctype": source_doctype,
        "source_name": source_name,
        "source_docstatus": source_docstatus,
        "source_modified": source_modified,
        "source_event_type": source_event_type,
        "source_hash": source_hash,
        "company": company,
        "cutoff": cutoff,
    }
    if status == RunStatus.RUNNING:
        values["started_at"] = now_datetime()
        values["attempt_count"] = 1
        values["worker_id"] = worker_id or _current_worker_id()
        values["lease_expires_on"] = add_to_date(now_datetime(), seconds=lease_seconds)
        if job_id:
            values["job_id"] = job_id
    doc = frappe.get_doc(values)
    try:
        doc.insert(ignore_permissions=True)
        return doc.name
    except Exception:
        # Race-safe fallback for duplicate idempotency key.
        existing = frappe.db.get_value(
            "Performance Measurement Run",
            {"idempotency_key": idempotency_key},
            ["name", "status"],
            as_dict=True,
        )
        if existing:
            if status == RunStatus.RUNNING and existing.get("status") == RunStatus.PENDING:
                return start_measurement_run(
                    source_doctype=source_doctype,
                    source_name=source_name,
                    source_docstatus=source_docstatus,
                    source_modified=source_modified,
                    company=company,
                    cutoff=cutoff,
                    trigger=trigger,
                    idempotency_key=idempotency_key,
                    status=RunStatus.RUNNING,
                    job_id=job_id,
                )
            return existing.name
        raise


def _claim_run_doc(run_name: str, *, job_id=None, worker_id=None, lease_seconds: int = DEFAULT_LEASE_SECONDS) -> str:
    """Atomically claim a Pending run for this worker with a renewable lease."""
    doc = frappe.get_doc("Performance Measurement Run", run_name)
    doc.status = RunStatus.RUNNING
    doc.started_at = doc.started_at or now_datetime()
    doc.attempt_count = int(doc.attempt_count or 0) + 1
    doc.worker_id = worker_id or _current_worker_id()
    doc.lease_expires_on = add_to_date(now_datetime(), seconds=lease_seconds)
    if job_id:
        doc.job_id = job_id
    doc.flags.ignore_permissions = True
    doc.save(ignore_permissions=True)
    return doc.name


def claim_measurement_run(run_name: str, *, job_id=None, worker_id=None, lease_seconds: int = DEFAULT_LEASE_SECONDS) -> str | None:
    """Claim a run by name for this worker.

    Returns None when the run is terminal or still leased by another worker.
    """
    if not run_name or not frappe.db.exists("Performance Measurement Run", run_name):
        return None
    row = frappe.db.get_value(
        "Performance Measurement Run",
        run_name,
        ["name", "status", "lease_expires_on"],
        as_dict=True,
    )
    if not row:
        return None
    status = row.get("status")
    if status in RunStatus.TERMINAL:
        return None
    if status == RunStatus.RUNNING:
        lease = row.get("lease_expires_on")
        if lease and str(lease) > str(now_datetime()):
            return None
    return _claim_run_doc(run_name, job_id=job_id, worker_id=worker_id, lease_seconds=lease_seconds)


def release_measurement_run(run_name: str, *, reason: str = "") -> str | None:
    """Release an abandoned claim back to Pending so recovery can re-dispatch it."""
    if not run_name or not frappe.db.exists("Performance Measurement Run", run_name):
        return None
    doc = frappe.get_doc("Performance Measurement Run", run_name)
    if doc.status != RunStatus.RUNNING:
        return None
    doc.status = RunStatus.PENDING
    doc.worker_id = None
    doc.lease_expires_on = None
    if reason:
        doc.last_error = str(reason)[:1000]
    doc.save(ignore_permissions=True)
    return doc.name


def stalled_measurement_runs(*, limit: int = 50) -> list[dict]:
    """Runs that recovery must look at: expired Running leases and stale Pending runs."""
    now = now_datetime()
    fields = [
        "name", "source_doctype", "source_name", "trigger", "attempt_count",
        "worker_id", "lease_expires_on", "company", "cutoff", "status",
    ]
    running = frappe.get_all(
        "Performance Measurement Run",
        filters={
            "status": RunStatus.RUNNING,
            "lease_expires_on": ["<", now],
        },
        fields=fields,
        order_by="lease_expires_on asc",
        limit_page_length=limit,
    )
    pending = frappe.get_all(
        "Performance Measurement Run",
        filters={
            "status": RunStatus.PENDING,
            "modified": ["<", add_to_date(now, minutes=-30)],
        },
        fields=fields,
        order_by="modified asc",
        limit_page_length=limit,
    )
    return list(running) + list(pending)


def finish_measurement_run(run_name: str, *, status: str, measurement_outcome: str | None = None, error_message: str | None = None, totals: dict | None = None):
    if not run_name or not frappe.db.exists("Performance Measurement Run", run_name):
        return
    doc = frappe.get_doc("Performance Measurement Run", run_name)
    if doc.status in RunStatus.TERMINAL:
        return
    doc.status = status
    if status in (RunStatus.COMPLETED, RunStatus.PARTIAL):
        doc.measurement_outcome = measurement_outcome or "Incomplete"
    if error_message:
        doc.error_message = str(error_message)[:1000]
    totals = totals or {}
    for k in ("targets_selected", "targets_measured", "events_created", "events_reversed", "unresolved_count", "attempt_count"):
        if k in totals:
            doc.set(k, totals[k])
    # Schema field is completed_at (not ended_at).
    doc.completed_at = now_datetime()
    doc.lease_expires_on = None
    if not doc.started_at:
        doc.started_at = doc.completed_at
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
            "period_from", "period_to", "metric", "source_modified", "source_snapshot_hash",
            "cost_evidence_hash", "attribution_reference", "effective_at",
        ],
        order_by="creation desc",
        limit_page_length=1,
    )
    return rows[0] if rows else None


def _is_reversed(event_name: str) -> bool:
    return bool(frappe.db.exists("Performance Target Progress Event", {"reverses_event": event_name, "event_type": "Reversal"}))


def _calculation_status_for(resolution_status) -> str:
    """Map source resolution to ledger calculation status without collapsing Error."""
    status = (resolution_status or "Resolved").strip()
    if status == "Resolved":
        return CalculationStatus.COMPLETE
    if status == "Error":
        return CalculationStatus.ERROR
    return CalculationStatus.INCOMPLETE


def _record_credit_for_row(target, result, row, *, measurement_run=None, source_doctype=None, source_name=None):
    source_doctype_row = row.get("source_doctype") or source_doctype or "Sales Invoice"
    source_document_row = row.get("source_document") or source_name or ""
    source_row_name = row.get("source_row") or ""
    # Sales Credit Event rows expose credited_amount / credited_quantity rather
    # than the generic amount / quantity keys. Fall back so persisted progress
    # events carry the correct amounts. The source Sales Credit Event identity
    # (row "name") is part of the logical key so distinct credit contributions
    # on the same invoice row/target are not collapsed.
    amount = row.get("amount")
    if amount is None:
        amount = row.get("credited_amount")
    qty = row.get("quantity")
    if qty is None:
        qty = row.get("credited_quantity")
    attribution_reference = (
        row.get("attribution_reference")
        or row.get("name")
        or row.get("sales_credit_event")
        or ""
    )
    # Preserve the source Sales Credit Event's event type so a reversal is
    # recorded as an immutable Reversal progress event, not a negative Credit.
    incoming_event_type = (row.get("event_type") or "Credit").strip() or "Credit"
    progress_event_type = "Reversal" if incoming_event_type.lower() == "reversal" else "Credit"
    source_reverses = row.get("reverses_event") or row.get("reverses_credit_event") or None
    reverses_event = None
    # For a reversal, resolve the source Sales Credit Event identity to the
    # original Performance Progress Event and preserve its logical key, so the
    # reversal is linked to the correct immutable credit contribution.
    original_logical_key = None
    if progress_event_type == "Reversal" and source_reverses:
        originals = frappe.get_all(
            "Performance Target Progress Event",
            filters={
                "performance_target": target.name,
                "attribution_reference": source_reverses,
                "event_type": "Credit",
            },
            fields=["name", "logical_key"],
            limit_page_length=2,
        )
        if len(originals) != 1:
            # Fail closed: a reversal must reference exactly one original
            # Performance Credit Event.
            raise ValueError(
                "Expected exactly one original Performance Credit Event for "
                "attribution_reference {0}, found {1}.".format(source_reverses, len(originals))
            )
        reverses_event = originals[0].get("name")
        original_logical_key = originals[0].get("logical_key")
    # attribution_reference uses the resolved source identity for reversals.
    if progress_event_type == "Reversal" and source_reverses:
        attribution_reference = source_reverses
    else:
        attribution_reference = (
            row.get("attribution_reference")
            or row.get("name")
            or row.get("sales_credit_event")
            or ""
        )
    if original_logical_key:
        logical_key = original_logical_key
    else:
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
            attribution_reference=attribution_reference,
        )
    payload = {
        "logical_key": logical_key,
        "event_type": progress_event_type,
        "company": target.company,
        "performance_target": target.name,
        "plan_version": target.plan_version,
        "config_hash": getattr(target, "config_hash", None),
        "owner_type": target.owner_type,
        "target_owner": target.target_owner,
        "source_doctype": source_doctype_row,
        "source_document": source_document_row,
        "source_row": source_row_name,
        "reverses_event": reverses_event,
        "posting_date": str(row.get("posting_date") or result.get("as_of_cutoff") or now_datetime())[:10],
        "metric": target.metric,
        "measurement_basis": target.measurement_basis,
        "period_from": target.period_from,
        "period_to": target.period_to,
        "calculation_status": _calculation_status_for(row.get("resolution_status")),
        "reason_code": row.get("reason_code") or "",
        "base_net_amount": row.get("base_net_amount"),
        "resolved_cost_company": row.get("resolved_cost_company"),
        "metric_amount": amount,
        "credited_amount": amount if target.metric != "Quantity" else None,
        "credited_quantity": qty if target.metric == "Quantity" else None,
        "qty": row.get("qty"),
        "stock_qty": row.get("stock_qty"),
        "uom": row.get("uom") or result.get("uom"),
        "stock_uom": row.get("stock_uom"),
        "net_amount": row.get("net_amount"),
        "source_currency": row.get("source_currency") or row.get("currency"),
        "company_currency": row.get("company_currency") or (
            frappe.get_cached_value("Company", target.company, "default_currency") if target.company else None
        ),
        "exchange_rate": row.get("exchange_rate"),
        "customer_group": row.get("customer_group"),
        "currency": row.get("currency") or result.get("currency"),
        "allocation_pct": row.get("allocation_percentage"),
        "item_code": row.get("item_code"),
        "item_group": row.get("item_group"),
        "customer": row.get("customer"),
        "source_modified": row.get("source_modified"),
        "source_revision": row.get("source_revision") or str(row.get("source_modified") or ""),
        "attribution_reference": attribution_reference,
        "source_snapshot_hash": make_source_snapshot_hash(row),
        "cost_evidence_hash": make_cost_evidence_hash(row.get("cost_evidence") or row),
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        "adjustment_reference": (row.get("event_key") or row.get("name")) if progress_event_type == "Reversal" else None,
        "measurement_run": measurement_run,
        "effective_at": row.get("effective_at") or row.get("posting_date") or result.get("as_of_cutoff") or now_datetime(),
        "recorded_at": now_datetime(),
        "evidence_json": json.dumps(row, sort_keys=True, default=str),
    }
    # Lineage is part of identity: decide supersession before hashing.
    # Supersession applies to Credit events only. A Reversal uses its explicit
    # reverses_event lineage and must not supersede or auto-reverse the original
    # a second time.
    latest = _find_latest_credit(logical_key) if progress_event_type == "Credit" else None
    supersedes = None
    if progress_event_type == "Credit" and latest and not _is_reversed(latest.get("name")):
        latest_modified = str(latest.get("source_modified") or "")
        incoming_modified = str(row.get("source_modified") or "")
        if latest_modified and incoming_modified and incoming_modified < latest_modified:
            # Out-of-order worker: a newer source revision is already
            # authoritative. Never let an older revision overwrite it.
            return None, logical_key
        supersedes = latest.get("name")
        payload["supersedes_event"] = supersedes

    ev_hash = make_evidence_hash(payload)
    event_key = make_event_key_v2(
        logical_key=logical_key,
        event_type=progress_event_type,
        evidence_hash=ev_hash,
        reverses_event=reverses_event,
        supersedes_event=supersedes,
        adjustment_reference=payload.get("adjustment_reference"),
    )
    payload["name"] = event_key
    payload["event_key"] = event_key
    payload["evidence_hash"] = ev_hash
    if progress_event_type == "Credit" and supersedes:
        # Evidence changed: reverse only this logical contribution, then insert new revision.
        _reverse_event_row(
            latest,
            reason_code="evidence_changed",
            measurement_run=measurement_run,
        )
    return create_progress_event(payload), logical_key

def record_target_measurement(target, result, *, measurement_run=None, source_doctype=None, source_name=None):
    """Record measurement facts as immutable progress events. Idempotent.

    Only transaction-level source rows become Credit events. When no rows are
    returned, no synthetic transaction event is created; the achievement snapshot
    carries the measurement_status (No Evidence / Complete / Incomplete).
    """
    rows = result.get("measurement_rows") or []
    seen_logical_keys: set[str] = set()
    created = 0

    for row in rows:
        event_key, logical_key = _record_credit_for_row(
            target, result, row,
            measurement_run=measurement_run,
            source_doctype=source_doctype,
            source_name=source_name,
        )
        seen_logical_keys.add(logical_key)
        if event_key:
            created += 1

    # Reverse stale credits for this same source document/target that are no
    # longer present in the measured row set (row removed, scope changed, etc.).
    reversed_stale = 0
    if source_doctype and source_name:
        reversed_stale = reverse_stale_source_events_for_target(
            target_name=target.name,
            source_doctype=source_doctype,
            source_name=source_name,
            seen_logical_keys=seen_logical_keys,
            measurement_run=measurement_run,
        )

    return {"events_created": created, "events_reversed_stale": reversed_stale}


def _reverse_event_row(row, *, measurement_run=None, reason_code="source_cancelled"):
    """Append a reversal for one credit event row. Idempotent by reversal event key."""
    row_name = row.get("name") if isinstance(row, dict) else getattr(row, "name", None)
    logical_key = row.get("logical_key") if isinstance(row, dict) else getattr(row, "logical_key", None)
    if not row_name or not logical_key:
        raise ValueError("credit event row must include name and logical_key")

    def _get(field):
        return row.get(field) if isinstance(row, dict) else getattr(row, field, None)

    metric = _get("metric")
    signed = _get("credited_amount") if metric != "Quantity" else _get("credited_quantity")
    if signed is None:
        signed = _get("metric_amount")
    # Carry the exact inverse of the original signed contribution. This keeps
    # negative-profit reversals positive and positive-profit reversals negative.
    signed = -flt(signed)

    payload = {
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
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
        "source_snapshot_hash": _get("source_snapshot_hash"),
        "cost_evidence_hash": _get("cost_evidence_hash"),
        "attribution_reference": _get("attribution_reference"),
        "measurement_run": measurement_run,
        "effective_at": _get("effective_at") or _get("posting_date") or now_datetime(),
        "recorded_at": now_datetime(),
        "evidence_json": json.dumps({"reverses_event": row_name, "reason": reason_code}, sort_keys=True),
    }
    reversal_evidence = make_evidence_hash(payload)
    payload["evidence_hash"] = reversal_evidence
    reversal_key = make_event_key_v2(
        logical_key=logical_key,
        event_type=EventType.REVERSAL,
        evidence_hash=reversal_evidence,
        reverses_event=row_name,
    )
    payload["name"] = reversal_key
    payload["event_key"] = reversal_key
    return reversal_key if create_progress_event(payload) else None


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
            "source_snapshot_hash", "cost_evidence_hash", "attribution_reference", "effective_at",
        ],
    )
    created = 0
    for row in rows:
        if _reverse_event_row(row, measurement_run=measurement_run, reason_code="source_cancelled"):
            created += 1
    return created


def reverse_stale_source_events_for_target(*, target_name: str, source_doctype: str, source_name: str, seen_logical_keys: set[str], measurement_run: str | None = None):
    """Reverse credit events for a source/target that were not produced by the latest measurement.

    This keeps the ledger deterministic when source rows disappear or fall out of scope.
    """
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
            "source_snapshot_hash", "cost_evidence_hash", "attribution_reference", "effective_at",
        ],
    )
    created = 0
    for row in rows:
        logical_key = row.get("logical_key") if isinstance(row, dict) else getattr(row, "logical_key", None)
        if logical_key in seen_logical_keys:
            continue
        if _is_reversed(row.get("name") if isinstance(row, dict) else row.name):
            continue
        if _reverse_event_row(row, measurement_run=measurement_run, reason_code="source_row_no_longer_eligible"):
            created += 1
    return created


def _normalize_inclusive_cutoff(value) -> str:
    """Date-only cutoffs include the whole day; timestamps are used as given."""
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 10:
        return text + " 23:59:59.999999"
    return text


def _row_in_period(row, period_from, period_to) -> bool:
    date = str(row.get("posting_date") or row.get("effective_at") or "")[:10]
    if not date:
        return True
    if period_from and date < str(period_from)[:10]:
        return False
    if period_to and date > str(period_to)[:10]:
        return False
    return True


def aggregate_target_from_events(target_name: str, *, plan_version: str | None = None, config_hash: str | None = None, knowledge_cutoff=None, effective_cutoff=None, period_from=None, period_to=None) -> dict:
    """Aggregate achievement from immutable progress events.

    Only *active* contributions count. A Credit/Adjustment becomes inactive once
    a Reversal references it; the Reversal itself is audit history and is never
    summed again. Incomplete active evidence is reported as unresolved but never
    treated as a monetary contribution. Results can be bounded to one plan
    version and configuration hash so different target revisions never mix.

    The two cutoffs are independent: `effective_cutoff` is business time (when
    the transaction belongs), `knowledge_cutoff` is what the engine had recorded
    by then. Live projection policy: the refresh caller passes the same
    evaluation moment as both; historical reconstruction may pass different
    values to replay what was known about what had already happened.
    """
    empty = {
        "achieved_amount": 0,
        "achieved_quantity": 0,
        "complete": 0,
        "incomplete": 0,
        "count": 0,
        "event_count": 0,
        "active_count": 0,
        "complete_count": 0,
        "unresolved_count": 0,
        "reversed_count": 0,
        "measurement_status": MeasurementStatus.NO_EVIDENCE,
    }
    if not frappe.db.table_exists("Performance Target Progress Event"):
        empty["event_set_hash"] = make_event_set_hash(
            aggregation_version=AGGREGATION_VERSION,
            target=target_name,
            plan_version=plan_version,
            config_hash=config_hash,
            period_from=period_from,
            period_to=period_to,
            effective_cutoff=effective_cutoff,
            knowledge_cutoff=knowledge_cutoff,
            active_events=[],
        )
        return empty

    filters = {"performance_target": target_name}
    if plan_version:
        filters["plan_version"] = plan_version
    if config_hash:
        filters["config_hash"] = config_hash

    rows = frappe.get_all(
        "Performance Target Progress Event",
        filters=filters,
        fields=[
            "name", "event_type", "reverses_event", "calculation_status",
            "credited_amount", "credited_quantity", "metric_amount", "metric",
            "recorded_at", "creation", "effective_at", "posting_date",
        ],
    )
    if knowledge_cutoff:
        # Reconstruct what the engine knew at the cutoff: evidence recorded
        # later (for example a reversal) must not change an earlier result.
        cutoff = _normalize_inclusive_cutoff(knowledge_cutoff)
        rows = [
            row for row in rows
            if str(row.get("recorded_at") or row.get("creation") or "") <= cutoff
        ]
    if effective_cutoff:
        # Business-effective time: a transaction posted after the cutoff is not
        # part of that measurement, whatever time the engine learned about it.
        cutoff = _normalize_inclusive_cutoff(effective_cutoff)
        rows = [
            row for row in rows
            if not row.get("effective_at") or str(row.get("effective_at")) <= cutoff
        ]
    if period_from or period_to:
        # The requested business period is part of the aggregation contract,
        # not only of the event-set hash.
        rows = [row for row in rows if _row_in_period(row, period_from, period_to)]
    reversed_names = {
        row.get("reverses_event")
        for row in rows
        if row.get("event_type") == EventType.REVERSAL and row.get("reverses_event")
    }
    active = [
        row
        for row in rows
        if row.get("event_type") != EventType.REVERSAL and row.get("name") not in reversed_names
    ]

    achieved_amount = 0.0
    achieved_quantity = 0.0
    complete = 0
    incomplete = 0
    error_count = 0
    for row in active:
        status = row.get("calculation_status")
        if status == CalculationStatus.ERROR:
            error_count += 1
            continue
        if status != CalculationStatus.COMPLETE:
            incomplete += 1
            continue
        complete += 1
        if row.get("metric") == Metric.QUANTITY:
            value = row.get("credited_quantity")
            if value is None:
                value = row.get("metric_amount")
            achieved_quantity += flt(value)
        else:
            value = row.get("credited_amount")
            if value is None:
                value = row.get("metric_amount")
            achieved_amount += flt(value)

    active_count = len(active)
    unresolved = incomplete + error_count
    if active_count == 0:
        measurement_status = MeasurementStatus.NO_EVIDENCE
    elif unresolved == 0:
        measurement_status = MeasurementStatus.COMPLETE
    else:
        measurement_status = MeasurementStatus.INCOMPLETE

    event_set_hash = make_event_set_hash(
        aggregation_version=AGGREGATION_VERSION,
        target=target_name,
        plan_version=plan_version,
        config_hash=config_hash,
        period_from=period_from,
        period_to=period_to,
        effective_cutoff=effective_cutoff,
        knowledge_cutoff=knowledge_cutoff,
        active_events=[
            {
                "event_key": row.get("name"),
                "event_type": row.get("event_type"),
                "calculation_status": row.get("calculation_status"),
            }
            for row in active
        ],
    )

    return {
        "achieved_amount": achieved_amount,
        "achieved_quantity": achieved_quantity,
        "complete": complete,
        "incomplete": incomplete,
        "error_count": error_count,
        "count": active_count,
        "event_count": len(rows),
        "active_count": active_count,
        "complete_count": complete,
        "unresolved_count": unresolved,
        "reversed_count": len(reversed_names),
        "measurement_status": measurement_status,
        "event_set_hash": event_set_hash,
        "aggregation_version": AGGREGATION_VERSION,
        "effective_cutoff": str(effective_cutoff or ""),
        "knowledge_cutoff": str(knowledge_cutoff or ""),
    }


def record_company_pl_measurement(target, result, *, measurement_run=None):
    """Record a company-period Net Profit measurement as an immutable event.

    This is a dedicated lifecycle for Company P&L targets. It does not use the
    generic invoice/credit writer, supports signed (positive/negative/zero)
    amounts, and is idempotent when the resolver evidence is unchanged.
    """
    if not frappe.db.table_exists("Performance Target Progress Event"):
        return {"events_created": 0, "events_reversed_stale": 0}

    target_name = target.name if hasattr(target, "name") else target
    target = frappe.get_doc("Performance Target", target_name) if not hasattr(target, "plan_version") else target

    if result.get("measurement_status") != "Complete":
        return {"events_created": 0, "events_reversed_stale": 0}
    if any(
        (isinstance(d, dict) and d.get("resolution_status") == "Error")
        or (hasattr(d, "get") and d.get("resolution_status") == "Error")
        for d in (result.get("diagnostics") or [])
    ):
        return {"events_created": 0, "events_reversed_stale": 0}

    company = target.company
    period_from = str(target.period_from)
    period_to = str(target.period_to)
    amount = flt(result.get("achieved_amount"))
    currency = result.get("currency") or target.currency
    measurement_rows = result.get("measurement_rows") or []
    row = measurement_rows[0] if measurement_rows else {}
    evidence_hash = row.get("evidence_hash") or result.get("evidence_hash")
    if not evidence_hash:
        evidence_hash = make_evidence_hash({"metric": target.metric, "amount": amount, "period_from": period_from, "period_to": period_to})

    logical_key = make_logical_key(
        target_name=target.name,
        plan_version=target.plan_version,
        config_hash=getattr(target, "config_hash", "") or "",
        owner_type=target.owner_type,
        target_owner=target.target_owner,
        source_doctype="Company",
        source_document=company,
        source_row="{0}..{1}".format(period_from, period_to),
        metric=target.metric,
        measurement_basis=target.measurement_basis,
        attribution_reference="",
    )

    latest = _find_latest_credit(logical_key)
    if latest and (latest.get("source_snapshot_hash") or latest.get("cost_evidence_hash")) == evidence_hash:
        return {"events_created": 0, "events_reversed_stale": 0}

    reversed_count = 0
    if latest and not _is_reversed(latest.get("name")):
        _reverse_event_row(latest, reason_code="evidence_changed", measurement_run=measurement_run)
        reversed_count = 1

    payload = {
        "logical_key": logical_key,
        "event_type": "Credit",
        "company": company,
        "performance_target": target.name,
        "plan_version": target.plan_version,
        "config_hash": getattr(target, "config_hash", None),
        "owner_type": target.owner_type,
        "target_owner": target.target_owner,
        "source_doctype": "Company",
        "source_document": company,
        "source_row": "{0}..{1}".format(period_from, period_to),
        "posting_date": period_to[:10],
        "metric": target.metric,
        "measurement_basis": target.measurement_basis,
        "period_from": target.period_from,
        "period_to": target.period_to,
        "calculation_status": (
            CalculationStatus.COMPLETE
            if result.get("measurement_status") == "Complete"
            else (CalculationStatus.ERROR if result.get("measurement_status") == "Error" else CalculationStatus.INCOMPLETE)
        ),
        "reason_code": "",
        "metric_amount": amount,
        "credited_amount": amount if target.metric != "Quantity" else None,
        "credited_quantity": None,
        "currency": currency,
        "uom": target.uom,
        "effective_at": result.get("as_of_cutoff") or period_to,
        "recorded_at": frappe.utils.now_datetime(),
        "measurement_run": measurement_run,
        "evidence_hash": evidence_hash,
        "evidence_json": json.dumps(result, sort_keys=True, default=str),
        "source_snapshot_hash": evidence_hash,
        "cost_evidence_hash": None,
        "attribution_reference": evidence_hash,
        "evidence_schema_version": EVIDENCE_SCHEMA_VERSION,
    }
    ev_hash = make_evidence_hash(payload)
    event_key = make_event_key_v2(
        logical_key=logical_key,
        event_type="Credit",
        evidence_hash=ev_hash,
    )
    payload["name"] = event_key
    payload["event_key"] = event_key
    payload["evidence_hash"] = ev_hash
    created = 1 if create_progress_event(payload) else 0
    return {"events_created": created, "events_reversed_stale": reversed_count}

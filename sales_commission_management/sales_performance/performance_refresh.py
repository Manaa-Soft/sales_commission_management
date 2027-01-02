"""Sales Performance refresh triggers (independent of Commission).

Listens to Sales Invoice lifecycle events and rebuilds affected Performance
Achievements. This module never reads Commission Plan/Entry/Target Progress.
"""

from __future__ import annotations

import frappe
from frappe.utils import getdate, now_datetime

from sales_commission_management.sales_performance.performance_constants import (
	MeasurementOutcome,
	RunStatus,
	ScopeMode,
	SourceDoctype,
	SourceEventType,
	Trigger,
	trigger_for_docstatus,
)


def _is_sales_invoice(doc) -> bool:
	return getattr(doc, "doctype", None) == "Sales Invoice"


def _stable_measurement_cutoff(source_modified=None):
	"""Use source modified timestamp as stable run cutoff/watermark when available."""
	return source_modified or now_datetime()


def _ensure_pending_measurement_run(*, source_doctype, source_name, source_docstatus=None, source_modified=None, company=None, trigger, source_event_type=None, source_facts=None):
	"""Create the durable Pending run inside the source transaction.

	The run is the outbox record: its canonical identity is the source event
	identity, so duplicate hooks converge on one record.
	"""
	if not frappe.db.table_exists("Performance Measurement Run"):
		return None
	try:
		from sales_commission_management.sales_performance.performance_ledger import (
			make_run_idempotency_key,
			make_source_hash,
			start_measurement_run,
		)

		idempotency_key = make_run_idempotency_key(
			source_doctype=source_doctype,
			source_name=source_name,
			source_event_type=source_event_type,
			source_revision=source_modified,
		)
		source_hash = make_source_hash(
			source_doctype=source_doctype,
			source_name=source_name,
			source_event_type=source_event_type,
			source_revision=source_modified,
			facts=source_facts,
		)
		cutoff = _stable_measurement_cutoff(source_modified)
		return start_measurement_run(
			source_doctype=source_doctype,
			source_name=source_name,
			source_docstatus=source_docstatus,
			source_modified=source_modified,
			source_event_type=source_event_type,
			source_hash=source_hash,
			company=company,
			cutoff=cutoff,
			trigger=trigger,
			idempotency_key=idempotency_key,
			status=RunStatus.PENDING,
		)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Performance pending run creation failed for {source_doctype} {source_name}")
		return None


def dispatch_measurement_run(run_name, *, after_commit: bool = True) -> bool:
	"""Push a durable run to the worker; safe to call repeatedly.

	Recovery runs outside a source transaction, so it dispatches immediately.
	"""
	if not run_name:
		return False
	frappe.enqueue(
		"sales_commission_management.sales_performance.performance_refresh.process_measurement_run",
		queue="long",
		enqueue_after_commit=after_commit,
		measurement_run=run_name,
	)
	return True


def enqueue_invoice_refresh(doc, method=None):
	"""Capture and enqueue Performance refresh after SI submit/cancel commit."""
	if not _is_sales_invoice(doc):
		return
	# Only react to submitted/cancelled invoices (source facts are submitted rows).
	if int(getattr(doc, "docstatus", 0) or 0) not in (1, 2):
		return
	if not frappe.db.table_exists("Performance Target"):
		return

	trigger = trigger_for_docstatus(getattr(doc, "docstatus", 0))
	event_type = SourceEventType.CANCEL if int(getattr(doc, "docstatus", 0) or 0) == 2 else SourceEventType.SUBMIT
	run_name = _ensure_pending_measurement_run(
		source_doctype=doc.doctype,
		source_name=doc.name,
		source_docstatus=getattr(doc, "docstatus", None),
		source_modified=getattr(doc, "modified", None),
		company=getattr(doc, "company", None),
		trigger=trigger,
		source_event_type=event_type,
		source_facts={
			"company": getattr(doc, "company", None),
			"posting_date": str(getattr(doc, "posting_date", None) or ""),
			"customer": getattr(doc, "customer", None),
			"currency": getattr(doc, "currency", None),
			"grand_total": getattr(doc, "grand_total", None),
			"docstatus": getattr(doc, "docstatus", None),
		},
	)
	if dispatch_measurement_run(run_name):
		return
	frappe.enqueue(
		"sales_commission_management.sales_performance.performance_refresh.refresh_for_invoice",
		queue="long",
		enqueue_after_commit=True,
		source_doctype=doc.doctype,
		source_name=doc.name,
	)


def refresh_for_invoice(source_doctype: str, source_name: str, *, measurement_run: str | None = None):
	"""Rebuild affected Performance Achievements for one Sales Invoice.

	Runs in a background worker after commit. Reads only Sales Invoice facts and
	Performance Target/Achievement records; never reads Commission ledgers.
	One source event owns exactly one measurement run. When the caller already
	claimed it (`measurement_run`), this function returns a summary and leaves
	finishing to the caller; otherwise it claims and finishes the run itself.
	"""
	owns_run = not measurement_run
	if source_doctype != SourceDoctype.SALES_INVOICE or not source_name:
		return
	if not frappe.db.exists("Sales Invoice", source_name):
		return
	if not frappe.db.table_exists("Performance Target"):
		return

	invoice = frappe.db.get_value(
		"Sales Invoice",
		source_name,
		["name", "docstatus", "company", "posting_date", "posting_time", "customer", "customer_group", "modified"],
		as_dict=True,
	)
	if not invoice or int(invoice.get("docstatus") or 0) not in (1, 2):
		return

	trigger = trigger_for_docstatus(invoice.get("docstatus"))
	run_name = measurement_run or _claim_source_run(invoice, trigger=trigger)
	totals = {
		"targets_selected": 0,
		"targets_measured": 0,
		"events_created": 0,
		"events_reversed": 0,
		"unresolved_count": 0,
	}
	outcomes = []
	failure = None
	try:
		targets, skipped = select_affected_targets(invoice)
		totals["targets_selected"] = len(targets)
		for entry in skipped:
			outcomes.append({
				"performance_target": entry.get("performance_target"),
				"outcome": "Skipped",
				"error_message": entry.get("reason"),
			})
		for target_name in targets:
			outcome = _rebuild_target_snapshot(
				target_name,
				source_doctype=source_doctype,
				source_name=source_name,
				source_docstatus=invoice.get("docstatus"),
				source_modified=invoice.get("modified"),
				company=invoice.get("company"),
				trigger=trigger,
				measurement_run=run_name,
			)
			row = {"performance_target": target_name, "outcome": "Error"}
			if outcome:
				row["outcome"] = outcome.get("outcome") or "Incomplete"
				for key in ("events_created", "events_reversed", "unresolved_count"):
					row[key] = int(outcome.get(key) or 0)
					totals[key] += row[key]
				totals["targets_measured"] += 1
			outcomes.append(row)
	except Exception:
		failure = frappe.get_traceback()
		frappe.log_error(failure, f"Performance refresh failed for Sales Invoice {source_name}")
	finally:
		if owns_run:
			_finish_source_run(run_name, outcomes=outcomes, totals=totals, error_message=failure)
	return {"run": run_name, "totals": totals, "outcomes": outcomes, "failure": failure}


def _claim_source_run(invoice, *, trigger: str):
	"""Claim (or create) the single measurement run for a source event."""
	if not frappe.db.table_exists("Performance Measurement Run"):
		return None
	try:
		from sales_commission_management.sales_performance.performance_ledger import (
			start_measurement_run,
		)

		event_type = SourceEventType.CANCEL if int(invoice.get("docstatus") or 0) == 2 else SourceEventType.SUBMIT
		from sales_commission_management.sales_performance.performance_ledger import (
			make_source_hash,
		)
		source_hash = make_source_hash(
			source_doctype=SourceDoctype.SALES_INVOICE,
			source_name=invoice.get("name"),
			source_event_type=event_type,
			source_revision=invoice.get("modified"),
		)
		return start_measurement_run(
		source_doctype=SourceDoctype.SALES_INVOICE,
		source_name=invoice.get("name"),
		source_docstatus=invoice.get("docstatus"),
		source_modified=invoice.get("modified"),
		source_event_type=event_type,
		source_hash=source_hash,
		company=invoice.get("company"),
		cutoff=_stable_measurement_cutoff(invoice.get("modified")),
		trigger=trigger,
		status=RunStatus.RUNNING,
		job_id=getattr(frappe.local, "job_id", None),
	)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Performance run claim failed for Sales Invoice {invoice.get('name')}")
		return None


def _finish_source_run(run_name, *, outcomes, totals, error_message=None, outcome_override=None, status_override=None):
	"""Finish a measurement run exactly once and persist per-target outcomes."""
	if not run_name or not frappe.db.table_exists("Performance Measurement Run"):
		return
	from sales_commission_management.sales_performance.performance_ledger import (
		finish_measurement_run,
	)

	try:
		if error_message:
			finish_measurement_run(
				run_name,
				status=RunStatus.FAILED,
				error_message=error_message,
				totals=totals,
			)
			return
		if status_override:
			finish_measurement_run(
				run_name,
				status=status_override,
				measurement_outcome=outcome_override or MeasurementOutcome.INCOMPLETE,
				totals=totals,
			)
			return
		failed = any(o.get("outcome") == "Error" for o in outcomes)
		partial = failed or int(totals.get("unresolved_count") or 0) > 0
		status = RunStatus.PARTIAL if partial else RunStatus.COMPLETED
		measurement_outcome = MeasurementOutcome.INCOMPLETE if partial else MeasurementOutcome.COMPLETE
		finish_measurement_run(
			run_name,
			status=status,
			measurement_outcome=measurement_outcome,
			totals=totals,
		)
		if outcomes:
			run_doc = frappe.get_doc("Performance Measurement Run", run_name)
			for row in outcomes:
				run_doc.append("targets", {
					"performance_target": row.get("performance_target"),
					"outcome": row.get("outcome"),
					"events_created": int(row.get("events_created") or 0),
					"events_reversed": int(row.get("events_reversed") or 0),
					"unresolved_count": int(row.get("unresolved_count") or 0),
					"error_message": row.get("error_message"),
				})
			run_doc.save(ignore_permissions=True)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Performance run finalization failed for {run_name}")


def process_measurement_run(measurement_run: str):
	"""Worker entry point for the unified run (source event + execution)."""
	if not measurement_run or not frappe.db.exists("Performance Measurement Run", measurement_run):
		return
	run = frappe.db.get_value(
		"Performance Measurement Run",
		measurement_run,
		["name", "source_doctype", "source_name", "source_docstatus", "trigger", "status"],
		as_dict=True,
	)
	if not run or run.get("status") in RunStatus.TERMINAL:
		return
	from sales_commission_management.sales_performance.performance_ledger import (
		claim_measurement_run,
	)

	if not claim_measurement_run(measurement_run, job_id=getattr(frappe.local, "job_id", None)):
		return
	try:
		if run.get("source_doctype") == SourceDoctype.SALES_INVOICE:
			summary = refresh_for_invoice(SourceDoctype.SALES_INVOICE, run.get("source_name"), measurement_run=measurement_run)
		elif run.get("source_doctype") == SourceDoctype.DELIVERY_NOTE:
			summary = refresh_for_delivery_note(run.get("source_name"), measurement_run=measurement_run)
		elif run.get("source_doctype") == SourceDoctype.POS_INVOICE:
			_finish_source_run(
				measurement_run,
				outcomes=[],
				totals={},
				status_override=RunStatus.COMPLETED,
				outcome_override=MeasurementOutcome.UNSUPPORTED,
			)
			return
		else:
			_finish_source_run(
				measurement_run,
				outcomes=[],
				totals={},
				status_override=RunStatus.COMPLETED,
				outcome_override=MeasurementOutcome.UNSUPPORTED,
			)
			return
	except Exception:
		_finish_source_run(measurement_run, outcomes=[], totals={}, error_message=frappe.get_traceback())
		return
	if not summary:
		_finish_source_run(
			measurement_run,
			outcomes=[],
			totals={},
			error_message="Source could not be measured (missing or invalid source document).",
		)
		return
	totals = summary.get("totals") or {}
	outcomes = summary.get("outcomes") or []
	if summary.get("failure"):
		_finish_source_run(measurement_run, outcomes=outcomes, totals=totals, error_message=summary.get("failure"))
		return
	_finish_source_run(measurement_run, outcomes=outcomes, totals=totals)


def enqueue_pos_invoice_refresh(doc, method=None):
	"""Enqueue Performance refresh visibility for POS Invoice submit/cancel.

	POS fact measurement is not yet implemented in the SI-only adapter; we still
	record durable run visibility so operators can see pending/complete state.
	"""
	if getattr(doc, "doctype", None) != "POS Invoice":
		return
	if int(getattr(doc, "docstatus", 0) or 0) not in (1, 2):
		return
	if not frappe.db.table_exists("Performance Target"):
		return
	trigger = trigger_for_docstatus(getattr(doc, "docstatus", 0))
	event_type = SourceEventType.CANCEL if int(getattr(doc, "docstatus", 0) or 0) == 2 else SourceEventType.SUBMIT
	run_name = _ensure_pending_measurement_run(
		source_doctype=doc.doctype,
		source_name=doc.name,
		source_docstatus=getattr(doc, "docstatus", None),
		source_modified=getattr(doc, "modified", None),
		company=getattr(doc, "company", None),
		trigger=trigger,
		source_event_type=event_type,
	)
	if dispatch_measurement_run(run_name):
		return
	frappe.enqueue(
		"sales_commission_management.sales_performance.performance_refresh.refresh_for_pos_invoice",
		queue="long",
		enqueue_after_commit=True,
		source_doctype=doc.doctype,
		source_name=doc.name,
		source_docstatus=int(getattr(doc, "docstatus", 0) or 0),
		source_modified=getattr(doc, "modified", None),
		company=getattr(doc, "company", None),
		trigger=trigger,
	)


def refresh_for_pos_invoice(source_doctype: str, source_name: str, source_docstatus=None, source_modified=None, company=None, trigger=None):
	"""Durable adapter for POS Invoice events.

	Current measurement adapter is Sales-Invoice-only; record an explicit
	incomplete run outcome instead of silently dropping the event.
	"""
	if source_doctype != "POS Invoice" or not source_name:
		return
	trigger = trigger or trigger_for_docstatus(source_docstatus)
	run_name = None
	try:
		if frappe.db.table_exists("Performance Measurement Run"):
			from sales_commission_management.sales_performance.performance_ledger import (
				finish_measurement_run,
				start_measurement_run,
			)
			run_name = start_measurement_run(
				source_doctype=source_doctype,
				source_name=source_name,
				source_docstatus=source_docstatus,
				source_modified=source_modified,
				company=company,
				cutoff=_stable_measurement_cutoff(source_modified),
				trigger=trigger,
				status=RunStatus.RUNNING,
			)
			finish_measurement_run(
				run_name,
				status=RunStatus.COMPLETED,
				measurement_outcome="Unsupported",
				error_message="POS Invoice fact adapter not implemented; Sales Invoice-only measurement adapter cannot measure POS source facts.",
				totals={"targets_selected": 0, "targets_measured": 0, "events_created": 0, "events_reversed": 0, "unresolved_count": 0},
			)
	except Exception:
		try:
			if run_name and frappe.db.table_exists("Performance Measurement Run"):
				from sales_commission_management.sales_performance.performance_ledger import (
					finish_measurement_run,
				)
				finish_measurement_run(run_name, status=RunStatus.FAILED, error_message=frappe.get_traceback())
		except Exception:
			pass
		frappe.log_error(frappe.get_traceback(), f"Performance POS refresh failed for {source_name}")


def enqueue_delivery_note_refresh(doc, method=None):
	"""Enqueue Performance refresh for Sales Invoices linked to a Delivery Note.

	Gross Profit cost evidence can depend on Delivery Note / SLE facts; when a DN
	submits or cancels, linked Sales Invoices must be remeasured.
	"""
	if getattr(doc, "doctype", None) != "Delivery Note":
		return
	if int(getattr(doc, "docstatus", 0) or 0) not in (1, 2):
		return
	if not frappe.db.table_exists("Performance Target"):
		return
	trigger = trigger_for_docstatus(getattr(doc, "docstatus", 0))
	run_name = _ensure_pending_measurement_run(
		source_doctype=doc.doctype,
		source_name=doc.name,
		source_docstatus=getattr(doc, "docstatus", None),
		source_modified=getattr(doc, "modified", None),
		company=getattr(doc, "company", None),
		trigger=trigger,
		source_event_type=SourceEventType.UPDATE,
	)
	if dispatch_measurement_run(run_name):
		return
	frappe.enqueue(
		"sales_commission_management.sales_performance.performance_refresh.refresh_for_delivery_note",
		queue="long",
		enqueue_after_commit=True,
		delivery_note=doc.name,
	)


def _sales_invoices_for_delivery_note(delivery_note: str) -> list[str]:
	"""Conservatively map a Delivery Note to submitted Sales Invoices."""
	if not delivery_note:
		return []
	rows = frappe.get_all(
		"Sales Invoice Item",
		filters={"delivery_note": delivery_note, "docstatus": 1},
		pluck="parent",
	)
	dn_items = frappe.get_all("Delivery Note Item", filters={"parent": delivery_note}, pluck="name")
	if dn_items:
		rows.extend(
			frappe.get_all(
				"Sales Invoice Item",
				filters={"dn_detail": ["in", dn_items], "docstatus": 1},
				pluck="parent",
			)
		)
	return list(dict.fromkeys([r for r in rows if r]))


def refresh_for_delivery_note(delivery_note: str, *, measurement_run: str | None = None):
	"""Refresh Performance Achievements affected by a Delivery Note cost-source change.

	The originating Delivery Note run is shared by every linked invoice, so one
	source change stays one operational record. Returns a merged summary.
	"""
	if not delivery_note or not frappe.db.exists("Delivery Note", delivery_note):
		return None
	if not frappe.db.table_exists("Performance Target"):
		return None
	totals = {
		"targets_selected": 0,
		"targets_measured": 0,
		"events_created": 0,
		"events_reversed": 0,
		"unresolved_count": 0,
	}
	outcomes = []
	failure = None
	for si_name in _sales_invoices_for_delivery_note(delivery_note):
		summary = refresh_for_invoice(SourceDoctype.SALES_INVOICE, si_name, measurement_run=measurement_run)
		if not summary:
			continue
		for key in totals:
			totals[key] += int((summary.get("totals") or {}).get(key) or 0)
		outcomes.extend(summary.get("outcomes") or [])
		failure = failure or summary.get("failure")
	return {"run": measurement_run, "totals": totals, "outcomes": outcomes, "failure": failure}





@frappe.whitelist(methods=["POST"])
def refresh_open_gross_profit_targets(company: str | None = None) -> list[str]:
	"""Reconciliation for downstream cost-source changes.

	Gross Profit can change after SI submit when DN/PR/PI/SLE-backed cost evidence
	changes. Delivery Notes are mapped directly; other cost-source events may use
	this reconciliation to rebuild current draft Gross Profit achievements.
	"""
	from sales_commission_management.sales_performance.performance_authorization import assert_rebuild, authorized_targets
	assert_rebuild()
	if not frappe.db.table_exists("Performance Target"):
		return []
	filters = {"docstatus": 1, "measurement_basis": "Gross Profit"}
	if company:
		filters["company"] = company
	# Scope to authorized targets.
	from sales_commission_management.sales_performance.performance_authorization import assert_target_access
	allowed = set(authorized_targets(frappe.session.user, company))
	targets = frappe.get_list("Performance Target", filters=filters, pluck="name")
	targets = [t for t in targets if t in allowed]
	authorized = []
	for name in targets:
		try:
			assert_target_access(frappe.session.user, name, "write")
			authorized.append(name)
		except frappe.PermissionError:
			continue
	for name in authorized:
		try:
			_rebuild_target_snapshot(name, source_doctype="Performance Target", source_name=name, trigger=Trigger.REBUILD)
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"Performance progress event write failed for {name}")
	return authorized


@frappe.whitelist(methods=["POST"])
def backfill_performance_progress_events(company: str | None = None) -> list[str]:
	"""Backfill progress events + achievements for approved targets.

	Authorized for System Manager (all targets) and Sales Performance Manager
	(only targets within their authorized scope). Targets are further filtered
	by authorized_targets() and per-target write permission.
	"""
	from sales_commission_management.sales_performance.performance_authorization import assert_rebuild, authorized_targets
	assert_rebuild()
	if not frappe.db.table_exists("Performance Target"):
		return []
	filters = {"docstatus": 1}
	if company:
		filters["company"] = company
	allowed = set(authorized_targets(frappe.session.user, company))
	targets = frappe.get_list("Performance Target", filters=filters, pluck="name")
	targets = [t for t in targets if t in allowed]
	from sales_commission_management.sales_performance.performance_authorization import assert_target_access
	authorized = []
	for name in targets:
		try:
			assert_target_access(frappe.session.user, name, "write")
			authorized.append(name)
		except frappe.PermissionError:
			continue
	for name in authorized:
		try:
			_rebuild_target_snapshot(name, source_doctype="Performance Target", source_name=name, trigger=Trigger.BACKFILL)
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"Performance progress event write failed for {name}")
	return authorized


def _affected_targets(invoice: dict) -> list[str]:
	"""Conservatively select approved Performance Targets affected by an invoice."""
	affected, _skipped = select_affected_targets(invoice)
	return affected


def select_affected_targets(invoice: dict) -> tuple[list[str], list[dict]]:
	"""Select affected targets and report every candidate that was skipped.

	Returns (affected_names, skipped) where each skipped entry carries the
	target and an explicit reason, so unsupported scope or owner attribution is
	visible in the measurement run instead of disappearing silently.
	"""
	posting_date = invoice.get("posting_date")
	company = invoice.get("company")
	if not posting_date or not company:
		return [], [{"performance_target": "", "reason": "missing_invoice_period_or_company"}]

	item_rows = frappe.get_all(
		"Sales Invoice Item",
		filters={"parent": invoice.get("name"), "parenttype": "Sales Invoice"},
		fields=["item_code", "item_group"],
	)
	item_codes = {r.get("item_code") for r in item_rows if r.get("item_code")}
	item_groups = {r.get("item_group") for r in item_rows if r.get("item_group")}

	sales_people = {
		r.get("sales_person")
		for r in frappe.get_all(
			"Sales Team",
			filters={"parent": invoice.get("name"), "parenttype": "Sales Invoice"},
			fields=["sales_person"],
		)
		if r.get("sales_person")
	}

	# No independent owner attribution proof possible for current Gross Profit adapter.
	if not sales_people:
		return [], [{"performance_target": "", "reason": "no_sales_team_attribution"}]

	candidates = frappe.get_all(
		"Performance Target",
		filters={
			"docstatus": 1,
			"company": company,
			"period_from": ["<=", posting_date],
			"period_to": [">=", posting_date],
			"owner_type": "Sales Person",
			"target_owner": ["in", list(sales_people)],
		},
		fields=[
			"name",
			"target_owner",
			"item_code",
			"item_group",
			"customer",
			"customer_group",
			"region",
			"channel",
			"effective_from",
			"effective_to",
		],
	)

	# Succession is modeled from the successor side: a newer approved target
	# links to its predecessor via `supersedes`. Derive each predecessor's
	# supersession boundary from the successor's effective_from instead of
	# reading non-existent fields on the predecessor.
	successor_boundary: dict[str, str] = {}
	candidate_names = [t.get("name") for t in candidates if t.get("name")]
	if candidate_names:
		successors = frappe.get_all(
			"Performance Target",
			filters={"docstatus": 1, "supersedes": ["in", candidate_names]},
			fields=["name", "supersedes", "effective_from"],
		)
		for successor in successors:
			predecessor = successor.get("supersedes")
			boundary = successor.get("effective_from")
			if not predecessor or not boundary:
				continue
			if predecessor not in successor_boundary or str(boundary) < str(successor_boundary[predecessor]):
				successor_boundary[predecessor] = boundary

	affected: list[str] = []
	skipped: list[dict] = []
	for target in candidates:
		name = target.get("name")
		# Successor/watermark revisioning: superseded targets are historical
		# snapshots. Do not attribute source facts on/after the successor's
		# effective date to the old target.
		boundary = successor_boundary.get(name)
		if boundary is not None:
			if str(posting_date) >= str(boundary):
				skipped.append({"performance_target": name, "reason": "superseded"})
				continue
		# Respect target effective window when present.
		effective_from = target.get("effective_from")
		if effective_from and str(posting_date) < str(effective_from):
			skipped.append({"performance_target": name, "reason": "not_yet_effective"})
			continue
		effective_to = target.get("effective_to")
		if effective_to and str(posting_date) > str(effective_to):
			skipped.append({"performance_target": name, "reason": "no_longer_effective"})
			continue
		if target.get("region") or target.get("channel"):
			skipped.append({"performance_target": target["name"], "reason": "unsupported_scope_dimension"})
			continue
		if _target_matches_invoice(target, invoice, item_codes=item_codes, item_groups=item_groups):
			affected.append(target["name"])
		else:
			skipped.append({"performance_target": target["name"], "reason": "scope_not_matched"})
	# Stable order, dedup.
	return list(dict.fromkeys(affected)), skipped


def _target_matches_invoice(
	target: dict,
	invoice: dict,
	*,
	item_codes: set[str],
	item_groups: set[str],
) -> bool:
	"""Return True only when target scope is provably compatible with invoice facts."""
	# Unsupported scope dimensions for current fact adapter -> skip conservatively.
	if target.get("region") or target.get("channel"):
		return False

	target_item_code = target.get("item_code")
	if target_item_code and target_item_code not in item_codes:
		return False

	target_item_group = target.get("item_group")
	if target_item_group and target_item_group not in item_groups:
		return False

	target_customer = target.get("customer")
	if target_customer and target_customer != invoice.get("customer"):
		return False

	target_customer_group = target.get("customer_group")
	if target_customer_group and target_customer_group != invoice.get("customer_group"):
		return False

	return True


def _current_draft_snapshot(target_name: str):
	"""Return latest non-approved Performance Achievement for target.

	Never targets an Approved snapshot.
	"""
	if not frappe.db.table_exists("Performance Achievement"):
		return None

	rows = frappe.get_all(
		"Performance Achievement",
		filters={
			"performance_target": target_name,
			"approval_status": ["!=", "Approved"],
		},
		fields=["name", "as_of_cutoff", "approval_status"],
		order_by="modified desc",
		limit_page_length=1,
	)
	return rows[0] if rows else None


def refresh_for_target(target_name: str, require_measurement_run: bool = False):
	"""Rebuild a single approved Performance Target's current draft achievement.

	Used when a target is approved after historical source facts already exist.
	"""
	if not target_name or not frappe.db.exists("Performance Target", target_name):
		return
	if not frappe.db.table_exists("Performance Target"):
		return
	target = frappe.db.get_value("Performance Target", target_name, ["name", "docstatus", "company"], as_dict=True)
	if not target or int(target.get("docstatus") or 0) != 1:
		return
	try:
		result = _rebuild_target_snapshot(
			target_name,
			source_doctype="Performance Target",
			source_name=target_name,
			company=target.get("company"),
			trigger=Trigger.REBUILD,
			require_measurement_run=require_measurement_run,
		)
		return result
	except Exception as e:
		frappe.log_error(frappe.get_traceback(), f"Performance progress event write failed for {target_name}")
		raise

def _measurement_request(target_name, *, trigger, source_doctype=None, source_name=None, knowledge_cutoff=None):
	"""Build the explicit measurement scope for one target.

	Incremental only when a concrete Sales Invoice source is being processed;
	manual rebuilds, backfills and reconciliation stay full-period.
	"""
	from sales_commission_management.sales_performance.performance_contract import (
		MeasurementRequest,
	)

	incremental = bool(source_doctype == SourceDoctype.SALES_INVOICE and source_name)
	return MeasurementRequest(
		target=target_name,
		trigger=trigger,
		source_doctype=source_doctype if incremental else None,
		source_name=source_name if incremental else None,
		knowledge_cutoff=str(knowledge_cutoff) if knowledge_cutoff else None,
		scope_mode=ScopeMode.INCREMENTAL if incremental else ScopeMode.FULL,
	)


def _rebuild_target_snapshot(
	target_name: str,
	*,
	source_doctype: str | None = None,
	source_name: str | None = None,
	source_docstatus: int | None = None,
	source_modified=None,
	company: str | None = None,
	trigger: str = Trigger.SUBMIT,
	measurement_run: str | None = None,
	require_measurement_run: bool = False,
):
	"""Refresh the current draft Performance Achievement without touching approved ones.

	When `measurement_run` is supplied the caller owns the run lifecycle
	(claim/finish). Otherwise this call creates, claims and finishes its own run
	so manual/backfill callers stay auditable and recoverable.
	"""
	from sales_commission_management.sales_performance.performance_measurement import (
		_measure_performance_target,
	)
	from sales_commission_management.sales_performance.performance_achievement_service import (
		rebuild_current_achievement,
	)

	owns_run = not measurement_run
	run_name = measurement_run
	events_created = 0
	events_reversed = 0
	unresolved_count = 0
	outcome = "Incomplete"
	try:
		# Serialize per target to avoid duplicate/stale draft snapshots.
		if frappe.db.table_exists("Performance Target"):
			frappe.db.sql(
				"select name from `tabPerformance Target` where name=%s for update",
				(target_name,),
			)
		draft = _current_draft_snapshot(target_name)
		# Watermark/cutoff: keep source-modified watermark for durable run identity,
		# but use an actual evaluation cutoff for measurement.
		evaluation_cutoff = now_datetime()
		cutoff = evaluation_cutoff

		if owns_run:
			if require_measurement_run and not frappe.db.table_exists("Performance Measurement Run"):
				frappe.throw(_("Measurement Run infrastructure is required for durable reconciliation."), frappe.ValidationError)
			run_cutoff = _stable_measurement_cutoff(source_modified) if source_doctype and source_name else evaluation_cutoff
			if frappe.db.table_exists("Performance Measurement Run"):
				try:
					from sales_commission_management.sales_performance.performance_ledger import (
						start_measurement_run,
					)
					run_name = start_measurement_run(
						source_doctype=source_doctype or SourceDoctype.MANUAL,
						source_name=source_name or target_name,
						source_docstatus=source_docstatus,
						source_modified=source_modified,
						company=company,
						cutoff=run_cutoff,
						trigger=trigger,
						status=RunStatus.RUNNING,
						job_id=getattr(frappe.local, "job_id", None),
					)
				except Exception:
					if require_measurement_run:
						raise
					run_name = None
				if require_measurement_run and not run_name:
					frappe.throw(_("Measurement Run could not be created for durable reconciliation."), frappe.ValidationError)

		# On cancellation, append reversals for existing source credit events.
		if int(source_docstatus or 0) == 2 and source_doctype and source_name:
			if frappe.db.table_exists("Performance Target Progress Event"):
				from sales_commission_management.sales_performance.performance_ledger import (
					reverse_source_events_for_target,
				)
				events_reversed = reverse_source_events_for_target(
					target_name=target_name,
					source_doctype=source_doctype,
					source_name=source_name,
					measurement_run=run_name,
				) or 0

		measurement_request = _measurement_request(
			target_name,
			trigger=trigger,
			source_doctype=source_doctype,
			source_name=source_name,
			knowledge_cutoff=cutoff,
		)
		result = _measure_performance_target(target_name, as_of_cutoff=cutoff, request=measurement_request)
		result["scope_mode"] = measurement_request.scope_mode

		# Immutable ledger record — only when measurement succeeded (no Error
		# diagnostics). Preserve existing events on measurement failure.
		_measurement_failed = any(
			(isinstance(d, dict) and d.get("resolution_status") == "Error")
			or (hasattr(d, "get") and d.get("resolution_status") == "Error")
			for d in (result.get("diagnostics") or [])
		)
		try:
			if (
				not _measurement_failed
				and frappe.db.table_exists("Performance Target Progress Event")
				and int(source_docstatus or 0) != 2
			):
				target = frappe.get_doc("Performance Target", target_name)
				if target.measurement_basis == "Company P&L":
					from sales_commission_management.sales_performance.performance_ledger import (
						record_company_pl_measurement,
					)
					ledger_result = record_company_pl_measurement(
						target, result, measurement_run=run_name,
					)
				else:
					from sales_commission_management.sales_performance.performance_ledger import (
						record_target_measurement,
					)
					ledger_result = record_target_measurement(
						target, result, measurement_run=run_name,
						source_doctype=source_doctype, source_name=source_name,
					)
				if isinstance(ledger_result, dict):
					events_created = int(ledger_result.get("events_created") or 0)
					events_reversed += int(ledger_result.get("events_reversed_stale") or 0)
				else:
					events_created = int(ledger_result or 0)
		except Exception:
			frappe.log_error(frappe.get_traceback(), f"Performance progress event write failed for {target_name}")
			raise

		# Event-sourced aggregate overrides measured totals when the ledger has
		# active events. Bounded to this target's version and configuration.
		if frappe.db.table_exists("Performance Target Progress Event"):
			from sales_commission_management.sales_performance.performance_ledger import (
				aggregate_target_from_events,
			)
			identity = frappe.db.get_value(
				"Performance Target",
				target_name,
				["plan_version", "config_hash", "period_from", "period_to"],
				as_dict=True,
			) or {}
			agg = aggregate_target_from_events(
				target_name,
				plan_version=identity.get("plan_version"),
				config_hash=identity.get("config_hash"),
				knowledge_cutoff=cutoff,
				effective_cutoff=cutoff,
				period_from=identity.get("period_from"),
				period_to=identity.get("period_to"),
			)
			unresolved_count = int(agg.get("unresolved_count") or 0)
			if agg.get("count"):
				result["achieved_amount"] = agg["achieved_amount"]
				result["achieved_quantity"] = agg["achieved_quantity"]
				result["measurement_status"] = agg["measurement_status"]
			# No active events: keep measured status (No Evidence/Complete/Incomplete).
			result.setdefault("diagnostic_payload", {})
			result["diagnostic_payload"]["event_aggregate"] = agg

		rebuild = rebuild_current_achievement(
			target_name,
			effective_cutoff=cutoff,
			knowledge_cutoff=cutoff,
			request=measurement_request,
			coverage_status=result.get("coverage_status"),
			coverage_run=run_name,
		)
		measurement_status = ((rebuild or {}).get("result") or {}).get("measurement_status")
		outcome = "Complete" if measurement_status == "Complete" and not unresolved_count else "Incomplete"
		if isinstance(rebuild, dict):
			rebuild = dict(rebuild)
			rebuild.update({
				"events_created": events_created,
				"events_reversed": events_reversed,
				"unresolved_count": unresolved_count,
				"outcome": outcome,
			})
		return rebuild
	except Exception:
		outcome = "Error"
		frappe.log_error(frappe.get_traceback(), f"Performance refresh failed for {target_name}")
		return None
	finally:
		if owns_run and run_name:
			_finish_source_run(
				run_name,
				outcomes=[{
					"performance_target": target_name,
					"outcome": outcome,
					"events_created": events_created,
					"events_reversed": events_reversed,
					"unresolved_count": unresolved_count,
				}],
				totals={
					"targets_selected": 1,
					"targets_measured": 0 if outcome == "Error" else 1,
					"events_created": events_created,
					"events_reversed": events_reversed,
					"unresolved_count": unresolved_count,
				},
			)


MAX_RUN_ATTEMPTS = 3


def recover_stalled_measurement_runs():
	"""Scheduler: recover runs abandoned by a crashed worker or lost queue job.

	Expired Running leases are released back to Pending and re-dispatched;
	Pending runs that nobody dispatched are re-dispatched too. After
	MAX_RUN_ATTEMPTS the run is failed instead of being retried forever.
	"""
	if not frappe.db.table_exists("Performance Measurement Run"):
		return []
	from sales_commission_management.sales_performance.performance_ledger import (
		finish_measurement_run,
		release_measurement_run,
		stalled_measurement_runs,
	)

	recovered = []
	for run in stalled_measurement_runs():
		name = run.get("name")
		attempts = int(run.get("attempt_count") or 0)
		if attempts >= MAX_RUN_ATTEMPTS:
			finish_measurement_run(
				name,
				status=RunStatus.FAILED,
				error_message="Measurement run abandoned after repeated worker lease expiry.",
			)
			recovered.append({"run": name, "action": "failed"})
			continue
		source_doctype = run.get("source_doctype")
		source_name = run.get("source_name")
		if (
			source_doctype in (SourceDoctype.SALES_INVOICE, SourceDoctype.DELIVERY_NOTE, SourceDoctype.POS_INVOICE, SourceDoctype.PERFORMANCE_TARGET)
			and source_name
			and not frappe.db.exists(source_doctype, source_name)
		):
			finish_measurement_run(
				name,
				status=RunStatus.FAILED,
				error_message=f"Source {source_doctype} {source_name} no longer exists; cannot retry measurement.",
			)
			recovered.append({"run": name, "action": "failed_missing_source"})
			continue
		release_measurement_run(name, reason="Worker lease expired; released for retry.")
		dispatch_measurement_run(name, after_commit=False)
		recovered.append({"run": name, "action": "redispatched"})
	return recovered


@frappe.whitelist(methods=["POST"])
def reconcile_company_pl_targets(company, from_date=None, to_date=None):
    """Durable full-period reconciliation for Company P&L Performance Targets.

    Re-measures every approved Company P&L target for the company (optionally
    intersecting the supplied period) and records immutable period-level events.
    Requires company-scoped accounting access.
    """
    if not company:
        frappe.throw(_("Company is required for Company P&L reconciliation."))

    # System Manager may reconcile any company; other users need both an
    # approved accounting role and company read access (no role fallback).
    roles = set(frappe.get_roles(frappe.session.user))
    is_system_manager = "System Manager" in roles or frappe.session.user == "Administrator"
    accounting_roles = {"Commission Manager", "Accounts Manager", "Accounts User", "Auditor"}
    if not is_system_manager:
        if not (roles & accounting_roles):
            frappe.throw(_("Not permitted to reconcile Company P&L for {0}.").format(company), frappe.PermissionError)
        if not frappe.has_permission("Company", "read", company):
            frappe.throw(_("Not permitted to reconcile Company P&L for {0}.").format(company), frappe.PermissionError)

    # Validate period inputs.
    parsed_from = None
    parsed_to = None
    if from_date:
        try:
            parsed_from = getdate(from_date)
        except Exception:
            frappe.throw(_("Invalid From Date."))
    if to_date:
        try:
            parsed_to = getdate(to_date)
        except Exception:
            frappe.throw(_("Invalid To Date."))
    if parsed_from and parsed_to and parsed_to < parsed_from:
        frappe.throw(_("From Date cannot be after To Date."))

    if not frappe.db.table_exists("Performance Target"):
        return {"reconciled": 0, "selected": [], "completed": [], "incomplete": [], "failed": [], "skipped": [], "errors": []}

    filters = {"docstatus": 1, "company": company, "owner_type": "Company", "measurement_basis": "Company P&L"}
    candidates = frappe.get_all("Performance Target", filters=filters, pluck="name") or []

    selected = []
    skipped = []
    completed = []
    incomplete = []
    failed = []
    errors = []

    for name in candidates:
        pt = frappe.db.get_value("Performance Target", name, ["period_from", "period_to"], as_dict=True) or {}
        p_from = pt.get("period_from")
        p_to = pt.get("period_to")
        if parsed_from and p_to and getdate(p_to) < parsed_from:
            skipped.append(name)
            continue
        if parsed_to and p_from and getdate(p_from) > parsed_to:
            skipped.append(name)
            continue
        selected.append(name)

    for name in selected:
        try:
            result = refresh_for_target(name, require_measurement_run=True)
            outcome = None
            if isinstance(result, dict):
                outcome = (result.get("outcome") or ((result.get("result") or {}).get("measurement_status")))
            if outcome == "Complete":
                completed.append(name)
            elif outcome == "Incomplete":
                incomplete.append(name)
            elif result is None:
                failed.append(name)
                errors.append({"target": name, "error": "Refresh returned no result."})
            else:
                # Treat unknown outcome as incomplete, not success.
                incomplete.append(name)
        except Exception as e:
            frappe.log_error(frappe.get_traceback(), "Company P&L reconciliation failed for {0}".format(name))
            failed.append(name)
            errors.append({"target": name, "error": str(e)})

    return {
        "reconciled": len(completed),
        "selected": selected,
        "completed": completed,
        "incomplete": incomplete,
        "failed": failed,
        "skipped": skipped,
        "errors": errors,
    }

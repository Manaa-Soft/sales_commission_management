"""Sales Performance refresh triggers (independent of Commission).

Listens to Sales Invoice lifecycle events and rebuilds affected Performance
Achievements. This module never reads Commission Plan/Entry/Target Progress.
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import flt, now_datetime


def _is_sales_invoice(doc) -> bool:
	return getattr(doc, "doctype", None) == "Sales Invoice"


def _measurement_trigger_for_docstatus(docstatus) -> str:
	return "Invoice Cancel" if int(docstatus or 0) == 2 else "Invoice Submit"


def _stable_measurement_cutoff(source_modified=None):
	"""Use source modified timestamp as stable run cutoff/watermark when available."""
	return source_modified or now_datetime()


def _ensure_pending_measurement_run(*, source_doctype, source_name, source_docstatus=None, source_modified=None, company=None, trigger):
	"""Create durable Pending run visibility before enqueueing background work."""
	if not frappe.db.table_exists("Performance Measurement Run"):
		return None
	try:
		from sales_commission_management.sales_performance.performance_ledger import start_measurement_run

		cutoff = _stable_measurement_cutoff(source_modified)
		return start_measurement_run(
			source_doctype=source_doctype,
			source_name=source_name,
			source_docstatus=source_docstatus,
			source_modified=source_modified,
			company=company,
			cutoff=cutoff,
			trigger=trigger,
			status="Pending",
		)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Performance pending run creation failed for {source_doctype} {source_name}")
		return None


def enqueue_invoice_refresh(doc, method=None):
	"""Enqueue Performance Achievement refresh after SI submit/cancel commit."""
	if not _is_sales_invoice(doc):
		return
	# Only react to submitted/cancelled invoices (source facts are submitted rows).
	if int(getattr(doc, "docstatus", 0) or 0) not in (1, 2):
		return
	if not frappe.db.table_exists("Performance Target"):
		return

	trigger = _measurement_trigger_for_docstatus(getattr(doc, "docstatus", 0))
	_ensure_pending_measurement_run(
		source_doctype=doc.doctype,
		source_name=doc.name,
		source_docstatus=getattr(doc, "docstatus", None),
		source_modified=getattr(doc, "modified", None),
		company=getattr(doc, "company", None),
		trigger=trigger,
	)
	frappe.enqueue(
		"sales_commission_management.sales_performance.performance_refresh.refresh_for_invoice",
		queue="long",
		enqueue_after_commit=True,
		source_doctype=doc.doctype,
		source_name=doc.name,
	)


def refresh_for_invoice(source_doctype: str, source_name: str):
	"""Rebuild affected Performance Achievements for one Sales Invoice.

	Runs in a background worker after commit. Reads only Sales Invoice facts and
	Performance Target/Achievement records; never reads Commission ledgers.
	"""
	if source_doctype != "Sales Invoice" or not source_name:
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

	try:
		targets = _affected_targets(invoice)
	except Exception:
		frappe.log_error(
			frappe.get_traceback(),
			f"Performance target selection failed for Sales Invoice {source_name}",
		)
		return
	for target_name in targets:
		_rebuild_target_snapshot(
			target_name,
			source_doctype=source_doctype,
			source_name=source_name,
			source_docstatus=invoice.get("docstatus"),
			source_modified=invoice.get("modified"),
			company=invoice.get("company"),
			trigger="Invoice Cancel" if int(invoice.get("docstatus") or 0) == 2 else "Invoice Submit",
		)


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
	trigger = _measurement_trigger_for_docstatus(getattr(doc, "docstatus", 0))
	_ensure_pending_measurement_run(
		source_doctype=doc.doctype,
		source_name=doc.name,
		source_docstatus=getattr(doc, "docstatus", None),
		source_modified=getattr(doc, "modified", None),
		company=getattr(doc, "company", None),
		trigger=trigger,
	)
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
	trigger = trigger or _measurement_trigger_for_docstatus(source_docstatus)
	run_name = None
	try:
		if frappe.db.table_exists("Performance Measurement Run"):
			from sales_commission_management.sales_performance.performance_ledger import start_measurement_run, finish_measurement_run
			run_name = start_measurement_run(
				source_doctype=source_doctype,
				source_name=source_name,
				source_docstatus=source_docstatus,
				source_modified=source_modified,
				company=company,
				cutoff=_stable_measurement_cutoff(source_modified),
				trigger=trigger,
				status="Running",
			)
			finish_measurement_run(
				run_name,
				status="Completed",
				measurement_outcome="Incomplete",
				error_message="POS Invoice fact adapter not implemented; Sales Invoice-only measurement adapter cannot measure POS source facts.",
				totals={"targets_selected": 0, "targets_measured": 0, "events_created": 0, "events_reversed": 0, "unresolved_count": 0},
			)
	except Exception:
		try:
			if run_name and frappe.db.table_exists("Performance Measurement Run"):
				from sales_commission_management.sales_performance.performance_ledger import finish_measurement_run
				finish_measurement_run(run_name, status="Failed", error_message=frappe.get_traceback())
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


def refresh_for_delivery_note(delivery_note: str):
	"""Refresh Performance Achievements affected by a Delivery Note cost-source change."""
	if not delivery_note or not frappe.db.exists("Delivery Note", delivery_note):
		return
	if not frappe.db.table_exists("Performance Target"):
		return
	for si_name in _sales_invoices_for_delivery_note(delivery_note):
		refresh_for_invoice("Sales Invoice", si_name)





@frappe.whitelist(methods=["POST"])
def refresh_open_gross_profit_targets(company: str | None = None) -> list[str]:
	"""Reconciliation for downstream cost-source changes.

	Gross Profit can change after SI submit when DN/PR/PI/SLE-backed cost evidence
	changes. Delivery Notes are mapped directly; other cost-source events may use
	this reconciliation to rebuild current draft Gross Profit achievements.
	"""
	if not frappe.has_permission("Performance Target", "read"):
		frappe.throw(frappe._("Not permitted to reconcile performance targets."), frappe.PermissionError)
	if not frappe.db.table_exists("Performance Target"):
		return []
	filters = {"docstatus": 1, "measurement_basis": "Gross Profit"}
	if company:
		filters["company"] = company
	targets = frappe.get_all("Performance Target", filters=filters, pluck="name")
	for name in targets:
		_rebuild_target_snapshot(name, source_doctype="Performance Target", source_name=name, trigger="Manual Rebuild")
	return targets


@frappe.whitelist(methods=["POST"])
def backfill_performance_progress_events(company: str | None = None) -> list[str]:
	"""Backfill progress events + achievements for approved targets (admin use)."""
	if not frappe.has_permission("Performance Target", "write"):
		frappe.throw(frappe._("Not permitted to backfill performance targets."), frappe.PermissionError)
	if not frappe.db.table_exists("Performance Target"):
		return []
	filters = {"docstatus": 1}
	if company:
		filters["company"] = company
	targets = frappe.get_all("Performance Target", filters=filters, pluck="name")
	for name in targets:
		_rebuild_target_snapshot(name, source_doctype="Performance Target", source_name=name, trigger="Manual Rebuild")
	return targets


def _affected_targets(invoice: dict) -> list[str]:
	"""Conservatively select approved Performance Targets affected by an invoice."""
	posting_date = invoice.get("posting_date")
	company = invoice.get("company")
	if not posting_date or not company:
		return []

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
		return []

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
			"superseded_by_target",
			"superseded_on",
			"effective_from",
			"effective_to",
		],
	)

	affected: list[str] = []
	for target in candidates:
		# Successor/watermark revisioning: superseded targets are historical snapshots.
		# Do not attribute source facts on/after supersession watermark to the old target.
		if target.get("superseded_by_target"):
			superseded_on = target.get("superseded_on") or target.get("effective_to")
			if not superseded_on or str(posting_date) >= str(superseded_on):
				continue
		# Respect target effective window when present (effective_to handled by supersession).
		effective_from = target.get("effective_from")
		if effective_from and str(posting_date) < str(effective_from):
			continue
		effective_to = target.get("effective_to")
		if effective_to and str(posting_date) > str(effective_to):
			continue
		if _target_matches_invoice(target, invoice, item_codes=item_codes, item_groups=item_groups):
			affected.append(target["name"])
	# Stable order, dedup.
	return list(dict.fromkeys(affected))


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


def refresh_for_target(target_name: str):
	"""Rebuild a single approved Performance Target's current draft achievement.

	Used when a target is approved after historical source facts already exist.
	"""
	if not target_name or not frappe.db.exists("Performance Target", target_name):
		return
	if not frappe.db.table_exists("Performance Target"):
		return
	target = frappe.db.get_value("Performance Target", target_name, ["name", "docstatus"], as_dict=True)
	if not target or int(target.get("docstatus") or 0) != 1:
		return
	_rebuild_target_snapshot(target_name, source_doctype="Performance Target", source_name=target_name)


def _rebuild_target_snapshot(target_name: str, *, source_doctype: str | None = None, source_name: str | None = None, source_docstatus: int | None = None, source_modified=None, company: str | None = None, trigger: str = "Invoice Submit"):
	"""Refresh the current draft Performance Achievement without touching approved ones."""
	from sales_commission_management.sales_performance.performance_measurement import (
		_measure_performance_target,
		_rebuild_performance_achievement,
	)

	run_name = None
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
		run_cutoff = _stable_measurement_cutoff(source_modified) if source_doctype and source_name else evaluation_cutoff
		cutoff = evaluation_cutoff
		# Measurement run record (best effort)
		try:
			if frappe.db.table_exists("Performance Measurement Run"):
				from sales_commission_management.sales_performance.performance_ledger import (
					start_measurement_run,
					finish_measurement_run,
				)
				run_name = start_measurement_run(
					source_doctype=source_doctype or "Manual",
					source_name=source_name or target_name,
					source_docstatus=source_docstatus,
					source_modified=source_modified,
					company=company,
					cutoff=run_cutoff,
					trigger=trigger,
					status="Running",
					job_id=getattr(frappe.local, "job_id", None) or frappe.get_request_header("X-Frappe-Job-Id") if getattr(frappe, "get_request_header", None) else None,
				)
		except Exception:
			run_name = None

		events_created = 0
		events_reversed = 0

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

		result = _measure_performance_target(target_name, as_of_cutoff=cutoff)

		# Immutable ledger record (Phase 2).
		try:
			if frappe.db.table_exists("Performance Target Progress Event") and int(source_docstatus or 0) != 2:
				target = frappe.get_doc("Performance Target", target_name)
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
		except Exception as e:
			ledger_error = e
			frappe.log_error(frappe.get_traceback(), f"Performance progress event write failed for {target_name}")

		# Event-sourced aggregate overrides measured totals when ledger has events.
		if frappe.db.table_exists("Performance Target Progress Event"):
			from sales_commission_management.sales_performance.performance_ledger import aggregate_target_from_events
			agg = aggregate_target_from_events(target_name)
			if agg.get("count"):
				result["achieved_amount"] = agg["achieved_amount"]
				result["achieved_quantity"] = agg["achieved_quantity"]
				result["measurement_status"] = agg["measurement_status"]
				result.setdefault("diagnostic_payload", {})
				result["diagnostic_payload"]["event_aggregate"] = agg
			else:
				# No transaction events recorded: keep measured status (No Evidence/Complete/Incomplete).
				result.setdefault("diagnostic_payload", {})
				result["diagnostic_payload"]["event_aggregate"] = agg

		rebuild = _rebuild_performance_achievement(
			target_name,
			as_of_cutoff=cutoff,
			refresh_draft_name=(draft.get("name") if draft else None),
		)
		return rebuild

		# Upsert achievement directly (single measurement pass).
		target = frappe.get_doc("Performance Target", target_name)
		existing = (draft.get("name") if draft else None) or frappe.db.get_value(
			"Performance Achievement",
			{"performance_target": target_name, "as_of_cutoff": str(cutoff)},
			"name",
		)
		if existing:
			doc = frappe.get_doc("Performance Achievement", existing)
		else:
			doc = frappe.new_doc("Performance Achievement")
			doc.performance_target = target_name
			doc.as_of_cutoff = cutoff
		doc.target_version = target.plan_version
		doc.company = target.company
		doc.owner_type = target.owner_type
		doc.target_owner = target.target_owner
		doc.metric = target.metric
		doc.measurement_basis = target.measurement_basis
		doc.period_from = target.period_from
		doc.period_to = target.period_to
		doc.target_amount = target.target_value
		doc.achieved_amount = flt(result.get("achieved_amount"))
		doc.achieved_quantity = flt(result.get("achieved_quantity"))
		doc.currency = result.get("currency") or target.currency
		doc.uom = result.get("uom") or target.uom
		doc.measurement_status = result.get("measurement_status") or "No Evidence"
		doc.measurement_diagnostic = json.dumps(result.get("diagnostic_payload") or {}, sort_keys=True, separators=(",", ":"), default=str)
		agg_payload = (result.get("diagnostic_payload") or {}).get("event_aggregate") or {}
		if hasattr(doc, "event_count"):
			doc.event_count = int(agg_payload.get("event_count") or agg_payload.get("count") or 0)
			doc.complete_event_count = int(agg_payload.get("complete_count") or agg_payload.get("complete") or 0)
			doc.unresolved_event_count = int(agg_payload.get("unresolved_count") or agg_payload.get("incomplete") or 0)
		if hasattr(doc, "last_measurement_run") and run_name:
			doc.last_measurement_run = run_name
		doc.flags.from_measurement_rebuild = True
		doc.save(ignore_permissions=True)
		rebuild = {"achievement": doc.name, "result": result}
		try:
			if run_name and frappe.db.table_exists("Performance Measurement Run"):
				from sales_commission_management.sales_performance.performance_ledger import finish_measurement_run
				finish_measurement_run(
					run_name,
					status="Completed",
					measurement_outcome=result.get("measurement_status"),
					totals={
						"targets_selected": 1,
						"targets_measured": 1,
						"events_created": events_created,
						"events_reversed": events_reversed,
					},
				)
		except Exception:
			pass
		return rebuild
	except Exception:
		try:
			if run_name and frappe.db.table_exists("Performance Measurement Run"):
				from sales_commission_management.sales_performance.performance_ledger import finish_measurement_run
				finish_measurement_run(run_name, status="Failed", error_message=frappe.get_traceback())
		except Exception:
			pass
		frappe.log_error(frappe.get_traceback(), f"Performance refresh failed for {target_name}")

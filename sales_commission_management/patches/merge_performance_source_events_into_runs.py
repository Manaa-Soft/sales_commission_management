import frappe
from frappe.utils import now_datetime

from sales_commission_management.sales_performance.performance_constants import (
	RunStatus,
	SourceEventStatus,
)
from sales_commission_management.sales_performance.performance_ledger import (
	make_run_idempotency_key,
)

TRIGGER_FOR_EVENT = {
	"Submit": "Submit",
	"Cancel": "Cancel",
	"Update": "Submit",
}


def execute():
	"""Fold legacy Performance Source Event delivery state into Measurement Runs.

	Non-destructive: the legacy rows stay in place (read-only) for one release.
	Idempotent: rerunning reconciles to the same runs.
	"""
	if not frappe.db.table_exists("Performance Source Event"):
		return
	if not frappe.db.table_exists("Performance Measurement Run"):
		return
	events = frappe.get_all(
		"Performance Source Event",
		fields=[
			"name", "event_key", "source_doctype", "source_name", "source_docstatus",
			"event_type", "source_modified", "source_hash", "company", "status",
			"retry_count", "last_error", "processed_on", "measurement_run",
		],
		order_by="creation asc",
	)
	for event in events:
		frappe.db.savepoint("merge_source_event")
		try:
			run_name = event.get("measurement_run") or _find_run(event) or _create_run(event)
			if run_name:
				_merge(event, run_name)
		except Exception:
			# Legacy operational rows may reference deleted records (for example
			# test residue). Never let one stale row abort the whole migration;
			# record it and continue. The patch stays rerunnable.
			frappe.log_error(
				frappe.get_traceback(),
				f"Performance source event migration failed for {event.get('name')}",
			)
			frappe.db.rollback(save_point="merge_source_event")


def _safe_company(company):
	if company and frappe.db.exists("Company", company):
		return company
	return None


def _find_run(event):
	if not event.get("source_doctype") or not event.get("source_name"):
		return None
	filters = {
		"source_doctype": event.get("source_doctype"),
		"source_name": event.get("source_name"),
	}
	if event.get("source_modified"):
		filters["source_modified"] = event.get("source_modified")
	rows = frappe.get_all(
		"Performance Measurement Run",
		filters=filters,
		pluck="name",
		order_by="creation desc",
		limit_page_length=1,
	)
	return rows[0] if rows else None


def _create_run(event):
	source_doctype = event.get("source_doctype")
	source_name = event.get("source_name")
	if source_doctype and source_name and not frappe.db.exists(source_doctype, source_name):
		# Legacy residue pointing at a deleted document: the read-only source
		# event remains the audit record; do not fabricate a run for it.
		return None
	trigger = TRIGGER_FOR_EVENT.get(event.get("event_type") or "Submit", "Submit")
	idempotency_key = make_run_idempotency_key(
		source_doctype=event.get("source_doctype"),
		source_name=event.get("source_name"),
		source_event_type=event.get("event_type"),
		source_revision=event.get("source_modified"),
	)
	existing = frappe.db.get_value(
		"Performance Measurement Run", {"idempotency_key": idempotency_key}, "name"
	)
	if existing:
		return existing
	doc = frappe.get_doc(
		{
			"doctype": "Performance Measurement Run",
			"naming_series": "PMR-.YYYY.-.####",
			"idempotency_key": idempotency_key,
			"trigger": trigger,
			"status": RunStatus.PENDING,
			"source_doctype": event.get("source_doctype"),
			"source_name": event.get("source_name"),
			"source_docstatus": event.get("source_docstatus"),
			"source_modified": event.get("source_modified"),
			"source_event_type": event.get("event_type"),
			"source_hash": event.get("source_hash"),
			"company": _safe_company(event.get("company")),
			"cutoff": event.get("source_modified") or now_datetime(),
		}
	)
	doc.insert(ignore_permissions=True)
	return doc.name


def _merge(event, run_name):
	run = frappe.get_doc("Performance Measurement Run", run_name)
	changed = False
	if not run.source_event_type and event.get("event_type"):
		run.source_event_type = event.get("event_type")
		changed = True
	if not run.source_hash and event.get("source_hash"):
		run.source_hash = event.get("source_hash")
		changed = True

	event_status = event.get("status")
	if run.status == RunStatus.PENDING:
		if event_status == SourceEventStatus.FAILED:
			run.status = RunStatus.FAILED
			run.last_error = event.get("last_error")
			changed = True
		elif event_status == SourceEventStatus.UNSUPPORTED:
			run.status = RunStatus.COMPLETED
			run.measurement_outcome = "Unsupported"
			run.completed_at = event.get("processed_on") or now_datetime()
			changed = True
		elif event_status == SourceEventStatus.RETRY:
			run.last_error = event.get("last_error")
			changed = True
		if int(event.get("retry_count") or 0) > int(run.attempt_count or 0):
			run.attempt_count = int(event.get("retry_count") or 0)
			changed = True
	elif run.status == RunStatus.RUNNING and not run.lease_expires_on:
		# A claim with no lease cannot be recovered; release it.
		run.status = RunStatus.PENDING
		changed = True
	if changed:
		run.save(ignore_permissions=True)

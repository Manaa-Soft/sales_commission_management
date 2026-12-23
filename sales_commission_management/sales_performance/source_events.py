"""Durable source-event outbox for Sales Performance.

The Redis queue is a courier, not the record. Every source change is captured
as a `Performance Source Event` inside the source document's database
transaction, dispatched after commit, and recovered by the scheduler when the
queue or worker is lost. Capture, dispatch, claim and delivery are separate,
individually idempotent steps.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe.utils import add_to_date, now_datetime

from sales_commission_management.sales_performance.performance_constants import (
	RunStatus,
	SourceDoctype,
	SourceEventStatus,
	trigger_for_docstatus,
)

MAX_SOURCE_EVENT_ATTEMPTS = 5
DISPATCH_STALE_MINUTES = 10
PROCESSING_STALE_MINUTES = 30
RETRY_BACKOFF_MINUTES = 5


def make_source_event_key(*, source_doctype, source_name, event_type, source_modified) -> str:
	canonical = json.dumps(
		{
			"source_doctype": source_doctype,
			"source_name": source_name,
			"event_type": event_type,
			"source_modified": str(source_modified or ""),
		},
		sort_keys=True,
		separators=(",", ":"),
		default=str,
	)
	return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def capture_source_event(doc, *, event_type: str) -> str | None:
	"""Create the durable outbox record inside the source transaction.

	Returns the event name, or None when the outbox DocType is not installed
	(callers then fall back to direct enqueueing during rollout).
	"""
	if not frappe.db.table_exists("Performance Source Event"):
		return None
	event_key = make_source_event_key(
		source_doctype=doc.doctype,
		source_name=doc.name,
		event_type=event_type,
		source_modified=getattr(doc, "modified", None),
	)
	existing = frappe.db.exists("Performance Source Event", event_key)
	if existing:
		return existing
	event = frappe.get_doc(
		{
			"doctype": "Performance Source Event",
			"event_key": event_key,
			"source_doctype": doc.doctype,
			"source_name": doc.name,
			"source_docstatus": getattr(doc, "docstatus", None),
			"event_type": event_type,
			"source_modified": getattr(doc, "modified", None),
			"source_hash": event_key,
			"company": getattr(doc, "company", None),
			"status": SourceEventStatus.PENDING,
		}
	)
	event.insert(ignore_permissions=True)
	return event.name


def dispatch_source_event(event_name: str, *, after_commit: bool = True) -> None:
	"""Push a captured event to the worker; safe to call repeatedly.

	Recovery runs outside a source transaction, so it dispatches immediately.
	"""
	if not event_name:
		return
	frappe.enqueue(
		"sales_commission_management.sales_performance.source_events.process_source_event",
		queue="long",
		enqueue_after_commit=after_commit,
		source_event=event_name,
	)


def _claim_source_event(event_name: str) -> bool:
	"""Atomically claim a Pending/Retry event; only one worker wins."""
	affected = frappe.db.sql(
		"""update `tabPerformance Source Event`
		   set status=%s, modified=%s
		   where name=%s and status in (%s, %s)""",
		(
			SourceEventStatus.PROCESSING,
			now_datetime(),
			event_name,
			SourceEventStatus.PENDING,
			SourceEventStatus.RETRY,
		),
	)
	try:
		return int(affected or 0) == 1
	except (TypeError, ValueError):
		return False


def _finish_source_event(event_name: str, status: str, *, error: str | None = None, run: str | None = None) -> None:
	doc = frappe.get_doc("Performance Source Event", event_name)
	doc.status = status
	if run:
		doc.measurement_run = run
	if error:
		doc.last_error = str(error)[:1000]
	if status in (
		SourceEventStatus.PROCESSED,
		SourceEventStatus.FAILED,
		SourceEventStatus.UNSUPPORTED,
	):
		doc.processed_on = now_datetime()
	doc.save(ignore_permissions=True)


def _retry_or_fail(event_name: str, error: str) -> str:
	doc = frappe.get_doc("Performance Source Event", event_name)
	doc.retry_count = int(doc.retry_count or 0) + 1
	doc.last_error = str(error)[:1000]
	if doc.retry_count >= MAX_SOURCE_EVENT_ATTEMPTS:
		doc.status = SourceEventStatus.FAILED
		doc.processed_on = now_datetime()
	else:
		doc.status = SourceEventStatus.RETRY
	doc.save(ignore_permissions=True)
	return doc.status


def process_source_event(source_event: str) -> None:
	"""Worker entry point: deliver one captured source event exactly once."""
	from sales_commission_management.sales_performance.performance_refresh import (
		refresh_for_delivery_note,
		refresh_for_invoice,
		refresh_for_pos_invoice,
	)

	if not frappe.db.exists("Performance Source Event", source_event):
		return
	if not _claim_source_event(source_event):
		# Another worker owns it, or it is already delivered.
		return

	event = frappe.get_doc("Performance Source Event", source_event)
	run_name = None
	try:
		if event.source_doctype == SourceDoctype.SALES_INVOICE:
			run_name = refresh_for_invoice(event.source_doctype, event.source_name)
		elif event.source_doctype == SourceDoctype.DELIVERY_NOTE:
			refresh_for_delivery_note(event.source_name)
		elif event.source_doctype == SourceDoctype.POS_INVOICE:
			refresh_for_pos_invoice(
				event.source_doctype,
				event.source_name,
				source_docstatus=event.source_docstatus,
				source_modified=event.source_modified,
				company=event.company,
				trigger=trigger_for_docstatus(event.source_docstatus),
			)
			_finish_source_event(
				source_event,
				SourceEventStatus.UNSUPPORTED,
				error="POS Invoice fact adapter not implemented; event recorded as unsupported.",
			)
			return
		else:
			_finish_source_event(
				source_event,
				SourceEventStatus.UNSUPPORTED,
				error=f"No source adapter for {event.source_doctype}.",
			)
			return
	except Exception:
		_retry_or_fail(source_event, frappe.get_traceback())
		return

	if run_name and frappe.db.get_value("Performance Measurement Run", run_name, "status") == RunStatus.FAILED:
		_retry_or_fail(source_event, "Measurement run failed; see Performance Measurement Run.")
		return
	_finish_source_event(source_event, SourceEventStatus.PROCESSED, run=run_name)


def recover_pending_source_events() -> list[str]:
	"""Scheduler: re-dispatch lost, abandoned or retryable source events."""
	if not frappe.db.table_exists("Performance Source Event"):
		return []
	now = now_datetime()
	recovered: list[str] = []

	# A worker died while holding a claim: release it for another attempt.
	abandoned = frappe.get_all(
		"Performance Source Event",
		filters={
			"status": SourceEventStatus.PROCESSING,
			"modified": ["<", add_to_date(now, minutes=-PROCESSING_STALE_MINUTES)],
		},
		pluck="name",
		limit_page_length=100,
	)
	for name in abandoned:
		doc = frappe.get_doc("Performance Source Event", name)
		doc.status = SourceEventStatus.RETRY
		doc.last_error = "Processing claim was abandoned; released for retry."
		doc.save(ignore_permissions=True)

	# Lost after-commit dispatch or a scheduled retry.
	dispatchable = frappe.get_all(
		"Performance Source Event",
		filters={
			"status": ["in", [SourceEventStatus.PENDING, SourceEventStatus.RETRY]],
			"modified": ["<", add_to_date(now, minutes=-RETRY_BACKOFF_MINUTES)],
		},
		pluck="name",
		limit_page_length=100,
	)
	for name in dispatchable:
		dispatch_source_event(name, after_commit=False)
		recovered.append(name)
	return recovered

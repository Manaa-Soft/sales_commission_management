"""Canonical vocabulary for the Sales Performance engine.

DocType Select options live as plain strings in JSON metadata. This module is
the single Python source of truth for the values runtime code writes, and
contract tests compare it against the DocType metadata so code can never write
a value the schema rejects (the defect that silently killed measurement runs).

Keep this module dependency-free: no frappe import, importable anywhere.
"""

from __future__ import annotations


class Trigger:
	"""`Performance Measurement Run.trigger` values."""

	SUBMIT = "Submit"
	CANCEL = "Cancel"
	REBUILD = "Rebuild"
	SCHEDULER = "Scheduler"
	MANUAL = "Manual"
	BACKFILL = "Backfill"

	ALL = (SUBMIT, CANCEL, REBUILD, SCHEDULER, MANUAL, BACKFILL)


class RunStatus:
	"""`Performance Measurement Run.status` values."""

	PENDING = "Pending"
	RUNNING = "Running"
	COMPLETED = "Completed"
	PARTIAL = "Partial"
	FAILED = "Failed"

	ALL = (PENDING, RUNNING, COMPLETED, PARTIAL, FAILED)
	TERMINAL = (COMPLETED, PARTIAL, FAILED)


class MeasurementOutcome:
	"""`Performance Measurement Run.measurement_outcome` values."""

	COMPLETE = "Complete"
	INCOMPLETE = "Incomplete"
	UNSUPPORTED = "Unsupported"

	ALL = (COMPLETE, INCOMPLETE, UNSUPPORTED)


class EventType:
	"""`Performance Target Progress Event.event_type` values."""

	CREDIT = "Credit"
	REVERSAL = "Reversal"
	ADJUSTMENT = "Adjustment"

	ALL = (CREDIT, REVERSAL, ADJUSTMENT)


class CalculationStatus:
	"""`Performance Target Progress Event.calculation_status` values."""

	COMPLETE = "Complete"
	INCOMPLETE = "Incomplete"
	ERROR = "Error"

	ALL = (COMPLETE, INCOMPLETE, ERROR)


class MeasurementStatus:
	"""`Performance Achievement.measurement_status` values."""

	NO_EVIDENCE = "No Evidence"
	COMPLETE = "Complete"
	INCOMPLETE = "Incomplete"

	ALL = (NO_EVIDENCE, COMPLETE, INCOMPLETE)


class CoverageStatus:
	"""In-memory measurement coverage states (diagnostic payload)."""

	COVERED = "Covered"
	UNCOVERED = "Uncovered"
	UNKNOWN = "Unknown"

	ALL = (COVERED, UNCOVERED, UNKNOWN)


class Metric:
	"""`Performance Target.metric` values."""

	NET_SALES = "Net Sales"
	GROSS_PROFIT = "Gross Profit"
	NET_PROFIT = "Net Profit"
	QUANTITY = "Quantity"
	COLLECTED_NET_SALES = "Collected Net Sales"

	ALL = (NET_SALES, GROSS_PROFIT, NET_PROFIT, QUANTITY, COLLECTED_NET_SALES)


class MeasurementBasis:
	"""`Performance Target.measurement_basis` values."""

	ACTUAL_TRANSACTION = "Actual Transaction"
	DIRECT_SALES_CREDIT = "Direct Sales Credit"
	TEAM_ROLL_UP = "Team Roll-up"
	MANAGEMENT_ROLL_UP = "Management Roll-up"
	PARTNER_CREDIT = "Partner Credit"
	COLLECTED_SALES = "Collected Sales"
	GROSS_PROFIT = "Gross Profit"

	ALL = (
		ACTUAL_TRANSACTION,
		DIRECT_SALES_CREDIT,
		TEAM_ROLL_UP,
		MANAGEMENT_ROLL_UP,
		PARTNER_CREDIT,
		COLLECTED_SALES,
		GROSS_PROFIT,
	)


class SourceDoctype:
	"""Source document types the Performance engine can integrate with."""

	SALES_INVOICE = "Sales Invoice"
	POS_INVOICE = "POS Invoice"
	DELIVERY_NOTE = "Delivery Note"
	PAYMENT_ENTRY = "Payment Entry"
	PERFORMANCE_TARGET = "Performance Target"
	MANUAL = "Manual"

	ALL = (SALES_INVOICE, POS_INVOICE, DELIVERY_NOTE, PAYMENT_ENTRY, PERFORMANCE_TARGET, MANUAL)


class SourceEventType:
	"""`Performance Source Event.event_type` values (durable outbox)."""

	SUBMIT = "Submit"
	CANCEL = "Cancel"
	UPDATE = "Update"

	ALL = (SUBMIT, CANCEL, UPDATE)


class SourceEventStatus:
	"""`Performance Source Event.status` values (durable outbox)."""

	PENDING = "Pending"
	PROCESSING = "Processing"
	PROCESSED = "Processed"
	RETRY = "Retry"
	FAILED = "Failed"
	UNSUPPORTED = "Unsupported"

	ALL = (PENDING, PROCESSING, PROCESSED, RETRY, FAILED, UNSUPPORTED)
	REPROCESSABLE = (PENDING, RETRY, PROCESSING)


class ScopeMode:
	"""Measurement scope: one changed source document vs the whole target period."""

	INCREMENTAL = "Incremental"
	FULL = "Full"

	ALL = (INCREMENTAL, FULL)


def trigger_for_docstatus(docstatus) -> str:
	"""Map a source document docstatus to the measurement-run trigger."""
	try:
		return Trigger.CANCEL if int(docstatus or 0) == 2 else Trigger.SUBMIT
	except (TypeError, ValueError):
		return Trigger.SUBMIT

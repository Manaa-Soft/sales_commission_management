# Copyright (c) 2026, LogiSoft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

ALLOWED_TRANSITIONS = {
	None: {"Pending", "Running", "Completed", "Partial", "Failed"},
	"": {"Pending", "Running", "Completed", "Partial", "Failed"},
	# No-op saves are always valid: a run may be updated without a status change.
	"Pending": {"Pending", "Running", "Completed", "Partial", "Failed"},
	# A lease-expired claim may be released back to Pending for recovery.
	"Running": {"Running", "Pending", "Completed", "Partial", "Failed"},
	"Completed": {"Completed"},
	"Partial": {"Partial"},
	"Failed": {"Failed"},
}


class PerformanceMeasurementRun(Document):
	def validate(self):
		self._validate_transition()
		self._validate_outcome()

	def before_save(self):
		# Runs are system records; prevent arbitrary field mutation after terminal state except no-op saves.
		if self.is_new():
			return
		before = self.get_doc_before_save()
		if not before:
			return
		if before.status in {"Completed", "Partial", "Failed"} and self.status != before.status:
			frappe.throw(_("Terminal measurement runs cannot change execution status."))
		# Allow only status/outcome/count/runtime/error/targets updates through controlled code paths.
		immutable = ("idempotency_key", "trigger", "source_doctype", "source_name", "source_docstatus", "source_modified", "company", "cutoff")
		for field in immutable:
			if (before.get(field) or None) != (self.get(field) or None):
				frappe.throw(_("Measurement run field {0} is immutable after creation.").format(field))

	def _validate_transition(self):
		before = self.get_doc_before_save()
		old = before.status if before else None
		allowed = ALLOWED_TRANSITIONS.get(old, {self.status})
		if self.status not in allowed:
			frappe.throw(_("Invalid measurement run status transition: {0} -> {1}.").format(old or "New", self.status))

	def _validate_outcome(self):
		if self.status in {"Completed", "Partial"}:
			if self.measurement_outcome not in {"Complete", "Incomplete", "Unsupported"}:
				frappe.throw(_("Completed measurement runs must record a measurement outcome."))
		elif self.measurement_outcome:
			# Running/Failed/Pending should not claim final measurement outcome.
			frappe.throw(_("Measurement outcome can only be set for completed runs."))

# Copyright (c) 2026, LogiSoft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class PerformanceTargetProgressEvent(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("Performance Target Progress Event records are immutable."))
		self._validate_identity()
		self._validate_references()
		self._validate_amount_semantics()

	def before_save(self):
		if not self.is_new():
			frappe.throw(_("Performance Target Progress Event records are immutable."))

	def on_trash(self):
		frappe.throw(_("Performance Target Progress Event records cannot be deleted."))

	def _validate_identity(self):
		if not (self.event_key or "").strip():
			frappe.throw(_("Event Key is required."))
		if not (self.logical_key or "").strip():
			frappe.throw(_("Logical Key is required."))
		if not (self.company or "").strip():
			frappe.throw(_("Company is required."))
		if not (self.performance_target or "").strip():
			frappe.throw(_("Performance Target is required."))
		if not (self.plan_version or "").strip():
			frappe.throw(_("Plan Version is required."))
		if not (self.config_hash or "").strip():
			frappe.throw(_("Target Configuration Hash is required."))
		if not (self.source_doctype or "").strip() or not (self.source_document or "").strip():
			frappe.throw(_("Source reference is required."))
		if not (self.metric or "").strip():
			frappe.throw(_("Metric is required."))
		if not (self.measurement_basis or "").strip():
			frappe.throw(_("Measurement Basis is required."))
		if self.event_type not in {"Credit", "Reversal", "Adjustment"}:
			frappe.throw(_("Event Type must be Credit, Reversal, or Adjustment."))

	def _validate_references(self):
		if self.reverses_event:
			if self.event_type != "Reversal":
				frappe.throw(_("Only Reversal events may reference reverses_event."))
			if self.reverses_event == self.name or self.reverses_event == self.event_key:
				frappe.throw(_("An event cannot reverse itself."))
			original = frappe.db.get_value(
				"Performance Target Progress Event",
				self.reverses_event,
				["name", "event_type", "performance_target", "logical_key", "credited_amount", "credited_quantity", "metric_amount"],
				as_dict=True,
			)
			if not original:
				frappe.throw(_("Reversed event {0} does not exist.").format(self.reverses_event))
			if original.event_type == "Reversal":
				frappe.throw(_("A Reversal event cannot be reversed by another reversal."))
			if original.performance_target != self.performance_target:
				frappe.throw(_("Reversal must reference an event for the same Performance Target."))
			if original.logical_key != self.logical_key:
				frappe.throw(_("Reversal must reference an event with the same logical key."))
		elif self.event_type == "Reversal":
			frappe.throw(_("Reversal events must reference reverses_event."))
		# Cumulative reversal cap (with row-level locking for concurrency):
		# the sum of all reversal amounts/quantities against one original credit
		# may not exceed the original contribution.
		if self.reverses_event and self.event_type == "Reversal":
			# Lock the original row to serialize concurrent reversal inserts.
			frappe.db.sql(
				"SELECT name FROM `tabPerformance Target Progress Event` WHERE name = %s FOR UPDATE",
				(self.reverses_event,),
			)
			original_amount = abs(flt(original.get("credited_amount") or original.get("metric_amount") or 0))
			original_quantity = abs(flt(original.get("credited_quantity") or 0))
			# Use a locking current read so the cumulative calculation observes
			# reversals committed by a transaction that held the original-event
			# lock before us (avoids stale snapshot under REPEATABLE READ).
			existing_reversals = frappe.db.sql(
				"SELECT credited_amount, credited_quantity "
				"FROM `tabPerformance Target Progress Event` "
				"WHERE reverses_event = %s AND event_type = 'Reversal' "
				"AND name != %s FOR UPDATE",
				(self.reverses_event, self.name or self.event_key or ""),
				as_dict=True,
			)
			cumulative_amount = sum(abs(flt(r.get("credited_amount") or 0)) for r in existing_reversals)
			cumulative_quantity = sum(abs(flt(r.get("credited_quantity") or 0)) for r in existing_reversals)
			this_amount = abs(flt(self.credited_amount or self.metric_amount or 0))
			this_quantity = abs(flt(self.credited_quantity or 0))
			if original_amount > 0 and cumulative_amount + this_amount > original_amount + 1e-9:
				frappe.throw(
					_("Cumulative reversal amount {0} exceeds original credit {1}.").format(
						cumulative_amount + this_amount, original_amount
					)
				)
			if original_quantity > 0 and cumulative_quantity + this_quantity > original_quantity + 1e-9:
				frappe.throw(
					_("Cumulative reversal quantity {0} exceeds original credit {1}.").format(
						cumulative_quantity + this_quantity, original_quantity
					)
				)

		if self.supersedes_event:
			if self.supersedes_event == self.name or self.supersedes_event == self.event_key:
				frappe.throw(_("An event cannot supersede itself."))
			prior = frappe.db.get_value(
				"Performance Target Progress Event",
				self.supersedes_event,
				["name", "performance_target", "logical_key"],
				as_dict=True,
			)
			if not prior:
				frappe.throw(_("Superseded event {0} does not exist.").format(self.supersedes_event))
			if prior.performance_target != self.performance_target:
				frappe.throw(_("Superseded event must belong to the same Performance Target."))
			if prior.logical_key != self.logical_key:
				frappe.throw(_("Superseded event must have the same logical key."))

		if self.event_type == "Adjustment" and not (self.reason_code or "").strip():
			frappe.throw(_("Adjustment events require a reason code."))

	def _validate_amount_semantics(self):
		status = self.calculation_status or "Incomplete"
		if status == "Complete":
			if self.metric == "Quantity":
				if self.credited_quantity is None and self.metric_amount is None:
					frappe.throw(_("Complete quantity events require a credited quantity or metric amount."))
			else:
				if self.credited_amount is None and self.metric_amount is None:
					frappe.throw(_("Complete monetary events require a credited amount or metric amount."))

		if self.event_type == "Reversal":
			if self.metric == "Quantity":
				value = self.credited_quantity if self.credited_quantity is not None else self.metric_amount
			else:
				value = self.credited_amount if self.credited_amount is not None else self.metric_amount
			if self.measurement_basis == "Company P&L":
				# A reversal carries the exact inverse of the original contribution.
				# Permit a positive reversal only when the original was negative.
				if self.reverses_event and value is not None:
					original = frappe.db.get_value(
						"Performance Target Progress Event",
						self.reverses_event,
						"credited_amount" if self.metric != "Quantity" else "credited_quantity",
					)
					if original is None:
						original = frappe.db.get_value(
							"Performance Target Progress Event",
							self.reverses_event,
							"metric_amount",
						)
					if original is not None:
						if flt(original) == 0:
							if flt(value) != 0:
								frappe.throw(_("A zero contribution cannot be reversed by a non-zero amount."))
						elif (flt(value) > 0) == (flt(original) > 0):
							frappe.throw(_("Reversal must carry the inverse sign of the original contribution."))
			else:
				if value is not None and flt(value) > 0:
					frappe.throw(_("Reversal events must not carry a positive credited value."))
		elif self.event_type == "Credit":
			if self.measurement_basis == "Company P&L":
				# Company P&L may legitimately be negative.
				pass
			else:
				if self.metric == "Quantity":
					value = self.credited_quantity if self.credited_quantity is not None else self.metric_amount
				else:
					value = self.credited_amount if self.credited_amount is not None else self.metric_amount
				if value is not None and flt(value) < 0:
					frappe.throw(_("Credit events must not carry a negative credited value."))

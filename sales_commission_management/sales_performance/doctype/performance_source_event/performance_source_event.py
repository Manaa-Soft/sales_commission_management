# Copyright (c) 2026, LogiSoft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document

from sales_commission_management.sales_performance.performance_constants import (
	SourceEventStatus,
	SourceEventType,
)


class PerformanceSourceEvent(Document):
	def validate(self):
		if self.event_type not in SourceEventType.ALL:
			frappe.throw(_("Event Type must be Submit, Cancel or Update."))
		if self.status not in SourceEventStatus.ALL:
			frappe.throw(_("Status must be one of: {0}.").format(", ".join(SourceEventStatus.ALL)))
		self._validate_immutable_identity()

	def _validate_immutable_identity(self):
		if self.is_new():
			return
		before = self.get_doc_before_save()
		if not before:
			return
		for field in ("event_key", "source_doctype", "source_name", "source_docstatus", "event_type", "source_modified", "source_hash", "company"):
			if (before.get(field) or None) != (self.get(field) or None):
				frappe.throw(_("Source event field {0} is immutable after creation.").format(field))

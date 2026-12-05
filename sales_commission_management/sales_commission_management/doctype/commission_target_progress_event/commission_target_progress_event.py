# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CommissionTargetProgressEvent(Document):
    def validate(self):
        if not self.is_new():
            frappe.throw(_("Commission Target Progress Event records are immutable."))
        self._validate_payload()

    def before_save(self):
        if not self.is_new():
            frappe.throw(_("Commission Target Progress Event records are immutable."))

    def on_trash(self):
        frappe.throw(_("Commission Target Progress Event records cannot be deleted."))

    def _validate_payload(self):
        if not (self.event_key or "").strip():
            frappe.throw(_("Event Key is required."))
        if not (self.source_event_key or "").strip():
            frappe.throw(_("Source Event Key is required."))
        if not (self.company or "").strip():
            frappe.throw(_("Company is required."))
        if not (self.commission_plan or "").strip():
            frappe.throw(_("Commission Plan is required."))
        if not (self.commission_target_row_id or "").strip():
            frappe.throw(_("Commission Target Row ID is required."))
        # Fail closed: incomplete monetary/quantity events must not carry guessed numeric credit.
        if (self.calculation_status or "Complete") == "Incomplete":
            return
        if (self.target_metric or "") == "Quantity":
            if self.credited_quantity is None:
                frappe.throw(_("Credited Quantity is required for complete quantity events."))
        elif self.credited_amount is None:
            frappe.throw(_("Credited Amount is required for complete monetary events."))

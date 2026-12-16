# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class CommissionCollectionAllocationEvent(Document):
    def validate(self):
        if not self.is_new():
            frappe.throw(_("Commission Collection Allocation Event records are immutable."))
        self._validate_payload()

    def before_save(self):
        if not self.is_new():
            frappe.throw(_("Commission Collection Allocation Event records are immutable."))

    def on_trash(self):
        frappe.throw(_("Commission Collection Allocation Event records cannot be deleted."))

    def _validate_payload(self):
        if not (self.event_key or "").strip():
            frappe.throw(_("Event Key is required."))
        if not (self.allocation_operation_id or "").strip():
            frappe.throw(_("Allocation Operation ID is required."))
        if not (self.company or "").strip():
            frappe.throw(_("Company is required."))
        if not (self.reference_name or "").strip():
            frappe.throw(_("Reference Document is required."))
        if not (self.payment_entry or "").strip():
            frappe.throw(_("Payment Entry is required."))
        if self.collection_ratio_delta is None:
            frappe.throw(_("Collection Ratio Delta is required."))

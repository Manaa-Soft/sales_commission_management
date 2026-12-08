# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


# Re-export repair helpers onto the doctype class for convenience.
try:
    from sales_commission_management.sales_commission_management.target_progress import (
        repair_invoice_target_progress_events as _repair_fn,
    )
except Exception:
    _repair_fn = None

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


def _repair_progress_event_method(self, *args, **kwargs):
    kwargs.setdefault("source_doctype", getattr(self, "source_doctype", None))
    kwargs.setdefault("source_document", getattr(self, "source_document", None))
    kwargs.setdefault("source_row", getattr(self, "source_row", None))
    kwargs.setdefault("event_name", self.name)
    if _repair_fn is not None:
        return _repair_fn(*args, **kwargs)
    from sales_commission_management.sales_commission_management.target_progress import (
        repair_invoice_target_progress_events,
    )
    return repair_invoice_target_progress_events(*args, **kwargs)


CommissionTargetProgressEvent.repair = _repair_progress_event_method
CommissionTargetProgressEvent.repair_progress_event = _repair_progress_event_method
CommissionTargetProgressEvent.repair_target_progress_event = _repair_progress_event_method

"""Sales Credit Event: the immutable sales credit ledger row.

A credit event is evidence, not a payable document. It is never cancelled and
never edited after submission: a source invoice cancellation posts a linked
reversal event instead, so history keeps both the original credit and its
correction.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from sales_commission_management.sales_commission_management.sales_credit import (
    EVENT_TYPE_CREDIT,
    EVENT_TYPE_REVERSAL,
    build_credit_event_key,
)


class SalesCreditEvent(Document):
    def validate(self):
        if not self.event_key:
            frappe.throw(_("Sales Credit Event requires an event identity."))
        expected = build_credit_event_key(self)
        if self.event_key != expected:
            frappe.throw(_("Sales Credit Event identity does not match its payload."))
        if self.event_type not in (EVENT_TYPE_CREDIT, EVENT_TYPE_REVERSAL):
            frappe.throw(
                _("Sales Credit Event type {0} is invalid.").format(self.event_type)
            )
        if self.event_type == EVENT_TYPE_REVERSAL and not self.reverses_event:
            frappe.throw(_("A reversal event must name the event it reverses."))
        if self.event_type == EVENT_TYPE_CREDIT and self.reverses_event:
            frappe.throw(_("A credit event cannot reverse another event."))

    def on_cancel(self):
        frappe.throw(
            _(
                "A Sales Credit Event is never cancelled; post a linked "
                "reversal event instead."
            )
        )

    def on_update_after_submit(self):
        frappe.throw(_("A Sales Credit Event is immutable after submission."))

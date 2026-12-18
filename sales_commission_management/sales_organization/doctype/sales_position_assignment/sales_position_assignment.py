import frappe
from frappe import _
from frappe.model.document import Document

from sales_commission_management.sales_commission_management.effective_dating import (
    find_overlapping,
    normalize_window,
)


class SalesPositionAssignment(Document):
    def validate(self):
        normalize_window(
            self.valid_from, self.valid_to, "Sales Position Assignment", self.name
        )
        self.validate_no_overlap()

    def validate_no_overlap(self):
        """A seat has one holder at a time: date windows never overlap."""
        if not self.position:
            return
        overlapping = find_overlapping(
            "Sales Position Assignment",
            {"position": self.position},
            self.valid_from,
            self.valid_to,
            exclude_name=self.name,
        )
        if overlapping:
            frappe.throw(
                _(
                    "Sales Position Assignment {0} ({1} to {2}) overlaps existing "
                    "assignment {3} for position {4}. Close the previous assignment "
                    "before assigning the seat again."
                ).format(
                    self.name or _("new"),
                    self.valid_from,
                    self.valid_to or _("open-ended"),
                    overlapping[0],
                    self.position,
                )
            )

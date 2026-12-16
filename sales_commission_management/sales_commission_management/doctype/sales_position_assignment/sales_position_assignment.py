import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


class SalesPositionAssignment(Document):
    def validate(self):
        self.validate_window()
        self.validate_no_overlap()

    def validate_window(self):
        if not self.valid_from:
            frappe.throw(_("Valid From is required."))
        if self.valid_to and getdate(self.valid_to) < getdate(self.valid_from):
            frappe.throw(
                _(
                    "Sales Position Assignment {0}: Valid To ({1}) cannot be "
                    "before Valid From ({2})."
                ).format(self.name, self.valid_to, self.valid_from)
            )

    def validate_no_overlap(self):
        """A seat has one holder at a time: date windows never overlap."""
        if not (self.position and self.valid_from):
            return
        start = getdate(self.valid_from)
        end = getdate(self.valid_to) if self.valid_to else getdate("9999-12-31")
        overlapping = frappe.get_all(
            "Sales Position Assignment",
            filters={
                "position": self.position,
                "name": ["!=", self.name or ""],
                "valid_from": ["<=", end],
            },
            or_filters=[
                ["valid_to", ">=", start],
                ["valid_to", "is", "not set"],
            ],
            pluck="name",
            limit=1,
        )
        if overlapping:
            frappe.throw(
                _(
                    "Sales Position Assignment {0} ({1} to {2}) overlaps existing "
                    "assignment {3} for position {4}. Close the previous assignment "
                    "before assigning the seat again."
                ).format(
                    self.name or _("new"),
                    start,
                    self.valid_to or _("open-ended"),
                    overlapping[0],
                    self.position,
                )
            )

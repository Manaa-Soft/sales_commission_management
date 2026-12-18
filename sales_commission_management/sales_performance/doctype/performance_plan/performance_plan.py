import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


class PerformancePlan(Document):
    def validate(self):
        if self.valid_from and self.valid_to:
            if getdate(self.valid_to) < getdate(self.valid_from):
                frappe.throw(_("Valid To cannot be before Valid From."))
        if self.current_version and not frappe.db.exists(
            "Performance Plan Version", self.current_version
        ):
            frappe.throw(
                _("Current Approved Version {0} does not exist.").format(
                    self.current_version
                )
            )

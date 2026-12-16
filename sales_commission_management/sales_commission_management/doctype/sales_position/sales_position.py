import frappe
from frappe import _
from frappe.model.document import Document


class SalesPosition(Document):
    def validate(self):
        self.position_name = (self.position_name or "").strip()
        if not self.position_name:
            frappe.throw(_("Position Name is required."))

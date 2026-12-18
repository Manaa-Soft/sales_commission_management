import frappe
from frappe import _
from frappe.model.document import Document


class SalesOrganizationUnit(Document):
    def validate(self):
        self.unit_name = (self.unit_name or "").strip()
        if not self.unit_name:
            frappe.throw(_("Unit Name is required."))

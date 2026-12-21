"""Performance Owner Type: the registry of owner types a target may use.

The key is the identity: it is hashed by approved versions and can never
change. The display label is cosmetic and may change without affecting a
historical configuration.
"""

import frappe
from frappe import _
from frappe.model.document import Document


class PerformanceOwnerType(Document):
    def validate(self):
        if self.is_new():
            if not self.label:
                self.label = self.owner_type_key
            return
        before = self.get_doc_before_save()
        if before and before.owner_type_key != self.owner_type_key:
            frappe.throw(
                _("The registry key is immutable; create a new key for a new meaning.")
            )

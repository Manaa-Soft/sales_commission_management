import frappe
from frappe import _
from frappe.model.document import Document

from sales_commission_management.sales_commission_management.effective_dating import (
    find_overlapping,
    normalize_window,
)


class SalesTerritoryAlignment(Document):
    def validate(self):
        self._validate_owner()
        normalize_window(
            self.valid_from, self.valid_to, "Sales Territory Alignment", self.name
        )
        self._validate_no_duplicate_scope()

    def _validate_owner(self):
        if bool(self.position) == bool(self.organization_unit):
            frappe.throw(
                _(
                    "Set exactly one of Sales Position or Sales Organization Unit "
                    "on alignment {0}."
                ).format(self.name or _("new"))
            )

    def _validate_no_duplicate_scope(self):
        if not (self.territory and self.valid_from):
            return
        self.channel = (self.channel or "").strip() or None
        match = {
            "position": self.position or ["is", "not set"],
            "organization_unit": self.organization_unit or ["is", "not set"],
            "territory": self.territory,
            "item_group": self.item_group or ["is", "not set"],
            "customer_group": self.customer_group or ["is", "not set"],
            "channel": self.channel or ["is", "not set"],
        }
        conflict = find_overlapping(
            "Sales Territory Alignment",
            match,
            self.valid_from,
            self.valid_to,
            exclude_name=self.name,
        )
        if conflict:
            frappe.throw(
                _(
                    "Alignment {0} ({1} to {2}) duplicates the scope of existing "
                    "alignment {3}. Narrow it with an item group, customer group "
                    "or channel, or close the previous window."
                ).format(
                    self.name or _("new"),
                    self.valid_from,
                    self.valid_to or _("open-ended"),
                    conflict[0],
                )
            )

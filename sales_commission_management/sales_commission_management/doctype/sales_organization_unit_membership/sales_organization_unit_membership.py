import frappe
from frappe import _
from frappe.model.document import Document

from sales_commission_management.sales_commission_management.effective_dating import (
    find_overlapping,
    normalize_window,
)


class SalesOrganizationUnitMembership(Document):
    def validate(self):
        normalize_window(
            self.valid_from,
            self.valid_to,
            "Sales Organization Unit Membership",
            self.name,
        )
        self._validate_no_overlap()
        self._validate_company()
        if self.is_leader:
            self._validate_single_leader()

    def _validate_company(self):
        if not (self.organization_unit and self.position):
            return
        unit_company = frappe.db.get_value(
            "Sales Organization Unit", self.organization_unit, "company"
        )
        position_company = frappe.db.get_value(
            "Sales Position", self.position, "company"
        )
        if unit_company and position_company and unit_company != position_company:
            frappe.throw(
                _(
                    "Membership {0}: Sales Position {1} belongs to {2} but unit {3} "
                    "belongs to {4}. Organization links never cross companies."
                ).format(
                    self.name or _("new"),
                    self.position,
                    position_company,
                    self.organization_unit,
                    unit_company,
                )
            )

    def _validate_no_overlap(self):
        if not (self.organization_unit and self.position):
            return
        conflict = find_overlapping(
            "Sales Organization Unit Membership",
            {"organization_unit": self.organization_unit, "position": self.position},
            self.valid_from,
            self.valid_to,
            exclude_name=self.name,
        )
        if conflict:
            frappe.throw(
                _(
                    "Membership {0} ({1} to {2}) overlaps existing membership {3} "
                    "for position {4} in unit {5}."
                ).format(
                    self.name or _("new"),
                    self.valid_from,
                    self.valid_to or _("open-ended"),
                    conflict[0],
                    self.position,
                    self.organization_unit,
                )
            )

    def _validate_single_leader(self):
        if not self.organization_unit:
            return
        conflict = find_overlapping(
            "Sales Organization Unit Membership",
            {"organization_unit": self.organization_unit, "is_leader": 1},
            self.valid_from,
            self.valid_to,
            exclude_name=self.name,
        )
        if conflict:
            frappe.throw(
                _(
                    "Unit {0} already has leader membership {1} effective in this "
                    "period. End it before assigning a new leader."
                ).format(self.organization_unit, conflict[0])
            )

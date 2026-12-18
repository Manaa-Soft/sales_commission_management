"""Performance Target: first-class target owned by a performance plan version."""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sales_commission_management.sales_commission_management.performance_engine import (
    MEASUREMENT_BASES,
)

MONETARY_METRICS = ("Net Sales", "Gross Profit", "Net Profit", "Collected Net Sales")


class PerformanceTarget(Document):
    def validate(self):
        self.validate_plan_version()
        self.validate_measurement()
        self.validate_period()

    def validate_plan_version(self):
        version = frappe.db.get_value(
            "Performance Plan Version",
            self.plan_version,
            ["plan", "docstatus"],
            as_dict=True,
        )
        if not version:
            frappe.throw(_("Plan Version {0} does not exist.").format(self.plan_version))
        if version.get("plan") != self.performance_plan:
            frappe.throw(
                _("Plan Version {0} does not belong to plan {1}.").format(
                    self.plan_version, self.performance_plan
                )
            )
        if version.get("docstatus") != 1:
            frappe.throw(
                _(
                    "Plan Version {0} is not approved; a target requires an "
                    "approved version."
                ).format(self.plan_version)
            )

    def validate_measurement(self):
        # The basis contract is owned by the performance engine. The owner
        # type is deliberately not validated against a hard-coded list: the
        # approved types come from the plan version policy.
        if self.measurement_basis not in MEASUREMENT_BASES:
            frappe.throw(
                _("Measurement Basis {0} is not supported.").format(
                    self.measurement_basis
                )
            )
        if not self.target_value or self.target_value <= 0:
            frappe.throw(_("Target Value must be greater than zero."))
        if self.metric == "Quantity":
            if not self.uom:
                frappe.throw(_("A Quantity target requires a UOM."))
        elif self.metric in MONETARY_METRICS and not self.currency:
            frappe.throw(_("A monetary target requires a Currency."))

    def validate_period(self):
        if self.period_from and self.period_to:
            if getdate(self.period_to) < getdate(self.period_from):
                frappe.throw(_("Period To cannot be before Period From."))

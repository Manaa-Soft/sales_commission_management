"""Performance Target: first-class target owned by a performance plan version."""

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sales_commission_management.sales_performance import performance_contract as contract

MONETARY_METRICS = contract.MONETARY_METRICS

# Target fields that carry a scope dimension.
_TARGET_SCOPE_FIELDS = ("region", "item_group", "item_code", "customer_group", "channel")


class PerformanceTarget(Document):
    def validate(self):
        self.validate_plan_version()
        self.validate_measurement()
        self.validate_period()

    def validate_plan_version(self):
        version = frappe.db.get_value(
            "Performance Plan Version",
            self.plan_version,
            [
                "plan",
                "docstatus",
                "effective_from",
                "effective_to",
                "metrics_policy",
                "owner_types",
                "scope_policy",
            ],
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
        self.validate_version_authorization(version)

    def validate_version_authorization(self, version):
        """The approved version is the policy contract this target must obey."""
        errors = []
        allowed_metrics = {
            row.get("metric")
            for row in _policy_list(version.get("metrics_policy"))
            if isinstance(row, dict) and row.get("metric")
        }
        if self.metric not in allowed_metrics:
            errors.append(
                _(
                    "Plan Version {0} does not authorize metric {1}; authorized: {2}."
                ).format(
                    self.plan_version,
                    self.metric or "-",
                    ", ".join(sorted(allowed_metrics)) or _("none"),
                )
            )
        owner_types = _policy_list(version.get("owner_types"))
        if self.owner_type not in owner_types:
            errors.append(
                _(
                    "Plan Version {0} does not authorize owner type {1}; authorized: {2}."
                ).format(
                    self.plan_version,
                    self.owner_type or "-",
                    ", ".join(owner_types) or _("none"),
                )
            )
        dimensions = _policy_dict(version.get("scope_policy")).get("dimensions")
        if dimensions is not None:
            for fieldname in _TARGET_SCOPE_FIELDS:
                if self.get(fieldname) and fieldname not in dimensions:
                    errors.append(
                        _(
                            "Plan Version {0} does not authorize scope dimension {1}."
                        ).format(self.plan_version, fieldname)
                    )
        effective_from = version.get("effective_from")
        effective_to = version.get("effective_to")
        if self.period_from and effective_from:
            if getdate(self.period_from) < getdate(effective_from):
                errors.append(
                    _("Period From {0} is before Plan Version {1} starts ({2}).").format(
                        self.period_from, self.plan_version, effective_from
                    )
                )
        if self.period_to and effective_to:
            if getdate(self.period_to) > getdate(effective_to):
                errors.append(
                    _("Period To {0} is after Plan Version {1} ends ({2}).").format(
                        self.period_to, self.plan_version, effective_to
                    )
                )
        if errors:
            frappe.throw("<br>".join(errors))

    def validate_measurement(self):
        if self.metric == contract.QUANTITY_METRIC:
            # Currency is meaningless for a Quantity target and can arrive from
            # the site's global default, so it is cleared rather than stored.
            self.currency = None
        errors = contract.measurement_contract_errors(
            self.metric,
            self.measurement_basis,
            currency=self.currency,
            uom=self.uom,
            owner_type=self.owner_type,
        )
        if not self.target_value or self.target_value <= 0:
            errors.append("Target Value must be greater than zero.")
        if errors:
            frappe.throw("<br>".join(_(error) for error in errors))

    def validate_period(self):
        if self.period_from and self.period_to:
            if getdate(self.period_to) < getdate(self.period_from):
                frappe.throw(_("Period To cannot be before Period From."))


def _policy_json(raw, default):
    if raw in (None, ""):
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _policy_list(raw):
    value = _policy_json(raw, [])
    return value if isinstance(value, list) else []


def _policy_dict(raw):
    value = _policy_json(raw, {})
    return value if isinstance(value, dict) else {}

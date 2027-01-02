"""Performance Target: first-class target owned by a performance plan version.

A target is a governed definition: it is validated against its approved
Performance Plan Version, and approval (submit) freezes it. An approved target
is never edited, cancelled or deleted - a successor target replaces it for a
future effective period.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now

from sales_commission_management.sales_performance import performance_contract as contract
from sales_commission_management.sales_performance.doctype.performance_plan_version.performance_plan_version import (
    version_contract,
)

MONETARY_METRICS = contract.MONETARY_METRICS

# Target fields that carry a scope dimension.
_TARGET_SCOPE_FIELDS = ("region", "item_group", "item_code", "customer_group", "customer", "channel")

# Fields that define the target. Approval freezes them; changing any of them
# requires a successor target.
_SEMANTIC_FIELDS = (
    "performance_plan",
    "plan_version",
    "company",
    "owner_type",
    "target_owner",
    "metric",
    "measurement_basis",
    "target_value",
    "currency",
    "uom",
    "period_from",
    "period_to",
    "region",
    "item_group",
    "item_code",
    "customer_group",
    "customer",
    "channel",
    "target_credit_method",
    "is_rollup",
    "effective_from",
    "effective_to",
    "supersedes",
    "legacy_source_type",
    "legacy_source_id",
)


class PerformanceTarget(Document):
    def validate(self):
        self.validate_plan_version()
        self.validate_measurement()
        self.validate_period()
        self.validate_effective_window()
        self.validate_supersedes()

    def before_submit(self):
        # Approval is the boundary: every rule is re-proven on the exact
        # definition that is about to be frozen.
        self.validate()
        self.validate_no_approved_overlap()
        self.config_hash = self._compute_config_hash()
        self.approved_by = frappe.session.user
        self.approved_on = now()
        self.status = "Approved"

    def on_submit(self):
        """Enqueue initial measurement so approved targets measure existing facts."""
        if not frappe.db.table_exists("Performance Target"):
            return
        frappe.enqueue(
            "sales_commission_management.sales_performance.performance_refresh.refresh_for_target",
            queue="long",
            enqueue_after_commit=True,
            target_name=self.name,
        )

    def before_update_after_submit(self):
        before = self.get_doc_before_save()
        if before is None:
            return
        changed = [
            field
            for field in _SEMANTIC_FIELDS
            if (self.get(field) or None) != (before.get(field) or None)
        ]
        if changed:
            frappe.throw(
                _(
                    "An approved Performance Target is immutable; changed: {0}. "
                    "Create a successor target instead."
                ).format(", ".join(changed))
            )

    def on_cancel(self):
        frappe.throw(
            _(
                "An approved Performance Target cannot be cancelled; "
                "create a successor target instead."
            )
        )

    def on_trash(self):
        if self.docstatus == 1:
            frappe.throw(_("An approved Performance Target cannot be deleted."))

    def validate_plan_version(self):
        version_name = self.plan_version
        if not version_name or not frappe.db.exists("Performance Plan Version", version_name):
            frappe.throw(_("Plan Version {0} does not exist.").format(version_name))
        # Load full doc so V2 structured rows (child tables) are available.
        version = frappe.get_doc("Performance Plan Version", version_name)
        if version.plan != self.performance_plan:
            frappe.throw(
                _("Plan Version {0} does not belong to plan {1}.").format(
                    self.plan_version, self.performance_plan
                )
            )
        if version.docstatus != 1:
            frappe.throw(
                _(
                    "Plan Version {0} is not approved; a target requires an "
                    "approved version."
                ).format(self.plan_version)
            )
        self.validate_version_authorization(version)

    def validate_version_authorization(self, version):
        """The approved version is the policy contract this target must obey.

        Works for V1 (legacy JSON) and V2 (structured) versions via the
        normalized version contract.
        """
        contract_data = version_contract(version)
        errors = []

        metric_rows = [
            row for row in (contract_data.get("metrics") or [])
            if isinstance(row, dict) and row.get("metric") and row.get("enabled", 1)
        ]
        allowed_metrics = {row.get("metric") for row in metric_rows}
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
        else:
            # V2 metric policies pin the measurement basis (B3). V1 rows may have no basis.
            matching = [row for row in metric_rows if row.get("metric") == self.metric]
            pinned_bases = {row.get("basis") for row in matching if row.get("basis")}
            if pinned_bases and self.measurement_basis not in pinned_bases:
                errors.append(
                    _(
                        "Plan Version {0} metric {1} requires measurement basis {2} (got {3})."
                    ).format(
                        self.plan_version,
                        self.metric,
                        ", ".join(sorted(pinned_bases)),
                        self.measurement_basis or "-",
                    )
                )

        owner_types = contract_data.get("owner_types") or []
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

        dimensions = contract_data.get("scope_dimensions")
        # None/[] means no scope restriction in V1; in V2 an explicit empty list
        # also means no dimension restriction was selected (dimensions are optional).
        if dimensions:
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
        errors = contract.measurement_contract_errors(
            self.metric,
            self.measurement_basis,
            currency=self.currency,
            uom=self.uom,
            owner_type=self.owner_type,
        )
        if self.measurement_basis == "Company P&L":
            if self.owner_type != "Company":
                errors.append("Company P&L requires a Company owner.")
            if self.target_owner and self.target_owner != self.company:
                errors.append("Company P&L target owner must equal the target company.")
            for field in ("region", "item_group", "item_code", "customer", "customer_group", "channel"):
                if self.get(field):
                    errors.append("Company P&L does not support {0} scope in v1.".format(field))
        if not self.target_value or self.target_value <= 0:
            errors.append("Target Value must be greater than zero.")
        if errors:
            frappe.throw("<br>".join(_(error) for error in errors))

    def validate_period(self):
        if self.period_from and self.period_to:
            if getdate(self.period_to) < getdate(self.period_from):
                frappe.throw(_("Period To cannot be before Period From."))

    def validate_effective_window(self):
        if self.effective_from and self.effective_to:
            if getdate(self.effective_to) < getdate(self.effective_from):
                frappe.throw(_("Effective To cannot be before Effective From."))

    def validate_supersedes(self):
        if not self.supersedes:
            return
        if self.supersedes == self.name:
            frappe.throw(_("A target cannot supersede itself."))
        superseded = frappe.db.get_value(
            "Performance Target",
            self.supersedes,
            ["docstatus", "effective_from", "performance_plan"],
            as_dict=True,
        )
        if not superseded:
            frappe.throw(
                _("Superseded target {0} does not exist.").format(self.supersedes)
            )
        if superseded.get("docstatus") != 1:
            frappe.throw(
                _("Superseded target {0} is not approved.").format(self.supersedes)
            )
        if superseded.get("performance_plan") != self.performance_plan:
            frappe.throw(_("A successor must belong to the same Performance Plan."))
        if not self.effective_from:
            frappe.throw(_("A successor target requires an Effective From date."))
        if superseded.get("effective_from"):
            if getdate(self.effective_from) < getdate(superseded.effective_from):
                frappe.throw(
                    _("A successor cannot start before the target it supersedes.")
                )

    def validate_no_approved_overlap(self):
        """One approved definition per plan, owner, metric, basis and scope/period."""
        if not (self.period_from and self.period_to):
            return
        others = frappe.get_all(
            "Performance Target",
            filters={
                "name": ["!=", self.name or ""],
                "docstatus": 1,
                "performance_plan": self.performance_plan,
                "owner_type": self.owner_type or "",
                "target_owner": self.target_owner or "",
                "metric": self.metric or "",
                "measurement_basis": self.measurement_basis or "",
            },
            fields=[
                "name",
                "period_from",
                "period_to",
                "effective_from",
                "effective_to",
                "region",
                "item_group",
                "item_code",
                "customer_group",
                "customer",
                "channel",
            ],
        )
        for other in others or []:
            if not _windows_overlap(
                self.period_from, self.period_to, other.period_from, other.period_to
            ):
                continue
            if not _windows_overlap(
                self.effective_from,
                self.effective_to,
                other.effective_from,
                other.effective_to,
            ):
                continue
            if any(
                (self.get(field) or "") != (other.get(field) or "")
                for field in _TARGET_SCOPE_FIELDS
            ):
                continue
            frappe.throw(
                _(
                    "Another approved target for the same plan, owner, metric, "
                    "basis and scope overlaps period {0} to {1}."
                ).format(self.period_from, self.period_to)
            )

    def _compute_config_hash(self):
        payload = {field: self.get(field) for field in _SEMANTIC_FIELDS}
        canonical = json.dumps(
            payload, sort_keys=True, default=str, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _windows_overlap(start_a, end_a, start_b, end_b):
    """Inclusive window overlap; a missing start or end is open-ended."""
    start_a = getdate(start_a) if start_a else None
    end_a = getdate(end_a) if end_a else None
    start_b = getdate(start_b) if start_b else None
    end_b = getdate(end_b) if end_b else None
    if end_b and start_a and start_a > end_b:
        return False
    if end_a and start_b and start_b > end_a:
        return False
    return True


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

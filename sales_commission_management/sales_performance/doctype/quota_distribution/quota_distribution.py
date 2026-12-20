"""Quota Distribution: auditable allocation of a parent target to child targets.

The allocation rules live in the performance engine. This controller only
persists them: it resolves each child's snapshot, reuses the engine validation
(compatibility, 100% for complete groups, largest-remainder values) and freezes
the approved result. A roll-up target is never a distribution child, and the
100% rule applies only to a complete allocation group.

Known limitations (Stage 5 acceptance defects, recorded 2026-12-19, not closed):

- A partial allocation can exceed 100% when some children are unallocated.
- A caller-supplied version number bypasses automatic assignment, and
  concurrent numbering is not serialized.
- Superseding marks every previous submitted version superseded without
  respecting their effective windows.
- Approved distributions depend on live, mutable target definitions rather
  than fully frozen calculation inputs.

An incomplete distribution can no longer be submitted: approval requires a
complete allocation group totalling 100% (ADR-0008 decision 2).
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, now

from sales_commission_management.sales_commission_management.performance_engine import (
    even_distribution,
    resolve_distribution_values,
    validate_distribution_method,
    validate_quota_distribution,
    validate_quota_distribution_for_approval,
)


def _target_snapshot(name):
    target = frappe.get_doc("Performance Target", name)
    return {
        "name": target.name,
        "plan": target.performance_plan,
        "metric": target.metric,
        "uom": target.uom,
        "currency": target.currency,
        "period_from": target.period_from,
        "period_to": target.period_to,
        "is_rollup": bool(target.is_rollup),
        "target_value": target.target_value,
        "scope": {
            "region": target.region,
            "item_group": target.item_group,
            "item_code": target.item_code,
            "customer_group": target.customer_group,
            "channel": target.channel,
        },
    }


class QuotaDistribution(Document):
    def validate(self):
        self.validate_window()
        self.validate_version_number()
        self.apply_method()
        self.validate_distribution()

    def before_submit(self):
        if not self.items:
            frappe.throw(_("A quota distribution needs at least one child target."))
        self.validate_distribution(for_approval=True)
        self.prepared_by = self.prepared_by or frappe.session.user
        self.approved_by = frappe.session.user
        self.approved_on = now()
        self.status = "Approved"

    def on_submit(self):
        previous = frappe.get_all(
            "Quota Distribution",
            filters={
                "parent_target": self.parent_target,
                "docstatus": 1,
                "name": ["!=", self.name],
            },
            pluck="name",
        )
        for name in previous:
            frappe.db.set_value("Quota Distribution", name, "status", "Superseded")

    def on_update_after_submit(self):
        frappe.throw(
            _("An approved Quota Distribution is immutable. Create a new version.")
        )

    def on_cancel(self):
        frappe.throw(
            _("An approved Quota Distribution is never cancelled. Create a new version.")
        )

    def validate_window(self):
        if self.effective_from and self.effective_to:
            if getdate(self.effective_to) < getdate(self.effective_from):
                frappe.throw(_("Effective To cannot be before Effective From."))

    def validate_version_number(self):
        if self.version_no:
            return
        highest = frappe.db.sql(
            "select max(version_no) from `tabQuota Distribution` "
            "where parent_target = %s and docstatus < 2",
            (self.parent_target,),
        )[0][0]
        self.version_no = int(highest or 0) + 1

    def apply_method(self):
        validate_distribution_method(self.method)
        if self.method != "Even" or not self.items:
            return
        if any(row.distribution_pct not in (None, 0) for row in self.items):
            return
        shares = even_distribution(100.0, len(self.items), precision=2)
        for row, share in zip(self.items, shares):
            row.distribution_pct = share

    def validate_distribution(self, for_approval=False):
        parent = _target_snapshot(self.parent_target)
        children = []
        seen = set()
        for row in self.items:
            if not row.child_target:
                frappe.throw(_("A distribution row is missing its child target."))
            if row.child_target == self.parent_target:
                frappe.throw(_("A target cannot distribute to itself."))
            if row.child_target in seen:
                frappe.throw(
                    _("Target {0} appears more than once.").format(row.child_target)
                )
            seen.add(row.child_target)
            child = _target_snapshot(row.child_target)
            if child["plan"] != parent["plan"]:
                frappe.throw(
                    _("Child target {0} belongs to another performance plan.").format(
                        row.child_target
                    )
                )
            if child["is_rollup"]:
                frappe.throw(
                    _("Roll-up target {0} is never a quota distribution child.").format(
                        row.child_target
                    )
                )
            row.is_rollup = child["is_rollup"]
            children.append(
                dict(child, child=child["name"], distribution_pct=row.distribution_pct)
            )
        if not children:
            self.total_distribution_pct = 0
            return
        if for_approval:
            validate_quota_distribution_for_approval(parent, children, precision=2)
        else:
            validate_quota_distribution(parent, children, precision=2)
        self.total_distribution_pct = sum(
            flt(child["distribution_pct"] or 0) for child in children
        )
        values = resolve_distribution_values(parent, children, precision=2)
        by_child = {row["child"]: row["resulting_value"] for row in values}
        for row in self.items:
            row.resulting_value = by_child.get(row.child_target)

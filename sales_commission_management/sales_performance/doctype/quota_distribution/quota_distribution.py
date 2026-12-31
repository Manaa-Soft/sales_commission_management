"""Quota Distribution: auditable allocation of a parent target to child targets.

The allocation rules live in the performance engine. This controller only
persists them: it resolves each child's snapshot, reuses the engine validation
(compatibility, 100% for complete groups, largest-remainder values) and freezes
the approved result. A roll-up target is never a distribution child, and the
100% rule applies only to a complete allocation group.

Known limitations closed by P1-R3 (2026-12-30):
- Partial allocations are capped at 100% even while some children are unallocated.
- Version numbers are always assigned server-side (caller-supplied values ignored);
  parent target rows are locked while allocating a version number.
- Superseding respects effective windows: only overlapping submitted versions
  are superseded.
- Approved distributions persist an immutable approval-time snapshot of parent
  and child calculation inputs.
- Maker-checker: prepared_by is set at creation; the preparer cannot approve
  their own distribution.
- Only "Even" and "Manual" methods are supported; Historical and Weighted are
  rejected until their algorithms are implemented.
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

SUPPORTED_METHODS = ("Manual", "Even")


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
        # prepared_by is immutable after creation (maker-checker enforcement).
        if self.is_new():
            if not self.prepared_by:
                self.prepared_by = frappe.session.user
        else:
            # Preserve the original preparer; reject caller attempts to change it.
            original = frappe.db.get_value("Quota Distribution", self.name, "prepared_by")
            if original and self.prepared_by != original:
                frappe.throw(_("prepared_by cannot be changed after creation."))
            self.prepared_by = original or self.prepared_by or frappe.session.user
        self.validate_window()
        self.validate_version_number()
        self.apply_method()
        self.validate_distribution()
        self.validate_cumulative_ceiling()

    def before_submit(self):
        if not self.items:
            frappe.throw(_("A quota distribution needs at least one child target."))
        # Maker-checker: preparer cannot approve their own distribution.
        if self.prepared_by and self.prepared_by == frappe.session.user:
            frappe.throw(_("The preparer cannot approve their own quota distribution."))
        self.validate_distribution(for_approval=True)
        self.approved_by = frappe.session.user
        self.approved_on = now()
        self.status = "Approved"
        # Persist immutable approval-time snapshot.
        self.approval_snapshot = self._approval_snapshot()

    def on_submit(self):
        # Supersede only submitted versions whose effective window overlaps.
        previous = frappe.get_all(
            "Quota Distribution",
            filters={
                "parent_target": self.parent_target,
                "docstatus": 1,
                "name": ["!=", self.name],
            },
            fields=["name", "effective_from", "effective_to"],
        )
        for row in previous:
            if _windows_overlap(
                self.effective_from, self.effective_to,
                row.get("effective_from"), row.get("effective_to"),
            ):
                frappe.db.set_value("Quota Distribution", row["name"], "status", "Superseded")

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
        # Already assigned (e.g. on submit re-validation): keep it.
        if self.version_no and not self.is_new():
            return
        # Always assign server-side; ignore caller-supplied values.
        # Lock the parent target to serialize concurrent numbering.
        if self.parent_target:
            frappe.db.sql(
                "SELECT name FROM `tabPerformance Target` WHERE name = %s FOR UPDATE",
                (self.parent_target,),
            )
        highest = frappe.db.sql(
            "select max(version_no) from `tabQuota Distribution` "
            "where parent_target = %s and docstatus < 2",
            (self.parent_target,),
        )[0][0]
        self.version_no = int(highest or 0) + 1

    def apply_method(self):
        validate_distribution_method(self.method)
        if self.method not in SUPPORTED_METHODS:
            frappe.throw(
                _("Distribution method {0} is not yet supported; use Manual or Even.").format(self.method)
            )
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

    def validate_cumulative_ceiling(self):
        # Even for incomplete groups, allocated percentages must not exceed 100%.
        total = sum(flt(row.distribution_pct or 0) for row in (self.items or []))
        if total > 100.0 + 1e-9:
            frappe.throw(
                _("Total distribution {0}% exceeds 100%.").format(flt(total, 2))
            )

    def _approval_snapshot(self):
        import json
        parent = _target_snapshot(self.parent_target)
        children = []
        for row in self.items or []:
            children.append(
                {
                    "child_target": row.child_target,
                    "distribution_pct": row.distribution_pct,
                    "resulting_value": row.resulting_value,
                }
            )
        return json.dumps(
            {"parent": parent, "children": children, "method": self.method,
             "effective_from": str(self.effective_from or ""),
             "effective_to": str(self.effective_to or "")},
            sort_keys=True, default=str,
        )


def _windows_overlap(a_from, a_to, b_from, b_to):
    from datetime import date
    a_start = getdate(a_from) if a_from else date.min
    a_end = getdate(a_to) if a_to else date.max
    b_start = getdate(b_from) if b_from else date.min
    b_end = getdate(b_to) if b_to else date.max
    if a_start is None:
        a_start = date.min
    if a_end is None:
        a_end = date.max
    if b_start is None:
        b_start = date.min
    if b_end is None:
        b_end = date.max
    return a_start <= b_end and b_start <= a_end
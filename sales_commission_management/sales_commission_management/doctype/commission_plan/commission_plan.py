import frappe
from frappe import _
from frappe.model.document import Document


from sales_commission_management.sales_commission_management.doctype.commission_rule.commission_rule import (
    synchronise_plan_rule_basis_fields,
)
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _validate_plan_target_consistency,
)
from sales_commission_management.sales_commission_management.plan_versioning import (
    freeze_commission_plan_version,
)


_ALLOWED_CONTRIBUTOR_SOURCES = (
    "Sales Invoice Sales Team",
    "Plan Contributors",
    "No Internal Contributors",
)


def _validate_contributor_configuration(plan):
    """Validate how a Commission Plan resolves its transaction beneficiaries."""
    source = (plan.get("contributor_source") or "").strip()
    if not source:
        frappe.throw(_("Contributor Source is required."))
    if source not in _ALLOWED_CONTRIBUTOR_SOURCES:
        frappe.throw(_("Invalid Contributor Source: {0}.").format(source))

    if source != "Plan Contributors":
        return

    contributors = plan.get("contributors") or []
    if not contributors:
        frappe.throw(
            _("At least one Contributor is required when Contributor Source is Plan Contributors.")
        )

    for index, row in enumerate(contributors, start=1):
        contributor_type = (row.get("contributor_type") or "Sales Person").strip()
        sales_person = row.get("sales_person")
        sales_partner = row.get("sales_partner")

        if contributor_type == "Sales Person":
            if not sales_person:
                frappe.throw(
                    _("Contributor row {0}: Sales Person is required.").format(index)
                )
            if sales_partner:
                frappe.throw(
                    _("Contributor row {0}: select either a Sales Person or a Sales Partner, not both.").format(index)
                )
        elif contributor_type == "Sales Partner":
            if not sales_partner:
                frappe.throw(
                    _("Contributor row {0}: Sales Partner is required.").format(index)
                )
            if sales_person:
                frappe.throw(
                    _("Contributor row {0}: select either a Sales Person or a Sales Partner, not both.").format(index)
                )
        else:
            frappe.throw(
                _("Contributor row {0}: invalid Contributor Type {1}.").format(index, contributor_type)
            )


class CommissionPlan(Document):
    def validate(self):
        _validate_contributor_configuration(self)
        self._validate_commission_currency()
        # Frappe runs validate() on the parent document only; child table rows'
        # custom validate() methods are not invoked during the normal parent
        # save lifecycle. Synchronise the Commission Rule basis fields here so
        # `basis` (authoritative) and `calculation_basis` can never disagree.
        synchronise_plan_rule_basis_fields(self)
        self._validate_no_removed_targets_with_progress_events()
        self._validate_target_rows()
        # Enforce a single plan-wide target configuration (metric, period, UOM).
        _validate_plan_target_consistency(self)

    def _validate_commission_currency(self):
        policy = (self.get("commission_currency_policy") or "Company Currency").strip()
        if policy == "Fixed Currency" and not self.get("commission_currency"):
            frappe.throw(
                _("Commission Currency is required when the policy is Fixed Currency.")
            )

    def on_update(self):
        # P0 Step 4: freeze an immutable Commission Plan Version whenever the
        # calculation config changed (idempotent when the hash is unchanged),
        # so generation never silently depends on the live editable plan.
        freeze_commission_plan_version(self)

    def on_trash(self):
        self._validate_no_progress_events_for_plan_targets()

    def _validate_no_progress_events_for_plan_targets(self):
        """Fail closed: do not delete plans with progress-event history."""
        target_names = [(row.name or "").strip() for row in (self.get("targets") or []) if (row.name or "").strip()]
        try:
            has = False
            if self.name:
                has = frappe.db.exists("Commission Target Progress Event", {"commission_plan": self.name})
            if not has and target_names:
                has = frappe.db.exists("Commission Target Progress Event", {"commission_target_row_id": ["in", target_names]})
        except Exception:
            frappe.throw(_("Cannot verify target progress event history for plan {0}; deletion is blocked.").format(self.name or ""))
        if has:
            frappe.throw(_("Cannot delete Commission Plan {0} because Commission Target Progress Events already exist.").format(self.name or ""))

    def _validate_no_removed_targets_with_progress_events(self):
        """Block deletion of historical target rows that already have progress events.

        Stage 2.5: event rows reference commission_target_row_id; removing the row
        would orphan KPI history from normal target-performance queries.
        Fail closed when event history cannot be verified.
        """
        old_doc = self.get_doc_before_save()
        if not old_doc:
            return
        old_names = {
            (row.name or "").strip()
            for row in (old_doc.get("targets") or [])
            if (row.name or "").strip()
        }
        new_names = {
            (row.name or "").strip()
            for row in (self.get("targets") or [])
            if (row.name or "").strip()
        }
        removed = old_names - new_names
        if not removed:
            return
        # Best-effort serialization with progress writers that lock the plan row.
        try:
            frappe.db.sql("select name from `tabCommission Plan` where name=%s for update", (self.name,))
        except Exception:
            # Keep the history check fail-closed below; lock shape may not be
            # available on every backend/diagnostic path.
            pass
        for target_row_id in sorted(removed):
            try:
                has_events = frappe.db.exists(
                    "Commission Target Progress Event",
                    {
                        "commission_target_row_id": target_row_id,
                        "commission_plan": self.name,
                    },
                )
            except Exception:
                frappe.throw(
                    _(
                        "Cannot verify target progress event history for removed target row {0}; removal is blocked."
                    ).format(target_row_id)
                )
            if has_events:
                frappe.throw(
                    _(
                        "Cannot remove target row {0} because Commission Target Progress Events already exist. Keep historical target rows and add a new row for new configuration."
                    ).format(target_row_id)
                )

    def _validate_target_rows(self):
        """Validate embedded Commission Target child rows.

        Reuses CommissionTarget.validate() so beneficiary, metric/unit, and
        target-level rules cannot be bypassed by saving the parent plan.
        """
        targets = self.get("targets") or []
        for target in targets:
            target._plan_targets = targets
        for idx, target in enumerate(targets, start=1):
            try:
                target.validate()
            except frappe.ValidationError as e:
                msg = e.args[0] if getattr(e, "args", None) else str(e)
                frappe.throw(_("Target row {0}: {1}").format(idx, msg))

    def _validate_contributor_source(self):
        # Backward-compatible alias; consolidated into _validate_contributor_configuration.
        _validate_contributor_configuration(self)


@frappe.whitelist()
def contributor_source_migration_audit():
    """Produce an audit report of Commission Plans whose contributor_source
    may have been auto-filled by the schema default (F-11).

    Read-only: never modifies the database. Returns a list of rows:
    Commission Plan | Existing contributors | Current source | Suggested action
    """
    if frappe.session.user == "Guest":
        frappe.throw(_("Authentication required."), frappe.PermissionError)
    if not (
        frappe.has_permission("Commission Plan", "read")
        or "System Manager" in frappe.get_roles(frappe.session.user)
        or "Commission Manager" in frappe.get_roles(frappe.session.user)
    ):
        frappe.throw(_("Not permitted to audit Commission Plans."), frappe.PermissionError)
    rows = []
    for pname in frappe.get_all("Commission Plan", pluck="name"):
        current = frappe.db.get_value("Commission Plan", pname, "contributor_source")
        has_contribs = bool(
            frappe.db.exists(
                "Commission Contributor", {"parent": pname, "parenttype": "Commission Plan"}
            )
        )
        if current == "Sales Invoice Sales Team" and has_contribs:
            rows.append(
                {
                    "commission_plan": pname,
                    "existing_contributors": "Yes",
                    "current_source": current,
                    "suggested_action": "Review",
                }
            )
        elif current == "Plan Contributors":
            rows.append(
                {
                    "commission_plan": pname,
                    "existing_contributors": "Yes" if has_contribs else "No",
                    "current_source": current,
                    "suggested_action": "Keep",
                }
            )
        else:
            rows.append(
                {
                    "commission_plan": pname,
                    "existing_contributors": "Yes" if has_contribs else "No",
                    "current_source": current,
                    "suggested_action": "Keep",
                }
            )
    return rows
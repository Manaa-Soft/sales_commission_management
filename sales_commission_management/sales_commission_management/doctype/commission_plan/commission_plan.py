import frappe
from frappe import _
from frappe.model.document import Document


from sales_commission_management.sales_commission_management.doctype.commission_rule.commission_rule import (
    synchronise_plan_rule_basis_fields,
)
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _validate_plan_target_consistency,
)


class CommissionPlan(Document):
    def validate(self):
        # Frappe runs validate() on the parent document only; child table rows'
        # custom validate() methods are not invoked during the normal parent
        # save lifecycle. Synchronise the Commission Rule basis fields here so
        # `basis` (authoritative) and `calculation_basis` can never disagree.
        synchronise_plan_rule_basis_fields(self)
        self._validate_target_rows()
        # Enforce a single plan-wide target configuration (metric, period, UOM).
        _validate_plan_target_consistency(self)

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


@frappe.whitelist()
def contributor_source_migration_audit():
    """Produce an audit report of Commission Plans whose contributor_source
    may have been auto-filled by the schema default (F-11).

    Read-only: never modifies the database. Returns a list of rows:
    Commission Plan | Existing contributors | Current source | Suggested action
    """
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
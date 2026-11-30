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
        # Enforce a single plan-wide target configuration (metric, period, UOM).
        _validate_plan_target_consistency(self)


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
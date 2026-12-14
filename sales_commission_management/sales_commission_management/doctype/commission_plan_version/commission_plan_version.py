import frappe
from frappe import _
from frappe.model.document import Document


_PROTECTED_FIELDS = (
    "commission_plan",
    "version_no",
    "effective_from",
    "effective_to",
    "config_hash",
    "config_snapshot",
    "calc_version",
    "schema_version",
)


class CommissionPlanVersion(Document):
    """Immutable frozen snapshot of a Commission Plan configuration.

    Once submitted, protected fields cannot be edited and the record cannot
    be deleted; historical attribution must stay reproducible.
    """

    def validate(self):
        if not self.commission_plan:
            frappe.throw(_("Commission Plan is required for a plan version."))
        if self.docstatus == 1 and self.name and frappe.db.exists(
            "Commission Plan Version", self.name
        ):
            saved = frappe.db.get_value(
                "Commission Plan Version",
                self.name,
                list(_PROTECTED_FIELDS),
                as_dict=True,
            )
            if saved:
                for fieldname in _PROTECTED_FIELDS:
                    if str(self.get(fieldname) or "") != str(saved.get(fieldname) or ""):
                        frappe.throw(
                            _(
                                "Commission Plan Version {0} is immutable; "
                                "field {1} cannot be changed after submission."
                            ).format(self.name, fieldname)
                        )

    def before_cancel(self):
        # A submitted version is a permanent historical agreement: invoice
        # attribution snapshots reference it. Corrections are new versions.
        frappe.throw(
            _(
                "Commission Plan Version {0} cannot be cancelled. "
                "Create a new version instead."
            ).format(self.name or "")
        )

    def on_trash(self):
        # Submitted AND cancelled records are permanent; only drafts may be
        # deleted.
        if self.docstatus in (1, 2):
            frappe.throw(
                _(
                    "Commission Plan Version {0} cannot be deleted "
                    "(docstatus {1}). Historical commissions depend on it."
                ).format(self.name or "", self.docstatus)
            )

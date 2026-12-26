"""Performance Achievement: a rebuildable result projection.

Not a source ledger. It is reproducible from the target version, the measured
amounts and the as-of cutoff. The unrounded attainment is kept for decisions
and the rounded value only for display. The evidence hash binds every input,
so it changes exactly when the source evidence changes and a rebuild with the
same evidence is idempotent.
"""

import hashlib
import json
import math

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_datetime, now

EVIDENCE_FIELDS = (
    "performance_target",
    "target_version",
    "metric",
    "measurement_basis",
    "target_amount",
    "achieved_amount",
    "achieved_quantity",
    "currency",
    "uom",
    "as_of_cutoff",
    "period_from",
    "period_to",
    "measurement_status",
    "measurement_diagnostic",
    "config_hash",
    "coverage_status",
    "coverage_run",
    "event_set_hash",
    "knowledge_cutoff",
)

# Changing one of these changes what the projection claims, so an approved
# projection may not change them.
MEASURED_FIELDS = (
    "achieved_amount",
    "achieved_quantity",
    "as_of_cutoff",
    "attainment_raw_pct",
    "attainment_pct",
    "measurement_evidence_hash",
    "status",
    "measurement_status",
    "measurement_diagnostic",
)

# Only the measurement service may write calculated fields on drafts.
ENGINE_FIELDS = (
    "performance_target",
    "target_version",
    "company",
    "owner_type",
    "target_owner",
    "metric",
    "measurement_basis",
    "period_from",
    "period_to",
    "target_amount",
    "achieved_amount",
    "achieved_quantity",
    "currency",
    "uom",
    "attainment_raw_pct",
    "attainment_pct",
    "status",
    "measurement_status",
    "measurement_diagnostic",
    "event_count",
    "complete_event_count",
    "unresolved_event_count",
    "last_measurement_run",
    "supersedes_achievement",
    "revision_no",
    "as_of_cutoff",
    "measurement_evidence_hash",
    "rebuild_id",
    "last_rebuilt_on",
)

# Stored Float columns read back 0.0 where an in-memory doc may hold None.
NUMERIC_FIELDS = (
    "achieved_amount",
    "achieved_quantity",
    "attainment_raw_pct",
    "attainment_pct",
)

# Datetime fields read back as datetime objects where memory holds strings.
DATETIME_FIELDS = ("as_of_cutoff",)

TOLERANCE = 0.005


NUMERIC_EVIDENCE_FIELDS = (
    "target_amount",
    "achieved_amount",
    "achieved_quantity",
)

DIAGNOSTIC_STATUSES = ("No Evidence", "Complete", "Incomplete")


def _canonical_diagnostic(value):
    """Canonical structured diagnostic for hashing (never formatted text)."""
    if value in (None, ""):
        return {"measurement_status": "No Evidence", "diagnostics": []}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {"measurement_status": "No Evidence", "diagnostics": [{"reason_code": "legacy_note", "message": value}]}
    if not isinstance(value, dict):
        return {"measurement_status": "No Evidence", "diagnostics": []}
    status = value.get("measurement_status") or "No Evidence"
    diagnostics = value.get("diagnostics") or []
    if not isinstance(diagnostics, list):
        diagnostics = []
    norm = []
    for item in diagnostics:
        if not isinstance(item, dict):
            continue
        norm.append({
            "reason_code": item.get("reason_code") or "",
            "source_doctype": item.get("source_doctype") or "",
            "source_document": item.get("source_document") or "",
            "source_row": item.get("source_row") or "",
            "resolution_status": item.get("resolution_status") or "",
        })
    norm.sort(key=lambda x: (x["reason_code"], x["source_doctype"], x["source_document"], x["source_row"], x["resolution_status"]))
    return {"measurement_status": status, "diagnostics": norm}


def compute_measurement_evidence_hash(source):
    payload = {}
    # Legacy compatibility: old achievements had no diagnostic fields; keep their
    # hash stable when those fields are still unset.
    legacy_diag = (
        (source.get("measurement_status") if hasattr(source, "get") else getattr(source, "measurement_status", None)) in (None, "")
        and (source.get("measurement_diagnostic") if hasattr(source, "get") else getattr(source, "measurement_diagnostic", None)) in (None, "", "{}", '{"diagnostics":[],"measurement_status":"No Evidence"}')
    )
    for field in EVIDENCE_FIELDS:
        if legacy_diag and field in ("measurement_status", "measurement_diagnostic"):
            continue
        value = (
            source.get(field)
            if hasattr(source, "get")
            else getattr(source, field, None)
        )
        if field == "as_of_cutoff":
            value = str(value or "")
        elif field == "measurement_diagnostic":
            value = _canonical_diagnostic(value)
        elif field == "measurement_status":
            value = value or "No Evidence"
        elif field in NUMERIC_EVIDENCE_FIELDS or isinstance(value, float):
            # An int in memory and its stored Float must hash the same, or a
            # reload alone would look like new evidence.
            value = round(float(value or 0), 9)
        payload[field] = value
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PerformanceAchievement(Document):
    def validate(self):
        self.validate_engine_write_access()
        self.validate_target_version()
        self.compute_attainment()
        self.normalize_measurement_status()
        self.compute_evidence()
        self.validate_one_projection_per_target()
        self.validate_approval_change()
        self.validate_approved_immutability()

    def _field_changed(self, field):
        before = self.get_doc_before_save()
        if not before:
            return self.get(field) not in (None, "", 0, 0.0)
        before_value = before.get(field)
        current = self.get(field)
        if field in NUMERIC_FIELDS:
            return abs(flt(before_value) - flt(current)) > 1e-9
        if field in DATETIME_FIELDS:
            return get_datetime(before_value) != get_datetime(current)
        return (before_value or None) != (current or None)

    def validate_engine_write_access(self):
        """Only the measurement service may create/update calculated achievement fields."""
        if getattr(self.flags, "from_measurement_rebuild", False):
            return
        if getattr(self.flags, "approval_action", False):
            changed = [f for f in ENGINE_FIELDS if self._field_changed(f)]
            if changed:
                frappe.throw(
                    _(
                        "Review action cannot change calculated achievement fields ({0})."
                    ).format(", ".join(changed))
                )
            return
        if self.is_new():
            frappe.throw(_("Performance Achievement is system-generated and cannot be created manually."))
        changed = [f for f in ENGINE_FIELDS if self._field_changed(f)]
        if changed:
            frappe.throw(
                _(
                    "Performance Achievement calculated fields are system-generated ({0})."
                ).format(", ".join(changed))
            )

    def validate_approval_change(self):
        """Approval Status only changes through the review action."""
        if self.is_new():
            return
        before = self.get_doc_before_save()
        if not before:
            return
        if (before.get("approval_status") or "Draft") == (
            self.get("approval_status") or "Draft"
        ):
            return
        if not (
            getattr(self.flags, "approval_action", False)
            or getattr(self.flags, "approval_reset", False)
        ):
            frappe.throw(
                _(
                    "Approval Status changes only through the review action "
                    "(a direct edit is not an approval)."
                )
            )

    def validate_target_version(self):
        if not self.performance_target:
            return
        # Fetch_from normally fills these; resolve explicitly so a programmatic
        # build is never silently unmeasured.
        if not self.target_version:
            self.target_version = frappe.db.get_value(
                "Performance Target", self.performance_target, "plan_version"
            )
        if not self.target_amount:
            self.target_amount = frappe.db.get_value(
                "Performance Target", self.performance_target, "target_value"
            )
        if not self.target_version:
            return
        if frappe.db.get_value(
            "Performance Plan Version", self.target_version, "docstatus"
        ) != 1:
            frappe.throw(
                _("Target version {0} is not approved.").format(self.target_version)
            )

    def compute_attainment(self):
        target = flt(self.target_amount)
        amount = flt(self.achieved_amount)
        quantity = flt(self.achieved_quantity)
        if not math.isfinite(amount) or not math.isfinite(quantity):
            frappe.throw(_("Achieved amounts must be finite numbers."))
        metric = (self.get("metric") or "").strip()
        achieved = quantity if metric == "Quantity" else amount
        if target <= 0:
            # No denominator: never fabricate attainment.
            self.attainment_raw_pct = None
            self.attainment_pct = None
            self.status = "Not Started"
            self.measurement_status = "Incomplete"
            return
        raw = achieved / target * 100.0
        self.attainment_raw_pct = raw
        self.attainment_pct = flt(raw, 2)
        # Achievement status is outcome-only. Measurement completeness is tracked separately.
        if achieved > target + TOLERANCE:
            self.status = "Overachieved"
        elif achieved >= target - TOLERANCE and target > 0:
            self.status = "Achieved"
        elif achieved > 0:
            self.status = "In Progress"
        else:
            self.status = "Not Started"

    def normalize_measurement_status(self):
        # Never mutate an approved achievement's evidence fields.
        if self.approval_status == "Approved":
            return
        status = self.get("measurement_status")
        diagnostic = self.get("measurement_diagnostic")
        if status not in DIAGNOSTIC_STATUSES:
            # Preserve legacy empty state for untouched drafts only when both unset.
            if not status and not diagnostic:
                # Leave unset so legacy hash stays stable until a real rebuild sets it.
                return
            status = status or "No Evidence"
        diag = _canonical_diagnostic(diagnostic)
        diag["measurement_status"] = status or "No Evidence"
        self.measurement_diagnostic = json.dumps(diag, sort_keys=True, separators=(",", ":"), default=str)
        self.measurement_status = status or "No Evidence" 

    def compute_evidence(self):
        new_hash = compute_measurement_evidence_hash(self)
        if self.is_new() or new_hash != (self.measurement_evidence_hash or ""):
            if not self.is_new() and (self.approval_status or "Draft") in ("Approved", "Reviewed"):
                # A rebuild with different evidence cannot inherit an old review/approval:
                # it was granted for another measurement. Keep review notes as history.
                self.flags.approval_reset = True
                self.approval_status = "Draft"
                self.approved_by = None
                self.approved_on = None
                self.approved_evidence_hash = None
            self.measurement_evidence_hash = new_hash
            self.rebuild_id = "RB-" + new_hash[:12]
            self.last_rebuilt_on = now()

    def validate_one_projection_per_target(self):
        # DB-level unique on active_projection_key is the real guard; this
        # is the controller-level check for a clearer error message.
        if self.active_projection_key:
            duplicate = frappe.db.exists(
                "Performance Achievement",
                {
                    "active_projection_key": self.active_projection_key,
                    "name": ["!=", self.name],
                },
            )
            if duplicate:
                frappe.throw(
                    _(
                        "An active projection for target {0} already exists: {1}."
                    ).format(self.performance_target, duplicate)
                )
        # Never allow two active (is_projection=1) projections for one target.
        if self.is_projection and self.performance_target:
            duplicate = frappe.db.exists(
                "Performance Achievement",
                {
                    "performance_target": self.performance_target,
                    "is_projection": 1,
                    "name": ["!=", self.name],
                },
            )
            if duplicate:
                frappe.throw(
                    _(
                        "An active projection for target {0} already exists: {1}."
                    ).format(self.performance_target, duplicate)
                )

    def validate_approved_immutability(self):
        if self.is_new() or self.approval_status != "Approved":
            return
        before = self.get_doc_before_save()
        if not before:
            return
        for field in MEASURED_FIELDS:
            before_value = before.get(field)
            current = self.get(field)
            if field in NUMERIC_FIELDS:
                changed = abs(flt(before_value) - flt(current)) > 1e-9
            elif field in DATETIME_FIELDS:
                changed = get_datetime(before_value) != get_datetime(current)
            else:
                changed = before_value != current
            if changed:
                frappe.throw(
                    _("An approved achievement is immutable ({0} changed).").format(
                        field
                    )
                )


APPROVAL_ROLES = ("System Manager", "Sales Performance Manager")
_APPROVAL_STATUSES = ("Draft", "Reviewed", "Approved")


@frappe.whitelist(methods=["POST"])
def review_achievement(name: str, approval_status: str, notes: str | None = None):
    """DEPRECATED: Legacy Achievement approval. Use Snapshot review/submit lifecycle.
    This method remains for backwards compatibility only and does not create
    a native Snapshot approval.
    """
    """The only path that changes an achievement's approval.

    Records who approved which evidence hash: a later rebuild with different
    evidence cannot keep that approval.
    """
    frappe.log("review_achievement is deprecated; use Snapshot review/submit lifecycle.", "warning")
    from sales_commission_management.sales_performance.performance_authorization import assert_target_access
    _target = frappe.db.get_value("Performance Achievement", name, "performance_target")
    if _target:
        assert_target_access(frappe.session.user, _target, "write")
    if not set(frappe.get_roles()) & set(APPROVAL_ROLES):
        frappe.throw(
            _("You are not permitted to review performance achievements."),
            frappe.PermissionError,
        )
    if approval_status not in _APPROVAL_STATUSES:
        frappe.throw(_("Approval Status {0} is invalid.").format(approval_status))
    doc = frappe.get_doc("Performance Achievement", name)
    doc.check_permission("write")
    doc.approval_status = approval_status
    if notes is not None:
        doc.review_notes = notes
    if approval_status == "Approved":
        if (doc.measurement_status or "No Evidence") != "Complete":
            frappe.throw(
                _("Cannot approve an achievement unless measurement status is Complete.")
            )
        if not doc.measurement_evidence_hash:
            frappe.throw(
                _("Cannot approve an achievement without measurement evidence.")
            )
        doc.approved_by = frappe.session.user
        doc.approved_on = now()
        doc.approved_evidence_hash = doc.measurement_evidence_hash
    else:
        doc.approved_by = None
        doc.approved_on = None
        doc.approved_evidence_hash = None
    doc.flags.approval_action = True
    doc.save()
    return doc.name

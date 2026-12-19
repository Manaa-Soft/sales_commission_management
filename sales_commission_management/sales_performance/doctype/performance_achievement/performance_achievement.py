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


def compute_measurement_evidence_hash(source):
    payload = {}
    for field in EVIDENCE_FIELDS:
        value = (
            source.get(field)
            if hasattr(source, "get")
            else getattr(source, field, None)
        )
        if field == "as_of_cutoff":
            value = str(value or "")
        elif isinstance(value, float):
            value = round(value, 9)
        payload[field] = value
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PerformanceAchievement(Document):
    def validate(self):
        self.validate_target_version()
        self.compute_attainment()
        self.compute_evidence()
        self.validate_unique_snapshot()
        self.validate_approved_immutability()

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
        achieved = flt(self.achieved_amount)
        quantity = flt(self.achieved_quantity)
        if not math.isfinite(achieved) or not math.isfinite(quantity):
            frappe.throw(_("Achieved amounts must be finite numbers."))
        if target <= 0:
            # No denominator: never fabricate attainment.
            self.attainment_raw_pct = None
            self.attainment_pct = None
            self.status = "Incomplete"
            return
        raw = achieved / target * 100.0
        self.attainment_raw_pct = raw
        self.attainment_pct = flt(raw, 2)
        if achieved <= 0:
            self.status = "Not Started"
        elif achieved >= target - TOLERANCE:
            self.status = "Achieved"
        else:
            self.status = "In Progress"

    def compute_evidence(self):
        new_hash = compute_measurement_evidence_hash(self)
        if self.is_new() or new_hash != (self.measurement_evidence_hash or ""):
            self.measurement_evidence_hash = new_hash
            self.rebuild_id = "RB-" + new_hash[:12]
            self.last_rebuilt_on = now()

    def validate_unique_snapshot(self):
        duplicate = frappe.db.exists(
            "Performance Achievement",
            {
                "performance_target": self.performance_target,
                "as_of_cutoff": self.as_of_cutoff,
                "name": ["!=", self.name],
            },
        )
        if duplicate:
            frappe.throw(
                _(
                    "An achievement for target {0} at {1} already exists: {2}."
                ).format(self.performance_target, self.as_of_cutoff, duplicate)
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

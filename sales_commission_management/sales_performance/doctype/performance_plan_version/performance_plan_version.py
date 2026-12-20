"""Performance Plan Version: the immutable, hashed performance configuration.

A version freezes the approved policy of its plan. Once submitted it is never
edited, cancelled or deleted: a change is a new version. Historical resolution
always uses the version effective on the asked date, never the plan's current
pointer.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now

from sales_commission_management.sales_performance import performance_contract as contract

# Fields that carry semantic meaning. Identity, audit and approval metadata
# (name, plan, version_no, supersedes, approved_by/on, docstatus) are excluded
# so identical configuration hashes identically.
SEMANTIC_FIELDS = (
    "schema_version",
    "measurement_engine_version",
    "effective_from",
    "effective_to",
    "metrics_policy",
    "owner_types",
    "scope_policy",
    "credit_factor_policy",
    "currency_normalization_policy",
    "quota_policy",
    "source_adapter_versions",
)

JSON_FIELDS = (
    "metrics_policy",
    "owner_types",
    "scope_policy",
    "quota_policy",
    "source_adapter_versions",
)

REQUIRED_JSON_FIELDS = ("metrics_policy", "owner_types", "scope_policy")


def _get(source, fieldname, default=None):
    if source is None:
        return default
    getter = getattr(source, "get", None)
    if callable(getter):
        return getter(fieldname, default)
    return getattr(source, fieldname, default)


def _canonical_json_value(value):
    """Parse-and-re-dump so whitespace and key order never change the hash."""
    if value in (None, ""):
        return ""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def compute_config_hash(source):
    """SHA-256 over the canonical semantic configuration."""
    payload = {}
    for field in SEMANTIC_FIELDS:
        value = _get(source, field)
        if field in JSON_FIELDS:
            value = _canonical_json_value(value)
        elif field in ("effective_from", "effective_to"):
            value = str(getdate(value)) if value else ""
        else:
            value = "" if value in (None, "") else value
        payload[field] = value
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_effective_performance_plan_version(plan, on_date):
    """Latest approved version effective on ``on_date``, or None.

    Fails closed when several approved versions are effective: overlap is a
    configuration error, never resolved by picking one.
    """
    rows = frappe.get_all(
        "Performance Plan Version",
        filters={"plan": plan, "docstatus": 1, "effective_from": ["<=", on_date]},
        or_filters=[
            ["effective_to", ">=", on_date],
            ["effective_to", "is", "not set"],
        ],
        fields=["name", "effective_from"],
        order_by="effective_from desc",
        limit_page_length=2,
    )
    if len(rows) > 1:
        frappe.throw(
            _(
                "Several approved Performance Plan Versions are effective on "
                "{0} for plan {1}; resolve the overlap."
            ).format(on_date, plan)
        )
    return rows[0].name if rows else None


class PerformancePlanVersion(Document):
    def validate(self):
        self.validate_window()
        self.validate_version_number()
        self.validate_policies()
        if self.docstatus == 1:
            self.validate_overlap()
        if self.docstatus == 0:
            self.config_hash = compute_config_hash(self)

    def before_submit(self):
        self.validate_overlap()
        self.config_hash = compute_config_hash(self)
        self.approved_by = frappe.session.user
        self.approved_on = now()

    def on_submit(self):
        plan = frappe.get_doc("Performance Plan", self.plan)
        plan.current_version = self.name
        plan.approval_status = "Approved"
        plan.save(ignore_permissions=True)

    def on_update_after_submit(self):
        frappe.throw(
            _(
                "An approved Performance Plan Version is immutable. Create a "
                "new version instead."
            )
        )

    def on_cancel(self):
        frappe.throw(
            _(
                "An approved Performance Plan Version is never cancelled. "
                "Create a new version instead."
            )
        )

    def on_trash(self):
        if self.docstatus == 1:
            frappe.throw(
                _("An approved Performance Plan Version cannot be deleted.")
            )

    def validate_window(self):
        if not self.effective_from:
            frappe.throw(_("Effective From is required."))
        if self.effective_to and getdate(self.effective_to) < getdate(
            self.effective_from
        ):
            frappe.throw(_("Effective To cannot be before Effective From."))

    def validate_version_number(self):
        if not self.version_no:
            highest = frappe.db.sql(
                "select max(version_no) from `tabPerformance Plan Version` "
                "where plan = %s and docstatus < 2",
                (self.plan,),
            )[0][0]
            self.version_no = int(highest or 0) + 1
        duplicate = frappe.db.exists(
            "Performance Plan Version",
            {
                "plan": self.plan,
                "version_no": self.version_no,
                "name": ["!=", self.name],
                "docstatus": ["<", 2],
            },
        )
        if duplicate:
            frappe.throw(
                _("Version number {0} already exists for plan {1}.").format(
                    self.version_no, self.plan
                )
            )

    def validate_policies(self):
        parsed = {}
        for field in JSON_FIELDS:
            value = self.get(field)
            if value in (None, ""):
                parsed[field] = None
                continue
            try:
                parsed[field] = json.loads(value)
            except ValueError:
                frappe.throw(
                    _("{0} must be valid JSON.").format(_(self.meta.get_label(field)))
                )
        for field in REQUIRED_JSON_FIELDS:
            if self.get(field) in (None, ""):
                frappe.throw(
                    _("{0} is required before a version can be approved.").format(
                        _(self.meta.get_label(field))
                    )
                )
        errors = contract.version_policy_errors(
            metrics_policy=parsed.get("metrics_policy"),
            owner_types=parsed.get("owner_types"),
            scope_policy=parsed.get("scope_policy"),
            quota_policy=parsed.get("quota_policy"),
            source_adapter_versions=parsed.get("source_adapter_versions"),
            credit_factor_policy=self.get("credit_factor_policy"),
            currency_normalization_policy=self.get("currency_normalization_policy"),
        )
        if errors:
            frappe.throw("<br>".join(_(error) for error in errors))

    def validate_overlap(self):
        others = frappe.get_all(
            "Performance Plan Version",
            filters={"plan": self.plan, "docstatus": 1, "name": ["!=", self.name]},
            fields=["name", "effective_from", "effective_to"],
        )
        for other in others:
            if _windows_overlap(
                self.effective_from,
                self.effective_to,
                other.get("effective_from"),
                other.get("effective_to"),
            ):
                frappe.throw(
                    _(
                        "This version's effective window overlaps approved "
                        "version {0}. Resolve the overlap before submitting."
                    ).format(other.get("name"))
                )


def _windows_overlap(from_a, to_a, from_b, to_b):
    """Inclusive windows; an empty end is open-ended."""
    start_a = getdate(from_a)
    start_b = getdate(from_b)
    end_a = getdate(to_a) if to_a else None
    end_b = getdate(to_b) if to_b else None
    if end_b and start_a > end_b:
        return False
    if end_a and start_b > end_a:
        return False
    return True

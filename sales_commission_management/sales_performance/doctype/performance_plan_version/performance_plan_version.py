"""Performance Plan Version: the immutable, hashed performance configuration.

A version freezes the approved policy of its plan. Once submitted it is never
edited, cancelled or deleted: a change is a new version. Historical resolution
always uses the version effective on the asked date, never the plan's current
pointer.

Schema V1 (legacy): semantic policy lives in JSON fields. The V1 hash algorithm
is frozen and must never change for an approved V1 version.
Schema V2 (structured): semantic policy lives in metric policy rows and
structured parent fields. JSON fields are not authoritative for V2.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, now

from sales_commission_management.sales_performance import performance_contract as contract

# ---- V1 (frozen) -----------------------------------------------------------
# Fields that carry semantic meaning for V1. Identity, audit and approval
# metadata are excluded so identical configuration hashes identically.
V1_SEMANTIC_FIELDS = (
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

V1_JSON_FIELDS = (
    "metrics_policy",
    "owner_types",
    "scope_policy",
    "quota_policy",
    "source_adapter_versions",
)

V1_REQUIRED_JSON_FIELDS = ("metrics_policy", "owner_types", "scope_policy")

# Backward-compat names used by older imports/tests.
SEMANTIC_FIELDS = V1_SEMANTIC_FIELDS
JSON_FIELDS = V1_JSON_FIELDS
REQUIRED_JSON_FIELDS = V1_REQUIRED_JSON_FIELDS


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


def _schema_version(source):
    raw = _get(source, "schema_version")
    try:
        return int(raw) if raw not in (None, "") else 1
    except (TypeError, ValueError):
        return 1


def is_v2(source):
    schema = _get(source, "configuration_schema")
    if schema == "V2 Structured":
        return True
    if schema == "V1 Legacy JSON":
        return False
    return _schema_version(source) >= contract.SCHEMA_V2


def _norm(value):
    return "" if value in (None, "") else str(value).strip()


def _metric_policy_rows(source):
    """Normalized metric policy rows (list of dict) from a doc or mapping."""
    rows = _get(source, "metric_policies") or []
    out = []
    for row in rows:
        getter = getattr(row, "get", None)
        if callable(getter):
            item = {
                "metric_code": _norm(getter("metric_code")),
                "metric": _norm(getter("metric")),
                "measurement_basis": _norm(getter("measurement_basis")),
                "aggregation_method": _norm(getter("aggregation_method")) or "Sum",
                "source_adapter": _norm(getter("source_adapter")),
                "inclusion_policy": _norm(getter("inclusion_policy")),
                "uom_policy": _norm(getter("uom_policy")),
                "enabled": 1 if getter("enabled") in (1, True, "1") else 0,
            }
        else:
            item = {
                "metric_code": _norm(getattr(row, "metric_code", None)),
                "metric": _norm(getattr(row, "metric", None)),
                "measurement_basis": _norm(getattr(row, "measurement_basis", None)),
                "aggregation_method": _norm(getattr(row, "aggregation_method", None)) or "Sum",
                "source_adapter": _norm(getattr(row, "source_adapter", None)),
                "inclusion_policy": _norm(getattr(row, "inclusion_policy", None)),
                "uom_policy": _norm(getattr(row, "uom_policy", None)),
                "enabled": 1 if getattr(row, "enabled", None) in (1, True, "1") else 0,
            }
        # Ignore fully empty rows.
        if any(v not in ("", 0) for k, v in item.items() if k != "enabled") or item["enabled"]:
            # keep row if it has any content (including an explicit disabled empty? no)
            if any(item.get(k) for k in ("metric_code", "metric", "measurement_basis", "source_adapter", "inclusion_policy", "uom_policy")):
                out.append(item)
            elif item.get("aggregation_method") not in ("", "Sum"):
                out.append(item)
    return out


def _link_keys(source, table_field, key_field):
    rows = _get(source, table_field) or []
    keys = []
    for row in rows:
        getter = getattr(row, "get", None)
        value = getter(key_field) if callable(getter) else getattr(row, key_field, None)
        value = _norm(value)
        if value:
            keys.append(value)
    return keys


def _v1_payload(source):
    payload = {}
    for field in V1_SEMANTIC_FIELDS:
        value = _get(source, field)
        if field in V1_JSON_FIELDS:
            value = _canonical_json_value(value)
        elif field in ("effective_from", "effective_to"):
            value = str(getdate(value)) if value else ""
        else:
            value = "" if value in (None, "") else value
        payload[field] = value
    return payload


def _v2_payload(source):
    metric_rows = _metric_policy_rows(source)
    # Canonical row ordering for deterministic hash.
    metric_rows = sorted(
        metric_rows,
        key=lambda r: (r.get("metric_code", "").lower(), r.get("metric", ""), r.get("measurement_basis", "")),
    )
    owner_types = sorted(set(_link_keys(source, "allowed_owner_types", "owner_type")))
    scope_dimensions = sorted(set(_link_keys(source, "allowed_scope_dimensions", "dimension")))
    payload = {
        "schema_version": contract.SCHEMA_V2,
        "measurement_engine_version": "" if _get(source, "measurement_engine_version") in (None, "") else _get(source, "measurement_engine_version"),
        "effective_from": str(getdate(_get(source, "effective_from"))) if _get(source, "effective_from") else "",
        "effective_to": str(getdate(_get(source, "effective_to"))) if _get(source, "effective_to") else "",
        "metric_policies": metric_rows,
        "owner_types": owner_types,
        "scope_dimensions": scope_dimensions,
        "currency_normalization": _norm(_get(source, "currency_normalization")),
        "target_credit_method": _norm(_get(source, "target_credit_method")),
        "target_credit_factor": "" if _get(source, "target_credit_factor") in (None, "") else str(_get(source, "target_credit_factor")),
        "default_distribution_method": _norm(_get(source, "default_distribution_method")),
        "require_complete_allocation": 1 if _get(source, "require_complete_allocation") in (1, True, "1") else 0,
    }
    return payload


def compute_config_hash(source):
    """SHA-256 over the canonical semantic configuration.

    V1 uses the frozen V1 payload (byte-stable for approved V1 versions).
    V2 uses the structured payload.
    """
    payload = _v2_payload(source) if is_v2(source) else _v1_payload(source)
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


def _parse_json_field(doc, fieldname, parsed):
    value = doc.get(fieldname)
    if value in (None, ""):
        parsed[fieldname] = None
        return None
    try:
        parsed[fieldname] = json.loads(value)
        return None
    except ValueError:
        return _("{0} must be valid JSON.").format(_(doc.meta.get_label(fieldname)))


def _has_legacy_json(doc):
    for field in V1_JSON_FIELDS:
        value = doc.get(field)
        if value not in (None, "", "{}", "[]"):
            return True
    for field in ("credit_factor_policy", "currency_normalization_policy"):
        if doc.get(field) not in (None, ""):
            return True
    return False


def _v1_equivalent_structured(doc):
    """Best-effort V1-equivalent view of structured V2 data for contradiction check."""
    metric_rows = _metric_policy_rows(doc)
    metrics_policy = [
        {"metric": r["metric"], "basis": r["measurement_basis"]}
        for r in metric_rows
        if r.get("metric")
    ]
    owner_types = _link_keys(doc, "allowed_owner_types", "owner_type")
    scope_dimensions = _link_keys(doc, "allowed_scope_dimensions", "dimension")
    scope_policy = {"dimensions": scope_dimensions} if scope_dimensions else {}
    quota_policy = {}
    method = _norm(doc.get("default_distribution_method")) or _norm(doc.get("target_credit_method"))
    if method:
        quota_policy["method"] = method
    if doc.get("require_complete_allocation"):
        quota_policy["require_complete_allocation"] = True
    return {
        "metrics_policy": metrics_policy,
        "owner_types": owner_types,
        "scope_policy": scope_policy,
        "quota_policy": quota_policy,
    }


def _contradictory_legacy_json_errors(doc):
    """V2 must not carry contradictory legacy JSON."""
    if not _has_legacy_json(doc):
        return []
    # If any legacy JSON field is present, it must match the structured meaning.
    # We compare canonicalized semantic equivalents where possible.
    errors = []
    equivalent = _v1_equivalent_structured(doc)

    def _norm_json(val):
        if val in (None, ""):
            return None
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except ValueError:
                return val
        return val

    # metrics_policy
    legacy_metrics = _norm_json(doc.get("metrics_policy"))
    if legacy_metrics not in (None, "", []):
        if _canonical_json_value(legacy_metrics) != _canonical_json_value(equivalent["metrics_policy"]):
            errors.append(
                "Legacy Metrics Policy JSON contradicts the structured Metric Policies rows; remove the legacy JSON or make it match."
            )
    legacy_owner = _norm_json(doc.get("owner_types"))
    if legacy_owner not in (None, "", []):
        if _canonical_json_value(legacy_owner) != _canonical_json_value(equivalent["owner_types"]):
            errors.append(
                "Legacy Owner Types JSON contradicts Allowed Owner Types; remove the legacy JSON or make it match."
            )
    legacy_scope = _norm_json(doc.get("scope_policy"))
    if legacy_scope not in (None, "", {}):
        # Compare dimensions set.
        legacy_dims = []
        if isinstance(legacy_scope, dict):
            legacy_dims = legacy_scope.get("dimensions") or []
        if sorted([str(d) for d in legacy_dims]) != sorted(equivalent["scope_policy"].get("dimensions", [])):
            errors.append(
                "Legacy Scope Policy JSON contradicts Allowed Scope Dimensions; remove the legacy JSON or make it match."
            )
    legacy_quota = _norm_json(doc.get("quota_policy"))
    if legacy_quota not in (None, "", {}):
        # Only compare keys we own.
        if isinstance(legacy_quota, dict):
            method = legacy_quota.get("method")
            struct_method = equivalent["quota_policy"].get("method")
            if method and struct_method and str(method).lower() != str(struct_method).lower():
                errors.append(
                    "Legacy Quota Policy JSON contradicts structured distribution method; remove the legacy JSON or make it match."
                )
    if doc.get("credit_factor_policy") not in (None, ""):
        try:
            legacy_factor = float(doc.get("credit_factor_policy"))
            struct_factor = doc.get("target_credit_factor")
            if struct_factor not in (None, "") and float(struct_factor) != legacy_factor:
                errors.append(
                    "Legacy Credit Factor Policy contradicts Target Credit Factor; remove the legacy value or make it match."
                )
        except (TypeError, ValueError):
            # legacy validator will report; don't double-noise badly
            pass
    if doc.get("currency_normalization_policy") not in (None, ""):
        legacy_norm = _norm(doc.get("currency_normalization_policy"))
        struct_norm = _norm(doc.get("currency_normalization"))
        if struct_norm and legacy_norm.lower() not in struct_norm.lower().replace(" ", "_").lower() and legacy_norm != struct_norm:
            # be conservative: flag obvious contradiction
            # normalize simple cases
            norm_map = {
                "company_currency": "Company Currency",
                "transaction_currency": "Transaction Currency",
                "company currency": "Company Currency",
                "transaction currency": "Transaction Currency",
            }
            legacy_mapped = norm_map.get(legacy_norm.lower(), legacy_norm)
            if legacy_mapped != struct_norm:
                errors.append(
                    "Legacy Currency Normalization Policy contradicts Currency Normalization; remove the legacy value or make it match."
                )
    return errors


def _active_registry_keys(doctype, key_field):
    if not frappe.db.table_exists(f"tab{doctype}"):
        return None  # cannot validate; let it pass
    return set(
        frappe.get_all(doctype, filters={"enabled": 1}, pluck=key_field) or []
    )


def _validate_v2(doc, require_complete=True):
    errors = []
    metric_rows = _metric_policy_rows(doc)
    owner_type_keys = _link_keys(doc, "allowed_owner_types", "owner_type")
    scope_dimension_keys = _link_keys(doc, "allowed_scope_dimensions", "dimension")

    allowed_owner_keys = _active_registry_keys("Performance Owner Type", "owner_type_key")
    allowed_scope_keys = _active_registry_keys("Performance Scope Dimension", "dimension_key")

    errors += contract.version_v2_policy_errors(
        metric_policies=metric_rows,
        owner_type_keys=owner_type_keys,
        scope_dimension_keys=scope_dimension_keys,
        currency_normalization=doc.get("currency_normalization"),
        target_credit_method=doc.get("target_credit_method"),
        target_credit_factor=doc.get("target_credit_factor"),
        default_distribution_method=doc.get("default_distribution_method"),
        allowed_owner_keys=allowed_owner_keys,
        allowed_scope_keys=allowed_scope_keys,
        require_complete=require_complete,
    )

    # Target credit method/factor coherence
    if _norm(doc.get("target_credit_method")) and doc.get("target_credit_factor") in (None, ""):
        # no factor is allowed (means use default 100 at resolution time) - not an error
        pass

    errors += _contradictory_legacy_json_errors(doc)
    return errors


def _validate_v1(doc):
    parsed = {}
    errors = []
    for field in V1_JSON_FIELDS:
        err = _parse_json_field(doc, field, parsed)
        if err:
            errors.append(err)
    for field in V1_REQUIRED_JSON_FIELDS:
        if doc.get(field) in (None, ""):
            errors.append(
                _("{0} is required before a version can be approved.").format(
                    _(doc.meta.get_label(field))
                )
            )
    if errors:
        return errors
    errors += contract.version_policy_errors(
        metrics_policy=parsed.get("metrics_policy"),
        owner_types=parsed.get("owner_types"),
        scope_policy=parsed.get("scope_policy"),
        quota_policy=parsed.get("quota_policy"),
        source_adapter_versions=parsed.get("source_adapter_versions"),
        credit_factor_policy=doc.get("credit_factor_policy"),
        currency_normalization_policy=doc.get("currency_normalization_policy"),
    )
    return errors


def version_contract(source):
    """Normalized contract consumed by Performance Target and the engine.

    Works for V1 (JSON) and V2 (structured). Returns a dict with:
      schema_version, metrics (list of dict), owner_types (list), scope_dimensions (list),
      currency_normalization, target_credit_method, target_credit_factor,
      default_distribution_method, require_complete_allocation.
    """
    if is_v2(source):
        metric_rows = _metric_policy_rows(source)
        metrics = []
        for r in metric_rows:
            metrics.append({
                "metric": r.get("metric"),
                "basis": r.get("measurement_basis"),
                "metric_code": r.get("metric_code"),
                "aggregation_method": r.get("aggregation_method") or "Sum",
                "source_adapter": r.get("source_adapter"),
                "inclusion_policy": r.get("inclusion_policy"),
                "uom_policy": r.get("uom_policy"),
                "enabled": r.get("enabled", 1),
            })
        return {
            "schema_version": contract.SCHEMA_V2,
            "metrics": metrics,
            "owner_types": _link_keys(source, "allowed_owner_types", "owner_type"),
            "scope_dimensions": _link_keys(source, "allowed_scope_dimensions", "dimension"),
            "currency_normalization": _norm(_get(source, "currency_normalization")),
            "target_credit_method": _norm(_get(source, "target_credit_method")),
            "target_credit_factor": _get(source, "target_credit_factor"),
            "default_distribution_method": _norm(_get(source, "default_distribution_method")),
            "require_complete_allocation": 1 if _get(source, "require_complete_allocation") in (1, True, "1") else 0,
            "warnings": contract.metric_policy_warnings(metric_rows),
        }

    # V1
    def _j(val, default):
        if val in (None, ""):
            return default
        if isinstance(val, str):
            try:
                return json.loads(val)
            except ValueError:
                return default
        return val

    metrics_raw = _j(_get(source, "metrics_policy"), []) or []
    metrics = []
    for row in metrics_raw:
        if isinstance(row, dict):
            metrics.append({
                "metric": row.get("metric"),
                "basis": row.get("basis"),
                "metric_code": row.get("metric_code") or row.get("metric"),
                "aggregation_method": row.get("aggregation_method") or "Sum",
                "source_adapter": row.get("source_adapter") or "",
                "inclusion_policy": row.get("inclusion_policy") or "",
                "uom_policy": row.get("uom_policy") or "",
                "enabled": 1,
            })
    owner_types = _j(_get(source, "owner_types"), []) or []
    scope_policy = _j(_get(source, "scope_policy"), {}) or {}
    scope_dimensions = scope_policy.get("dimensions") if isinstance(scope_policy, dict) else None
    if scope_dimensions is None:
        scope_dimensions = []
    quota_policy = _j(_get(source, "quota_policy"), {}) or {}
    return {
        "schema_version": contract.SCHEMA_V1,
        "metrics": metrics,
        "owner_types": owner_types if isinstance(owner_types, list) else [],
        "scope_dimensions": scope_dimensions if isinstance(scope_dimensions, list) else [],
        "currency_normalization": _norm(_get(source, "currency_normalization_policy")),
        "target_credit_method": (quota_policy.get("method") if isinstance(quota_policy, dict) else None) or "",
        "target_credit_factor": _get(source, "credit_factor_policy"),
        "default_distribution_method": (quota_policy.get("method") if isinstance(quota_policy, dict) else None) or "",
        "require_complete_allocation": bool((quota_policy or {}).get("require_complete_allocation")) if isinstance(quota_policy, dict) else False,
        "warnings": [],
    }


def _sync_schema_fields(doc):
    """Keep configuration_schema and schema_version consistent."""
    if is_v2(doc):
        doc.configuration_schema = "V2 Structured"
        doc.schema_version = contract.SCHEMA_V2
    else:
        # If it has structured content but schema not set, treat as V2.
        has_structured = bool(_metric_policy_rows(doc) or _link_keys(doc, "allowed_owner_types", "owner_type") or _link_keys(doc, "allowed_scope_dimensions", "dimension"))
        if has_structured and doc.get("configuration_schema") != "V1 Legacy JSON":
            doc.configuration_schema = "V2 Structured"
            doc.schema_version = contract.SCHEMA_V2
        else:
            doc.configuration_schema = "V1 Legacy JSON"
            if not doc.schema_version:
                doc.schema_version = contract.SCHEMA_V1


class PerformancePlanVersion(Document):
    def validate(self):
        _sync_schema_fields(self)
        self.validate_window()
        self.validate_version_number()
        self.validate_policies(require_complete=False)
        if self.docstatus == 1:
            self.validate_overlap()
        if self.docstatus == 0:
            self.config_hash = compute_config_hash(self)

    def before_submit(self):
        _sync_schema_fields(self)
        # V2 is the authoring surface for new submissions once structured data exists.
        # A V1 draft that has no structured data remains V1.
        self.validate_window()
        self.validate_version_number()
        self.validate_policies(require_complete=True)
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

    def validate_policies(self, require_complete=None):
        if require_complete is None:
            # Draft saves may be incomplete; submission must be complete.
            require_complete = self.docstatus == 1
        if is_v2(self):
            errors = _validate_v2(self, require_complete=require_complete)
        else:
            errors = _validate_v1(self)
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

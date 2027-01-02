"""Shared measurement and policy contract for the sales performance model.

Pure definitions and validators. This module deliberately imports no frappe
code, so every rule is unit testable on a plain Python host; the DocType
controllers translate the returned error lists into ``frappe.throw``.

One registry drives every layer (plan version policy, performance target
validation, the performance engine and quota distribution): the metric and
basis vocabulary, the metric/basis compatibility table, the scope dimensions
and the owner types.
"""

from dataclasses import dataclass

from sales_commission_management.sales_performance.performance_constants import (
	ScopeMode,
	Trigger,
)


@dataclass(frozen=True)
class MeasurementRequest:
	"""Explicit scope for one target measurement.

	Incremental requests must name the changed source document; full rebuilds
	(backfill, reconciliation, manual rebuild) leave the source unset. Validating
	this object before execution prevents an incremental call from silently
	falling back to a whole-period scan.
	"""

	target: str
	trigger: str = Trigger.MANUAL
	plan_version: str | None = None
	config_hash: str | None = None
	source_doctype: str | None = None
	source_name: str | None = None
	knowledge_cutoff: str | None = None
	scope_mode: str = ScopeMode.FULL

	def validate(self) -> "MeasurementRequest":
		if self.scope_mode not in ScopeMode.ALL:
			raise ValueError(f"Unknown scope mode {self.scope_mode!r}.")
		if not self.target:
			raise ValueError("MeasurementRequest.target is required.")
		if self.scope_mode == ScopeMode.INCREMENTAL and not (self.source_doctype and self.source_name):
			raise ValueError("Incremental measurement requires source_doctype and source_name.")
		return self

	@property
	def is_incremental(self) -> bool:
		return self.scope_mode == ScopeMode.INCREMENTAL

QUANTITY_METRIC = "Quantity"

METRICS = (
    "Net Sales",
    "Gross Profit",
    "Net Profit",
    "Quantity",
    "Collected Net Sales",
)

MONETARY_METRICS = (
    "Net Sales",
    "Gross Profit",
    "Net Profit",
    "Collected Net Sales",
)

MEASUREMENT_BASES = (
    "Actual Transaction",
    "Direct Sales Credit",
    "Team Roll-up",
    "Management Roll-up",
    "Partner Credit",
    "Collected Sales",
    "Gross Profit",
    "Company P&L",
)

# Bases that measure the sales credit ledger instead of raw transaction facts.
CREDIT_BASES = (
    "Direct Sales Credit",
    "Team Roll-up",
    "Management Roll-up",
    "Partner Credit",
)

# Supported (metric, basis) combinations with a wired runtime adapter.
# Advertised-but-unimplemented combinations are rejected at approval time.
SUPPORTED_MEASUREMENT_COMBINATIONS = {
    ("Gross Profit", "Gross Profit"),
    ("Net Profit", "Company P&L"),
    ("Net Sales", "Direct Sales Credit"),
    ("Net Sales", "Team Roll-up"),
    ("Net Sales", "Management Roll-up"),
    ("Net Sales", "Partner Credit"),
    ("Quantity", "Direct Sales Credit"),
    ("Quantity", "Team Roll-up"),
    ("Quantity", "Management Roll-up"),
    ("Quantity", "Partner Credit"),
}

# The fact metric each fact-based basis requires. None accepts any fact
# metric; the target metric still has to match the measurement metric.
FACT_BASIS_REQUIRED_METRIC = {
    "Actual Transaction": None,
    "Gross Profit": "Gross Profit",
    "Collected Sales": "Collected Net Sales",
    "Company P&L": "Net Profit",
}

# Which measurement basis can serve which target metric. Derived from what the
# engine can actually measure - never broader than the engine.
METRIC_BASIS_COMPATIBILITY = {
    "Net Sales": (
        "Actual Transaction",
        "Direct Sales Credit",
        "Team Roll-up",
        "Management Roll-up",
        "Partner Credit",
    ),
    "Gross Profit": ("Actual Transaction", "Gross Profit"),
    "Net Profit": ("Company P&L",),
    "Quantity": (
        "Actual Transaction",
        "Direct Sales Credit",
        "Team Roll-up",
        "Management Roll-up",
        "Partner Credit",
    ),
    "Collected Net Sales": ("Actual Transaction", "Collected Sales"),
}

# The scope dimensions the measurement path can actually filter on. An
# authoring surface must not accept a dimension the engine rejects.
SCOPE_DIMENSIONS = ("company", "region", "item_group", "item_code", "customer", "customer_group")

# Owner types the app can resolve as a Dynamic Link owner.
OWNER_TYPES = (
    "Company",
    "Sales Person",
    "Sales Partner",
    "Sales Position",
    "Sales Organization Unit",
    "Territory",
)

DISTRIBUTION_METHODS = ("Manual", "Even", "Historical", "Weighted")

# V2 structured configuration (Milestone B). Code-owned constants: registry
# keys and adapter versions are frozen into approved versions; labels are not.
AGGREGATION_METHODS = ("Sum", "Count")

# Aggregation is a semantic property of the metric. Current metrics are all
# summed by the engine; Count is reserved for a future count-like metric and
# must not be accepted for monetary/quantity metrics (it would be silently
# ignored by target_performance, or worse, misread as a transaction count).
AGGREGATION_BY_METRIC = {
    "Net Sales": ("Sum",),
    "Gross Profit": ("Sum",),
    "Net Profit": ("Sum",),
    "Quantity": ("Sum",),
    "Collected Net Sales": ("Sum",),
}
CURRENCY_NORMALIZATION_POLICIES = ("Company Currency", "Transaction Currency")
SOURCE_ADAPTERS = (
    "Actual Transaction",
    "Direct Sales Credit",
    "Team Roll-up",
    "Management Roll-up",
    "Partner Credit",
    "Collected Sales",
    "Gross Profit",
    "Company P&L",
)

SCHEMA_V1 = 1
SCHEMA_V2 = 2


def measurement_contract_errors(metric, basis, currency=None, uom=None, owner_type=None):
    """Every rule one target measurement must satisfy before it is saved."""
    errors = []
    if metric not in METRICS:
        errors.append(
            "Metric {0} is not supported; use one of {1}.".format(metric, ", ".join(METRICS))
        )
    if basis not in MEASUREMENT_BASES:
        errors.append(
            "Measurement Basis {0} is not supported; use one of {1}.".format(
                basis, ", ".join(MEASUREMENT_BASES)
            )
        )
    if metric in METRICS and basis in MEASUREMENT_BASES:
        if basis not in METRIC_BASIS_COMPATIBILITY[metric]:
            errors.append(
                "Metric {0} cannot be measured with {1}; compatible bases: {2}.".format(
                    metric, basis, ", ".join(METRIC_BASIS_COMPATIBILITY[metric])
                )
            )
    if metric == QUANTITY_METRIC:
        if not uom:
            errors.append("A Quantity target requires a UOM.")
        # A currency on a Quantity target is not rejected: Frappe fills the
        # site default on every new document after validation, so it cannot be
        # kept empty. It carries no meaning for a quantity measurement.
    elif metric in MONETARY_METRICS:
        if not currency:
            errors.append("A monetary target requires a Currency.")
        if uom:
            errors.append("A monetary target cannot carry a UOM.")
    if basis == "Actual Transaction" and owner_type:
        # Transaction facts are filtered by scope only; carrying the target's
        # owner label into the measurement would validate the label, not the
        # facts. Credit bases filter by recipient and are safe.
        errors.append(
            "Actual Transaction does not attribute facts by owner; an "
            "owner-scoped target must use a credit basis."
        )
    # Company P&L / Net Profit is company-level only.
    if owner_type == "Company":
        if metric != "Net Profit":
            errors.append("A Company owner is only supported for Net Profit.")
        if basis != "Company P&L":
            errors.append("A Company owner requires the Company P&L measurement basis.")
    if metric == "Net Profit":
        if owner_type != "Company":
            errors.append("Net Profit requires a Company owner.")
        if basis != "Company P&L":
            errors.append("Net Profit requires the Company P&L measurement basis.")
    if basis == "Company P&L":
        if owner_type != "Company":
            errors.append("Company P&L requires a Company owner.")
        if metric != "Net Profit":
            errors.append("Company P&L requires the Net Profit metric.")
    # Supported-measurement registry: only (metric, basis) combinations with a
    # wired runtime adapter may be approved. Advertised-but-unimplemented
    # combinations are rejected at approval time, not at runtime.
    if metric in METRICS and basis in MEASUREMENT_BASES:
        if (metric, basis) not in SUPPORTED_MEASUREMENT_COMBINATIONS:
            errors.append(
                "Measurement basis {0} is not yet supported for metric {1}.".format(basis, metric)
            )
    return errors


def metrics_policy_errors(value):
    """Shape and vocabulary of the approved metrics policy."""
    if not isinstance(value, list) or not value:
        return ["Metrics Policy must be a non-empty JSON list of metrics."]
    errors = []
    for index, row in enumerate(value, 1):
        if not isinstance(row, dict):
            errors.append("Metrics Policy row {0} must be an object.".format(index))
            continue
        metric = row.get("metric")
        if metric not in METRICS:
            errors.append(
                "Metrics Policy row {0}: metric {1} is not supported.".format(index, metric)
            )
        basis = row.get("basis")
        if basis and basis not in MEASUREMENT_BASES:
            errors.append(
                "Metrics Policy row {0}: basis {1} is not supported.".format(index, basis)
            )
        if metric in METRICS and basis in MEASUREMENT_BASES:
            if basis not in METRIC_BASIS_COMPATIBILITY[metric]:
                errors.append(
                    "Metrics Policy row {0}: {1} cannot be measured with {2}.".format(
                        index, metric, basis
                    )
                )
    return errors


def owner_types_errors(value):
    if not isinstance(value, list) or not value:
        return ["Owner Types must be a non-empty JSON list."]
    errors = []
    for owner_type in value:
        if not isinstance(owner_type, str) or owner_type not in OWNER_TYPES:
            errors.append(
                "Owner type {0} is not supported; use one of {1}.".format(
                    owner_type, ", ".join(OWNER_TYPES)
                )
            )
    return errors


def scope_policy_errors(value):
    if value in (None, {}, []):
        # Empty means no scope restriction, which stays valid.
        return []
    if not isinstance(value, dict):
        return ["Scope Policy must be a JSON object."]
    dimensions = value.get("dimensions")
    if dimensions is None:
        return []
    if not isinstance(dimensions, list):
        return ["Scope Policy dimensions must be a JSON list."]
    errors = []
    unknown = [dim for dim in dimensions if dim not in SCOPE_DIMENSIONS]
    if unknown:
        errors.append(
            "Scope dimensions {0} are not measurable; supported: {1}.".format(
                ", ".join(str(dim) for dim in unknown), ", ".join(SCOPE_DIMENSIONS)
            )
        )
    if len(set(dimensions)) != len(dimensions):
        errors.append("Scope Policy dimensions must be unique.")
    return errors


def quota_policy_errors(value):
    if value in (None, {}, []):
        return []
    if not isinstance(value, dict):
        return ["Quota Policy must be a JSON object."]
    method = value.get("method")
    if method is None:
        return []
    if str(method).lower() not in {m.lower() for m in DISTRIBUTION_METHODS}:
        return [
            "Quota Policy method {0} is not supported; use one of {1}.".format(
                method, ", ".join(DISTRIBUTION_METHODS)
            )
        ]
    return []


def source_adapter_versions_errors(value):
    if value in (None, {}, []):
        return []
    if not isinstance(value, dict):
        return ["Source Adapter Versions must be a JSON object."]
    return []


def credit_factor_policy_errors(value):
    if value in (None, ""):
        return []
    try:
        factor = float(value)
    except (TypeError, ValueError):
        return ["Credit Factor Policy must be a number."]
    if factor < 0:
        return ["Credit Factor Policy cannot be negative."]
    return []


def currency_normalization_policy_errors(value):
    if value in (None, ""):
        return []
    if not isinstance(value, str) or not value.strip():
        return ["Currency Normalization Policy must be a non-empty token."]
    return []


def version_policy_errors(
    metrics_policy,
    owner_types,
    scope_policy=None,
    quota_policy=None,
    source_adapter_versions=None,
    credit_factor_policy=None,
    currency_normalization_policy=None,
):
    """Aggregate every policy error, so one save reports all of them."""
    errors = []
    errors += metrics_policy_errors(metrics_policy)
    errors += owner_types_errors(owner_types)
    errors += scope_policy_errors(scope_policy)
    errors += quota_policy_errors(quota_policy)
    errors += source_adapter_versions_errors(source_adapter_versions)
    errors += credit_factor_policy_errors(credit_factor_policy)
    errors += currency_normalization_policy_errors(currency_normalization_policy)
    return errors


def _norm_token(value):
    return "" if value in (None, "") else str(value).strip()


def _metric_policy_row_errors(row, index):
    """Validate one V2 metric policy row. Errors name the row and field."""
    prefix = "Metric Policy row {0}".format(index)
    errors = []
    if not isinstance(row, dict):
        return ["{0}: must be an object.".format(prefix)]
    metric_code = _norm_token(row.get("metric_code"))
    metric = _norm_token(row.get("metric"))
    basis = _norm_token(row.get("measurement_basis"))
    aggregation = _norm_token(row.get("aggregation_method")) or "Sum"
    source_adapter = _norm_token(row.get("source_adapter"))
    enabled = row.get("enabled")

    if not metric_code:
        errors.append("{0} (metric_code): Metric Code is required.".format(prefix))
    if metric not in METRICS:
        errors.append(
            "{0} (metric): {1} is not supported; use one of {2}.".format(
                prefix, metric or "-", ", ".join(METRICS)
            )
        )
    if basis not in MEASUREMENT_BASES:
        errors.append(
            "{0} (measurement_basis): {1} is not supported; use one of {2}.".format(
                prefix, basis or "-", ", ".join(MEASUREMENT_BASES)
            )
        )
    if metric in METRICS and basis in MEASUREMENT_BASES:
        if basis not in METRIC_BASIS_COMPATIBILITY[metric]:
            errors.append(
                "{0} (metric/measurement_basis): {1} cannot be measured with {2}; compatible bases: {3}.".format(
                    prefix, metric, basis, ", ".join(METRIC_BASIS_COMPATIBILITY[metric])
                )
            )
    if aggregation not in AGGREGATION_METHODS:
        errors.append(
            "{0} (aggregation_method): {1} is not supported; use one of {2}.".format(
                prefix, aggregation or "-", ", ".join(AGGREGATION_METHODS)
            )
        )
    elif metric in AGGREGATION_BY_METRIC and aggregation not in AGGREGATION_BY_METRIC[metric]:
        errors.append(
            "{0} (aggregation_method): {1} is not valid for metric {2}; allowed: {3}.".format(
                prefix, aggregation, metric, ", ".join(AGGREGATION_BY_METRIC[metric])
            )
        )
    if source_adapter and source_adapter not in SOURCE_ADAPTERS:
        errors.append(
            "{0} (source_adapter): {1} is not a registered source adapter; use one of {2}.".format(
                prefix, source_adapter, ", ".join(SOURCE_ADAPTERS)
            )
        )
    # Metric-specific UOM policy: Quantity requires a policy.
    uom_policy = _norm_token(row.get("uom_policy"))
    if metric == QUANTITY_METRIC and not uom_policy:
        errors.append(
            "{0} (uom_policy): a Quantity metric requires a UOM policy.".format(prefix)
        )
    if metric in MONETARY_METRICS and uom_policy:
        # Monetary metrics must not carry a UOM policy.
        errors.append(
            "{0} (uom_policy): a monetary metric cannot carry a UOM policy.".format(prefix)
        )
    if enabled not in (None, "", 0, 1, True, False, "0", "1"):
        errors.append("{0} (enabled): must be 0 or 1.".format(prefix))
    return errors


def metric_policies_v2_errors(rows, require_complete=True):
    """Validate V2 metric policy rows (list of dicts)."""
    if not isinstance(rows, list) or not rows:
        if require_complete:
            return ["Metric Policies: at least one metric policy row is required for a V2 version."]
        return []
    errors = []
    seen_codes = set()
    seen_pairs = set()
    for index, row in enumerate(rows, 1):
        errors.extend(_metric_policy_row_errors(row, index))
        if not isinstance(row, dict):
            continue
        code = _norm_token(row.get("metric_code")).lower()
        metric = _norm_token(row.get("metric"))
        basis = _norm_token(row.get("measurement_basis"))
        if code:
            if code in seen_codes:
                errors.append(
                    "Metric Policy row {0} (metric_code): duplicate metric code '{1}'.".format(
                        index, row.get("metric_code")
                    )
                )
            seen_codes.add(code)
        pair = (metric, basis)
        if metric and basis and pair in seen_pairs:
            errors.append(
                "Metric Policy row {0} (metric/measurement_basis): duplicate pair {1}/{2}.".format(
                    index, metric, basis
                )
            )
        if metric and basis:
            seen_pairs.add(pair)
    return errors


def owner_type_keys_errors(keys, allowed_keys=None, require_complete=True):
    """Validate a list of owner-type registry keys (V2)."""
    if not isinstance(keys, list) or not keys:
        if require_complete:
            return ["Allowed Owner Types: at least one owner type is required for a V2 version."]
        return []
    errors = []
    seen = set()
    for key in keys:
        token = _norm_token(key)
        if not token:
            errors.append("Allowed Owner Types: an empty owner type key is not allowed.")
            continue
        if token in seen:
            errors.append("Allowed Owner Types: duplicate owner type '{0}'.".format(token))
        seen.add(token)
        if allowed_keys is not None and token not in allowed_keys:
            errors.append(
                "Allowed Owner Types: '{0}' is not an active registered owner type.".format(token)
            )
        elif allowed_keys is None and token not in OWNER_TYPES:
            # Fallback to static contract when registry not provided.
            errors.append(
                "Allowed Owner Types: '{0}' is not a supported owner type; use one of {1}.".format(
                    token, ", ".join(OWNER_TYPES)
                )
            )
    return errors


def scope_dimension_keys_errors(keys, allowed_keys=None):
    """Validate a list of scope-dimension registry keys (V2). Empty means no restriction."""
    if keys in (None, "", []):
        return []
    if not isinstance(keys, list):
        return ["Allowed Scope Dimensions: must be a list of registry keys."]
    errors = []
    seen = set()
    for key in keys:
        token = _norm_token(key)
        if not token:
            errors.append("Allowed Scope Dimensions: an empty dimension key is not allowed.")
            continue
        if token in seen:
            errors.append("Allowed Scope Dimensions: duplicate dimension '{0}'.".format(token))
        seen.add(token)
        if allowed_keys is not None and token not in allowed_keys:
            errors.append(
                "Allowed Scope Dimensions: '{0}' is not an active registered scope dimension.".format(token)
            )
        elif allowed_keys is None and token not in SCOPE_DIMENSIONS:
            errors.append(
                "Allowed Scope Dimensions: '{0}' is not a supported dimension; use one of {1}.".format(
                    token, ", ".join(SCOPE_DIMENSIONS)
                )
            )
    return errors


def currency_normalization_v2_errors(value):
    value = _norm_token(value)
    if not value:
        return []
    if value not in CURRENCY_NORMALIZATION_POLICIES:
        return [
            "Currency Normalization: '{0}' is not supported; use one of {1}.".format(
                value, ", ".join(CURRENCY_NORMALIZATION_POLICIES)
            )
        ]
    return []


def target_credit_factor_v2_errors(value):
    if value in (None, ""):
        return []
    try:
        factor = float(value)
    except (TypeError, ValueError):
        return ["Target Credit Factor: must be a number."]
    if factor < 0 or factor > 100:
        return ["Target Credit Factor: must be between 0 and 100."]
    return []


def distribution_method_v2_errors(value, field_label="Default Distribution Method"):
    value = _norm_token(value)
    if not value:
        return []
    if value not in DISTRIBUTION_METHODS:
        return [
            "{0}: '{1}' is not supported; use one of {2}.".format(
                field_label, value, ", ".join(DISTRIBUTION_METHODS)
            )
        ]
    return []



def metric_policy_warnings(rows):
    """Non-blocking warnings for legacy approved rows that predate a stricter rule."""
    warnings = []
    if not isinstance(rows, list):
        return warnings
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            continue
        metric = _norm_token(row.get("metric"))
        aggregation = _norm_token(row.get("aggregation_method")) or "Sum"
        allowed = AGGREGATION_BY_METRIC.get(metric)
        if allowed and aggregation not in allowed:
            warnings.append(
                "Metric Policy row {0} ({1}): aggregation '{2}' is legacy; metric semantics use {3}. "
                "Preserve the approved record; correct only via a new version.".format(
                    index, metric or "-", aggregation, ", ".join(allowed)
                )
            )
    return warnings


def version_v2_policy_errors(
    metric_policies,
    owner_type_keys,
    scope_dimension_keys=None,
    currency_normalization=None,
    target_credit_method=None,
    target_credit_factor=None,
    default_distribution_method=None,
    allowed_owner_keys=None,
    allowed_scope_keys=None,
    require_complete=True,
):
    """Aggregate V2 validation errors (names row/field)."""
    errors = []
    errors += metric_policies_v2_errors(metric_policies, require_complete=require_complete)
    errors += owner_type_keys_errors(owner_type_keys, allowed_keys=allowed_owner_keys, require_complete=require_complete)
    errors += scope_dimension_keys_errors(scope_dimension_keys, allowed_keys=allowed_scope_keys)
    errors += currency_normalization_v2_errors(currency_normalization)
    errors += distribution_method_v2_errors(target_credit_method, "Target Credit Method")
    errors += target_credit_factor_v2_errors(target_credit_factor)
    errors += distribution_method_v2_errors(default_distribution_method, "Default Distribution Method")
    return errors

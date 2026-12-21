"""Shared measurement and policy contract for the sales performance model.

Pure definitions and validators. This module deliberately imports no frappe
code, so every rule is unit testable on a plain Python host; the DocType
controllers translate the returned error lists into ``frappe.throw``.

One registry drives every layer (plan version policy, performance target
validation, the performance engine and quota distribution): the metric and
basis vocabulary, the metric/basis compatibility table, the scope dimensions
and the owner types.
"""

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
)

# Bases that measure the sales credit ledger instead of raw transaction facts.
CREDIT_BASES = (
    "Direct Sales Credit",
    "Team Roll-up",
    "Management Roll-up",
    "Partner Credit",
)

# The fact metric each fact-based basis requires. None accepts any fact
# metric; the target metric still has to match the measurement metric.
FACT_BASIS_REQUIRED_METRIC = {
    "Actual Transaction": None,
    "Gross Profit": "Gross Profit",
    "Collected Sales": "Collected Net Sales",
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
    "Net Profit": ("Actual Transaction",),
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
SCOPE_DIMENSIONS = ("company", "region", "item_group", "item_code", "customer")

# Owner types the app can resolve as a Dynamic Link owner.
OWNER_TYPES = (
    "Sales Person",
    "Sales Partner",
    "Sales Position",
    "Sales Organization Unit",
    "Territory",
)

DISTRIBUTION_METHODS = ("Manual", "Even", "Historical", "Weighted")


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

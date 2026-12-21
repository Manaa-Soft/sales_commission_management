"""Draft-only migration of V1 Performance Plan Versions to V2 structured config.

Safety rules:
- Never touches submitted/cancelled versions (docstatus != 0).
- Never rewrites approved historical records.
- Converts only drafts whose legacy JSON is complete and valid.
- Invalid/incomplete drafts are reported and left for correction.
- Idempotent: V2/already-structured drafts are skipped.
"""

import json

import frappe

from sales_commission_management.sales_performance import performance_contract as contract
from sales_commission_management.sales_performance.doctype.performance_plan_version.performance_plan_version import (
    is_v2,
    version_contract,
)


def _j(value, default):
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def _convertible(doc):
    metrics = _j(doc.get("metrics_policy"), None)
    owner_types = _j(doc.get("owner_types"), None)
    if not isinstance(metrics, list) or not metrics:
        return False, "metrics_policy is missing or invalid"
    if not isinstance(owner_types, list) or not owner_types:
        return False, "owner_types is missing or invalid"
    # V2 requires a measurement basis per metric row.
    for i, row in enumerate(metrics, 1):
        if not isinstance(row, dict) or not row.get("metric"):
            return False, f"metrics_policy row {i} is incomplete"
        if not row.get("basis") and not row.get("measurement_basis"):
            return False, f"metrics_policy row {i} ({row.get('metric')}) has no basis; V2 requires it"
    # Validate via contract so we don't convert garbage.
    scope_policy = _j(doc.get("scope_policy"), {})
    quota_policy = _j(doc.get("quota_policy"), {})
    source_adapters = _j(doc.get("source_adapter_versions"), {})
    errors = contract.version_policy_errors(
        metrics_policy=metrics,
        owner_types=owner_types,
        scope_policy=scope_policy,
        quota_policy=quota_policy,
        source_adapter_versions=source_adapters,
        credit_factor_policy=doc.get("credit_factor_policy"),
        currency_normalization_policy=doc.get("currency_normalization_policy"),
    )
    if errors:
        return False, "; ".join(errors[:3])
    return True, ""


def execute():
    if not frappe.db.table_exists("tabPerformance Plan Version"):
        return
    # Ensure registries exist (V2 validation checks active registry keys).
    if frappe.db.table_exists("tabPerformance Owner Type"):
        from sales_commission_management.patches.seed_performance_registries import execute as seed_registries
        seed_registries()
    names = frappe.get_all(
        "Performance Plan Version",
        filters={"docstatus": 0},
        pluck="name",
        order_by="creation asc",
    )
    converted = []
    skipped = []
    for name in names:
        doc = frappe.get_doc("Performance Plan Version", name)
        if is_v2(doc):
            # Already V2.
            continue
        ok, reason = _convertible(doc)
        if not ok:
            skipped.append(f"{name}: {reason}")
            continue

        metrics = _j(doc.metrics_policy, [])
        owner_types = _j(doc.owner_types, [])
        scope_policy = _j(doc.scope_policy, {}) or {}
        quota_policy = _j(doc.quota_policy, {}) or {}

        # Rebuild as V2 structured.
        doc.configuration_schema = "V2 Structured"
        doc.schema_version = contract.SCHEMA_V2

        doc.set("metric_policies", [])
        for row in metrics:
            if not isinstance(row, dict):
                continue
            metric = row.get("metric")
            basis = row.get("basis")
            doc.append(
                "metric_policies",
                {
                    "metric_code": (row.get("metric_code") or metric or "METRIC"),
                    "metric": metric,
                    "measurement_basis": basis,
                    "aggregation_method": row.get("aggregation_method") or "Sum",
                    "source_adapter": row.get("source_adapter") or "",
                    "inclusion_policy": row.get("inclusion_policy") or "",
                    "uom_policy": row.get("uom_policy") or "",
                    "enabled": 1,
                },
            )

        doc.set("allowed_owner_types", [])
        for ot in owner_types:
            if ot:
                doc.append("allowed_owner_types", {"owner_type": ot})

        doc.set("allowed_scope_dimensions", [])
        dims = scope_policy.get("dimensions") if isinstance(scope_policy, dict) else None
        for dim in (dims or []):
            if dim:
                doc.append("allowed_scope_dimensions", {"dimension": dim})

        # Map policies.
        method = (quota_policy.get("method") if isinstance(quota_policy, dict) else None) or ""
        norm = (doc.get("currency_normalization_policy") or "").strip()
        norm_map = {
            "company_currency": "Company Currency",
            "transaction_currency": "Transaction Currency",
            "company currency": "Company Currency",
            "transaction currency": "Transaction Currency",
        }
        doc.currency_normalization = norm_map.get(norm.lower(), norm if norm in contract.CURRENCY_NORMALIZATION_POLICIES else "")
        doc.target_credit_method = method if method in contract.DISTRIBUTION_METHODS else ""
        doc.default_distribution_method = method if method in contract.DISTRIBUTION_METHODS else ""
        if isinstance(quota_policy, dict) and quota_policy.get("require_complete_allocation"):
            doc.require_complete_allocation = 1
        if doc.get("credit_factor_policy") not in (None, ""):
            try:
                doc.target_credit_factor = float(doc.credit_factor_policy)
            except Exception:
                pass

        # Clear legacy JSON to avoid contradiction/stale display.
        doc.metrics_policy = None
        doc.owner_types = None
        doc.scope_policy = None
        doc.quota_policy = None
        doc.credit_factor_policy = None
        doc.currency_normalization_policy = None

        doc.flags.ignore_validate_update_after_submit = True
        doc.save(ignore_permissions=True)
        converted.append(name)

    if skipped:
        frappe.log_error(
            title="Performance Plan Version V2 draft migration: skipped drafts",
            message="\n".join(skipped[:200]),
        )
    if converted:
        frappe.logger().info(
            "Migrated %s draft Performance Plan Version(s) to V2: %s",
            len(converted),
            ", ".join(converted[:50]),
        )

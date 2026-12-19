"""Read-only adapter from a legacy Commission Target to the performance contract.

It never writes, never creates progress events and never starts a second
measurement. The legacy target keeps its existing measurement path until a
migration is approved (see docs/enterprise-spm-single-ledger-audit.md).
"""

from frappe.utils import flt


def _get(source, fieldname, default=None):
    if source is None:
        return default
    getter = getattr(source, "get", None)
    if callable(getter):
        return getter(fieldname, default) or default
    return getattr(source, fieldname, default)


def adapt_legacy_target(target, plan=None, plan_version=None):
    """Expose one Commission Target row in the performance contract shape.

    ``measurement_basis`` stays None on purpose: legacy targets do not record
    one, and it is never inferred from a commission amount or rate.
    """
    beneficiary_type = _get(target, "beneficiary_type") or ""
    if beneficiary_type == "Sales Person":
        owner = _get(target, "sales_person")
    elif beneficiary_type == "Sales Partner":
        owner = _get(target, "sales_partner")
    else:
        owner = None
    return {
        "owner_type": beneficiary_type or None,
        "owner": owner,
        "metric": _get(target, "target_metric"),
        "target_value": flt(_get(target, "target_value")),
        "currency": _get(target, "target_currency"),
        "uom": _get(target, "target_uom"),
        "period_type": _get(target, "period_type"),
        "fiscal_year": _get(target, "fiscal_year"),
        "monthly_distribution": _get(target, "monthly_distribution"),
        "scope": {
            "item_group": _get(target, "item_group"),
            "item_code": _get(target, "item_code"),
        },
        "target_credit_method": _get(target, "target_credit_method") or "Full Value",
        "qualification_basis": _get(target, "target_qualification_basis"),
        "measurement_basis": None,
        "legacy_source_type": "Commission Target",
        "legacy_source_id": _get(target, "name"),
        "legacy_plan": _get(plan, "name") or _get(target, "parent"),
        "legacy_plan_version": plan_version,
        "legacy_measurement_path": True,
    }

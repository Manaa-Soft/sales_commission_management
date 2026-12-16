"""Independent target resolution (Stage 1).

Plan applicability, frozen target rows and the qualification basis are resolved
here without depending on the commission engine having produced a component.
Commission eligibility and target eligibility are independent decisions: an
item can qualify for a target without earning commission, and earn commission
without qualifying for a particular target.

Frozen configuration is the source of truth: historical processing never reads
today's live plan settings for applicability or target definitions.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

KPI_BASIS = "Target Scope (KPI)"
MATCHED_BASIS = "Matched Commission Component"


def _get(obj, fieldname, default=None):
    if obj is None:
        return default
    getter = getattr(obj, "get", None)
    if callable(getter):
        try:
            return getter(fieldname, default)
        except TypeError:
            value = getter(fieldname)
            return default if value is None else value
    return getattr(obj, fieldname, default)


def _pct(value):
    if value is None or value == "":
        return None
    return flt(value)


def resolve_applicable_plan_versions(doc, version_rows=None, config_loader=None):
    """Plans applicable to ``doc`` by header scope, independent of components.

    Returns candidates ``{"plan": plan namespace, "version": version name}``.
    """
    from sales_commission_management.sales_commission_management.item_attribution import (
        _discover_frozen_candidates,
    )
    from sales_commission_management.sales_commission_management.plan_versioning import (
        get_plan_version_config,
        get_snapshot_required_from,
    )

    posting_date = _get(doc, "posting_date") or _get(doc, "transaction_date")
    doc_date = getdate(posting_date) if posting_date else None
    candidates, _versioned = _discover_frozen_candidates(
        doc,
        doc_date,
        get_snapshot_required_from(),
        version_rows,
        config_loader or get_plan_version_config,
    )
    resolved = []
    for candidate in candidates or []:
        version = candidate.get("version")
        version_name = (
            version.get("name")
            if isinstance(version, dict)
            else getattr(version, "name", None)
        )
        resolved.append({"plan": candidate.get("config"), "version": version_name})
    return resolved


def load_frozen_targets(candidate):
    """Target rows for a candidate, read from its frozen configuration."""
    from sales_commission_management.sales_commission_management.plan_versioning import (
        get_plan_version_config,
    )

    plan = candidate.get("plan")
    version_name = candidate.get("version")
    if version_name:
        config = get_plan_version_config(version_name, require_current_schema=True) or {}
        rows = config.get("targets") or []
    else:
        rows = _get(plan, "targets") or []
    targets = []
    for row in rows:
        data = row.as_dict() if hasattr(row, "as_dict") else dict(row)
        data["parent"] = _get(plan, "name")
        data["parenttype"] = "Commission Plan"
        data["_plan_company"] = _get(plan, "company")
        targets.append(data)
    return targets


def _basis(target):
    return (_get(target, "target_qualification_basis") or KPI_BASIS).strip()


def qualify_targets_for_item(plan, targets, item, snapshot_row=None, plan_version=None):
    """Apply the qualification basis for one item.

    ``Target Scope (KPI)`` needs scope only and is evaluated even on a
    ``NO_MATCH`` snapshot row. ``Matched Commission Component`` requires
    same-plan, same-version frozen component evidence on v7; the live rule
    resolver is a legacy-only fallback where no frozen evidence exists.
    """
    out = []
    has_component = None
    legacy_rule = None
    for target in targets or []:
        if _basis(target) != MATCHED_BASIS:
            out.append(target)
            continue
        if snapshot_row is not None:
            if has_component is None:
                has_component = any(
                    component.get("plan") == _get(plan, "name")
                    and (
                        not plan_version
                        or component.get("plan_version") == plan_version
                    )
                    for component in (snapshot_row.get("components") or [])
                )
            if has_component:
                out.append(target)
            continue
        if legacy_rule is None:
            from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
                _resolve_eligible_commission_rule,
            )

            legacy_rule = _resolve_eligible_commission_rule(plan, item)
        if legacy_rule:
            out.append(target)
    return out


def _merge_allocation(allocations, name, pct, evidence):
    if not name:
        return
    if name in allocations and allocations[name] != pct:
        frappe.throw(
            _(
                "Conflicting allocation for {0} in {1}: {2} vs {3}. "
                "Resolve the attribution before generating target progress."
            ).format(name, evidence, allocations[name], pct)
        )
    allocations[name] = pct


def _plan_contributor_allocations(plan):
    allocations = {}
    for row in _get(plan, "contributors") or []:
        if (_get(row, "contributor_type") or "Sales Person") != "Sales Person":
            continue
        _merge_allocation(
            allocations,
            (_get(row, "sales_person") or "").strip(),
            _pct(_get(row, "split_percentage")),
            "Plan Contributors",
        )
    return allocations


def _invoice_team_allocations(sales_team):
    allocations = {}
    for row in sales_team or []:
        _merge_allocation(
            allocations,
            (_get(row, "sales_person") or "").strip(),
            _pct(_get(row, "allocated_percentage")),
            "Sales Invoice Sales Team",
        )
    return allocations


def _partner_info(partner):
    partner = (partner or "").strip()
    if not partner:
        return None
    # Presence only: the commission rate is never a sales allocation.
    return {
        "sales_partner": partner,
        "allocated_percentage": None,
        "allocation_source": "invoice_partner_presence",
    }


def resolve_target_beneficiaries(doc, plan, invoice_snapshot=None):
    """Beneficiary attribution for target crediting, with explicit granularity.

    The contributor source decides who may be measured. Invoice-level Sales
    Team attribution is read from the frozen snapshot when present; only
    snapshots that predate the frozen copy fall back to the live invoice rows,
    and the source records that fact.
    """
    invoice_snapshot = invoice_snapshot or {}
    source = (_get(plan, "contributor_source") or "").strip()
    partner = invoice_snapshot.get("sales_partner") or _get(doc, "sales_partner")

    if source == "Plan Contributors":
        return {
            "sales_person_allocations": _plan_contributor_allocations(plan),
            "partner_info": _partner_info(partner),
            "source": "plan_contributors",
            "attribution_granularity": "Invoice",
        }
    if source == "No Internal Contributors":
        return {
            "sales_person_allocations": {},
            "partner_info": _partner_info(partner),
            "source": "no_internal_contributors",
            "attribution_granularity": "Invoice",
        }

    frozen_team = invoice_snapshot.get("sales_team")
    if frozen_team is not None:
        return {
            "sales_person_allocations": _invoice_team_allocations(frozen_team),
            "partner_info": _partner_info(partner),
            "source": "frozen_invoice_sales_team",
            "attribution_granularity": (
                invoice_snapshot.get("attribution_granularity") or "Invoice"
            ),
        }
    return {
        "sales_person_allocations": _invoice_team_allocations(
            _get(doc, "sales_team") or []
        ),
        "partner_info": _partner_info(partner),
        "source": "live_invoice_sales_team",
        "attribution_granularity": "Invoice",
    }

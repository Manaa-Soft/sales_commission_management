"""Item-level multi-plan commission attribution (Stage 1 resolver).

A Sales Invoice item may participate in several independent incentive
components. This module resolves, per item row, the winning rule of each
stack group across all applicable Commission Plans:

- ``stacking_policy = No Stacking``         -> the plan competes in ``BASE``.
- ``stacking_policy = Explicit Stack Groups`` -> every matching rule must
  declare ``stack_group``; different groups earn together, same group
  competes with exactly one winner.

Within a group, precedence is: customer-scope rank (Specific Customer >
Customer Group > Territory > All), plan priority (desc), rule specificity
(Item > deeper Item Group > All Items), rule priority (desc). A full tie
raises instead of depending on database ordering.

Stage 1 only resolves and returns components; generation paths are wired in
later stages.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate

from sales_commission_management.sales_commission_management.plan_versioning import (
    get_snapshot_required_from,
    resolve_effective_plan_version,
)


STACK_BASE = "BASE"
STATUS_RESOLVED = "Resolved"
STATUS_NO_MATCH = "NO_MATCH"

_SCOPE_RANK = {
    "Specific Customer": 0,
    "Customer Group": 1,
    "Territory": 2,
    "All": 3,
}
_MATCH_RANK = {"Item": 0, "Item Group": 1, "All Items": 2}


def _get(obj, fieldname, default=None):
    if isinstance(obj, dict):
        return obj.get(fieldname, default)
    return getattr(obj, fieldname, default)


def _item_group_path(item_group):
    path = []
    current = item_group
    seen = set()
    while current and current not in seen:
        seen.add(current)
        path.append(current)
        try:
            parent = frappe.get_cached_value("Item Group", current, "parent_item_group")
        except Exception:
            parent = None
        if not parent or parent == current:
            break
        current = parent
    path.reverse()
    return path


def resolve_stack_group(plan, rule):
    """Return the stack group a matching rule competes in."""
    policy = _get(plan, "stacking_policy") or "No Stacking"
    if policy == "No Stacking":
        return STACK_BASE
    if policy == "Explicit Stack Groups":
        group = (_get(rule, "stack_group") or "").strip()
        if not group:
            frappe.throw(
                _(
                    "Commission Plan {0} uses Explicit Stack Groups but rule {1} "
                    "has no Stack Group."
                ).format(_get(plan, "name"), _get(rule, "name"))
            )
        return group
    frappe.throw(
        _("Unsupported stacking policy {0} on Commission Plan {1}.").format(
            policy, _get(plan, "name")
        )
    )


def _rule_rank(rule, group_path):
    match_type = _get(rule, "match_type") or "All Items"
    match_rank = _MATCH_RANK.get(match_type, 9)
    group_rank = 0
    if match_type == "Item Group":
        matched_group = _get(rule, "item_group")
        try:
            group_rank = -list(group_path or []).index(matched_group)
        except ValueError:
            group_rank = 0
    return (match_rank, group_rank, -flt(_get(rule, "priority", 0)))


def get_matching_rules(plan, item_code, item_group, group_path=None):
    """Return enabled rules of ``plan`` matching the item, most specific first."""
    rules = [_get(r, "enabled", 1) and r for r in (_get(plan, "rules") or [])]
    rules = [r for r in rules if r]
    path = group_path if group_path is not None else (_item_group_path(item_group) if item_group else [])
    matched = []
    for rule in rules:
        match_type = _get(rule, "match_type") or "All Items"
        if match_type == "Item":
            if _get(rule, "item_code") == item_code:
                matched.append(rule)
        elif match_type == "Item Group":
            if _get(rule, "item_group") in (path or []):
                matched.append(rule)
        elif match_type == "All Items":
            matched.append(rule)
    matched.sort(key=lambda r: (_rule_rank(r, path), _get(r, "name") or ""))
    return matched


def _scope_rank(plan):
    return _SCOPE_RANK.get(_get(plan, "applies_to"), 9)


def _normalize_candidate_plans(doc, plans):
    if plans is None:
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            get_applicable_commission_plans,
        )

        raw = get_applicable_commission_plans(
            _get(doc, "customer"),
            _get(doc, "customer_group"),
            _get(doc, "territory"),
            _get(doc, "company"),
            _get(doc, "posting_date"),
        )
    else:
        raw = list(plans or [])
    normalized = []
    for candidate in raw:
        if isinstance(candidate, dict):
            # frappe._dict returns None for missing attribute keys, so
            # hasattr() cannot distinguish a full plan payload from a
            # name-only row: check membership explicitly.
            if "rules" in candidate:
                normalized.append(frappe._dict(candidate))
                continue
        elif hasattr(candidate, "rules"):
            # Already a plan-like document object.
            normalized.append(candidate)
            continue
        name = candidate.get("name") if isinstance(candidate, dict) else getattr(candidate, "name", None)
        if not name:
            continue
        normalized.append(frappe.get_doc("Commission Plan", name))
    return normalized


def build_attribution_id(
    source_doctype, source_name, source_row, plan, plan_version, rule, stack_group
):
    """Deterministic component identity (stable across runs)."""
    payload = {
        "source": [source_doctype, source_name, source_row],
        "plan": plan,
        "plan_version": plan_version,
        "rule": rule,
        "stack_group": stack_group,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_item_components(
    doc,
    plans=None,
    version_resolver=None,
    cutover_getter=None,
    group_path_resolver=None,
):
    """Resolve per-item plan components for an invoice.

    Returns ``{"invoice": {...}, "items": {row: {...}}, "component_count": n}``.
    """
    version_resolver = version_resolver or resolve_effective_plan_version
    cutover_getter = cutover_getter or get_snapshot_required_from
    group_path_resolver = group_path_resolver or _item_group_path

    posting_date = _get(doc, "posting_date")
    cutover = cutover_getter()
    doc_date = getdate(posting_date) if posting_date else None
    candidate_plans = _normalize_candidate_plans(doc, plans)
    version_cache = {}

    def _version_for(plan_name):
        if plan_name not in version_cache:
            version_cache[plan_name] = version_resolver(plan_name, posting_date)
        version = version_cache[plan_name]
        if not version and (cutover is None or doc_date is None or doc_date >= getdate(cutover)):
            frappe.throw(
                _(
                    "No effective Commission Plan Version for {0} on {1}; "
                    "freeze the plan before generating post-cutover commission."
                ).format(plan_name, posting_date)
            )
        return version

    items_out = {}
    component_count = 0
    for item in (_get(doc, "items") or []):
        row_name = _get(item, "name")
        item_code = _get(item, "item_code")
        item_group = _get(item, "item_group")
        group_path = group_path_resolver(item_group) if item_group else []
        winners = {}
        for plan in candidate_plans:
            matched = get_matching_rules(plan, item_code, item_group, group_path)
            if not matched:
                continue
            per_plan_group = {}
            for rule in matched:
                stack_group = resolve_stack_group(plan, rule)
                key = _rule_rank(rule, group_path)
                if stack_group in per_plan_group:
                    prev_key, prev_rule = per_plan_group[stack_group]
                    if key == prev_key:
                        frappe.throw(
                            _(
                                "Ambiguous commission rules for item row {0}: rules {1} "
                                "and {2} tie in stack group {3} of plan {4}."
                            ).format(
                                row_name, _get(prev_rule, "name"), _get(rule, "name"),
                                stack_group, _get(plan, "name"),
                            )
                        )
                    if key > prev_key:
                        continue
                per_plan_group[stack_group] = (key, rule)
            for stack_group, (rule_key, rule) in per_plan_group.items():
                selection_key = (
                    _scope_rank(plan),
                    -flt(_get(plan, "priority", 0)),
                ) + rule_key
                if stack_group in winners:
                    prev_key, prev_plan, prev_rule = winners[stack_group]
                    if selection_key == prev_key:
                        frappe.throw(
                            _(
                                "Ambiguous commission plan selection for item row {0} in "
                                "stack group {1}: plans {2} and {3} have equal precedence."
                            ).format(
                                row_name, stack_group, _get(prev_plan, "name"),
                                _get(plan, "name"),
                            )
                        )
                    if selection_key > prev_key:
                        continue
                winners[stack_group] = (selection_key, plan, rule)

        components = []
        for stack_group in sorted(winners):
            _key, plan, rule = winners[stack_group]
            version = _version_for(_get(plan, "name"))
            plan_version = version.get("name") if version else None
            plan_version_hash = version.get("config_hash") if version else None
            components.append(
                {
                    "attribution_id": build_attribution_id(
                        _get(doc, "doctype"),
                        _get(doc, "name"),
                        row_name,
                        _get(plan, "name"),
                        plan_version,
                        _get(rule, "name"),
                        stack_group,
                    ),
                    "plan": _get(plan, "name"),
                    "plan_version": plan_version,
                    "plan_version_hash": plan_version_hash,
                    "rule": _get(rule, "name"),
                    "stack_group": stack_group,
                    "earning_event": _get(plan, "earning_event") or "On Invoice Submit",
                    "beneficiary_type": _get(plan, "beneficiary_type") or "Sales Person",
                    "plan_priority": flt(_get(plan, "priority", 0)),
                    "scope_rank": _scope_rank(plan),
                    "rule_match_type": _get(rule, "match_type") or "All Items",
                }
            )
        component_count += len(components)
        items_out[row_name] = {
            "item_code": item_code,
            "item_group": item_group,
            "resolution_status": STATUS_RESOLVED if components else STATUS_NO_MATCH,
            "components": components,
        }

    stack_groups = sorted(
        {c["stack_group"] for row in items_out.values() for c in row["components"]}
    )
    return {
        "invoice": {
            "doctype": _get(doc, "doctype"),
            "name": _get(doc, "name"),
            "posting_date": posting_date,
            "cutover": cutover,
            "stack_groups": stack_groups,
            "resolution_status": STATUS_RESOLVED if component_count else STATUS_NO_MATCH,
        },
        "items": items_out,
        "component_count": component_count,
    }

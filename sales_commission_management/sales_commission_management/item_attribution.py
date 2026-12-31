"""Item-level multi-plan commission attribution.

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

Stage 2 resolves against the immutable Commission Plan Version effective at
the invoice posting date (never the live plan for post-cutover documents) and
builds/validates the item-level attribution snapshot (schema v7). The legacy
invoice snapshot (v6) keeps its own reader and is never backfilled. Generation
paths are wired in later stages.

Stage 3 freezes the effective-dated transaction dimensions (commercial region,
item group, customer group, channel, seller seats) of every item row into the
same snapshot, so later processing never reads today's organization alignment.
"""

import hashlib
import json
import math

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from sales_commission_management.sales_commission_management.plan_versioning import (
    PLAN_VERSION_CONFIG_SCHEMA_VERSION,
    PlanVersionValidationError,
    get_plan_version_config,
    get_snapshot_required_from,
    plan_namespace_from_config,
    resolve_effective_plan_version,
    validate_plan_version_reference,
)
from sales_commission_management.sales_commission_management.transaction_dimensions import (
    resolve_transaction_dimensions,
    validate_dimensions_block,
)


STACK_BASE = "BASE"
STATUS_RESOLVED = "Resolved"
STATUS_NO_MATCH = "NO_MATCH"

# Invoice attribution schema for the item-level snapshot. Independent of the
# Commission Plan Version configuration schema (plan_versioning).
ITEM_ATTRIBUTION_SCHEMA_VERSION = 8
# Multi-version reader contract: a schema bump must never route an existing
# item-level snapshot to the legacy reader. v8 is reserved for the frozen
# participant-to-position mapping; v7 stays fully supported.
SUPPORTED_ITEM_ATTRIBUTION_VERSIONS = (7, 8)
MAX_ITEM_ATTRIBUTION_SCHEMA_VERSION = max(SUPPORTED_ITEM_ATTRIBUTION_VERSIONS)
# Explicitly recognized legacy contracts (single-plan invoice snapshots).
# Anything else - missing, null, nonnumeric or unknown - is rejected, never
# silently treated as legacy.
LEGACY_ITEM_ATTRIBUTION_VERSIONS = (2, 3, 4, 5, 6)


def parse_item_attribution_schema_version(value):
    """Strict schema identifier, or None.

    Never truncates: ``int(7.9)`` would be 7 and could pass as a legitimate v7
    snapshot. Fractional numbers, booleans, empty and nonnumeric values are
    invalid. Integer strings are accepted because JSON may serialize them.
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return None
    return None

_SCOPE_RANK = {
    "Specific Customer": 0,
    "Customer Group": 1,
    "Territory": 2,
    "All": 3,
}
_MATCH_RANK = {"Item": 0, "Item Group": 1, "All Items": 2}

_COMPONENT_REQUIRED_FIELDS = (
    "attribution_id",
    "plan",
    "plan_version",
    "rule",
    "stack_group",
    "earning_event",
    "beneficiary_type",
    "contributors",
)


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


def _is_post_cutover(doc_date, cutover):
    """True when the document must carry frozen attribution evidence."""
    if cutover is None or doc_date is None:
        return True
    return doc_date >= getdate(cutover)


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
        if group == "EXTERNAL_PARTNER":
            frappe.throw(
                _(
                    "Stack Group 'EXTERNAL_PARTNER' is reserved for the "
                    "system-generated external partner component (rule {0})."
                ).format(_get(rule, "name"))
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


def _normalize_injected_plans(raw):
    normalized = []
    for candidate in raw or []:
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


def _load_live_applicable_plans(doc):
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
    return _normalize_injected_plans(raw)


def _matches_scope(config, doc):
    scope = _get(config, "applies_to") or "All"
    if scope == "Specific Customer":
        return _get(config, "customer") == _get(doc, "customer")
    if scope == "Customer Group":
        return _get(config, "customer_group") == _get(doc, "customer_group")
    if scope == "Territory":
        return _get(config, "territory") == _get(doc, "territory")
    if scope == "All":
        return True
    return False


def _version_row_value(row, fieldname, default=None):
    if isinstance(row, dict):
        return row.get(fieldname, default)
    return getattr(row, fieldname, default)


def _discover_frozen_candidates(
    doc, doc_date, cutover, version_rows, config_loader, live_plans=None
):
    """Resolve the Plan Version effective at the invoice date per plan.

    Historical eligibility comes from the frozen configuration (company,
    enabled, applies_to scope, contributor source, validity), never from
    today's plan settings. The pre-cutover live fallback is per plan: a plan
    that already has version history is never revived from its current live
    settings, even when its historical version did not apply.
    """
    if version_rows is not None:
        rows = list(version_rows)
    else:
        rows = frappe.get_all(
            "Commission Plan Version",
            filters={
                "docstatus": 1,
                "effective_from": ["<=", doc_date] if doc_date else ["is", "set"],
            },
            fields=[
                "name",
                "commission_plan",
                "version_no",
                "config_hash",
                "effective_from",
                "effective_to",
                "schema_version",
            ],
            order_by="effective_from desc, version_no desc",
        )

    candidates = []
    # Two distinct collections: every plan with version history (protects the
    # live-plan fallback guard) vs the plan whose effective version has been
    # selected (the first non-expired row in production order).
    versioned_plan_names = set()
    selected_plan_names = set()
    for row in rows or []:
        plan_name = _version_row_value(row, "commission_plan")
        if not plan_name:
            continue
        versioned_plan_names.add(plan_name)
        if plan_name in selected_plan_names:
            continue
        effective_to = _version_row_value(row, "effective_to")
        if doc_date and effective_to and getdate(effective_to) < doc_date:
            # Expired: the next (older) row for this plan may still be valid.
            continue
        selected_plan_names.add(plan_name)
        try:
            # Load and hash-check first; the schema requirement is enforced
            # only after the plan proves applicable, so stale versions of
            # disabled/out-of-scope plans cannot block unrelated invoices.
            config = config_loader(_version_row_value(row, "name"))
        except PlanVersionValidationError as ex:
            frappe.throw(
                _("Cannot use frozen Commission Plan Version {0}: {1}").format(
                    _version_row_value(row, "name"), str(ex)
                )
            )
        if not config:
            frappe.throw(
                _("Commission Plan Version {0} has no frozen configuration.").format(
                    _version_row_value(row, "name")
                )
            )
        import hashlib as _hl

        canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str)
        if _hl.sha256(canonical.encode("utf-8")).hexdigest() != _version_row_value(row, "config_hash"):
            frappe.throw(
                _(
                    "Commission Plan Version {0} configuration does not match its "
                    "recorded hash."
                ).format(_version_row_value(row, "name"))
            )
        namespace = plan_namespace_from_config(config)
        if _get(namespace, "company") and _get(namespace, "company") != _get(doc, "company"):
            continue
        enabled = _get(namespace, "enabled")
        if enabled is None:
            # Historical configs predate the frozen enabled flag. Use the live
            # flag only to SKIP a disabled plan (never to grant eligibility);
            # an enabled plan with an old schema still fails closed below.
            try:
                enabled = frappe.db.get_value("Commission Plan", plan_name, "enabled")
            except Exception:
                enabled = None
        if enabled is not None and not cint(enabled):
            continue
        if not _matches_scope(namespace, doc):
            continue
        valid_from = _get(namespace, "valid_from")
        valid_to = _get(namespace, "valid_to")
        if doc_date and valid_from and doc_date < getdate(valid_from):
            continue
        if doc_date and valid_to and doc_date > getdate(valid_to):
            continue
        schema_version = _version_row_value(row, "schema_version")
        # Missing/NULL schema is rejected too: an applicable version must
        # prove it was frozen under the current contract.
        if cint(schema_version) != PLAN_VERSION_CONFIG_SCHEMA_VERSION:
            frappe.throw(
                _(
                    "Commission Plan Version {0} uses config schema {1}; current "
                    "processing requires schema {2}. Re-freeze active plans."
                ).format(
                    _version_row_value(row, "name"),
                    schema_version,
                    PLAN_VERSION_CONFIG_SCHEMA_VERSION,
                )
            )
        candidates.append({"config": namespace, "version": row})

    if doc_date is not None and not _is_post_cutover(doc_date, cutover):
        # Legacy pre-cutover policy, applied per plan: live configuration is
        # only used for plans with no version history at all.
        legacy_live = live_plans if live_plans is not None else _load_live_applicable_plans(doc)
        for plan in legacy_live or []:
            if _get(plan, "name") in versioned_plan_names:
                continue
            candidates.append({"config": plan, "version": None})
    # Selection uses the candidates; the unversioned-entitlement guard uses
    # every plan with version history, whether or not its config applied.
    return candidates, versioned_plan_names


def _assert_no_unversioned_entitlement(doc, live_plans, resolved_plan_names, group_path_resolver):
    """Fail closed when a live plan would earn but has no effective version."""
    for item in (_get(doc, "items") or []):
        group_path = (
            group_path_resolver(_get(item, "item_group")) if _get(item, "item_group") else []
        )
        for plan in live_plans or []:
            if _get(plan, "name") in resolved_plan_names:
                continue
            if get_matching_rules(plan, _get(item, "item_code"), _get(item, "item_group"), group_path):
                frappe.throw(
                    _(
                        "No effective Commission Plan Version for {0} on {1}; "
                        "cannot prove the commission agreement for item row {2}."
                    ).format(
                        _get(plan, "name"), _get(doc, "posting_date"), _get(item, "name")
                    )
                )


def _build_external_partner_component(doc, row_name, winners):
    """Build the independent external Sales Partner component, if any.

    The partner pool is invoice-level (Sales Partner on the invoice) and
    uses its own frozen rate, exactly like the legacy external pass; it is
    an independent stack group, never a rule winner.
    """
    partner = _get(doc, "sales_partner")
    if not partner or not winners:
        return None
    # A different plan may win each stack group; the partner pool belongs to
    # the highest-precedence winner whose plan actually allows external
    # beneficiaries (never silently dropped because another group's plan is
    # internal-only).
    external_winners = [
        entry
        for entry in winners.values()
        if (_get(entry[1]["config"], "beneficiary_type") or "Sales Person")
        in ("Sales Partner", "Both")
    ]
    if not external_winners:
        return None
    _key, candidate, rule = min(external_winners, key=lambda entry: entry[0])
    plan = candidate["config"]
    rate = _get(doc, "commission_rate")
    rate_source = None
    # Lookup failures must propagate: treating them as "no rate/supplier"
    # would silently drop or misconfigure partner commission.
    master_rate = frappe.get_cached_value("Sales Partner", partner, "commission_rate")
    if rate is not None:
        rate = flt(rate)
        rate_source = "Sales Invoice"
        if master_rate is not None and flt(master_rate) == rate:
            rate_source = "Sales Partner Master"
    else:
        rate = flt(master_rate)
        rate_source = "Sales Partner Master"
    if rate and (not math.isfinite(rate) or rate < 0 or rate > 100):
        frappe.throw(
            _("Invalid Sales Partner commission rate {0} for {1}.").format(rate, partner)
        )
    if rate <= 0:
        frappe.logger("sales_commission_management").warning(
            "Sales Partner %s on %s has no resolvable commission rate; "
            "no partner commission generated.", partner, _get(doc, "name"),
        )
        return None
    supplier = frappe.get_cached_value("Sales Partner", partner, "supplier")
    version_row = candidate.get("version")
    version_name = _version_row_value(version_row, "name") if version_row is not None else None
    version_hash = _version_row_value(version_row, "config_hash") if version_row is not None else None
    return {
        "attribution_id": build_attribution_id(
            _get(doc, "doctype"),
            _get(doc, "name"),
            row_name,
            _get(plan, "name"),
            version_name,
            # Must be the component's stored rule: validation re-derives the
            # identity from the component fields.
            _get(rule, "name"),
            "EXTERNAL_PARTNER",
        ),
        "plan": _get(plan, "name"),
        "plan_version": version_name,
        "plan_version_hash": version_hash,
        "rule": _get(rule, "name"),
        "stack_group": "EXTERNAL_PARTNER",
        "earning_event": _get(plan, "earning_event") or "On Invoice Submit",
        "beneficiary_type": "Sales Partner",
        "contributors": [],
        "partner": partner,
        "partner_rate": rate,
        "partner_rate_source": rate_source,
        "partner_supplier": supplier,
        "plan_priority": flt(_get(plan, "priority", 0)),
        "scope_rank": _scope_rank(plan),
        "rule_match_type": _get(rule, "match_type") or "All Items",
    }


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


def _employee_for(sales_person):
    if not sales_person:
        return None
    try:
        return frappe.get_cached_value("Sales Person", sales_person, "employee")
    except Exception:
        return None


def _freeze_contributors(doc, plan):
    """Freeze contributor and split-credit allocation for a component."""
    source = _get(plan, "contributor_source") or "Sales Invoice Sales Team"
    rows = []
    if source == "No Internal Contributors":
        return source, rows
    if source == "Plan Contributors":
        for pc in (_get(plan, "contributors") or []):
            ctype = _get(pc, "contributor_type") or "Sales Person"
            sp = _get(pc, "sales_person") if ctype == "Sales Person" else None
            partner = _get(pc, "sales_partner") if ctype == "Sales Partner" else None
            pool_code = _get(pc, "pool_code") or "INTERNAL_SALES"
            if ctype == "Sales Partner" and pool_code == "INTERNAL_SALES":
                # The child-table default is internal; a partner row must not
                # inherit it silently.
                pool_code = "EXTERNAL_PARTNER"
            rows.append(
                {
                    "sales_person": sp,
                    "sales_partner": partner,
                    "employee": _employee_for(sp),
                    "allocated_percentage": flt(_get(pc, "split_percentage", 100.0)),
                    "pool_code": pool_code,
                    "contributor_type": ctype,
                    "commission_rate": flt(_get(pc, "commission_rate")),
                }
            )
    else:
        for st in (_get(doc, "sales_team") or []):
            sp = _get(st, "sales_person")
            rows.append(
                {
                    "sales_person": sp,
                    "sales_partner": None,
                    "employee": _employee_for(sp),
                    "allocated_percentage": flt(_get(st, "allocated_percentage", 0)),
                    "pool_code": "INTERNAL_SALES",
                    "contributor_type": "Sales Person",
                    "commission_rate": 0.0,
                }
            )
    return source, rows


def _default_cost_resolver(doc, item):
    from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
        _company_currency,
        _resolve_cost_for_item,
    )

    company_currency = _company_currency(_get(doc, "company"))
    return _resolve_cost_for_item(
        item,
        doc,
        company_currency,
        cost_snapshot=None,
        require_frozen=False,
        allow_live=True,
    )


def resolve_item_components(
    doc,
    plans=None,
    version_resolver=None,
    cutover_getter=None,
    group_path_resolver=None,
    version_rows=None,
    config_loader=None,
    live_plans=None,
):
    """Resolve per-item plan components for an invoice.

    Post-cutover documents resolve exclusively from frozen Commission Plan
    Versions. ``plans`` (injected plan-like configs) and ``version_resolver``
    remain for legacy/injected callers; ``version_rows``/``config_loader``/
    ``live_plans`` are injectable seams for tests.

    Returns ``{"invoice": {...}, "items": {row: {...}}, "component_count": n}``.
    """
    version_resolver = version_resolver or resolve_effective_plan_version
    cutover_getter = cutover_getter or get_snapshot_required_from
    group_path_resolver = group_path_resolver or _item_group_path
    config_loader = config_loader or get_plan_version_config

    posting_date = _get(doc, "posting_date")
    cutover = cutover_getter()
    doc_date = getdate(posting_date) if posting_date else None

    if plans is not None:
        candidates = [{"config": p, "version": None} for p in _normalize_injected_plans(plans)]
        frozen_mode = False
    else:
        candidates, versioned_plan_names = _discover_frozen_candidates(
            doc, doc_date, cutover, version_rows, config_loader, live_plans
        )
        frozen_mode = True
        if _is_post_cutover(doc_date, cutover):
            live = live_plans if live_plans is not None else _load_live_applicable_plans(doc)
            _assert_no_unversioned_entitlement(
                doc, live, versioned_plan_names, group_path_resolver
            )

    version_cache = {}

    def _version_for(plan_name, candidate):
        if candidate.get("version") is not None:
            row = candidate["version"]
            return {
                "name": _version_row_value(row, "name"),
                "config_hash": _version_row_value(row, "config_hash"),
            }
        if plan_name not in version_cache:
            version_cache[plan_name] = version_resolver(plan_name, posting_date)
        version = version_cache[plan_name]
        if not version and _is_post_cutover(doc_date, cutover):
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
        for candidate in candidates:
            plan = candidate["config"]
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
                    prev_key, prev_candidate, prev_rule = winners[stack_group]
                    if selection_key == prev_key:
                        frappe.throw(
                            _(
                                "Ambiguous commission plan selection for item row {0} in "
                                "stack group {1}: plans {2} and {3} have equal precedence."
                            ).format(
                                row_name, stack_group,
                                _get(prev_candidate["config"], "name"),
                                _get(plan, "name"),
                            )
                        )
                    if selection_key > prev_key:
                        continue
                winners[stack_group] = (selection_key, candidate, rule)

        components = []
        for stack_group in sorted(winners):
            _key, candidate, rule = winners[stack_group]
            plan = candidate["config"]
            version = _version_for(_get(plan, "name"), candidate)
            plan_version = version.get("name") if version else None
            plan_version_hash = version.get("config_hash") if version else None
            contributor_source, contributors = _freeze_contributors(doc, plan)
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
                    "contributor_source": contributor_source,
                    "contributors": contributors,
                    "plan_priority": flt(_get(plan, "priority", 0)),
                    "scope_rank": _scope_rank(plan),
                    "rule_match_type": _get(rule, "match_type") or "All Items",
                }
            )
        _plan_partner_names = {
            _get(rep, "sales_partner")
            for comp in components
            if (_get(comp, "beneficiary_type") or "Sales Person") in ("Sales Partner", "Both")
            for rep in (comp.get("contributors") or [])
            if (_get(rep, "contributor_type") or "Sales Person") == "Sales Partner"
        }
        _partner_component = _build_external_partner_component(doc, row_name, winners)
        if _partner_component and _get(_partner_component, "partner") not in _plan_partner_names:
            components.append(_partner_component)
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


def _find_item(doc, row_name):
    for item in (_get(doc, "items") or []):
        if _get(item, "name") == row_name:
            return item
    return None


def ensure_item_attribution_snapshot(doc):
    """Shared V7 snapshot lifecycle.

    Loads and validates an existing snapshot; returns it unchanged when valid.
    On first creation, locks the source document, builds the snapshot, validates
    it, and persists it once within the source document transaction.

    Idempotent: repeated calls reuse the existing valid snapshot. Never
    replaces a frozen agreement. Fails closed on missing/malformed/incompatible
    historical attribution.

    Does not depend on Commission generation being enabled.
    """
    def _read_raw_snapshot():
        return frappe.db.get_value(
            doc.doctype, doc.name, "commission_attribution_snapshot"
        )

    def _resolve_existing_snapshot():
        existing = load_item_attribution_snapshot(doc)
        if existing:
            return existing
        raw = _read_raw_snapshot()
        if raw:
            frappe.throw(
                _(
                    "{0} {1} already has a non-item-level attribution "
                    "snapshot; item-level generation requires controlled "
                    "resolution of the existing agreement."
                ).format(doc.doctype, doc.name)
            )
        return None

    snapshot = _resolve_existing_snapshot()
    if snapshot is None:
        frappe.db.sql(
            "SELECT name FROM `tab{0}` WHERE name = %s FOR UPDATE".format(doc.doctype),
            (doc.name,),
        )
        snapshot = _resolve_existing_snapshot()
    if snapshot is None:
        snapshot = build_item_attribution_snapshot(doc)
        validate_item_attribution_snapshot(snapshot, doc=doc)
        frappe.db.set_value(
            doc.doctype,
            doc.name,
            "commission_attribution_snapshot",
            frappe.as_json(snapshot),
            update_modified=False,
        )
    return snapshot


def build_item_attribution_snapshot(
    doc,
    cost_resolver=None,
    plans=None,
    version_resolver=None,
    cutover_getter=None,
    group_path_resolver=None,
    version_rows=None,
    config_loader=None,
    live_plans=None,
    dimensions_resolver=None,
):
    """Build the immutable schema-v7 item attribution snapshot (pure).

    One component list per invoice item row and one shared frozen cost
    snapshot per originating row (all components of a row use the same cost
    evidence). ``NO_MATCH`` rows stay explicit so later plan edits cannot
    create retroactive entitlement.

    Every item row also freezes its transaction dimensions (Stage 3) resolved
    as of the posting date, independent of whether the row matched a plan.
    """
    resolved = resolve_item_components(
        doc,
        plans=plans,
        version_resolver=version_resolver,
        cutover_getter=cutover_getter,
        group_path_resolver=group_path_resolver,
        version_rows=version_rows,
        config_loader=config_loader,
        live_plans=live_plans,
    )
    cost_resolver = cost_resolver or _default_cost_resolver
    dimensions_resolver = dimensions_resolver or resolve_transaction_dimensions
    items = {}
    for row_name, row_data in (resolved.get("items") or {}).items():
        item = _find_item(doc, row_name)
        cost_snapshot = None
        dimensions = None
        if item is not None:
            try:
                cost_snapshot = cost_resolver(doc, item)
            except Exception as ex:
                # Never fake a resolved zero cost; record the failure so the
                # frozen-cost consumer fails closed.
                cost_snapshot = {
                    "resolution_status": "Error",
                    "amount_company": None,
                    "reason_code": "snapshot_cost_resolution_failed",
                    "message": str(ex)[:200],
                }
            # Dimensions are mandatory frozen evidence: a resolution failure
            # stops the snapshot instead of freezing an incomplete region.
            dimensions = dimensions_resolver(doc, item)
        items[row_name] = {
            "item_code": row_data.get("item_code"),
            "item_group": row_data.get("item_group"),
            "resolution_status": row_data.get("resolution_status"),
            "components": row_data.get("components") or [],
            "cost_snapshot": cost_snapshot,
            "dimensions": dimensions,
        }
    return {
        "schema_version": ITEM_ATTRIBUTION_SCHEMA_VERSION,
        "invoice": {
            "doctype": _get(doc, "doctype"),
            "name": _get(doc, "name"),
            "posting_date": str(_get(doc, "posting_date") or ""),
            # Frozen for audit: the external partner pool and its rate.
            "sales_partner": _get(doc, "sales_partner"),
            "commission_rate": _get(doc, "commission_rate"),
            # Invoice-level attribution is transaction-wide, not item-specific.
            # Target resolution reads this frozen copy instead of live rows.
            "attribution_granularity": "Invoice",
            "sales_team": [
                {
                    "sales_person": (_get(row, "sales_person") or "").strip(),
                    "allocated_percentage": flt(_get(row, "allocated_percentage")),
                }
                for row in (_get(doc, "sales_team") or [])
                if (_get(row, "sales_person") or "").strip()
            ],
        },
        "cutover": str(resolved["invoice"].get("cutover") or ""),
        "items": items,
    }


def validate_item_attribution_snapshot(snapshot, doc=None, version_validator=None):
    """Validate a schema-v7 item attribution snapshot; returns True.

    Fails closed (frappe.ValidationError) on wrong schema, malformed rows,
    inconsistent NO_MATCH/resolved rows, missing component fields, a tampered
    attribution_id, an invoice identity/row-set mismatch against ``doc``, or a
    Plan Version reference rejected by ``version_validator``.
    """
    if not isinstance(snapshot, dict):
        frappe.throw(_("Item attribution snapshot must be an object."))
    if parse_item_attribution_schema_version(snapshot.get("schema_version")) not in SUPPORTED_ITEM_ATTRIBUTION_VERSIONS:
        frappe.throw(
            _("Unsupported item attribution schema version {0}.").format(
                snapshot.get("schema_version")
            )
        )
    invoice = snapshot.get("invoice") or {}
    if not invoice.get("name") or not invoice.get("doctype"):
        frappe.throw(_("Item attribution snapshot is missing invoice identity."))
    sales_team = invoice.get("sales_team")
    if sales_team is not None:
        if not isinstance(sales_team, list):
            frappe.throw(
                _("Item attribution snapshot invoice sales team must be a list.")
            )
        for team_row in sales_team:
            if not isinstance(team_row, dict) or not (
                team_row.get("sales_person") or ""
            ).strip():
                frappe.throw(
                    _(
                        "Item attribution snapshot invoice sales team row is "
                        "missing Sales Person."
                    )
                )
    items = snapshot.get("items")
    if not isinstance(items, dict) or not items:
        frappe.throw(_("Item attribution snapshot has no item rows."))

    doc_rows = None
    if doc is not None:
        # Exact identity: a snapshot must never be replayed onto another doc.
        if (
            invoice.get("doctype") != _get(doc, "doctype")
            or invoice.get("name") != _get(doc, "name")
        ):
            frappe.throw(
                _("Item attribution snapshot belongs to {0} {1}, not {2} {3}.").format(
                    invoice.get("doctype"), invoice.get("name"),
                    _get(doc, "doctype"), _get(doc, "name"),
                )
            )
        doc_rows = {_get(i, "name") for i in (_get(doc, "items") or [])}
        if set(items.keys()) != doc_rows:
            frappe.throw(
                _(
                    "Item attribution snapshot rows do not exactly match the "
                    "invoice items (snapshot {0}, invoice {1})."
                ).format(sorted(items.keys()), sorted(doc_rows))
            )

    for row_name, row in items.items():
        if doc_rows is not None and row_name not in doc_rows:
            frappe.throw(
                _("Item attribution snapshot row {0} is not an invoice item.").format(row_name)
            )
        status = _get(row, "resolution_status")
        if status not in (STATUS_RESOLVED, STATUS_NO_MATCH):
            frappe.throw(
                _("Item attribution row {0} has invalid resolution status {1}.").format(
                    row_name, status
                )
            )
        dimensions = _get(row, "dimensions")
        if dimensions is not None:
            # Legacy v7 snapshots predate Stage 3 and carry no dimensions;
            # a dimensions block that is present must be complete.
            validate_dimensions_block(
                dimensions, schema_version=snapshot.get("schema_version")
            )
        elif cint(snapshot.get("schema_version")) >= 8:
            frappe.throw(
                _("Item attribution row {0} of schema v8 has no frozen dimensions.").format(
                    row_name
                )
            )
        if dimensions is not None and cint(snapshot.get("schema_version")) >= 8:
            invoice_company = _get(doc, "company") if doc is not None else None
            for seat in dimensions.get("seller_position_assignments") or []:
                if invoice_company and _get(seat, "company") != invoice_company:
                    frappe.throw(
                        _(
                            "Frozen seller seat on row {0} belongs to company {1}, "
                            "not the invoice company {2}."
                        ).format(row_name, _get(seat, "company"), invoice_company)
                    )
        components = _get(row, "components") or []
        if status == STATUS_NO_MATCH and components:
            frappe.throw(
                _("Item attribution row {0} is NO_MATCH but carries components.").format(row_name)
            )
        if status == STATUS_RESOLVED and not components:
            frappe.throw(
                _("Item attribution row {0} is Resolved but has no components.").format(row_name)
            )
        seen_ids = set()
        for component in components:
            for required in _COMPONENT_REQUIRED_FIELDS:
                if _get(component, required) in (None, "", []):
                    if required == "contributors":
                        continue
                    frappe.throw(
                        _("Item attribution component on row {0} is missing {1}.").format(
                            row_name, required
                        )
                    )
            expected_id = build_attribution_id(
                invoice.get("doctype"),
                invoice.get("name"),
                row_name,
                _get(component, "plan"),
                _get(component, "plan_version"),
                _get(component, "rule"),
                _get(component, "stack_group"),
            )
            if _get(component, "attribution_id") != expected_id:
                frappe.throw(
                    _("Item attribution identity mismatch on row {0}.").format(row_name)
                )
            if expected_id in seen_ids:
                frappe.throw(
                    _("Duplicate item attribution component on row {0}.").format(row_name)
                )
            seen_ids.add(expected_id)
            if _get(component, "plan_version") and not _get(component, "plan_version_hash"):
                frappe.throw(
                    _("Item attribution component on row {0} is missing its Plan Version hash.").format(row_name)
                )
            if version_validator is not None:
                try:
                    version_validator(component)
                except Exception as ex:
                    frappe.throw(
                        _("Item attribution Plan Version reference is invalid on row {0}: {1}").format(
                            row_name, str(ex)
                        )
                    )
            if (_get(component, "beneficiary_type") or "Sales Person") == "Sales Partner":
                if not _get(component, "partner") or flt(_get(component, "partner_rate")) <= 0:
                    frappe.throw(
                        _(
                            "External partner component on row {0} is missing "
                            "partner or rate."
                        ).format(row_name)
                    )
            contributors = _get(component, "contributors") or []
            if not isinstance(contributors, list):
                frappe.throw(
                    _("Item attribution contributors on row {0} must be a list.").format(row_name)
                )
            for rep in contributors:
                _ctype = _get(rep, "contributor_type") or "Sales Person"
                if _ctype == "Sales Partner":
                    if not _get(rep, "sales_partner"):
                        frappe.throw(
                            _("Item attribution Sales Partner contributor on row {0} is missing Sales Partner.").format(row_name)
                        )
                elif _ctype == "Sales Person":
                    if not _get(rep, "sales_person"):
                        frappe.throw(
                            _("Item attribution contributor on row {0} is missing Sales Person.").format(row_name)
                        )
                else:
                    frappe.throw(
                        _("Item attribution contributor on row {0} has invalid Contributor Type {1}.").format(
                            row_name, _ctype
                        )
                    )
    return True


def load_item_attribution_snapshot(doc, snapshot_field="commission_attribution_snapshot"):
    """Read and validate a v7 snapshot from ``doc``.

    Returns None for legacy (v6 and earlier) snapshots so the existing legacy
    reader keeps handling them unchanged.
    """
    raw = frappe.db.get_value(_get(doc, "doctype"), _get(doc, "name"), snapshot_field)
    if not raw:
        return None
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        frappe.throw(_("Item attribution snapshot is not valid JSON."))
    if not isinstance(parsed, dict):
        frappe.throw(_("Item attribution snapshot is not an object."))
    raw_version = parsed.get("schema_version")
    schema_version = parse_item_attribution_schema_version(raw_version)
    if schema_version is None:
        frappe.throw(
            _("Item attribution snapshot schema_version {0} is invalid.").format(
                raw_version
            )
        )
    if schema_version > MAX_ITEM_ATTRIBUTION_SCHEMA_VERSION:
        # Unknown future contract: never route it into the legacy reader.
        frappe.throw(
            _("Unsupported item attribution schema version {0}.").format(schema_version)
        )
    if schema_version in LEGACY_ITEM_ATTRIBUTION_VERSIONS:
        # Recognized legacy contract: handled by the legacy reader.
        return None
    if schema_version not in SUPPORTED_ITEM_ATTRIBUTION_VERSIONS:
        # Unversioned or unrecognized is not the same as a known legacy row.
        frappe.throw(
            _("Unsupported item attribution schema version {0}.").format(schema_version)
        )

    def _db_version_validator(component):
        if not _get(component, "plan_version"):
            return
        validate_plan_version_reference(
            plan_name=_get(component, "plan"),
            plan_version=_get(component, "plan_version"),
            plan_version_hash=_get(component, "plan_version_hash"),
            on_date=_get(doc, "posting_date"),
        )

    validate_item_attribution_snapshot(parsed, doc=doc, version_validator=_db_version_validator)
    return parsed

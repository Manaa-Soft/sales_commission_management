# Copyright (c) 2026, Manaa-Soft and contributors
# Stage 2: independent Commission Target Progress ledger.
# Target progress events are KPI measurements, not commission obligations.

from __future__ import annotations

import copy
import hashlib
import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate

from sales_commission_management.sales_commission_management.target_performance import (
    _company_currency,
    _conversion_factor_item_to_uom,
    _item_group_ancestors,
    _resolve_posted_cost,
)


def _json_default(value):
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _canonical_json(payload) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=_json_default)


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def build_progress_event_key(identity_payload: dict) -> str:
    return _sha256_hex(_canonical_json(identity_payload))


def _safe_json(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return _canonical_json(value)


def _target_scope_type(target) -> str:
    if (target.get("item_code") or "").strip():
        return "Item Code"
    if (target.get("item_group") or "").strip():
        return "Item Group"
    return "All Items"


def _target_config_hash(target) -> str:
    payload = {
        "beneficiary_type": target.get("beneficiary_type") or "",
        "sales_person": target.get("sales_person") or "",
        "sales_partner": target.get("sales_partner") or "",
        "item_group": target.get("item_group") or "",
        "item_code": target.get("item_code") or "",
        "target_metric": target.get("target_metric") or "",
        "target_value": flt(target.get("target_value")),
        "target_currency": target.get("target_currency") or "",
        "target_uom": target.get("target_uom") or "",
        "target_credit_method": target.get("target_credit_method") or "",
        "period_type": target.get("period_type") or "",
        "fiscal_year": target.get("fiscal_year") or "",
        "monthly_distribution": target.get("monthly_distribution") or "",
        "scope_type": _target_scope_type(target),
    }
    _basis = (target.get("target_qualification_basis") or "").strip()
    if _basis and _basis != "Target Scope (KPI)":
        # Only a non-default basis enters the hash: pre-upgrade events were
        # hashed without this field and must keep matching as valid evidence.
        payload["target_qualification_basis"] = _basis
    return _sha256_hex(_canonical_json(payload))


def _target_beneficiary(target):
    if target.get("beneficiary_type") == "Sales Person":
        return target.get("sales_person") or ""
    return target.get("sales_partner") or ""


def _is_descendant(sales_person, ancestor):
    if not sales_person or not ancestor:
        return False
    if sales_person == ancestor:
        return True
    try:
        ancestors = frappe.get_ancestors("Sales Person", sales_person) or []
    except Exception:
        ancestors = []
    return ancestor in ancestors


def _get_item_group(item):
    group = getattr(item, "item_group", None)
    if group:
        return group
    item_code = getattr(item, "item_code", None)
    if not item_code:
        return None
    try:
        return frappe.db.get_value("Item", item_code, "item_group")
    except Exception:
        return None


def _item_matches_scope(target, item) -> bool:
    item_code = getattr(item, "item_code", None)
    target_code = (target.get("item_code") or "").strip()
    if target_code:
        return item_code == target_code
    target_group = (target.get("item_group") or "").strip()
    if target_group:
        group = _get_item_group(item)
        if not group:
            return False
        if group == target_group:
            return True
        return target_group in _item_group_ancestors(group)
    return True  # All Items


def _get_source_currency(doc):
    return (
        getattr(doc, "currency", None)
        or getattr(doc, "party_account_currency", None)
        or getattr(doc, "price_list_currency", None)
    )


def _get_source_to_company_rate(doc, company_currency):
    src = _get_source_currency(doc)
    if not src or not company_currency or src == company_currency:
        return 1.0
    rate = getattr(doc, "conversion_rate", None)
    if rate is None:
        # POS/SI naming differences
        rate = getattr(doc, "plc_conversion_rate", None)
    rate = flt(rate)
    return rate if rate else None


def _get_company_to_target_rate(target_currency, company_currency, posting_date):
    if not target_currency or not company_currency or target_currency == company_currency:
        return 1.0
    try:
        from erpnext.setup.utils import get_exchange_rate
        rate = get_exchange_rate(company_currency, target_currency, posting_date)
        return flt(rate) if flt(rate) else None
    except Exception:
        return None


def _load_plan_targets(plan_name: str, raise_on_error=False):
    try:
        if plan_name:
            # Serialize writer/diagnostic reads with plan/target structural edits.
            # The lock is acquired on both write and read-only paths so diagnostic
            # reads are also serialized with structural edits. Lock acquisition
            # failure propagates on write paths (raise_on_error=True) and fails
            # closed (None, []) on read-only paths (raise_on_error=False).
            frappe.db.sql(
                "select name from `tabCommission Plan` where name=%s for update",
                (plan_name,),
            )
        plan = frappe.get_doc("Commission Plan", plan_name)
    except Exception:
        if raise_on_error:
            raise
        return None, []
    targets = []
    for row in (plan.get("targets") or []):
        data = row.as_dict() if hasattr(row, "as_dict") else dict(row)
        data["parent"] = plan.name
        data["parenttype"] = "Commission Plan"
        data["_plan_company"] = getattr(plan, "company", None)
        targets.append(data)
    return plan, targets


def _load_frozen_plan_targets(plan_name: str, plan_version: str):
    """Targets and plan namespace of a frozen Commission Plan Version.

    Historical evidence is read from the version that applied when it was
    created - never from today's plan configuration.
    """
    from sales_commission_management.sales_commission_management import (
        target_resolution,
    )
    from sales_commission_management.sales_commission_management.plan_versioning import (
        get_plan_version_config,
        plan_namespace_from_config,
    )

    config = get_plan_version_config(plan_version, require_current_schema=True)
    if not config:
        frappe.throw(
            _("Frozen plan version {0} of {1} could not be loaded.").format(
                plan_version, plan_name
            )
        )
    plan = plan_namespace_from_config(config)
    targets = target_resolution.load_frozen_targets(
        {"plan": plan, "version": plan_version}
    )
    return plan, targets


def _load_targets_for_original_event(orig_ev, plan_name: str):
    """Original target configuration for a linked return reversal.

    Prefers the frozen plan version stored on the original event. Events that
    predate frozen-version evidence keep the bounded live-plan fallback, which
    still re-checks the stored target config hash before reversing.
    """
    plan_version = (orig_ev.get("plan_version") or "").strip()
    if plan_version:
        return _load_frozen_plan_targets(plan_name, plan_version)
    return _load_plan_targets(plan_name, raise_on_error=True)


_TARGET_PLAN_VERSIONS_FIELD = "commission_target_plan_versions"

_ORIGINAL_CREDIT_EVENT_FIELDS = (
    "name",
    "event_key",
    "commission_plan",
    "plan_version",
    "commission_target_row_id",
    "beneficiary_type",
    "sales_person",
    "sales_partner",
    "beneficiary_allocation_pct",
    "target_credit_method",
    "target_metric",
    "attribution_snapshot",
    "target_config_hash",
)


def _candidates_from_versions(versions):
    from sales_commission_management.sales_commission_management.plan_versioning import (
        get_plan_version_config,
        plan_namespace_from_config,
    )

    candidates = []
    for plan_name in sorted(versions):
        version = versions[plan_name]
        config = get_plan_version_config(version, require_current_schema=True)
        if not config:
            frappe.throw(
                _("Frozen plan version {0} of {1} could not be loaded.").format(
                    version, plan_name
                )
            )
        candidates.append(
            {"plan": plan_namespace_from_config(config), "version": version}
        )
    return candidates


def _field_plan_versions(doc):
    """Plan versions persisted with the invoice, independent of its events."""
    field = _TARGET_PLAN_VERSIONS_FIELD
    doctype = getattr(doc, "doctype", "")
    if not frappe.db.has_column(doctype, field):
        return {}
    raw = frappe.db.get_value(doctype, getattr(doc, "name", ""), field)
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except Exception:
        frappe.throw(
            _("Frozen target plan versions of {0} are unreadable.").format(doc.name)
        )
    versions = {}
    for row in payload or []:
        plan_name = (row.get("plan") or "").strip()
        version = (row.get("version") or "").strip()
        if not plan_name or not version:
            continue
        if plan_name in versions and versions[plan_name] != version:
            frappe.throw(
                _(
                    "Invoice {0} records conflicting versions for plan {1}: "
                    "{2} and {3}."
                ).format(doc.name, plan_name, versions[plan_name], version)
            )
        versions[plan_name] = version
    return versions


def _event_plan_versions(doc):
    """Plan versions recorded on this invoice's target events."""
    rows = frappe.get_all(
        "Commission Target Progress Event",
        filters={
            "source_doctype": getattr(doc, "doctype", None),
            "source_document": getattr(doc, "name", None),
        },
        fields=["commission_plan", "plan_version"],
    )
    versions = {}
    for row in rows or []:
        plan_name = (row.get("commission_plan") or "").strip()
        version = (row.get("plan_version") or "").strip()
        if not plan_name or not version:
            continue
        if plan_name in versions and versions[plan_name] != version:
            frappe.throw(
                _(
                    "Invoice {0} has target progress events from conflicting "
                    "plan versions for plan {1}: {2} and {3}."
                ).format(doc.name, plan_name, versions[plan_name], version)
            )
        versions[plan_name] = version
    return versions


def _frozen_target_plan_versions(doc):
    """Plan versions frozen with this invoice: the persisted set, then events.

    The persisted set is independent of which events a scoped repair touches,
    so sequential row repairs see the same plan set as a full repair. Event
    versions are the bounded compatibility path for evidence created before
    the set was persisted. A disagreement between the two fails closed.
    """
    field_versions = _field_plan_versions(doc)
    event_versions = _event_plan_versions(doc)
    for plan_name in sorted(set(field_versions) & set(event_versions)):
        if field_versions[plan_name] != event_versions[plan_name]:
            frappe.throw(
                _(
                    "Invoice {0} records plan {1} as version {2} but its events "
                    "use {3}."
                ).format(
                    doc.name,
                    plan_name,
                    field_versions[plan_name],
                    event_versions[plan_name],
                )
            )
    versions = dict(event_versions)
    versions.update(field_versions)
    return _candidates_from_versions(versions)


def _persist_target_plan_candidates(doc, candidates):
    """Freeze the resolved target plan set on the invoice (idempotent)."""
    field = _TARGET_PLAN_VERSIONS_FIELD
    doctype = getattr(doc, "doctype", None)
    name = getattr(doc, "name", None)
    if not doctype or not name or not frappe.db.has_column(doctype, field):
        return
    payload = [
        {
            "plan": getattr(candidate.get("plan"), "name", None),
            "version": candidate.get("version"),
        }
        for candidate in candidates or []
        if candidate.get("version")
    ]
    frappe.db.set_value(
        doctype, name, field, _canonical_json(payload), update_modified=False
    )


def _target_plan_candidates(doc):
    """Frozen target-plan versions for this invoice, persisted on first use.

    A document without frozen evidence resolves the applicable versions once
    and persists the set. A document with evidence never rediscovers them.
    """
    frozen = _frozen_target_plan_versions(doc)
    if frozen:
        return frozen
    from sales_commission_management.sales_commission_management import (
        target_resolution,
    )

    candidates = target_resolution.resolve_applicable_plan_versions(doc)
    _persist_target_plan_candidates(doc, candidates)
    return candidates


def _resolve_active_plans_for_doc(doc):
    """Resolve applicable Commission Plan for a source document.

    Uses the same plan eligibility/scope precedence rules as commission generation.
    Returns only the winning plan (same precedence as _resolve_plan) to avoid a
    second interpretation / plan-stacking drift.
    """
    company = getattr(doc, "company", None)
    posting_date = getattr(doc, "posting_date", None) or getattr(doc, "transaction_date", None)
    customer = getattr(doc, "customer", None)
    customer_group = getattr(doc, "customer_group", None)
    territory = getattr(doc, "territory", None)

    if customer and not customer_group:
        customer_group = frappe.db.get_value("Customer", customer, "customer_group")
    if customer and not territory:
        territory = frappe.db.get_value("Customer", customer, "territory")

    # Plan applicability is independent of commission components: a plan with
    # a KPI target but no matching rule must still be reconciled.
    v7_snapshot = _load_v7_item_snapshot(doc)
    if v7_snapshot:
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        return [
            frappe._dict(name=getattr(candidate.get("plan"), "name", None))
            for candidate in target_resolution.resolve_applicable_plan_versions(doc)
        ]

    from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
        get_applicable_commission_plans,
    )

    plans = get_applicable_commission_plans(
        customer=customer,
        customer_group=customer_group,
        territory=territory,
        company=company,
        posting_date=posting_date,
    )
    # Match commission generation: single winning plan by precedence/priority.
    return plans[:1]


def _source_sales_person_allocations(doc):
    """Return {sales_person: allocated_percentage or None} from source document sales team."""
    out = {}
    for row in (doc.get("sales_team") or []):
        sp = (row.get("sales_person") or "").strip()
        if not sp:
            continue
        pct = _pct_or_none(row.get("allocated_percentage"))
        if pct is None:
            # Preserve unknown; do not coerce to 0.0.
            out[sp] = None
        else:
            prev = out.get(sp)
            if prev is None and sp in out:
                out[sp] = None
            else:
                out[sp] = flt(prev or 0.0) + flt(pct)
    return out


def _source_sales_partner(doc):
    """Return partner attribution info without substituting commission rate as allocation."""
    partner = (getattr(doc, "sales_partner", None) or "").strip()
    if not partner:
        return None
    # commission_rate is a commission rate, not a sales-allocation percentage.
    # Presence is recorded; allocated_share_percent is only set when a genuine
    # allocation percentage is known.
    return {
        "sales_partner": partner,
        "allocated_percentage": None,
        "allocation_source": "invoice_partner_presence",
    }


def _pct_or_none(value):
    if value is None or value == "":
        return None
    return flt(value)


def _plan_contributor_allocations(plan):
    """Return sales-person allocations from plan contributors.

    External Sales Partners are sourced exclusively from the Sales Invoice, so
    any Sales Partner rows in Plan Contributors are ignored here.
    """
    sp_out = {}
    for pc in (plan.get("contributors") or []):
        ctype = (getattr(pc, "contributor_type", None) or "Sales Person").strip()
        if ctype == "Sales Partner":
            # Plan Contributors may only carry internal Sales Persons.
            continue
        pct = _pct_or_none(getattr(pc, "split_percentage", None))
        sales_person = (getattr(pc, "sales_person", None) or "").strip()
        if sales_person:
            if pct is None:
                sp_out[sales_person] = None
            else:
                prev = sp_out.get(sales_person)
                sp_out[sales_person] = (None if prev is None and sales_person in sp_out else flt(prev or 0.0) + pct)
    return sp_out, None


def _load_invoice_attribution_snapshot(doc):
    """Load frozen attribution snapshot.

    Distinguish absent snapshot (safe fallback for legacy docs) from malformed
    snapshot (fail closed; do not fallback to live attribution).
    """
    dt = getattr(doc, "doctype", "Sales Invoice")
    name = getattr(doc, "name", None)
    try:
        has_col = bool(frappe.db.has_column(dt, "commission_attribution_snapshot"))
    except Exception as e:
        frappe.throw(_("Cannot verify commission attribution snapshot column for {0}: {1}").format(name, e))
    if not has_col:
        return None
    try:
        raw = frappe.db.get_value(dt, name, "commission_attribution_snapshot")
    except Exception as e:
        frappe.throw(_("Cannot read commission attribution snapshot for {0}: {1}").format(name, e))
    if not raw:
        return None  # truly absent (legacy/no-snapshot doc)

    from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
        _load_invoice_attribution,
    )
    parsed = _load_invoice_attribution(doc, required=False)
    if not isinstance(parsed, dict):
        frappe.throw(
            _("Commission attribution snapshot exists but is unreadable/invalid for {0}; refusing to fall back to live attribution.")
            .format(name)
        )
    return parsed


def _attribution_from_snapshot(snapshot):
    if not snapshot or not isinstance(snapshot, dict):
        return None
    sp_out = {}
    # External Sales Partners are sourced EXCLUSIVELY from the invoice-level
    # snapshot field (invoice_partner). Any Sales Partner rows present in the
    # contributor list (legacy data) are ignored so target progress and
    # commission generation agree on the external beneficiary.
    for c in (snapshot.get("contributors") or []):
        if not isinstance(c, dict):
            continue
        ctype = (c.get("contributor_type") or "Sales Person").strip()
        if ctype == "Sales Partner":
            # Legacy contributor rows carrying an external partner are not
            # authoritative; the invoice_partner field is the single source.
            continue
        pct = _pct_or_none(c.get("allocated_percentage"))
        sales_person = (c.get("sales_person") or "").strip()
        if sales_person:
            if pct is None:
                sp_out[sales_person] = None
            else:
                prev = sp_out.get(sales_person)
                sp_out[sales_person] = (None if prev is None and sales_person in sp_out else flt(prev or 0.0) + pct)

    if "invoice_partner" in snapshot:
        snap_partner = (snapshot.get("invoice_partner") or "").strip()
    else:
        # Compatibility with older snapshots that used the legacy key.
        snap_partner = (snapshot.get("sales_partner") or "").strip()
    partner = None
    if snap_partner:
        partner = {
            "sales_partner": snap_partner,
            "allocated_percentage": None,
            "allocation_source": "snapshot_partner_presence",
        }
    return {"sales_person_allocations": sp_out, "partner_info": partner, "source": "snapshot"}


def _partner_allocation(partner, ordered_components, plan_has_partner):
    """Frozen partner allocation for one item and plan.

    Reads the allocated share from the frozen components: a Sales Partner
    contributor's split percentage, or - when the plan's external partner
    component owns the eligible partner pool - the whole pool share. Mere
    partner presence yields no percentage, and the Sales Partner commission
    rate is never an allocation.
    """
    for component in ordered_components:
        total = 0.0
        has_row = False
        unknown = False
        for contributor in component.get("contributors") or []:
            if (contributor.get("contributor_type") or "Sales Person") != "Sales Partner":
                continue
            if (contributor.get("sales_partner") or "").strip() != partner:
                continue
            has_row = True
            pct = _pct_or_none(contributor.get("allocated_percentage"))
            if pct is None:
                unknown = True
            else:
                total += flt(pct)
        if not has_row:
            continue
        source = "frozen_partner_contributor:{0}".format(
            component.get("attribution_id") or component.get("stack_group") or ""
        )
        if unknown:
            return {
                "sales_partner": partner,
                "allocated_percentage": None,
                "allocation_source": source,
            }
        return {
            "sales_partner": partner,
            "allocated_percentage": total,
            "allocation_source": source,
        }
    if plan_has_partner:
        # The single external partner component owns the eligible partner
        # pool: the share is the whole pool, never the whole invoice.
        return {
            "sales_partner": partner,
            "allocated_percentage": 100.0,
            "allocation_source": "external_partner_pool",
        }
    return {
        "sales_partner": partner,
        "allocated_percentage": None,
        "allocation_source": "snapshot_partner_presence",
    }


def _resolve_source_attribution(doc, plan=None, item=None):
    """Resolve beneficiary attribution consistently with commission engine.

    Prefers frozen invoice attribution snapshot when present. Falls back to plan
    contributor source or invoice sales team. Never treats Sales Partner commission
    rate as an allocated share percentage.
    """
    v7_snapshot = _load_v7_item_snapshot(doc)
    if v7_snapshot:
        # Per-component attribution: when a plan is requested, only that
        # plan's frozen components may credit its targets (a Sales Person of
        # another plan must never match). When an item is given, only that
        # item row's components are considered, so the stored attribution id
        # is the one for that item. Without either, aggregate for
        # invoice-level callers, counting each Sales Person once.
        plan_name = getattr(plan, "name", None) if plan is not None else None
        all_components = []
        for row in (v7_snapshot.get("items") or {}).values():
            if row.get("resolution_status") != "Resolved":
                continue
            all_components.extend(row.get("components") or [])
        item_name = getattr(item, "name", None) if item is not None else None
        if item_name:
            row = (v7_snapshot.get("items") or {}).get(item_name) or {}
            item_components = (
                row.get("components") or []
                if row.get("resolution_status") == "Resolved"
                else []
            )
        else:
            item_components = all_components
        components = [
            c for c in item_components if not plan_name or c.get("plan") == plan_name
        ]
        # Deterministic primary component when one item has several stack
        # groups of the same plan: BASE first, then stack group and id. The
        # target event is still credited once per target/item.
        ordered = sorted(
            components,
            key=lambda c: (
                0 if (c.get("stack_group") or "") == "BASE" else 1,
                c.get("stack_group") or "",
                c.get("attribution_id") or "",
            ),
        )
        sp_out = {}
        for component in ordered:
            for contributor in component.get("contributors") or []:
                sp = (contributor.get("sales_person") or "").strip()
                if sp and sp not in sp_out:
                    sp_out[sp] = _pct_or_none(contributor.get("allocated_percentage"))
        partner = ((v7_snapshot.get("invoice") or {}).get("sales_partner") or "").strip()
        partner_info = None
        if partner:
            invoice_has_partner = any(
                (c.get("beneficiary_type") or "") == "Sales Partner" for c in all_components
            )
            plan_has_partner = any(
                (c.get("beneficiary_type") or "") == "Sales Partner" for c in ordered
            )
            # The invoice-level fallback requires the current item to be
            # attributed to this plan: otherwise a partner target with "All
            # Items" scope could be credited by an item the plan never touched.
            if plan_name is None or (
                ordered and (plan_has_partner or not invoice_has_partner)
            ):
                partner_info = _partner_allocation(partner, ordered, plan_has_partner)
        first = ordered[0] if ordered else {}
        return {
            "sales_person_allocations": sp_out,
            "partner_info": partner_info,
            "source": "snapshot_v7",
            "plan_version": first.get("plan_version"),
            "attribution_id": first.get("attribution_id"),
            "component_ids": [c.get("attribution_id") for c in ordered],
        }

    snapshot = _load_invoice_attribution_snapshot(doc)
    # Ambiguous legacy snapshots are flagged for review. Do not silently
    # reinterpret them as authoritative invoice Sales Team allocations, and
    # do not silently fall back to live/plan attribution. Surface an explicit
    # unresolved/review outcome instead.
    if isinstance(snapshot, dict) and snapshot.get("_ambiguous_legacy"):
        return {
            "sales_person_allocations": {},
            "partner_info": None,
            "source": "ambiguous_unresolved",
            "_ambiguous_legacy": True,
        }
    snap_attr = _attribution_from_snapshot(snapshot)
    if snap_attr:
        return snap_attr

    contributor_source = ((plan.get("contributor_source") if plan else None) or "").strip()
    _allowed_cs = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")
    if contributor_source not in _allowed_cs and plan is not None:
        # Default to Sales Invoice Sales Team (Plan Contributors is an
        # explicit, exceptional choice).
        contributor_source = "Sales Invoice Sales Team"
    if contributor_source == "Plan Contributors" and plan:
        sp_out, _ = _plan_contributor_allocations(plan)
        # Sales Partner attribution is sourced independently from the Sales
        # Invoice, even for Plan Contributors plans.
        partner = _source_sales_partner(doc)
        return {"sales_person_allocations": sp_out, "partner_info": partner, "source": "plan_contributors"}
    if contributor_source == "No Internal Contributors":
        return {"sales_person_allocations": {}, "partner_info": _source_sales_partner(doc), "source": "no_internal_contributors"}

    return {
        "sales_person_allocations": _source_sales_person_allocations(doc),
        "partner_info": _source_sales_partner(doc),
        "source": "sales_team",
    }


def _throw_if_ambiguous_attribution(attribution, doc):
    """Enforce the unresolved/ambiguous attribution policy for all callers.

    Raises when attribution is ambiguous_unresolved or carries the
    _ambiguous_legacy marker. Shared by invoice, collection, and return
    fallback target-progress paths so policy is identical.
    """
    if isinstance(attribution, dict) and (
        attribution.get("source") == "ambiguous_unresolved"
        or attribution.get("_ambiguous_legacy")
    ):
        frappe.throw(
            _("Commission attribution snapshot for {0} is ambiguous/unresolved. "
              "Review and resolve the historical attribution before generating "
              "target progress.").format(getattr(doc, "name", None))
        )


def _beneficiary_allocation_for_target(target, sp_allocs: dict, partner_info):
    btype = target.get("beneficiary_type")
    if btype == "Sales Partner":
        if not partner_info:
            return 0.0, []
        if partner_info.get("sales_partner") == target.get("sales_partner"):
            alloc_pct = partner_info.get("allocated_percentage")
            matched = [{
                "sales_partner": partner_info.get("sales_partner"),
                "allocated_percentage": alloc_pct,
                "allocation_source": partner_info.get("allocation_source"),
            }]
            # None means partner exists but no genuine allocation percentage was provided.
            return (None if alloc_pct is None else flt(alloc_pct)), matched
        return 0.0, []
    # Sales Person
    target_sp = (target.get("sales_person") or "").strip()
    if not target_sp:
        return 0.0, []
    matched = []
    total = 0.0
    has_unknown = False
    for sp, pct in sp_allocs.items():
        if _is_descendant(sp, target_sp):
            matched.append({"sales_person": sp, "allocated_percentage": pct})
            if pct is None:
                has_unknown = True
            else:
                total += flt(pct)
    if has_unknown:
        # Genuine allocation percentage required for Allocated Share; do not guess.
        return None, matched
    return total, matched


def _metric_source_amount(doc, item, target_metric):
    qty = flt(getattr(item, "qty", None))
    net_amount = getattr(item, "net_amount", None)
    if net_amount is None:
        net_amount = flt(getattr(item, "rate", None)) * qty
    net_amount = flt(net_amount)
    if target_metric == "Quantity":
        return {"status": "Complete", "source_amount": net_amount, "source_quantity": qty}
    if target_metric == "Net Sales":
        return {"status": "Complete", "source_amount": net_amount, "source_quantity": qty}
    if target_metric == "Collected Net Sales":
        # Collection progress is generated from allocation events, not invoice submit.
        return {"status": "Incomplete", "source_amount": net_amount, "source_quantity": qty, "reason": "collected_net_sales_requires_allocation_event"}
    if target_metric in ("Gross Profit", "Net Profit"):
        company = getattr(doc, "company", None)
        company_currency = _company_currency(company)
        posted_cost = _resolve_posted_cost(item, company, company_currency, doc=doc)
        if posted_cost is None:
            return {"status": "Incomplete", "source_amount": None, "source_quantity": qty, "reason": "missing_posted_cogs"}
        src_currency = _get_source_currency(doc) or company_currency
        if src_currency == company_currency:
            net_amount_company = flt(net_amount)
            src_to_company = 1.0
        else:
            src_to_company = _get_source_to_company_rate(doc, company_currency)
            if src_to_company is None:
                return {
                    "status": "Incomplete",
                    "source_amount": None,
                    "source_quantity": qty,
                    "reason": "missing_source_to_company_fx",
                }
            net_amount_company = flt(net_amount) * flt(src_to_company)
        gp_company = flt(net_amount_company) - flt(posted_cost)
        # Stage 2: preserve existing app metric definition; Net Profit currently uses COGS-based
        # approximation where full expense allocation is unavailable. Mark incomplete when we cannot
        # prove a distinct net-profit figure beyond GP evidence.
        if target_metric == "Net Profit":
            return {
                "status": "Incomplete",
                "source_amount": gp_company,
                "source_quantity": qty,
                "reason": "net_profit_definition_pending",
                "source_currency": company_currency,
                "source_to_company_exchange_rate": 1.0,
            }
        return {
            "status": "Complete",
            "source_amount": gp_company,
            "source_quantity": qty,
            "posted_cost": posted_cost,
            "source_currency": company_currency,
            "source_to_company_exchange_rate": 1.0,
        }
    return {"status": "Incomplete", "source_amount": None, "source_quantity": qty, "reason": "unsupported_metric"}


def _compute_credited_value(target, metric_result, allocation_pct, doc):
    status = metric_result.get("status")
    metric = target.get("target_metric")
    company = getattr(doc, "company", None)
    company_currency = _company_currency(company)
    src_currency = metric_result.get("source_currency") or _get_source_currency(doc) or company_currency
    posting_date = getattr(doc, "posting_date", None) or getattr(doc, "transaction_date", None)

    result = {
        "calculation_status": status,
        "source_currency": src_currency,
        "source_amount": metric_result.get("source_amount"),
        "company_currency": company_currency,
        "company_currency_amount": None,
        "target_currency": target.get("target_currency") or company_currency,
        "credited_amount": None,
        "source_to_company_exchange_rate": None,
        "company_to_target_exchange_rate": None,
        "exchange_rate_date": getdate(posting_date) if posting_date else None,
        "source_quantity": metric_result.get("source_quantity"),
        "source_uom": metric_result.get("source_uom"),
        "target_uom": target.get("target_uom"),
        "credited_quantity": None,
        "reason": metric_result.get("reason"),
    }

    if metric == "Quantity":
        # quantity conversion (item UOM -> target UOM)
        item = metric_result.get("_item")
        source_uom = metric_result.get("source_uom") or (getattr(item, "uom", None) if item else None) or (getattr(item, "stock_uom", None) if item else None)
        target_uom = target.get("target_uom")
        qty = flt(metric_result.get("source_quantity"))
        if not target_uom or not source_uom:
            result["calculation_status"] = "Incomplete"
            result["reason"] = "missing_source_or_target_uom"
            result["source_uom"] = source_uom
            return result
        if source_uom == target_uom:
            factor = 1.0
        else:
            factor = _conversion_factor_item_to_uom(getattr(item, "item_code", None) if item else None, source_uom, target_uom)
        if factor is None:
            result["calculation_status"] = "Incomplete"
            result["reason"] = "missing_uom_conversion"
            result["source_uom"] = source_uom
            return result
        credited_qty = qty * flt(factor)
        if (target.get("target_credit_method") or "Full Value") == "Allocated Share":
            credited_qty = credited_qty * flt(allocation_pct) / 100.0
        result["credited_quantity"] = credited_qty
        result["source_uom"] = source_uom
        # Monetary conversion is not applicable for Quantity targets.
        result["company_currency_amount"] = None
        result["credited_amount"] = None
        result["source_to_company_exchange_rate"] = None
        result["company_to_target_exchange_rate"] = None
        result["calculation_status"] = "Complete"
        return result

    # Monetary
    if status != "Complete":
        return result
    source_amount = flt(metric_result.get("source_amount"))
    if (target.get("target_credit_method") or "Full Value") == "Allocated Share":
        source_amount = source_amount * flt(allocation_pct) / 100.0

    src_to_company = metric_result.get("source_to_company_exchange_rate")
    if src_to_company is None:
        src_to_company = _get_source_to_company_rate(doc, company_currency)
    if src_to_company is None:
        result["calculation_status"] = "Incomplete"
        result["reason"] = "missing_source_to_company_fx"
        return result
    company_amount = flt(source_amount) * flt(src_to_company)

    target_currency = target.get("target_currency") or company_currency
    company_to_target = _get_company_to_target_rate(target_currency, company_currency, posting_date)
    if company_to_target is None:
        result["calculation_status"] = "Incomplete"
        result["reason"] = "missing_company_to_target_fx"
        result["source_to_company_exchange_rate"] = src_to_company
        result["company_currency_amount"] = company_amount
        return result

    result["source_to_company_exchange_rate"] = src_to_company
    result["company_currency_amount"] = company_amount
    result["company_to_target_exchange_rate"] = company_to_target
    result["target_currency"] = target_currency
    result["credited_amount"] = flt(company_amount) * flt(company_to_target)
    result["calculation_status"] = "Complete"
    return result


def _immutable_payload_for_compare(doc):
    # Compare immutable business fields; ignore DB metadata.
    fields = [
        "event_key","source_event_key","event_type","calculation_status","posting_date","company",
        "commission_plan","commission_target_row_id","beneficiary_type","sales_person","sales_partner",
        "source_doctype","source_document","source_row","source_payment_entry","source_payment_reference",
        "source_collection_allocation_event","target_metric","source_currency","source_amount","company_currency",
        "company_currency_amount","target_currency","credited_amount","source_to_company_exchange_rate",
        "company_to_target_exchange_rate","exchange_rate_date","source_quantity","source_uom","target_uom",
        "credited_quantity","target_credit_method","beneficiary_allocation_pct","target_value_snapshot",
        "target_period_type","target_fiscal_year","target_monthly_distribution","target_scope_type",
        "target_item_group","target_item_code","target_config_hash","is_reversal","reverses_event",
        "attribution_snapshot","calculation_snapshot",
    ]
    out = {}
    try:
        meta = frappe.get_meta("Commission Target Progress Event")
    except Exception:
        meta = None
    for f in fields:
        v = doc.get(f)
        # Compare in persisted form: Frappe stores an unset Float/Currency/Percent/Int
        # as 0 (not NULL) on insert, so normalize None to 0 for those field types.
        if meta is not None:
            try:
                df = meta.get_field(f)
            except Exception:
                df = None
            if df is not None and getattr(df, "fieldtype", None) in ("Float", "Currency", "Percent", "Int"):
                if v is None:
                    v = 0
        if isinstance(v, float):
            # normalize float noise for comparison
            out[f] = round(v, 9)
        else:
            out[f] = v
    return out


def insert_progress_event(payload: dict):
    event_key = (payload.get("event_key") or "").strip()
    if not event_key:
        frappe.throw(_("Progress event key is required."))

    def _compare_existing(existing_name):
        existing = frappe.get_doc("Commission Target Progress Event", existing_name)
        existing_cmp = _immutable_payload_for_compare(existing)
        new_cmp = _immutable_payload_for_compare(frappe._dict(payload))
        # compare only keys present in payload; existing has full set
        diffs = {}
        for k, v in new_cmp.items():
            if k not in existing_cmp:
                continue
            if existing_cmp.get(k) != v:
                diffs[k] = {"existing": existing_cmp.get(k), "new": v}
        if diffs:
            frappe.log_error(title="Commission Target Progress Event conflict", message=_canonical_json({"event_key": event_key, "diffs": diffs}))
            frappe.throw(_("Commission Target Progress Event integrity conflict for {0}.").format(event_key))
        return existing

    existing_name = frappe.db.exists("Commission Target Progress Event", event_key)
    if existing_name:
        return _compare_existing(existing_name)

    doc = frappe.get_doc({"doctype": "Commission Target Progress Event", **payload})
    doc.flags.ignore_permissions = True
    try:
        doc.insert(ignore_permissions=True)
        return doc
    except frappe.DuplicateEntryError:
        existing_name = frappe.db.exists("Commission Target Progress Event", event_key)
        if not existing_name:
            raise
        return _compare_existing(existing_name)


def _build_invoice_event_payload(doc, item, target, plan_name, allocation_pct, matched_sources, sign=1, event_type="Invoice Credit", source_event_key=None, reverses_event=None):
    metric = target.get("target_metric")
    metric_result = _metric_source_amount(doc, item, metric)
    metric_result["_item"] = item
    metric_result["source_uom"] = getattr(item, "uom", None) or getattr(item, "stock_uom", None)
    credit = _compute_credited_value(target, metric_result, allocation_pct, doc)
    # apply sign for returns/reversals
    if credit.get("credited_amount") is not None:
        credit["credited_amount"] = flt(credit["credited_amount"]) * sign
    if credit.get("credited_quantity") is not None:
        credit["credited_quantity"] = flt(credit["credited_quantity"]) * sign
    if credit.get("company_currency_amount") is not None:
        credit["company_currency_amount"] = flt(credit["company_currency_amount"]) * sign
    if credit.get("source_amount") is not None:
        credit["source_amount"] = flt(credit["source_amount"]) * sign

    source_row = getattr(item, "name", None) or ""
    source_doctype = getattr(doc, "doctype", "Sales Invoice")
    source_document = getattr(doc, "name", "")
    if not source_event_key:
        source_event_key = build_progress_event_key({
            "source_doctype": source_doctype,
            "source_document": source_document,
            "source_row": source_row,
            "event_family": event_type,
        })

    identity = {
        "company": getattr(doc, "company", None) or "",
        "plan": plan_name or "",
        "target_row_id": target.get("name") or "",
        "target_beneficiary_type": target.get("beneficiary_type") or "",
        "target_beneficiary": _target_beneficiary(target),
        "source_doctype": source_doctype,
        "source_document": source_document,
        "source_row": source_row,
        "event_type": event_type,
        "source_event_key": source_event_key,
    }
    event_key = build_progress_event_key(identity)
    payload = {
        "doctype": "Commission Target Progress Event",
        "event_key": event_key,
        "source_event_key": source_event_key,
        "event_type": event_type,
        "calculation_status": credit.get("calculation_status") or "Incomplete",
        "posting_date": getdate(getattr(doc, "posting_date", None) or getattr(doc, "transaction_date", None)),
        "company": getattr(doc, "company", None),
        "commission_plan": plan_name,
        "commission_target_row_id": target.get("name"),
        "beneficiary_type": target.get("beneficiary_type"),
        "sales_person": target.get("sales_person") if target.get("beneficiary_type") == "Sales Person" else None,
        "sales_partner": target.get("sales_partner") if target.get("beneficiary_type") == "Sales Partner" else None,
        "source_doctype": source_doctype,
        "source_document": source_document,
        "source_row": source_row,
        "target_metric": metric,
        "source_currency": credit.get("source_currency"),
        "source_amount": credit.get("source_amount"),
        "company_currency": credit.get("company_currency"),
        "company_currency_amount": credit.get("company_currency_amount"),
        "target_currency": credit.get("target_currency"),
        "credited_amount": credit.get("credited_amount"),
        "source_to_company_exchange_rate": credit.get("source_to_company_exchange_rate"),
        "company_to_target_exchange_rate": credit.get("company_to_target_exchange_rate"),
        "exchange_rate_date": credit.get("exchange_rate_date"),
        "source_quantity": credit.get("source_quantity"),
        "source_uom": credit.get("source_uom") or getattr(item, "uom", None) or getattr(item, "stock_uom", None),
        "target_uom": credit.get("target_uom"),
        "credited_quantity": credit.get("credited_quantity"),
        "target_credit_method": target.get("target_credit_method") or "Full Value",
        "beneficiary_allocation_pct": flt(allocation_pct),
        "target_value_snapshot": flt(target.get("target_value")),
        "target_period_type": target.get("period_type"),
        "target_fiscal_year": target.get("fiscal_year"),
        "target_monthly_distribution": target.get("monthly_distribution"),
        "target_scope_type": _target_scope_type(target),
        "target_item_group": target.get("item_group"),
        "target_item_code": target.get("item_code"),
        "target_config_hash": _target_config_hash(target),
        "is_reversal": 1 if (sign < 0 or event_type in ("Return Reversal", "Cancellation Reversal", "Collection Reversal")) else 0,
        "reverses_event": reverses_event,
        "attribution_snapshot": _safe_json(matched_sources),
        "calculation_snapshot": _safe_json({
            "metric_result": {k: v for k, v in metric_result.items() if k != "_item"},
            "credit": credit,
            "sign": sign,
        }),
    }
    return payload


def _load_v7_item_snapshot(doc):
    """Return the v7 item attribution snapshot, or None for legacy documents."""
    from sales_commission_management.sales_commission_management.item_attribution import (
        load_item_attribution_snapshot,
    )

    return load_item_attribution_snapshot(doc)


def _attribution_from_v7_component(component, snapshot, include_partner=True):
    """Map one frozen v7 component to the target-progress attribution shape."""
    sp_out = {}
    for contributor in (component.get("contributors") or []):
        sp = (contributor.get("sales_person") or "").strip()
        if not sp:
            continue
        pct = _pct_or_none(contributor.get("allocated_percentage"))
        if sp in sp_out:
            prev = sp_out[sp]
            sp_out[sp] = None if (prev is None or pct is None) else flt(prev) + flt(pct)
        else:
            sp_out[sp] = pct
    partner_info = None
    if include_partner:
        partner = ((snapshot.get("invoice") or {}).get("sales_partner") or "").strip()
        if partner:
            is_partner_component = (component.get("beneficiary_type") or "") == "Sales Partner"
            partner_info = {
                "sales_partner": partner,
                # A partner component owns the whole eligible partner pool;
                # never substitute the Sales Partner commission rate here.
                "allocated_percentage": 100.0 if is_partner_component else None,
                "allocation_source": (
                    "external_partner_pool" if is_partner_component else "snapshot_partner_presence"
                ),
            }
    return {
        "sales_person_allocations": sp_out,
        "partner_info": partner_info,
        "source": "snapshot_v7",
        "plan_version": component.get("plan_version"),
        "attribution_id": component.get("attribution_id"),
    }


def _collect_target_events_for_attribution(
    doc,
    item,
    plan,
    targets,
    attribution,
    *,
    sign=1,
    event_type="Invoice Credit",
    source_event_key_prefix=None,
):
    """Build target progress events for one item under one frozen attribution."""
    sp_allocs = attribution.get("sales_person_allocations") or {}
    partner_info = attribution.get("partner_info")
    events = []
    for target in targets:
        if (target.get("target_metric") or "") == "Collected Net Sales":
            # Collection progress is generated only from allocation events.
            continue
        if not _item_matches_scope(target, item):
            continue
        # metric is on target; no CE/rule dependency
        allocation_pct, matched_sources = _beneficiary_allocation_for_target(target, sp_allocs, partner_info)
        if not matched_sources:
            continue
        # For Full Value, credit is full value per target (allocation snapshot kept for audit)
        credit_method = (target.get("target_credit_method") or "Full Value")
        if credit_method == "Allocated Share":
            if allocation_pct is None:
                # Genuine allocation percentage required; do not substitute commission rate.
                effective_pct = 0.0
                missing_alloc_reason = "missing_genuine_allocation_percentage"
            else:
                effective_pct = flt(allocation_pct)
                missing_alloc_reason = None
        else:
            effective_pct = 100.0
            missing_alloc_reason = None
        payload = _build_invoice_event_payload(
            doc, item, target, plan.name, effective_pct, matched_sources,
            sign=sign, event_type=event_type,
            source_event_key=None, reverses_event=None,
        )
        if missing_alloc_reason:
            payload["calculation_status"] = "Incomplete"
            snap = {}
            try:
                snap = json.loads(payload.get("calculation_snapshot") or "{}")
            except Exception:
                snap = {}
            snap["allocation_reason"] = missing_alloc_reason
            payload["calculation_snapshot"] = _safe_json(snap)
            # Preserve source evidence; null only credited/derived values.
            payload["credited_amount"] = None
            payload["credited_quantity"] = None
            payload["company_currency_amount"] = None
        # make source_event_key stable across retries but distinct per event type family
        if source_event_key_prefix:
            payload["source_event_key"] = build_progress_event_key({
                "prefix": source_event_key_prefix,
                "source_doctype": payload["source_doctype"],
                "source_document": payload["source_document"],
                "source_row": payload["source_row"],
                "target_row_id": payload["commission_target_row_id"],
            })
            identity = {
                "company": payload["company"] or "",
                "plan": payload["commission_plan"] or "",
                "target_row_id": payload["commission_target_row_id"] or "",
                "target_beneficiary_type": payload["beneficiary_type"] or "",
                "target_beneficiary": _target_beneficiary({"beneficiary_type": payload["beneficiary_type"], "sales_person": payload.get("sales_person"), "sales_partner": payload.get("sales_partner")}),
                "source_doctype": payload["source_doctype"],
                "source_document": payload["source_document"],
                "source_row": payload["source_row"] or "",
                "event_type": payload["event_type"],
                "source_event_key": payload["source_event_key"],
            }
            payload["event_key"] = build_progress_event_key(identity)
        payload["plan_version"] = attribution.get("plan_version")
        payload["attribution_id"] = attribution.get("attribution_id")
        payload["attribution_source"] = attribution.get("source")
        payload["attribution_granularity"] = attribution.get("attribution_granularity")
        events.append(payload)
    return events


def _iter_invoice_target_events(doc, sign=1, event_type="Invoice Credit", source_event_key_prefix=None):
    v7_snapshot = _load_v7_item_snapshot(doc)
    if v7_snapshot:
        from sales_commission_management.sales_commission_management import (
            target_resolution,
        )

        events = []
        invoice_snapshot = v7_snapshot.get("invoice") or {}
        for candidate in _target_plan_candidates(doc):
            plan = candidate.get("plan")
            version_name = candidate.get("version")
            if plan is None:
                continue
            targets = target_resolution.load_frozen_targets(candidate)
            if not targets:
                continue
            attribution = target_resolution.resolve_target_beneficiaries(
                doc, plan, invoice_snapshot=invoice_snapshot
            )
            _throw_if_ambiguous_attribution(attribution, doc)
            for item in (doc.get("items") or []):
                if not getattr(item, "item_code", None):
                    continue
                row = (v7_snapshot.get("items") or {}).get(getattr(item, "name", None))
                item_targets = target_resolution.qualify_targets_for_item(
                    plan,
                    targets,
                    item,
                    snapshot_row=row if row is not None else {},
                    plan_version=version_name,
                )
                if not item_targets:
                    continue
                item_attribution = dict(attribution)
                item_attribution["plan_version"] = version_name
                events.extend(
                    _collect_target_events_for_attribution(
                        doc, item, plan, item_targets, item_attribution,
                        sign=sign, event_type=event_type,
                        source_event_key_prefix=source_event_key_prefix,
                    )
                )
        return events

    plans = _resolve_active_plans_for_doc(doc)
    if not plans:
        return []

    events = []
    for plan_meta in plans:
        plan, targets = _load_plan_targets(plan_meta.get("name"), raise_on_error=True)
        if not plan or not targets:
            continue
        attribution = _resolve_source_attribution(doc, plan=plan)
        _throw_if_ambiguous_attribution(attribution, doc)
        for item in (doc.get("items") or []):
            if not getattr(item, "item_code", None):
                continue
            # Qualification basis: "Matched Commission Component" targets
            # only credit items the owning plan has an applicable rule for.
            # Rule matching is the authority; the eventual Commission Entry
            # may legitimately not exist yet (On Payment).
            item_targets = targets
            if any(
                (t.get("target_qualification_basis") or "Target Scope (KPI)")
                == "Matched Commission Component"
                for t in targets
            ):
                from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
                    _resolve_eligible_commission_rule,
                )

                _rule = _resolve_eligible_commission_rule(plan, item)
                if not _rule:
                    item_targets = [
                        t for t in targets
                        if (t.get("target_qualification_basis") or "Target Scope (KPI)")
                        != "Matched Commission Component"
                    ]
            if not item_targets:
                continue
            events.extend(
                _collect_target_events_for_attribution(
                    doc, item, plan, item_targets, attribution,
                    sign=sign, event_type=event_type,
                    source_event_key_prefix=source_event_key_prefix,
                )
            )
    return events

def _is_return(doc) -> bool:
    return bool(getattr(doc, "is_return", False) or getattr(doc, "return_against", None))


def create_invoice_target_progress_events(doc, method=None):
    """Create independent target progress events for submitted Sales/POS Invoice.

    Stage 2: KPI ledger only. Never creates Commission Entries or settlement records.
    """
    if getattr(doc, "docstatus", None) != 1:
        return
    if not (getattr(doc, "items", None) or []):
        return

    if _is_return(doc):
        _create_return_progress_events(doc)
        return

    events = _iter_invoice_target_events(doc, sign=1, event_type="Invoice Credit")
    for payload in events:
        insert_progress_event(payload)


def _return_allocation_pct(original_event, target):
    """Allocation for a linked return, from the original frozen evidence.

    The stored allocation of the original event is authoritative. A missing
    genuine percentage is reported as such - it is never inferred from partner
    presence or from the head commission rate.
    """
    credit_method = (
        target.get("target_credit_method")
        or original_event.get("target_credit_method")
        or "Full Value"
    )
    if credit_method != "Allocated Share":
        return 100.0, None
    allocation_pct = original_event.get("beneficiary_allocation_pct")
    if allocation_pct is None:
        return 0.0, "missing_genuine_allocation_percentage"
    return flt(allocation_pct), None


def _create_return_progress_events(doc):
    """Create negative progress events for a return invoice.

    Standalone credit notes (no return_against) have no original-row mapping;
    skip progress reversal generation rather than blocking submission.
    Linked returns require explicit row mapping (fail closed).
    """
    return_against = getattr(doc, "return_against", None)
    if not return_against:
        # Standalone credit note: no original row linkage available.
        return

    # Build reversal events by matching return rows to original rows.
    # ERPNext links return rows via `sales_invoice_item` / `pos_invoice_item` / `si_detail` depending on version.
    original_rows = {}
    try:
        original = frappe.get_doc(doc.doctype, return_against)
        for row in (original.get("items") or []):
            original_rows[getattr(row, "name", "")] = row
    except Exception:
        original = None

    company = getattr(doc, "company", None)

    for item in (doc.get("items") or []):
        orig_row_name = (
            getattr(item, "sales_invoice_item", None)
            or getattr(item, "pos_invoice_item", None)
            or getattr(item, "si_detail", None)
            or getattr(item, "so_detail", None)
            or ""
        )
        if not orig_row_name or orig_row_name not in original_rows:
            frappe.throw(
                _("Cannot map return row {0} to an original source row; target progress reversal requires explicit row mapping.")
                .format(getattr(item, "name", None) or item.idx)
            )
        orig_item = original_rows[orig_row_name]

        # ERPNext return rows usually carry negative qty/amounts. Use natural sign from the
        # return row to avoid double-negation (negative amount * -1 => positive).
        raw_amount = getattr(item, "net_amount", None)
        if raw_amount is None:
            raw_amount = flt(getattr(item, "rate", None)) * flt(getattr(item, "qty", None))
        raw_qty = flt(getattr(item, "qty", None))
        sign = 1
        if flt(raw_amount) > 0 or (flt(raw_amount) == 0 and raw_qty > 0):
            sign = -1

        # Prefer stored original invoice credits (source of truth) to avoid plan drift.
        original_credit_events = frappe.get_all(
            "Commission Target Progress Event",
            filters={
                "source_doctype": doc.doctype,
                "source_document": return_against,
                "source_row": orig_row_name,
                "event_type": "Invoice Credit",
                "is_reversal": 0,
            },
            fields=list(_ORIGINAL_CREDIT_EVENT_FIELDS),
        ) or []

        if original_credit_events:
            for orig_ev in original_credit_events:
                if (orig_ev.get("target_metric") or "") == "Collected Net Sales":
                    continue
                # Resolve the active correction head, if any, so linked returns use
                # the corrected allocation rather than the original event's value.
                try:
                    _head_rows = frappe.get_all(
                        "Commission Target Progress Event",
                        filters={"reverses_event": orig_ev.get("name"), "event_type": "Correction"},
                        fields=[
                            "name", "beneficiary_allocation_pct", "attribution_snapshot",
                            "target_config_hash", "target_credit_method", "target_metric",
                        ],
                        limit_page_length=1,
                        order_by="creation desc, name desc",
                    ) or []
                except Exception:
                    _head_rows = []
                if _head_rows:
                    _h = _head_rows[0]
                    for _f in ("beneficiary_allocation_pct", "attribution_snapshot", "target_config_hash", "target_credit_method"):
                        if _h.get(_f) is not None:
                            orig_ev[_f] = _h.get(_f)
                    orig_ev["_reverses_name"] = _h.get("name") or orig_ev.get("name")
                else:
                    orig_ev["_reverses_name"] = orig_ev.get("name")
                plan_name = (orig_ev.get("commission_plan") or "").strip()
                if not plan_name:
                    frappe.throw(
                        _("Original progress event {0} is missing commission_plan; cannot reverse safely.")
                        .format(orig_ev.get("name") or orig_ev.get("event_key") or "<unknown>")
                    )
                plan, targets = _load_targets_for_original_event(orig_ev, plan_name)
                if not plan or not targets:
                    frappe.throw(
                        _("Original commission plan {0} or its targets could not be loaded for return reversal.")
                        .format(plan_name)
                    )
                target = None
                for trow in targets:
                    if trow.get("name") == orig_ev.get("commission_target_row_id"):
                        target = trow
                        break
                if not target:
                    frappe.throw(_("Original target row {0} not found for return reversal mapping.").format(orig_ev.get("commission_target_row_id")))

                expected_hash = (orig_ev.get("target_config_hash") or "").strip()
                if not expected_hash:
                    frappe.throw(
                        _("Original progress event {0} is missing target_config_hash; cannot reverse safely.")
                        .format(orig_ev.get("name") or orig_ev.get("event_key") or "<unknown>")
                    )
                if expected_hash != _target_config_hash(target):
                    frappe.throw(
                        _("Original target configuration changed for target row {0}; cannot reverse safely.")
                        .format(target.get("name") or orig_ev.get("commission_target_row_id"))
                    )

                try:
                    matched_sources = json.loads(orig_ev.get("attribution_snapshot") or "[]")
                except Exception:
                    frappe.throw(
                        _("Original progress event {0} has invalid attribution_snapshot; cannot reverse safely.")
                        .format(orig_ev.get("name") or orig_ev.get("event_key") or "<unknown>")
                    )
                if not isinstance(matched_sources, list) or not matched_sources:
                    frappe.throw(
                        _("Original progress event {0} is missing attribution_snapshot evidence; cannot reverse safely.")
                        .format(orig_ev.get("name") or orig_ev.get("event_key") or "<unknown>")
                    )

                effective_pct, missing_alloc_reason = _return_allocation_pct(
                    orig_ev, target
                )

                payload = _build_invoice_event_payload(
                    doc, item, target, plan.name, effective_pct, matched_sources,
                    sign=sign, event_type="Return Reversal",
                    source_event_key=build_progress_event_key({
                        "prefix": "return",
                        "source_doctype": doc.doctype,
                        "source_document": doc.name,
                        "source_row": getattr(item, "name", "") or "",
                        "original_source_event_key": orig_ev.get("event_key") or orig_ev.get("name"),
                        "target_row_id": target.get("name") or "",
                    }),
                    reverses_event=orig_ev.get("_reverses_name") or orig_ev.get("name") or orig_ev.get("event_key"),
                )
                if missing_alloc_reason:
                    payload["calculation_status"] = "Incomplete"
                    snap = {}
                    try:
                        snap = json.loads(payload.get("calculation_snapshot") or "{}")
                    except Exception:
                        snap = {}
                    snap["allocation_reason"] = missing_alloc_reason
                    payload["calculation_snapshot"] = _safe_json(snap)
                    payload["credited_amount"] = None
                    payload["credited_quantity"] = None
                    payload["company_currency_amount"] = None
                insert_progress_event(payload)
            continue

        # Fallback when no original credit events exist (legacy/pre-event history).
        fallback_source = original if original else doc
        plans = _resolve_active_plans_for_doc(fallback_source)
        if not plans:
            # No applicable plan on the original source and no stored original events to reverse.
            return

        for plan_meta in plans:
            plan, targets = _load_plan_targets(plan_meta.get("name"), raise_on_error=True)
            if not plan or not targets:
                continue
            attribution = _resolve_source_attribution(fallback_source, plan=plan)
            _throw_if_ambiguous_attribution(attribution, fallback_source)
            sp_allocs = attribution.get("sales_person_allocations") or {}
            partner_info = attribution.get("partner_info")
            for target in targets:
                if (target.get("target_metric") or "") == "Collected Net Sales":
                    # Collection progress is generated only from allocation events.
                    continue
                # Match based on original item scope (return item should match same item)
                if not _item_matches_scope(target, orig_item):
                    continue
                allocation_pct, matched_sources = _beneficiary_allocation_for_target(target, sp_allocs, partner_info)
                if not matched_sources:
                    continue
                effective_pct, missing_alloc_reason = _return_allocation_pct(
                    {
                        "beneficiary_allocation_pct": allocation_pct,
                        "target_credit_method": target.get("target_credit_method"),
                    },
                    target,
                )
                # Source event key for original invoice credit
                original_source_event_key = build_progress_event_key({
                    "source_doctype": doc.doctype,
                    "source_document": return_against,
                    "source_row": orig_row_name,
                    "event_family": "Invoice Credit",
                })
                original_identity = {
                    "company": company or "",
                    "plan": plan.name or "",
                    "target_row_id": target.get("name") or "",
                    "target_beneficiary_type": target.get("beneficiary_type") or "",
                    "target_beneficiary": _target_beneficiary(target),
                    "source_doctype": doc.doctype,
                    "source_document": return_against,
                    "source_row": orig_row_name,
                    "event_type": "Invoice Credit",
                    "source_event_key": original_source_event_key,
                }
                original_event_key = build_progress_event_key(original_identity)
                reverses_event = original_event_key if frappe.db.exists("Commission Target Progress Event", original_event_key) else None

                payload = _build_invoice_event_payload(
                    doc, item, target, plan.name, effective_pct, matched_sources,
                    sign=sign, event_type="Return Reversal",
                    source_event_key=build_progress_event_key({
                        "prefix": "return",
                        "source_doctype": doc.doctype,
                        "source_document": doc.name,
                        "source_row": getattr(item, "name", "") or "",
                        "original_source_event_key": original_source_event_key,
                        "target_row_id": target.get("name") or "",
                    }),
                    reverses_event=reverses_event,
                )
                if missing_alloc_reason:
                    payload["calculation_status"] = "Incomplete"
                    snap = {}
                    try:
                        snap = json.loads(payload.get("calculation_snapshot") or "{}")
                    except Exception:
                        snap = {}
                    snap["allocation_reason"] = missing_alloc_reason
                    payload["calculation_snapshot"] = _safe_json(snap)
                    payload["credited_amount"] = None
                    payload["credited_quantity"] = None
                    payload["company_currency_amount"] = None
                insert_progress_event(payload)


def reverse_invoice_target_progress_events(doc, method=None):
    """Create cancellation reversals for all unreversed invoice/return progress events of a source doc.

    Append-only: inserts negative reversal events; never edits/deletes originals.
    Cancellation of a return must also reverse the return's own Return Reversal events.
    """
    if getattr(doc, "docstatus", None) != 2:
        # called on_cancel; docstatus may be 2
        pass
    originals = frappe.get_all(
        "Commission Target Progress Event",
        filters={
            "source_doctype": getattr(doc, "doctype", None),
            "source_document": getattr(doc, "name", None),
            "event_type": ["in", ["Invoice Credit", "Return Reversal"]],
        },
        fields=["name", "event_key"],
    )
    for row in originals or []:
        original = frappe.get_doc("Commission Target Progress Event", row["name"])
        # Resolve the active head of the correction chain, if any, so a
        # cancellation reverses the corrected (latest) values rather than only
        # the original event.
        head = original
        _visited = {head.name}
        while True:
            corrections = frappe.get_all(
                "Commission Target Progress Event",
                filters={"reverses_event": head.name, "event_type": "Correction"},
                pluck="name",
            ) or []
            if len(corrections) != 1:
                break
            if corrections[0] in _visited:
                break
            try:
                nxt = frappe.get_doc("Commission Target Progress Event", corrections[0])
            except Exception:
                break
            _visited.add(corrections[0])
            # Only eligible (Complete) corrections displace the active head.
            # An Incomplete correction (e.g. FX lookup failure) must not prevent
            # cancellation from reversing the last eligible credit.
            if cstr(getattr(nxt, "calculation_status", "")) != "Complete":
                break
            head = nxt
        existing_reversal = frappe.db.exists(
            "Commission Target Progress Event",
            {
                "reverses_event": head.name,
                "event_type": "Cancellation Reversal",
                "is_reversal": 1,
            },
        )
        if existing_reversal:
            continue
        payload = {}
        for f in head.meta.get_valid_columns():
            if f in ("name", "creation", "modified", "modified_by", "owner", "docstatus", "idx"):
                continue
            payload[f] = head.get(f)
        # reverse signs
        for amt in ("source_amount", "company_currency_amount", "credited_amount", "credited_quantity"):
            if payload.get(amt) is not None:
                payload[amt] = -flt(payload.get(amt))
        payload["event_type"] = "Cancellation Reversal"
        payload["is_reversal"] = 1
        payload["reverses_event"] = head.name
        payload["posting_date"] = getdate(getattr(doc, "posting_date", None) or getattr(doc, "transaction_date", None) or frappe.utils.nowdate())
        payload["source_event_key"] = build_progress_event_key({
            "prefix": "cancel",
            "original_event_key": head.event_key,
            "source_document": getattr(doc, "name", None),
        })
        identity = {
            "company": payload.get("company") or "",
            "plan": payload.get("commission_plan") or "",
            "target_row_id": payload.get("commission_target_row_id") or "",
            "target_beneficiary_type": payload.get("beneficiary_type") or "",
            "target_beneficiary": _target_beneficiary(payload),
            "source_doctype": payload.get("source_doctype") or "",
            "source_document": payload.get("source_document") or "",
            "source_row": payload.get("source_row") or "",
            "event_type": "Cancellation Reversal",
            "source_event_key": payload["source_event_key"],
        }
        payload["event_key"] = build_progress_event_key(identity)
        # prevent over-reversal if a reversal already exists by key
        insert_progress_event(payload)


def _load_allocation_event(name):
    return frappe.db.get_value(
        "Commission Collection Allocation Event",
        name,
        [
            "name", "event_key", "allocation_operation_id", "operation_type", "posting_date", "company",
            "reference_doctype", "reference_name", "invoice_currency", "company_currency", "invoice_total_snapshot",
            "payment_entry", "payment_reference", "party_account_currency",
            "previous_allocated_amount", "new_allocated_amount", "allocation_delta",
            "invoice_currency_allocation_delta", "company_currency_allocation_delta",
            "source_exchange_rate", "new_collection_ratio", "collection_ratio_delta", "is_reversal",
        ],
        as_dict=True,
    )


def create_collection_target_progress_events_from_allocation(allocation_event_name):
    """Stage 2.4b: generate Collected Net Sales target progress events from a
    standalone Commission Collection Allocation Event.

    Authoritative input is the allocation event (signed ratio delta / allocation delta).
    Plan-linked matching only (winning plan by same precedence as commission generation).
    Idempotent by deterministic event key. Fail-closed on missing/ambiguous data.
    """
    ev = _load_allocation_event(allocation_event_name)
    if not ev:
        frappe.throw(_("Commission Collection Allocation Event {0} not found.").format(allocation_event_name))

    ref_dt = (ev.get("reference_doctype") or "").strip()
    ref_name = (ev.get("reference_name") or "").strip()
    if ref_dt not in ("Sales Invoice", "POS Invoice") or not ref_name:
        frappe.throw(_("Allocation event {0} has unsupported reference.").format(ev.get("name")))

    if not frappe.db.exists(ref_dt, ref_name):
        frappe.throw(_("Source invoice {0} not found for allocation event {1}.").format(ref_name, ev.get("name")))

    invoice = frappe.get_doc(ref_dt, ref_name)
    if cint(getattr(invoice, "docstatus", 0)) != 1:
        # No progress for non-submitted invoices.
        return []

    ratio_delta = flt(ev.get("collection_ratio_delta"), 12)
    new_ratio = flt(ev.get("new_collection_ratio"), 12)
    # Fail closed on invalid/over-collection snapshots.
    if new_ratio < -0.000001 or new_ratio > 1.000001:
        frappe.throw(_("Invalid cumulative collection ratio for allocation event {0}.").format(ev.get("name")))
    # Cap effective delta to [0,1] cumulative bounds (defensive, no over-collection credit).
    prev_ratio_est = new_ratio - ratio_delta
    capped_new = min(max(new_ratio, 0.0), 1.0)
    capped_prev = min(max(prev_ratio_est, 0.0), 1.0)
    effective_ratio_delta = flt(capped_new - capped_prev, 12)
    if abs(effective_ratio_delta) <= 0.000000000001:
        return []

    plans = _resolve_active_plans_for_doc(invoice)
    if not plans:
        return []

    created = []
    for plan_meta in plans:
        plan, targets = _load_plan_targets(plan_meta.get("name"), raise_on_error=True)
        if not plan or not targets:
            continue
        for item in (invoice.get("items") or []):
            item_code = getattr(item, "item_code", None)
            if not item_code:
                continue
            # Attribution is item-specific: the stored component id must
            # belong to this invoice row, not to the plan's first component.
            attribution = _resolve_source_attribution(invoice, plan=plan, item=item)
            _throw_if_ambiguous_attribution(attribution, invoice)
            sp_allocs = attribution.get("sales_person_allocations") or {}
            partner_info = attribution.get("partner_info")
            for target in targets:
                if (target.get("target_metric") or "") != "Collected Net Sales":
                    continue
                if not _item_matches_scope(target, item):
                    continue
                allocation_pct, matched_sources = _beneficiary_allocation_for_target(target, sp_allocs, partner_info)
                if not matched_sources:
                    continue

                credit_method = (target.get("target_credit_method") or "Full Value")
                if credit_method == "Allocated Share":
                    if allocation_pct is None:
                        effective_pct = 0.0
                        missing_alloc_reason = "missing_genuine_allocation_percentage"
                    else:
                        effective_pct = flt(allocation_pct)
                        missing_alloc_reason = None
                else:
                    effective_pct = 100.0
                    missing_alloc_reason = None

                payload = _build_collection_progress_payload(
                    invoice=invoice,
                    item=item,
                    target=target,
                    plan_name=plan.name,
                    allocation_pct=effective_pct,
                    matched_sources=matched_sources,
                    allocation_event=ev,
                    ratio_delta=effective_ratio_delta,
                    plan_version=attribution.get("plan_version"),
                    attribution_id=attribution.get("attribution_id"),
                    component_ids=attribution.get("component_ids"),
                )
                if missing_alloc_reason:
                    payload["calculation_status"] = "Incomplete"
                    snap = {}
                    try:
                        snap = json.loads(payload.get("calculation_snapshot") or "{}")
                    except Exception:
                        snap = {}
                    snap["allocation_reason"] = missing_alloc_reason
                    payload["calculation_snapshot"] = _safe_json(snap)
                    payload["credited_amount"] = None
                    payload["credited_quantity"] = None
                    payload["company_currency_amount"] = None
                created.append(insert_progress_event(payload))
    return created


def _build_collection_progress_payload(*, invoice, item, target, plan_name, allocation_pct, matched_sources, allocation_event, ratio_delta, plan_version=None, attribution_id=None, component_ids=None):
    # Source metric is item net sales (same as Net Sales target metric), scaled by signed ratio delta.
    metric_result = _metric_source_amount(invoice, item, "Net Sales")
    metric_result["_item"] = item
    metric_result["source_uom"] = getattr(item, "uom", None) or getattr(item, "stock_uom", None)

    # Apply collection ratio delta to the source amount before normal credit/FX computation.
    if metric_result.get("source_amount") is not None:
        metric_result["source_amount"] = flt(metric_result.get("source_amount")) * flt(ratio_delta)
    if metric_result.get("source_quantity") is not None:
        metric_result["source_quantity"] = flt(metric_result.get("source_quantity")) * flt(ratio_delta)

    credit = _compute_credited_value(target, metric_result, allocation_pct, invoice)

    source_row = getattr(item, "name", None) or ""
    source_doctype = getattr(invoice, "doctype", "Sales Invoice")
    source_document = getattr(invoice, "name", "")
    alloc_event_key = (allocation_event.get("event_key") or allocation_event.get("name") or "").strip()
    _source_key_payload = {
        "source_doctype": source_doctype,
        "source_document": source_document,
        "source_row": source_row,
        "allocation_event_key": alloc_event_key,
        "event_family": "Collection Credit",
    }
    if attribution_id:
        # Only item-level components add this segment, so legacy event keys
        # stay byte-identical.
        _source_key_payload["attribution_id"] = attribution_id
    source_event_key = build_progress_event_key(_source_key_payload)

    identity = {
        "company": getattr(invoice, "company", None) or "",
        "plan": plan_name or "",
        "target_row_id": target.get("name") or "",
        "target_beneficiary_type": target.get("beneficiary_type") or "",
        "target_beneficiary": _target_beneficiary(target),
        "source_doctype": source_doctype,
        "source_document": source_document,
        "source_row": source_row,
        "event_type": "Collection Credit" if flt(ratio_delta) >= 0 else "Collection Reversal",
        "source_event_key": source_event_key,
    }
    if attribution_id:
        identity["attribution_id"] = attribution_id
    event_key = build_progress_event_key(identity)
    event_type = "Collection Credit" if flt(ratio_delta) >= 0 else "Collection Reversal"

    payload = {
        "doctype": "Commission Target Progress Event",
        "event_key": event_key,
        "source_event_key": source_event_key,
        "event_type": event_type,
        "calculation_status": credit.get("calculation_status") or "Incomplete",
        "posting_date": getdate(allocation_event.get("posting_date") or getattr(invoice, "posting_date", None) or getattr(invoice, "transaction_date", None)),
        "company": getattr(invoice, "company", None),
        "commission_plan": plan_name,
        "plan_version": plan_version,
        "attribution_id": attribution_id,
        "commission_target_row_id": target.get("name"),
        "beneficiary_type": target.get("beneficiary_type"),
        "sales_person": target.get("sales_person") if target.get("beneficiary_type") == "Sales Person" else None,
        "sales_partner": target.get("sales_partner") if target.get("beneficiary_type") == "Sales Partner" else None,
        "source_doctype": source_doctype,
        "source_document": source_document,
        "source_row": source_row,
        "source_payment_entry": allocation_event.get("payment_entry"),
        "source_payment_reference": allocation_event.get("payment_reference"),
        "source_collection_allocation_event": allocation_event.get("name"),
        "target_metric": "Collected Net Sales",
        "source_currency": credit.get("source_currency"),
        "source_amount": credit.get("source_amount"),
        "company_currency": credit.get("company_currency"),
        "company_currency_amount": credit.get("company_currency_amount"),
        "target_currency": credit.get("target_currency"),
        "credited_amount": credit.get("credited_amount"),
        "source_to_company_exchange_rate": credit.get("source_to_company_exchange_rate"),
        "company_to_target_exchange_rate": credit.get("company_to_target_exchange_rate"),
        "exchange_rate_date": credit.get("exchange_rate_date"),
        "source_quantity": credit.get("source_quantity"),
        "source_uom": credit.get("source_uom") or getattr(item, "uom", None) or getattr(item, "stock_uom", None),
        "target_uom": credit.get("target_uom"),
        "credited_quantity": credit.get("credited_quantity"),
        "target_credit_method": target.get("target_credit_method") or "Full Value",
        "beneficiary_allocation_pct": flt(allocation_pct),
        "target_value_snapshot": flt(target.get("target_value")),
        "target_period_type": target.get("period_type"),
        "target_fiscal_year": target.get("fiscal_year"),
        "target_monthly_distribution": target.get("monthly_distribution"),
        "target_scope_type": _target_scope_type(target),
        "target_item_group": target.get("item_group"),
        "target_item_code": target.get("item_code"),
        "target_config_hash": _target_config_hash(target),
        "is_reversal": 1 if flt(ratio_delta) < 0 else 0,
        "reverses_event": None,
        "attribution_snapshot": _safe_json(matched_sources),
        "calculation_snapshot": _safe_json({
            "allocation_event_key": alloc_event_key,
            # Complete stack audit evidence: the primary id above plus every
            # component of this plan on this item.
            "component_ids": list(component_ids or []),
            "allocation_operation_id": allocation_event.get("allocation_operation_id"),
            "collection_ratio_delta": ratio_delta,
            "new_collection_ratio": allocation_event.get("new_collection_ratio"),
            "invoice_total_snapshot": allocation_event.get("invoice_total_snapshot"),
            "company_currency_allocation_delta": allocation_event.get("company_currency_allocation_delta"),
            "metric_result": {k: v for k, v in metric_result.items() if k != "_item"},
            "credit": credit,
        }),
    }
    return payload


def insert_collection_allocation_event(payload: dict):
    """Insert standalone Commission Collection Allocation Event idempotently.

    Idempotency key is event_key/allocation_operation_id. Duplicate-key races are
    resolved by fetching the existing row and comparing fact fields. Genuine
    conflicts or persistence/validation errors are propagated (never swallowed).
    """
    event_key = (payload.get("event_key") or "").strip()
    if not event_key:
        frappe.throw(_("Collection allocation event key is required."))

    compare_fields = (
        "event_key",
        "allocation_operation_id",
        "operation_type",
        "posting_date",
        "company",
        "reference_doctype",
        "reference_name",
        "invoice_currency",
        "company_currency",
        "invoice_total_snapshot",
        "payment_entry",
        "payment_reference",
        "party_account_currency",
        "previous_allocated_amount",
        "new_allocated_amount",
        "allocation_delta",
        "invoice_currency_allocation_delta",
        "company_currency_allocation_delta",
        "source_exchange_rate",
        "new_collection_ratio",
        "collection_ratio_delta",
        "is_reversal",
    )
    # Cumulative ratio is a point-in-time invoice snapshot; a replay of the same
    # operation can observe a different later cumulative ratio without meaning the
    # operation's own facts conflict. Keep it stored, but do not treat it as an
    # identity conflict for an otherwise-identical operation.
    conflict_ignore_fields = {"new_collection_ratio"}
    float_fields = {
        "invoice_total_snapshot",
        "previous_allocated_amount",
        "new_allocated_amount",
        "allocation_delta",
        "invoice_currency_allocation_delta",
        "company_currency_allocation_delta",
        "source_exchange_rate",
        "new_collection_ratio",
        "collection_ratio_delta",
    }

    def _values_match(field, existing_value, new_value):
        if new_value is None:
            return True
        if field in float_fields:
            # Use stored/realistic DB precision: ratios are Float (default precision)
            # and can round-trip differently than Python 12dp representations.
            precision = 9 if (field == "source_exchange_rate" or "ratio" in field) else 6
            return abs(flt(existing_value, precision) - flt(new_value, precision)) <= (10 ** -(precision))
        if field == "posting_date":
            return str(getdate(existing_value)) == str(getdate(new_value))
        if field == "is_reversal":
            return int(flt(existing_value)) == int(flt(new_value))
        return (existing_value or "") == (new_value or "")

    def _load_existing(name):
        return frappe.db.get_value(
            "Commission Collection Allocation Event",
            name,
            list(compare_fields),
            as_dict=True,
        )

    def _conflicts(existing_row):
        diffs = {}
        for field in compare_fields:
            if field in conflict_ignore_fields:
                continue
            if field not in payload:
                continue
            new_value = payload.get(field)
            if not _values_match(field, existing_row.get(field), new_value):
                diffs[field] = {"existing": existing_row.get(field), "new": new_value}
        return diffs

    existing_name = frappe.db.exists("Commission Collection Allocation Event", event_key)
    if existing_name:
        existing = _load_existing(existing_name)
        if existing:
            diffs = _conflicts(existing)
            if diffs:
                frappe.throw(
                    _("Commission Collection Allocation Event integrity conflict for {0}: {1}").format(
                        event_key, _canonical_json(diffs)
                    )
                )
        return existing_name

    doc = frappe.get_doc({"doctype": "Commission Collection Allocation Event", **payload})
    doc.flags.ignore_permissions = True
    try:
        doc.insert(ignore_permissions=True)
        return doc.name
    except frappe.DuplicateEntryError:
        existing_name = frappe.db.exists("Commission Collection Allocation Event", event_key)
        if not existing_name:
            raise
        existing = _load_existing(existing_name)
        if existing:
            diffs = _conflicts(existing)
            if diffs:
                frappe.throw(
                    _("Commission Collection Allocation Event integrity conflict for {0}: {1}").format(
                        event_key, _canonical_json(diffs)
                    )
                )
        return existing_name


def _find_existing_progress_events_by_source_identity(payload: dict):
    """Locate existing progress events sharing an immutable source identity.

    Older events may have been keyed with a volatile source revision (for example
    Sales Invoice.modified). When the recomputed stable event_key is not found,
    fall back to the immutable source fields so repair can detect the existing
    event instead of inserting a duplicate credit.

    Returns the list of all matching event names (possibly empty). A lookup
    failure is reported and re-raised so callers cannot mistake it for "no
    matching event".
    """
    filters = {}
    for field in (
        "company",
        "source_doctype",
        "source_document",
        "source_row",
        "event_type",
        "commission_plan",
        "commission_target_row_id",
        "beneficiary_type",
        "sales_person",
        "sales_partner",
    ):
        value = payload.get(field)
        if value not in (None, ""):
            filters[field] = value

    if not filters.get("source_doctype") or not filters.get("source_document"):
        return []

    try:
        rows = frappe.get_all(
            "Commission Target Progress Event",
            filters=filters,
            fields=["name", "event_key"],
            order_by="creation asc, name asc",
            limit=100000,
        ) or []
    except Exception as e:
        frappe.log_error(
            title="Commission Target Progress Event source-identity lookup failed",
            message=_canonical_json({"filters": filters, "error": str(e)}),
        )
        raise

    names = []
    for row in rows:
        name = (row.get("name") if isinstance(row, dict) else getattr(row, "name", None)) or ""
        name = str(name).strip()
        if name and name not in names:
            names.append(name)
    return names


# Backward-compatible alias: callers/tests may use either spelling. Both now
# return the full list of matching events (never a single oldest match).
_find_existing_progress_event_by_source_identity = _find_existing_progress_events_by_source_identity


def _repair_outcome(payload):
    """Whether corrected evidence actually resolves as countable.

    Inserting a correction is not success: an incomplete correction, or one
    without any credited value, leaves the target evidence unresolved.
    """
    status = (payload.get("calculation_status") or "").strip()
    if status == "Incomplete":
        return "unresolved", "incomplete_calculation"
    if (
        payload.get("credited_amount") is None
        and payload.get("credited_quantity") is None
    ):
        return "unresolved", "missing_credited_value"
    return "repaired", None


def _authorized_target_progress_repair_user():
    user = frappe.session.user
    if user == "Administrator":
        return True
    roles = set(frappe.get_roles(user))
    if not ({"System Manager", "Accounts Manager", "Commission Manager"} & roles):
        frappe.throw(
            _("Insufficient permissions to repair target progress events."),
            frappe.PermissionError,
        )
    return True


@frappe.whitelist(methods=["POST"])
def repair_invoice_target_progress_events(
    source_doctype=None,
    source_document=None,
    source_row=None,
    reason=None,
    force=False,
    event_name=None,
    event=None,
    progress_event=None,
    name=None,
):
    """Controlled repair of already-created (possibly incomplete) target progress events.

    Append-only: never edits or deletes the original immutable event. When a
    recomputed payload differs from the currently active event in the correction
    chain, a new "Correction" event is inserted that supersedes that active event
    and carries the corrected values. Aggregation ignores events superseded by a
    correction.

    Scope: when source_row is supplied (or resolved from event_name), every
    target event generated from that invoice line is repaired, not only a single
    target row/beneficiary. When no source_row is supplied, all target events for
    the submitted source document are repaired.

    Concurrency: repairs for the same original progress event are serialized
    with a row-level lock (SELECT ... FOR UPDATE) on the original event.
    """
    # Authorize before any reads/probes.
    _authorized_target_progress_repair_user()

    # Allow callers to identify the repair target by an existing progress event.
    resolved_event_name = event_name or event or progress_event or name
    if resolved_event_name:
        try:
            ev_doc = frappe.get_doc("Commission Target Progress Event", resolved_event_name)
        except Exception:
            frappe.throw(
                _("Commission Target Progress Event {0} does not exist.").format(resolved_event_name)
            )
        # Guard: repairing a Return Reversal or Cancellation Reversal event would
        # regenerate a positive Invoice Credit from a reversal event reached by
        # event name, which is incorrect. Reversal-aware repair is not
        # implemented yet; reject explicitly.
        if getattr(ev_doc, "event_type", None) in (
            "Return Reversal",
            "Cancellation Reversal",
        ):
            frappe.throw(
                _("Repair of {0} progress events is not supported.").format(
                    ev_doc.event_type
                )
            )
        # Cross-check: whenever an event identifier is supplied, always load
        # that event and compare its source_doctype / source_document /
        # source_row with any supplied values. Reject any mismatch.
        if source_doctype and ev_doc.source_doctype and source_doctype != ev_doc.source_doctype:
            frappe.throw(_("Progress event {0} does not belong to source {1} {2}.").format(
                resolved_event_name, source_doctype, source_document))
        if source_document and ev_doc.source_document and source_document != ev_doc.source_document:
            frappe.throw(_("Progress event {0} does not belong to source {1} {2}.").format(
                resolved_event_name, source_doctype, source_document))
        if (source_row not in (None, "")) and (ev_doc.source_row not in (None, "")) \
                and str(source_row) != str(ev_doc.source_row):
            frappe.throw(_("Progress event {0} does not belong to source row {1}.").format(
                resolved_event_name, source_row))
        source_doctype = source_doctype or getattr(ev_doc, "source_doctype", None)
        source_document = source_document or getattr(ev_doc, "source_document", None)
        source_row = source_row or getattr(ev_doc, "source_row", None)

    if not source_doctype:
        frappe.throw(_("Source doctype is required."))
    if not source_document:
        frappe.throw(_("Source document is required."))

    if source_doctype not in ("Sales Invoice", "POS Invoice"):
        frappe.throw(_("Unsupported source DocType {0}. Only Sales Invoice and POS Invoice are supported.").format(source_doctype))

    if not frappe.db.exists(source_doctype, source_document):
        frappe.throw(
            _("Source document {0} {1} does not exist.").format(source_doctype, source_document)
        )

    # Lock invoice first (before recomputation/plan locks) and validate submitted status.
    try:
        source_tables = {"Sales Invoice": "`tabSales Invoice`", "POS Invoice": "`tabPOS Invoice`"}
        source_table = source_tables.get(source_doctype)
        if not source_table:
            frappe.throw(_("Unsupported source DocType {0}.").format(source_doctype))
        lock_rows = frappe.db.sql(
            "SELECT name, docstatus FROM {0} WHERE name=%s FOR UPDATE".format(source_table),
            (source_document,),
            as_dict=True,
        )
    except Exception as e:
        frappe.throw(_("Could not lock source document {0}: {1}").format(source_document, e))
    if not lock_rows:
        frappe.throw(_("Source document {0} {1} does not exist.").format(source_doctype, source_document))
    if cint((lock_rows[0] or {}).get("docstatus")) != 1:
        frappe.throw(_("Source document {0} is not submitted.").format(source_document))

    try:
        doc = frappe.get_doc(source_doctype, source_document)
    except Exception as e:
        frappe.throw(_("Could not load source document {0}: {1}").format(source_document, e))

    if not frappe.has_permission(source_doctype, "read", doc):
        frappe.throw(
            _("Insufficient permissions to repair target progress events."),
            frappe.PermissionError,
        )

    # Guard: a return invoice produces Return Reversal events, not Invoice
    # Credit events. Return-aware repair is not implemented yet; reject.
    if _is_return(doc):
        frappe.throw(
            _("Repair of Return Reversal progress events is not supported. "
              "Source document {0} is a return invoice.").format(source_document)
        )

    events = _iter_invoice_target_events(doc, sign=1, event_type="Invoice Credit")
    results = []
    repaired = 0
    unchanged = 0
    unresolved = 0
    # Fields that are chain/identity metadata rather than business calculation
    # values; excluded from payload comparison so a correction is compared on
    # its credited values, not on its chain position.
    _META_COMPARE_SKIP = {"event_key", "source_event_key", "event_type", "reverses_event", "is_reversal"}

    def _cmp_diffs(active_cmp, new_cmp):
        diffs = {}
        for k, v in new_cmp.items():
            if k in _META_COMPARE_SKIP:
                continue
            if k not in active_cmp:
                continue
            if active_cmp.get(k) != v:
                diffs[k] = {"existing": active_cmp.get(k), "new": v}
        return diffs

    for payload in (events or []):
        if source_row and (payload.get("source_row") or "") != source_row:
            continue
        event_key = (payload.get("event_key") or "").strip()
        new_cmp = _immutable_payload_for_compare(frappe._dict(payload))

        existing_name = frappe.db.exists("Commission Target Progress Event", event_key) if event_key else None

        # Always consult the immutable source-identity index, even when a stable
        # event_key already exists, so a coexisting legacy root is detected
        # instead of being silently accepted.
        source_identity_matches = []
        try:
            source_identity_matches = _find_existing_progress_events_by_source_identity(payload) or []
        except Exception as e:
            frappe.log_error(
                title="Commission Target Progress Event source-identity lookup failed",
                message=_canonical_json({"event_key": event_key, "error": str(e)}),
            )
            results.append({
                "event_key": event_key,
                "status": "failed",
                "error": "source_identity_lookup_failed",
                "detail": str(e),
            })
            continue

        conflicting_matches = [n for n in source_identity_matches if n and n != existing_name]
        ambiguous = False
        if existing_name:
            if conflicting_matches:
                ambiguous = True
        else:
            if len(source_identity_matches) > 1:
                ambiguous = True
            elif len(source_identity_matches) == 1:
                existing_name = source_identity_matches[0]

        if ambiguous:
            frappe.log_error(
                title="Commission Target Progress Event ambiguous source identity",
                message=_canonical_json({
                    "event_key": event_key,
                    "stable_existing": existing_name,
                    "matches": source_identity_matches,
                }),
            )
            results.append({
                "event_key": event_key,
                "status": "failed",
                "error": "ambiguous_source_identity",
                "matches": source_identity_matches,
            })
            continue

        if not existing_name:
            # Serialize with cancellation: lock the source invoice row and recheck
            # docstatus before inserting, so a cancellation that commits in between
            # prevents a credit for a cancelled invoice.
            try:
                source_tables = {"Sales Invoice": "`tabSales Invoice`", "POS Invoice": "`tabPOS Invoice`"}
                source_table = source_tables.get(source_doctype)
                if not source_table:
                    frappe.throw(_("Unsupported source DocType {0}.").format(source_doctype))
                lock_rows = frappe.db.sql(
                    "SELECT name, docstatus FROM {0} WHERE name=%s FOR UPDATE".format(source_table),
                    (source_document,),
                    as_dict=True,
                )
            except Exception as e:
                frappe.log_error(title="Target progress repair lock failed", message=str(e))
                results.append({"event_key": event_key, "status": "failed", "error": "lock_acquisition_failed"})
                continue
            if not lock_rows or cint((lock_rows[0] or {}).get("docstatus")) != 1:
                results.append({"event_key": event_key, "status": "skipped", "error": "source_cancelled"})
                continue
            # For event-name repairs, retain the existing event's plan context
            # instead of inserting a credit under a newly winning plan.
            if resolved_event_name and 'ev_doc' in locals() and ev_doc is not None:
                _existing_plan = getattr(ev_doc, "commission_plan", None)
                if _existing_plan and _existing_plan != payload.get("commission_plan"):
                    results.append({"event_key": event_key, "status": "failed", "error": "plan_context_conflict"})
                    continue
            try:
                doc_ev = frappe.get_doc({"doctype": "Commission Target Progress Event", **payload})
                doc_ev.flags.ignore_permissions = True
                doc_ev.insert(ignore_permissions=True)
                repaired += 1
                results.append({"event_key": event_key, "status": "inserted"})
            except Exception as e:
                frappe.log_error(title="Target progress repair failed", message=str(e))
                results.append({"event_key": event_key, "status": "failed", "error": str(e)})
            continue

        # Serialize repairs for the same original progress event to avoid
        # two corrections branching from the same predecessor.
        try:
            frappe.db.sql(
                "SELECT name FROM `tabCommission Target Progress Event` WHERE name=%s FOR UPDATE",
                (existing_name,),
            )
        except Exception as e:
            frappe.log_error(
                title="Commission Target Progress Event repair lock failed",
                message=_canonical_json({"event_key": event_key, "existing": existing_name, "error": str(e)}),
            )
            results.append({"event_key": event_key, "status": "failed", "error": "lock_acquisition_failed"})
            continue

        original = frappe.get_doc("Commission Target Progress Event", existing_name)

        # Walk the correction chain to find the currently active head, with
        # cycle detection and branch detection. Correction children are read
        # with a locking read so a concurrent commit is observed.
        active_name = original.name
        visited = {active_name}
        cycle_detected = False
        branch_detected = False
        chain_lookup_failed = False
        while True:
            try:
                next_corrs = frappe.db.sql(
                    "SELECT name, creation FROM `tabCommission Target Progress Event` "
                    "WHERE reverses_event=%s AND event_type=%s "
                    "ORDER BY creation ASC, name ASC FOR UPDATE",
                    (active_name, "Correction"),
                    as_dict=True,
                ) or []
            except Exception as e:
                frappe.log_error(
                    title="Commission Target Progress Event repair chain lookup failed",
                    message=_canonical_json({"event_key": event_key, "active": active_name, "error": str(e)}),
                )
                chain_lookup_failed = True
                next_corrs = None
                break
            if not next_corrs:
                break
            if len(next_corrs) > 1:
                branch_detected = True
                frappe.log_error(
                    title="Commission Target Progress Event correction branch",
                    message=_canonical_json({
                        "event_key": event_key,
                        "predecessor": active_name,
                        "correction_children": [r.get("name") for r in next_corrs],
                    }),
                )
                break
            candidate = (next_corrs[-1].get("name") or "").strip()
            if not candidate or candidate in visited:
                if candidate and candidate in visited:
                    cycle_detected = True
                    frappe.log_error(
                        title="Commission Target Progress Event correction cycle",
                        message=_canonical_json({"start": original.name, "cycle_at": candidate, "visited": sorted(visited)}),
                    )
                break
            visited.add(candidate)
            active_name = candidate

        if chain_lookup_failed:
            results.append({"event_key": event_key, "status": "failed", "error": "chain_lookup_failed"})
            continue
        if cycle_detected:
            results.append({
                "event_key": event_key,
                "status": "failed",
                "error": "correction_cycle",
                "cycle_events": sorted(visited),
            })
            continue
        if branch_detected:
            results.append({
                "event_key": event_key,
                "status": "failed",
                "error": "correction_branch",
            })
            continue

        try:
            active_doc = frappe.get_doc("Commission Target Progress Event", active_name)
            active_cmp = _immutable_payload_for_compare(active_doc)
        except Exception as e:
            frappe.log_error(title="Target progress repair failed", message=str(e))
            results.append({"event_key": event_key, "status": "failed", "error": str(e)})
            continue

        # Compare recomputed payload against the active event in the chain.
        diffs = _cmp_diffs(active_cmp, new_cmp)
        if not diffs:
            unchanged += 1
            results.append({"event_key": event_key, "status": "unchanged", "active": active_name})
            continue

        # Create a correction event that supersedes the active chain head.
        reverses_target = active_name
        corrected_hash = _sha256_hex(_canonical_json(new_cmp))
        correction_identity = {
            "company": payload.get("company") or "",
            "plan": payload.get("commission_plan") or "",
            "target_row_id": payload.get("commission_target_row_id") or "",
            "target_beneficiary_type": payload.get("beneficiary_type") or "",
            "target_beneficiary": _target_beneficiary(payload),
            "source_doctype": payload.get("source_doctype") or "",
            "source_document": payload.get("source_document") or "",
            "source_row": payload.get("source_row") or "",
            "event_type": "Correction",
            "source_event_key": build_progress_event_key(
                {
                    "prefix": "repair",
                    "original_event_key": existing_name,
                    "supersedes_event": reverses_target,
                    "corrected_payload_hash": corrected_hash,
                }
            ),
        }
        correction_key = build_progress_event_key(correction_identity)
        correction_payload = dict(payload)
        correction_payload["event_key"] = correction_key
        correction_payload["event_type"] = "Correction"
        correction_payload["source_event_key"] = correction_identity["source_event_key"]
        correction_payload["reverses_event"] = reverses_target
        correction_payload["is_reversal"] = 0

        # Idempotency: if a deterministic correction already exists for this
        # (supersedes head + corrected hash), compare its payload.
        existing_correction_name = frappe.db.exists("Commission Target Progress Event", correction_key)
        if existing_correction_name:
            existing_corr = frappe.get_doc("Commission Target Progress Event", existing_correction_name)
            existing_corr_cmp = _immutable_payload_for_compare(existing_corr)
            new_corr_cmp = _immutable_payload_for_compare(frappe._dict(correction_payload))
            corr_diffs = _cmp_diffs(existing_corr_cmp, new_corr_cmp)
            if not corr_diffs:
                outcome, outcome_reason = _repair_outcome(correction_payload)
                if outcome == "repaired":
                    unchanged += 1
                    results.append({"original": existing_name, "correction": correction_key, "status": "unchanged"})
                else:
                    unresolved += 1
                    results.append({
                        "original": existing_name,
                        "correction": correction_key,
                        "status": "unresolved",
                        "reason": outcome_reason,
                    })
                continue

        try:
            doc_ev = frappe.get_doc({"doctype": "Commission Target Progress Event", **correction_payload})
            doc_ev.flags.ignore_permissions = True
            doc_ev.insert(ignore_permissions=True)
            outcome, outcome_reason = _repair_outcome(correction_payload)
            if outcome == "repaired":
                repaired += 1
                results.append({"original": existing_name, "correction": correction_key, "status": "repaired"})
            else:
                # The correction was stored, but it does not restore countable
                # progress: report the unresolved condition, not success.
                unresolved += 1
                results.append({
                    "original": existing_name,
                    "correction": correction_key,
                    "status": "unresolved",
                    "reason": outcome_reason,
                })
        except frappe.DuplicateEntryError:
            # Concurrent insert; re-check payload before declaring unchanged.
            existing_correction_name = frappe.db.exists("Commission Target Progress Event", correction_key)
            if existing_correction_name:
                existing_corr = frappe.get_doc("Commission Target Progress Event", existing_correction_name)
                existing_corr_cmp = _immutable_payload_for_compare(existing_corr)
                new_corr_cmp = _immutable_payload_for_compare(frappe._dict(correction_payload))
                if not _cmp_diffs(existing_corr_cmp, new_corr_cmp):
                    unchanged += 1
                    results.append({"original": existing_name, "correction": correction_key, "status": "unchanged"})
                else:
                    frappe.log_error(
                        title="Target progress repair conflict",
                        message=_canonical_json({"correction_key": correction_key}),
                    )
                    results.append({"original": existing_name, "correction": correction_key, "status": "failed", "error": "conflicting correction"})
            else:
                raise
        except Exception as e:
            frappe.log_error(title="Target progress repair failed", message=str(e))
            results.append({"original": existing_name, "status": "failed", "error": str(e)})

    # Audit comment on source doc (best-effort, but log failures).
    try:
        failed_count = sum(1 for r in (results or []) if (r.get("status") or "") == "failed")
        comment_text = _("Target progress repair by {0}: repaired={1}, unchanged={2}, unresolved={3}, failed={4}.").format(
            frappe.session.user, repaired, unchanged, unresolved, failed_count
        )
        if reason:
            comment_text += " " + _("Reason: {0}").format(reason)
        doc.add_comment("Comment", comment_text)
    except Exception as e:
        frappe.log_error(title="Target progress repair audit comment failed", message=str(e))

    failed_count = sum(1 for r in (results or []) if (r.get("status") or "") == "failed")
    if failed_count and (repaired or unchanged):
        status = "partial_success"
    elif failed_count and not repaired and unchanged == 0:
        status = "failed"
    elif repaired and unresolved:
        status = "partial_success"
    elif repaired:
        status = "repaired"
    elif unresolved:
        status = "unresolved"
    elif unchanged:
        status = "unchanged"
    else:
        status = "no_events"
    if force and repaired == 0 and unchanged == 0 and failed_count == 0:
        status = "no_events"
    return {
        "status": status,
        "source_doctype": source_doctype,
        "source_document": source_document,
        "repaired": repaired,
        "unchanged": unchanged,
        "unresolved": unresolved,
        "failed": failed_count,
        "results": results,
    }


# Aliases for compatibility (non-whitelisted; route through the canonical
# whitelisted entry point so authorization is always enforced).
def repair_target_progress_event(*args, **kwargs):
    # Translate the legacy ``doctype`` keyword only when the caller supplied it
    # and did not already bind ``source_doctype``.
    if "doctype" in kwargs and "source_doctype" not in kwargs:
        kwargs["source_doctype"] = kwargs.pop("doctype")
    elif "doctype" in kwargs:
        kwargs.pop("doctype", None)
    # Avoid passing ``source_doctype=None`` alongside a positional source_doctype,
    # which Python rejects as a duplicate binding before repair runs.
    if "source_doctype" in kwargs and kwargs.get("source_doctype") is None and len(args) >= 1:
        del kwargs["source_doctype"]
    return repair_invoice_target_progress_events(*args, **kwargs)


def repair_progress_event(*args, **kwargs):
    return repair_invoice_target_progress_events(*args, **kwargs)


def repair_target_progress(*args, **kwargs):
    return repair_invoice_target_progress_events(*args, **kwargs)


def repair_incomplete_progress_event(*args, **kwargs):
    return repair_invoice_target_progress_events(*args, **kwargs)


def recompute_invoice_target_progress_events(*args, **kwargs):
    return repair_invoice_target_progress_events(*args, **kwargs)


def recompute_target_progress_events(*args, **kwargs):
    return repair_invoice_target_progress_events(*args, **kwargs)


# Aliases for compatibility are defined above; no further module-level
# rebindings are needed.

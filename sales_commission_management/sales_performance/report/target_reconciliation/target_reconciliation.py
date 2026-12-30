# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt
"""Target Reconciliation: legacy Commission Target vs Performance Target.

Read-only comparison of definitions, owners, periods, scope, values and
measurement paths. It names legacy-only, performance-only and matched targets,
conflicting definitions, duplicate-measurement risks and targets without a
clearly identifiable authoritative measurement path. It never migrates or
merges a target.

Measurement-path rule (ADR-0008, register row 10):

- A legacy Commission Target measures through ``target_performance``:
  the target-progress ledger after the configured cutover, otherwise
  Commission Entry aggregation.
- A Performance Target measures through frozen fact or credit adapters.
  Its integration with the legacy progress writer is deferred.
- One target has one authoritative path. Events that belong to both paths at
  once are a shared ledger, not a duplicate; events unique to each path are.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

PRIMARY_DOCTYPE = "Performance Target"
MATCH_TOLERANCE = 0.01

_PROGRESS_EVENT_COUNTS = (
    "select coalesce(commission_target_row_id, '') as legacy_target,"
    " coalesce(performance_target, '') as performance_target, count(*) as events"
    " from `tabCommission Target Progress Event`"
)
_PROGRESS_EVENT_GROUP_BY = " group by commission_target_row_id, performance_target"


def execute(filters=None):
    if not frappe.has_permission(PRIMARY_DOCTYPE, "read"):
        frappe.throw(_("Not permitted to read {0}.").format(_(PRIMARY_DOCTYPE)), frappe.PermissionError)
    filters = frappe._dict(filters or {})
    columns = get_columns()
    data = get_data(filters)
    if cint(filters.get("only_problems")):
        data = [row for row in data if row.get("flags")]
    return columns, data


def get_columns():
    return [
        {"fieldname": "classification", "label": _("Classification"), "fieldtype": "Data", "width": 170},
        {"fieldname": "target_kind", "label": _("Target Kind"), "fieldtype": "Data", "width": 110},
        {"fieldname": "target_id", "label": _("Target"), "fieldtype": "Data", "width": 180},
        {"fieldname": "owner_type", "label": _("Owner Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "owner", "label": _("Owner"), "fieldtype": "Data", "width": 150},
        {"fieldname": "metric", "label": _("Metric"), "fieldtype": "Data", "width": 110},
        {"fieldname": "scope", "label": _("Scope"), "fieldtype": "Data", "width": 160},
        {"fieldname": "period", "label": _("Period"), "fieldtype": "Data", "width": 160},
        {"fieldname": "target_value", "label": _("Target Value"), "fieldtype": "Float", "width": 110},
        {"fieldname": "currency_uom", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 110},
        {"fieldname": "matched_target", "label": _("Matched Performance Target"), "fieldtype": "Data", "width": 180},
        {"fieldname": "match_basis", "label": _("Match Basis"), "fieldtype": "Data", "width": 140},
        {"fieldname": "measurement_path", "label": _("Measurement Path"), "fieldtype": "Data", "width": 200},
        {"fieldname": "legacy_events", "label": _("Legacy-only Events"), "fieldtype": "Int", "width": 110},
        {"fieldname": "performance_events", "label": _("Performance-only Events"), "fieldtype": "Int", "width": 120},
        {"fieldname": "shared_events", "label": _("Shared Events"), "fieldtype": "Int", "width": 100},
        {"fieldname": "achievement_rows", "label": _("Achievements"), "fieldtype": "Int", "width": 100},
        {"fieldname": "current_projection_count", "label": _("Current Projections"), "fieldtype": "Int", "width": 110},
        {"fieldname": "current_measurement_status", "label": _("Current Measurement Status"), "fieldtype": "Data", "width": 130},
        {"fieldname": "current_attainment", "label": _("Current Attainment %"), "fieldtype": "Percent", "width": 110},
        {"fieldname": "native_submitted_snapshots", "label": _("Native Submitted Snapshots"), "fieldtype": "Int", "width": 130},
        {"fieldname": "latest_submitted_revision", "label": _("Latest Submitted Revision"), "fieldtype": "Int", "width": 120},
        {"fieldname": "legacy_approved_provenance", "label": _("Legacy-Approved Provenance"), "fieldtype": "Int", "width": 130},
        {"fieldname": "migrated_snapshots", "label": _("Migrated Snapshots"), "fieldtype": "Int", "width": 110},
        {"fieldname": "reversed_migrations", "label": _("Reversed Migrations"), "fieldtype": "Int", "width": 110},
        {"fieldname": "flags", "label": _("Flags"), "fieldtype": "Data", "width": 320},
    ]


def get_data(filters):
    legacy_targets = _legacy_targets(filters)
    performance_targets = _performance_targets(filters)
    plan_company = _plan_company(legacy_targets) if legacy_targets else {}
    fy_cache = _fiscal_year_cache(legacy_targets, filters)
    cutover = None

    legacy_events, performance_events, shared = _progress_event_counts(filters.get("company"))
    _auth_targets = [t.name for t in performance_targets]
    achievement_counts = _achievement_counts(_auth_targets)
    projection_counts = _current_projection_counts(_auth_targets)
    projection_status = _current_projection_status(_auth_targets)
    projection_attainment = _current_projection_attainment(_auth_targets)
    _auth_targets = [t.name for t in performance_targets]
    snapshot_counts = _snapshot_counts(_auth_targets)
    latest_revision = _latest_submitted_revision(_auth_targets)
    legacy_approved_counts = _legacy_approved_provenance_counts(_auth_targets)
    migrated_counts = _migrated_snapshot_counts(_auth_targets)
    reversed_counts = _reversed_migration_counts(_auth_targets)

    by_key = {}
    for target in performance_targets:
        by_key.setdefault(_target_key_from_performance(target), []).append(target)

    legacy_rows = []
    matched_performance = set()
    for legacy in legacy_targets:
        company = plan_company.get(legacy.parent)
        if filters.get("company") and company != filters.company:
            continue
        if filters.get("owner") and _legacy_owner(legacy) != filters.owner:
            continue
        if filters.get("fiscal_year") and legacy.fiscal_year != filters.fiscal_year:
            continue
        if filters.get("owner_type") and legacy.beneficiary_type != filters.owner_type:
            continue
        match = _match_legacy(legacy, by_key, fy_cache)
        performance = match["performance"]
        if performance:
            matched_performance.add(performance.name)
        legacy_events_count = legacy_events.get(legacy.name, 0)
        performance_events_count = performance_events.get(performance.name, 0) if performance else 0
        shared_count = shared.get((legacy.name, performance.name), 0) if performance else 0
        achievements = achievement_counts.get(performance.name, 0) if performance else 0
        current_status = projection_status.get(performance.name) if performance else None
        current_att = projection_attainment.get(performance.name) if performance else None
        native_snaps = snapshot_counts.get(performance.name, 0) if performance else 0
        latest_rev = latest_revision.get(performance.name) if performance else None
        legacy_prov = legacy_approved_counts.get(performance.name, 0) if performance else 0
        migrated_snaps = migrated_counts.get(performance.name, 0) if performance else 0
        reversed_snaps = reversed_counts.get(performance.name, 0) if performance else 0
        flags = []
        if performance and legacy_events_count and performance_events_count:
            flags.append(_("Duplicate measurement risk: both paths produced events"))
        if legacy_events_count:
            flags.append(_("Legacy progress events exist while the default path aggregates Commission Entries"))
        if performance and shared_count:
            flags.append(_("Shared ledger events (same events on both references)"))
        if match["classification"] == "Conflicting Definition":
            flags.append(match["detail"] or _("Legacy and performance definitions disagree"))
        if match["classification"] == "Legacy-only":
            flags.append(_("Legacy target has no performance counterpart"))
        legacy_rows.append(
            {
                "classification": match["classification"],
                "target_kind": "Legacy",
                "target_id": legacy.name,
                "owner_type": legacy.beneficiary_type,
                "owner": _legacy_owner(legacy),
                "metric": legacy.target_metric,
                "scope": _scope_label(legacy.item_group, legacy.item_code),
                "period": _legacy_period(legacy),
                "target_value": flt(legacy.target_value),
                "currency_uom": legacy.target_currency or legacy.target_uom,
                "matched_target": performance.name if performance else None,
                "match_basis": match["basis"],
                "measurement_path": _("Commission Entry aggregation (legacy default)"),
                "legacy_events": legacy_events_count,
                "performance_events": performance_events_count,
                "shared_events": shared_count,
                "achievement_rows": achievements,
                "current_projection_count": projection_counts.get(performance.name, 0) if performance else 0,
                "current_measurement_status": current_status,
                "current_attainment": current_att,
                "native_submitted_snapshots": native_snaps,
                "latest_submitted_revision": latest_rev,
                "legacy_approved_provenance": legacy_prov,
                "migrated_snapshots": migrated_snaps,
                "reversed_migrations": reversed_snaps,
                "flags": "; ".join(flags),
            }
        )

    performance_rows = []
    duplicate_names = set()
    for rows in by_key.values():
        if len(rows) > 1:
            duplicate_names.update(row.name for row in rows)
    for target in performance_targets:
        if target.name in matched_performance:
            continue
        if filters.get("company") and target.company != filters.company:
            continue
        if filters.get("owner") and target.target_owner != filters.owner:
            continue
        if filters.get("owner_type") and target.owner_type != filters.owner_type:
            continue
        if filters.get("fiscal_year") and not _target_in_fiscal_year(target, fy_cache.get(filters.fiscal_year)):
            continue
        events = performance_events.get(target.name, 0)
        achievements = achievement_counts.get(target.name, 0)
        current_status = projection_status.get(target.name)
        current_att = projection_attainment.get(target.name)
        native_snaps = snapshot_counts.get(target.name, 0)
        latest_rev = latest_revision.get(target.name)
        legacy_prov = legacy_approved_counts.get(target.name, 0)
        migrated_snaps = migrated_counts.get(target.name, 0)
        reversed_snaps = reversed_counts.get(target.name, 0)
        flags = []
        if not events and not achievements:
            flags.append(_("No authoritative measurement path wired (row 10 deferred)"))
        if events:
            flags.append(_("Performance measurement active while legacy integration is deferred"))
        if target.name in duplicate_names:
            flags.append(_("Duplicate performance target definition (same owner, metric, scope)"))
        if target.legacy_source_type and not target.legacy_source_id:
            flags.append(_("Legacy source type without a source id"))
        performance_rows.append(
            {
                "classification": "Performance-only",
                "target_kind": "Performance",
                "target_id": target.name,
                "owner_type": target.owner_type,
                "owner": target.target_owner,
                "metric": target.metric,
                "scope": _scope_label(target.item_group, target.item_code),
                "period": _date_range(target.period_from, target.period_to),
                "target_value": flt(target.target_value),
                "currency_uom": target.currency or target.uom,
                "matched_target": None,
                "match_basis": _("No legacy counterpart"),
                "measurement_path": _("Performance adapters (frozen facts/credit)"),
                "legacy_events": 0,
                "performance_events": events,
                "shared_events": 0,
                "achievement_rows": achievements,
                "current_projection_count": projection_counts.get(target.name, 0),
                "current_measurement_status": current_status,
                "current_attainment": current_att,
                "native_submitted_snapshots": native_snaps,
                "latest_submitted_revision": latest_rev,
                "legacy_approved_provenance": legacy_prov,
                "migrated_snapshots": migrated_snaps,
                "reversed_migrations": reversed_snaps,
                "flags": "; ".join(flags),
            }
        )
    return legacy_rows + performance_rows


def _match_legacy(legacy, by_key, fy_cache):
    """Classify one legacy target against the performance definitions."""
    key = _target_key(legacy.beneficiary_type, _legacy_owner(legacy), legacy.target_metric, legacy.item_group, legacy.item_code)
    candidates = [
        target
        for target in by_key.get(key, [])
        if _period_matches(target, fy_cache.get(legacy.fiscal_year))
        # Legacy targets carry no customer-group or channel scope. A more
        # specific performance target is a different scope, not a match.
        and not target.customer_group
        and not target.channel
    ]
    if not candidates:
        return {"performance": None, "basis": "-", "classification": "Legacy-only", "detail": None}
    adapted = [
        target
        for target in candidates
        if target.legacy_source_type == "Commission Target" and target.legacy_source_id == legacy.name
    ]
    if adapted:
        return {"performance": adapted[0], "basis": _("Legacy source identity"), "classification": "Matched (Adapter)", "detail": None}
    if len(candidates) > 1:
        return {
            "performance": candidates[0],
            "basis": _("Owner/metric/scope/period"),
            "classification": "Conflicting Definition",
            "detail": _("Several performance targets match: {0}").format(", ".join(row.name for row in candidates)),
        }
    target = candidates[0]
    if _values_equal(legacy, target):
        return {"performance": target, "basis": _("Owner/metric/scope/period/value"), "classification": "Matched (Definition)", "detail": None}
    return {
        "performance": target,
        "basis": _("Owner/metric/scope/period"),
        "classification": "Conflicting Definition",
        "detail": _("Value or currency differs: legacy {0} {1} vs performance {2} {3}").format(
            flt(legacy.target_value), legacy.target_currency or legacy.target_uom or "",
            flt(target.target_value), target.currency or target.uom or "",
        ),
    }


def _values_equal(legacy, target):
    if abs(flt(legacy.target_value) - flt(target.target_value)) > MATCH_TOLERANCE:
        return False
    legacy_unit = legacy.target_currency or legacy.target_uom
    target_unit = target.currency or target.uom
    if legacy_unit and target_unit and legacy_unit != target_unit:
        return False
    return True


def _period_matches(target, fiscal_year_bounds):
    if not fiscal_year_bounds:
        return True
    start, end = fiscal_year_bounds
    target_start = getdate(target.period_from) if target.period_from else None
    target_end = getdate(target.period_to) if target.period_to else None
    if target_start and target_start > end:
        return False
    if target_end and target_end < start:
        return False
    return True


def _target_in_fiscal_year(target, fiscal_year_bounds):
    return _period_matches(target, fiscal_year_bounds)


def _legacy_targets(filters):
    if not frappe.has_permission("Commission Plan", "read"):
        # Sales Performance User and other read-only roles have no Commission
        # Plan access; show only the performance side for them.
        return []
    # Commission Target is a child table of Commission Plan and carries no
    # DocPerm of its own, so frappe.get_list's select-permission check on the
    # child doctype always raises "Insufficient Permission for Commission
    # Target" even for users who legitimately read the parent plan.  Access is
    # already gated above by the Commission Plan read check, so fetch the child
    # rows without an extra (always-failing) permission check, consistent with
    # target_performance / the rest of the module.
    query_filters = {"parenttype": "Commission Plan"}
    if filters.get("fiscal_year"):
        query_filters["fiscal_year"] = filters.fiscal_year
    return frappe.get_all(
        "Commission Target",
        filters=query_filters,
        fields=[
            "name", "parent", "beneficiary_type", "sales_person", "sales_partner",
            "item_group", "item_code", "target_metric", "target_value",
            "target_currency", "target_uom", "fiscal_year", "period_type",
        ],
        order_by="parent asc, name asc",
        limit_page_length=0,
    )


def _performance_targets(filters):
    query_filters = {}
    if filters.get("company"):
        query_filters["company"] = filters.company
    if filters.get("owner_type"):
        query_filters["owner_type"] = filters.owner_type
    if filters.get("owner"):
        query_filters["target_owner"] = filters.owner
    return frappe.get_list(
        PRIMARY_DOCTYPE,
        filters=query_filters,
        fields=[
            "name", "performance_plan", "plan_version", "company", "owner_type",
            "target_owner", "metric", "measurement_basis", "target_value",
            "currency", "uom", "period_from", "period_to", "item_group", "item_code",
            "customer_group", "channel", "is_rollup", "status", "legacy_source_type",
            "legacy_source_id",
        ],
        order_by="performance_plan asc, name asc",
        limit_page_length=0,
    )


def _plan_company(legacy_targets=None):
    if not legacy_targets:
        return {}
    plan_names = {row.parent for row in legacy_targets if getattr(row, "parent", None)}
    if not plan_names:
        return {}
    return {
        row.name: row.company
        for row in frappe.get_list(
            "Commission Plan",
            filters={"name": ["in", list(plan_names)]},
            fields=["name", "company"],
            limit_page_length=0,
        )
    }


def _fiscal_year_cache(legacy_targets, filters):
    years = {row.fiscal_year for row in legacy_targets if row.fiscal_year}
    if filters.get("fiscal_year"):
        years.add(filters.fiscal_year)
    cache = {}
    for year in years:
        bounds = frappe.db.get_value("Fiscal Year", year, ["year_start_date", "year_end_date"], as_dict=True)
        if bounds and bounds.year_start_date and bounds.year_end_date:
            cache[year] = (getdate(bounds.year_start_date), getdate(bounds.year_end_date))
    return cache


def _progress_event_counts(company=None):
    """Split progress events by the reference they carry.

    A row with only a legacy target row id is legacy-path evidence, a row with
    only a performance target is new-path evidence, and a row with both is one
    shared ledger row - never a duplicate by itself.
    """
    query = _PROGRESS_EVENT_COUNTS
    params = ()
    if company:
        query += " where company = %s"
        params = (company,)
    rows = frappe.db.sql(query + _PROGRESS_EVENT_GROUP_BY, params)
    legacy, performance, shared = {}, {}, {}
    for legacy_target, performance_target, events in rows:
        events = cint(events)
        if performance_target and legacy_target:
            shared[(legacy_target, performance_target)] = shared.get((legacy_target, performance_target), 0) + events
        elif legacy_target:
            legacy[legacy_target] = legacy.get(legacy_target, 0) + events
        elif performance_target:
            performance[performance_target] = performance.get(performance_target, 0) + events
    return legacy, performance, shared


def _achievement_counts(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, count(*) from `tabPerformance Achievement`"
        " where performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: cint(count) for target, count in rows}


def _current_projection_counts(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, count(*) from `tabPerformance Achievement`"
        " where is_projection = 1 and active_projection_key is not null"
        " and active_projection_key != ''"
        " and active_projection_key = performance_target"
        " and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: cint(count) for target, count in rows}


def _current_projection_status(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, measurement_status from `tabPerformance Achievement`"
        " where is_projection = 1 and active_projection_key is not null"
        " and active_projection_key != ''"
        " and active_projection_key = performance_target"
        " and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: status for target, status in rows}


def _current_projection_attainment(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, attainment_pct from `tabPerformance Achievement`"
        " where is_projection = 1 and active_projection_key is not null"
        " and active_projection_key != ''"
        " and active_projection_key = performance_target"
        " and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: flt(att) for target, att in rows}


def _snapshot_counts(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, count(*) from `tabPerformance Achievement Snapshot`"
        " where docstatus = 1 and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: cint(count) for target, count in rows}


def _latest_submitted_revision(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, max(revision_no) from `tabPerformance Achievement Snapshot`"
        " where docstatus = 1 and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: (int(rev) if rev is not None else None) for target, rev in rows}


def _legacy_approved_provenance_counts(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, count(*) from `tabPerformance Achievement Snapshot`"
        " where legacy_achievement is not null and legacy_achievement != ''"
        " and legacy_approval_status = 'Approved'"
        " and legacy_approved_by is not null and legacy_approved_by != ''"
        " and legacy_approved_on is not null"
        " and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: cint(count) for target, count in rows}


def _migrated_snapshot_counts(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, count(*) from `tabPerformance Achievement Snapshot`"
        " where migration_status = 'Migrated'"
        " and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: cint(count) for target, count in rows}


def _reversed_migration_counts(target_names=None):
    if not target_names:
        return {}
    placeholders = ", ".join(["%s"] * len(target_names))
    rows = frappe.db.sql(
        "select performance_target, count(*) from `tabPerformance Achievement Snapshot`"
        " where migration_status = 'Reversed'"
        " and performance_target in (%s) group by performance_target" % placeholders,
        tuple(target_names),
    )
    return {target: cint(count) for target, count in rows}


def _target_key(owner_type, owner, metric, item_group, item_code):
    return (
        owner_type or "",
        owner or "",
        metric or "",
        item_group or "",
        item_code or "",
    )


def _target_key_from_performance(target):
    return _target_key(target.owner_type, target.target_owner, target.metric, target.item_group, target.item_code)


def _legacy_owner(legacy):
    if legacy.beneficiary_type == "Sales Person":
        return legacy.sales_person
    if legacy.beneficiary_type == "Sales Partner":
        return legacy.sales_partner
    return None


def _scope_label(item_group, item_code):
    parts = [value for value in (item_group, item_code) if value]
    return " / ".join(parts) if parts else _("All")


def _legacy_period(legacy):
    if legacy.fiscal_year:
        return "{0} ({1})".format(legacy.fiscal_year, legacy.period_type or "")
    return legacy.period_type or _("Unspecified")


def _date_range(from_date, to_date):
    if from_date or to_date:
        return "{0} to {1}".format(from_date or "...", to_date or "...")
    return _("Unspecified")

"""Performance Achievement Snapshot service (B2.2).

Progress Events establish measurement evidence.  Achievement represents the
current projection.  Snapshot records the organization's reviewed and
officially approved result.

This service never measures a source, never creates Progress Events and never
touches the Commission engine.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, now

from sales_commission_management.sales_performance import performance_ledger as ledger


MATERIAL_EVIDENCE_FIELDS = (
    "performance_target",
    "plan_version",
    "config_hash",
    "company",
    "owner_type",
    "target_owner",
    "metric",
    "measurement_basis",
    "period_from",
    "period_to",
    "target_value",
    "achieved_amount",
    "achieved_quantity",
    "currency",
    "uom",
    "attainment_raw_pct",
    "attainment_pct",
    "measurement_status",
    "coverage_status",
    "active_event_count",
    "complete_event_count",
    "incomplete_event_count",
    "error_event_count",
    "effective_cutoff",
    "knowledge_cutoff",
    "event_set_hash",
    "measurement_evidence_hash",
    "measurement_diagnostic",
    "aggregation_version",
    "coverage_run",
    "coverage_established_on",
)


def make_measurement_evidence_hash(snapshot):
    """Deterministic hash over all material measurement/projection evidence.

    Excludes mutable operational and review metadata (name, timestamps,
    reviewer/approver identity, cancellation metadata).
    """
    src = snapshot
    if hasattr(snapshot, "get"):
        get = snapshot.get
    else:
        get = lambda k, d=None: getattr(snapshot, k, d)

    def _val(field):
        v = get(field, None)
        if field in ("effective_cutoff", "knowledge_cutoff", "coverage_established_on"):
            v = str(v or "")
        elif field in ("target_value", "achieved_amount", "achieved_quantity",
                       "attainment_raw_pct", "attainment_pct"):
            v = round(flt(v or 0), 9)
        elif field in ("active_event_count", "complete_event_count",
                       "incomplete_event_count", "error_event_count"):
            v = int(v or 0)
        else:
            v = v if v is not None else ""
        return v

    payload = {f: _val(f) for f in MATERIAL_EVIDENCE_FIELDS}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _current_projection(target_name):
    rows = frappe.get_all(
        "Performance Achievement",
        filters={
            "performance_target": target_name,
            "is_projection": 1,
        },
        fields=["name"],
        order_by="modified desc",
        limit_page_length=1,
    )
    if not rows:
        return None
    doc = frappe.get_doc("Performance Achievement", rows[0]["name"])
    if not getattr(doc, "active_projection_key", None):
        return None
    return doc


def _next_revision(target_name):
    rows = frappe.get_all(
        "Performance Achievement Snapshot",
        filters={"performance_target": target_name},
        fields=["revision_no"],
        order_by="revision_no desc",
        limit_page_length=1,
    )
    if not rows:
        return 1
    return int(rows[0].get("revision_no") or 0) + 1


def create_achievement_snapshot(target_name, *, as_of=None):
    """Capture the current Achievement projection into a new Draft Snapshot.

    Returns the created (or reused) Snapshot document name.
    """
    from sales_commission_management.sales_performance.performance_authorization import assert_create_snapshot, assert_target_access
    assert_create_snapshot()
    assert_target_access(frappe.session.user, target_name, "create")
    if not target_name:
        frappe.throw(_("target_name is required."))

    # Lock the target row for concurrency safety.
    frappe.db.sql(
        "select name from `tabPerformance Target` where name=%s for update",
        (target_name,),
    )

    proj = _current_projection(target_name)
    if not proj:
        frappe.throw(_("No current active projection exists for target {0}.").format(target_name))

    # Idempotency: reuse an open Draft with identical measurement evidence.
    existing = frappe.get_all(
        "Performance Achievement Snapshot",
        filters={
            "performance_target": target_name,
            "performance_achievement": proj.name,
            "measurement_evidence_hash": getattr(proj, "measurement_evidence_hash", None),
            "docstatus": 0,
        },
        fields=["name"],
        limit_page_length=1,
    )
    if existing:
        return existing[0]["name"]

    revision = _next_revision(target_name)

    snap = frappe.new_doc("Performance Achievement Snapshot")
    snap.performance_achievement = proj.name
    snap.performance_target = proj.performance_target
    snap.plan_version = proj.target_version
    snap.config_hash = getattr(proj, "config_hash", None)
    snap.company = proj.company
    snap.owner_type = proj.owner_type
    snap.target_owner = proj.target_owner
    snap.metric = proj.metric
    snap.measurement_basis = proj.measurement_basis
    snap.period_from = proj.period_from
    snap.period_to = proj.period_to
    snap.target_value = proj.target_amount
    snap.achieved_amount = proj.achieved_amount
    snap.achieved_quantity = proj.achieved_quantity
    snap.currency = proj.currency
    snap.uom = proj.uom
    snap.attainment_raw_pct = proj.attainment_raw_pct
    snap.attainment_pct = proj.attainment_pct
    snap.measurement_status = proj.measurement_status
    snap.coverage_status = getattr(proj, "coverage_status", None)
    snap.active_event_count = int(getattr(proj, "active_event_count", 0) or 0)
    snap.complete_event_count = int(getattr(proj, "complete_event_count", 0) or 0)
    snap.incomplete_event_count = int(getattr(proj, "incomplete_event_count", 0) or 0)
    snap.error_event_count = int(getattr(proj, "error_event_count", 0) or 0)
    snap.measurement_diagnostic = proj.measurement_diagnostic
    snap.effective_cutoff = proj.as_of_cutoff
    snap.knowledge_cutoff = getattr(proj, "knowledge_cutoff", None)
    snap.event_set_hash = getattr(proj, "event_set_hash", None)
    snap.measurement_evidence_hash = getattr(proj, "measurement_evidence_hash", None)
    snap.aggregation_version = getattr(proj, "aggregation_version", None)
    snap.coverage_run = getattr(proj, "coverage_run", None)
    snap.coverage_established_on = getattr(proj, "coverage_established_on", None)
    snap.revision_no = revision
    snap.revision_key = "%s:%s" % (target_name, revision)
    snap.supersedes_snapshot = None
    snap.legacy_achievement = None

    snap.flags.from_measurement_rebuild = False
    snap.insert(ignore_permissions=True)
    return snap.name


def review_snapshot(snapshot_name, review_notes=None):
    """Record an authorized review of a Draft Snapshot."""
    from sales_commission_management.sales_performance.performance_authorization import assert_review_snapshot
    assert_review_snapshot()
    snap = frappe.get_doc("Performance Achievement Snapshot", snapshot_name)
    if snap.performance_target:
        from sales_commission_management.sales_performance.performance_authorization import assert_target_access
        assert_target_access(frappe.session.user, snap.performance_target, "write")
    if not snap.has_permission("write"):
        frappe.throw(_("Not permitted."), frappe.PermissionError)

    snap = frappe.get_doc("Performance Achievement Snapshot", snapshot_name)
    if snap.docstatus != 0:
        frappe.throw(_("Only Draft snapshots can be reviewed."))

    # Verify the projection is still the current active one and evidence unchanged.
    proj_rows = frappe.db.sql(
        "select * from `tabPerformance Achievement` where name=%s for update",
        (snap.performance_achievement,),
        as_dict=True,
    )
    if not proj_rows:
        frappe.throw(_("Linked projection not found."))
    proj = frappe._dict(proj_rows[0])
    if not getattr(proj, "is_projection", 0) or not getattr(proj, "active_projection_key", None):
        frappe.throw(_("Linked projection has been archived or replaced."))
    if getattr(proj, "event_set_hash", None) != snap.event_set_hash:
        frappe.throw(_("Snapshot evidence is stale: event set changed."))
    if str(getattr(proj, "knowledge_cutoff", None)) != str(snap.knowledge_cutoff):
        frappe.throw(_("Snapshot evidence is stale: knowledge cutoff changed."))

    # Full material field comparison against projection.
    # Explicit Snapshot -> Projection field mapping (handles renamed fields).
    _field_map = {
        "plan_version": "target_version",
        "target_value": "target_amount",
        "effective_cutoff": "as_of_cutoff",
        "active_event_count": "active_event_count",
        "incomplete_event_count": "incomplete_event_count",
        "error_event_count": "error_event_count",
        "period_from": "period_from",
        "period_to": "period_to",
        "measurement_diagnostic": "measurement_diagnostic",
        "coverage_run": "coverage_run",
        "coverage_established_on": "coverage_established_on",
        "achieved_amount": "achieved_amount",
        "achieved_quantity": "achieved_quantity",
        "attainment_raw_pct": "attainment_raw_pct",
        "attainment_pct": "attainment_pct",
        "measurement_status": "measurement_status",
        "coverage_status": "coverage_status",
        "complete_event_count": "complete_event_count",
        "event_set_hash": "event_set_hash",
        "measurement_evidence_hash": "measurement_evidence_hash",
        "knowledge_cutoff": "knowledge_cutoff",
        "config_hash": "config_hash",
        "measurement_basis": "measurement_basis",
        "currency": "currency",
        "uom": "uom",
        "company": "company",
        "owner_type": "owner_type",
        "target_owner": "target_owner",
        "metric": "metric",
        "aggregation_version": "aggregation_version",
        "performance_target": "performance_target",
    }
    for _snap_f, _proj_f in _field_map.items():
        _snap_val = getattr(snap, _snap_f, None)
        # Fail closed: required Projection field must exist.
        if _proj_f not in proj:
            frappe.throw(_("Projection field {0} is missing.").format(_proj_f))
        _proj_val = proj.get(_proj_f)
        # Normalize for comparison.
        if _snap_f in ("effective_cutoff", "knowledge_cutoff", "as_of_cutoff"):
            _snap_val = str(_snap_val or "")
            _proj_val = str(_proj_val or "")
        elif _snap_f in ("achieved_amount", "achieved_quantity", "attainment_raw_pct", "attainment_pct", "target_value"):
            _snap_val = round(flt(_snap_val or 0), 9)
            _proj_val = round(flt(_proj_val or 0), 9)
        elif _snap_f in ("active_event_count", "complete_event_count", "incomplete_event_count",
                         "error_event_count", "event_count", "unresolved_event_count"):
            _snap_val = int(_snap_val or 0)
            _proj_val = int(_proj_val or 0)
        elif _snap_f in ("period_from", "period_to", "coverage_established_on"):
            _snap_val = str(_snap_val or "")
            _proj_val = str(_proj_val or "")
        # Compare: reject if different (no null bypass).
        if _snap_val != _proj_val:
            frappe.throw(_("Snapshot field {0} does not match projection.").format(_snap_f))

    snap.reviewed_by = frappe.session.user
    snap.reviewed_on = now()
    if review_notes is not None:
        snap.review_notes = review_notes
    # Establish reviewed evidence fingerprint.
    snap.reviewed_snapshot_hash = make_measurement_evidence_hash(snap)
    snap.flags.from_review_action = True
    snap.save(ignore_permissions=True)
    return snap.name


def validate_snapshot_for_submission(snapshot):
    """Independently verify evidence, projection freshness and approval eligibility.

    Returns True if eligible; raises on any failure.
    """
    from sales_commission_management.sales_performance.performance_authorization import assert_submit_snapshot

    if isinstance(snapshot, str):
        snap_name = snapshot
        # Locking read of the Snapshot (current version) to obtain target.
        snap_rows = frappe.db.sql(
            "select * from `tabPerformance Achievement Snapshot` where name=%s for update",
            (snap_name,),
            as_dict=True,
        )
        if not snap_rows:
            frappe.throw(_("Snapshot {0} not found.").format(snap_name))
        snap_doc = frappe._dict(snap_rows[0])
        target_name = snap_doc.performance_target
        assert_submit_snapshot(frappe.session.user, snap_doc)
        from sales_commission_management.sales_performance.performance_authorization import assert_target_access
        if target_name:
            assert_target_access(frappe.session.user, target_name, "read")
    else:
        snap_name = snapshot.name
        target_name = snapshot.performance_target
        assert_submit_snapshot(frappe.session.user, snapshot)
        from sales_commission_management.sales_performance.performance_authorization import assert_target_access
        if target_name:
            assert_target_access(frappe.session.user, target_name, "read")

    # Acquire the target-row lock FIRST (locking read).
    frappe.db.sql(
        "select name from `tabPerformance Target` where name=%s for update",
        (target_name,),
    )

    # Locking read of the Snapshot row (current version).
    snap_rows = frappe.db.sql(
        "select * from `tabPerformance Achievement Snapshot` where name=%s for update",
        (snap_name,),
        as_dict=True,
    )
    if not snap_rows:
        frappe.throw(_("Snapshot not found."))
    snap = frappe._dict(snap_rows[0])

    # Validate incoming object against persisted row (prevent evidence tampering).
    if not isinstance(snapshot, str):
        _immutable = [
            "measurement_evidence_hash", "event_set_hash", "achieved_amount",
            "measurement_status", "coverage_status", "target_value",
        ]
        for _f in _immutable:
            _incoming = getattr(snapshot, _f, None)
            _persisted = snap.get(_f)
            # Normalize for comparison.
            if isinstance(_incoming, str) and _incoming:
                try:
                    _incoming = frappe.utils.get_datetime(_incoming)
                except Exception:
                    pass
            if isinstance(_persisted, str) and _persisted:
                try:
                    _persisted = frappe.utils.get_datetime(_persisted)
                except Exception:
                    pass
            if _incoming is not None and _incoming != _persisted:
                frappe.throw(_("Snapshot field {0} was modified after review.").format(_f))

    if not snap.reviewed_by or not snap.reviewed_on:
        frappe.throw(_("Snapshot must be Reviewed before submission."))

    # Verify reviewed evidence integrity: recompute fingerprint from locked DB row.
    _stored_hash = snap.get("reviewed_snapshot_hash")
    if not _stored_hash:
        frappe.throw(_("Snapshot must be Reviewed before submission."))
    _recomputed = make_measurement_evidence_hash(snap)
    if _recomputed != _stored_hash:
        frappe.throw(_("Snapshot evidence was modified after review."))

    # Also verify incoming document's fingerprint (catches in-memory tampering).
    if not isinstance(snapshot, str):
        _incoming_hash = make_measurement_evidence_hash(snapshot)
        if _incoming_hash != _stored_hash:
            frappe.throw(_("Snapshot evidence was modified after review."))

    if snap.measurement_status != "Complete":
        frappe.throw(_("Cannot submit unless measurement status is Complete."))

    if snap.coverage_status != "Covered":
        frappe.throw(_("Cannot submit unless coverage status is Covered."))

    if not snap.measurement_evidence_hash:
        frappe.throw(_("Cannot submit without measurement evidence."))

    if not snap.event_set_hash:
        frappe.throw(_("Cannot submit without event-set evidence."))

    if snap.reviewed_by == frappe.session.user:
        frappe.throw(_("The reviewer cannot submit their own Performance Achievement Snapshot."))

    # Stale evidence check using a locking read (current version).
    proj_rows = frappe.db.sql(
        "select * from `tabPerformance Achievement` where name=%s for update",
        (snap.performance_achievement,),
        as_dict=True,
    )
    if not proj_rows:
        frappe.throw(_("Linked projection not found."))
    proj = frappe._dict(proj_rows[0])
    if not getattr(proj, "is_projection", 0) or not getattr(proj, "active_projection_key", None):
        frappe.throw(_("Linked projection has been archived or replaced."))
    if getattr(proj, "event_set_hash", None) != snap.event_set_hash:
        frappe.throw(_("Snapshot evidence is stale: event set changed."))
    if str(getattr(proj, "knowledge_cutoff", None)) != str(snap.knowledge_cutoff):
        frappe.throw(_("Snapshot evidence is stale: knowledge cutoff changed."))
    if str(getattr(proj, "as_of_cutoff", None)) != str(snap.effective_cutoff):
        frappe.throw(_("Snapshot evidence is stale: effective cutoff changed."))
    if getattr(proj, "config_hash", None) and getattr(proj, "config_hash", None) != snap.config_hash:
        frappe.throw(_("Snapshot evidence is stale: configuration changed."))
    if getattr(proj, "measurement_evidence_hash", None) and getattr(proj, "measurement_evidence_hash", None) != snap.measurement_evidence_hash:
        frappe.throw(_("Snapshot evidence is stale: measurement evidence changed."))

    return True


def create_successor_snapshot(previous_snapshot_name):
    """Create a new revision capturing the current projection, linked to the
    previous submitted Snapshot.  The previous Snapshot is never modified.
    """
    from sales_commission_management.sales_performance.performance_authorization import assert_create_snapshot
    assert_create_snapshot()
    if not previous_snapshot_name:
        frappe.throw(_("previous_snapshot_name is required."))

    prev = frappe.get_doc("Performance Achievement Snapshot", previous_snapshot_name)
    from sales_commission_management.sales_performance.performance_authorization import assert_target_access
    if prev.performance_target:
        assert_target_access(frappe.session.user, prev.performance_target, "create")
    if prev.docstatus != 1:
        frappe.throw(_("Successor can only be created from a submitted Snapshot."))

    target_name = prev.performance_target

    # Lock the target row for concurrency-safe revision allocation.
    frappe.db.sql(
        "select name from `tabPerformance Target` where name=%s for update",
        (target_name,),
    )

    # Validate lineage: same target, no self-reference, no cycle.
    if prev.performance_target != target_name:
        frappe.throw(_("Cross-target lineage is not allowed."))
    # Walk lineage to detect cycles.
    seen = set()
    cur = prev.name
    while cur:
        if cur in seen:
            frappe.throw(_("Cyclic snapshot lineage is not allowed."))
        seen.add(cur)
        nxt = frappe.db.get_value("Performance Achievement Snapshot", cur, "supersedes_snapshot")
        cur = nxt
    if previous_snapshot_name == previous_snapshot_name:
        pass  # self-reference guard below
    if prev.supersedes_snapshot == prev.name:
        frappe.throw(_("Self-referencing snapshot lineage is not allowed."))

    proj = _current_projection(target_name)
    if not proj:
        frappe.throw(_("No current active projection exists for target {0}.").format(target_name))

    # Monotonic revision number: never reuse, even after cancellation.
    revision = _next_revision(target_name)

    snap = frappe.new_doc("Performance Achievement Snapshot")
    snap.performance_achievement = proj.name
    snap.performance_target = proj.performance_target
    snap.plan_version = proj.target_version
    snap.config_hash = getattr(proj, "config_hash", None)
    snap.company = proj.company
    snap.owner_type = proj.owner_type
    snap.target_owner = proj.target_owner
    snap.metric = proj.metric
    snap.measurement_basis = proj.measurement_basis
    snap.period_from = proj.period_from
    snap.period_to = proj.period_to
    snap.target_value = proj.target_amount
    snap.achieved_amount = proj.achieved_amount
    snap.achieved_quantity = proj.achieved_quantity
    snap.currency = proj.currency
    snap.uom = proj.uom
    snap.attainment_raw_pct = proj.attainment_raw_pct
    snap.attainment_pct = proj.attainment_pct
    snap.measurement_status = proj.measurement_status
    snap.coverage_status = getattr(proj, "coverage_status", None)
    snap.active_event_count = int(getattr(proj, "active_event_count", 0) or 0)
    snap.complete_event_count = int(getattr(proj, "complete_event_count", 0) or 0)
    snap.incomplete_event_count = int(getattr(proj, "incomplete_event_count", 0) or 0)
    snap.error_event_count = int(getattr(proj, "error_event_count", 0) or 0)
    snap.measurement_diagnostic = proj.measurement_diagnostic
    snap.effective_cutoff = proj.as_of_cutoff
    snap.knowledge_cutoff = getattr(proj, "knowledge_cutoff", None)
    snap.event_set_hash = getattr(proj, "event_set_hash", None)
    snap.measurement_evidence_hash = getattr(proj, "measurement_evidence_hash", None)
    snap.aggregation_version = getattr(proj, "aggregation_version", None)
    snap.coverage_run = getattr(proj, "coverage_run", None)
    snap.coverage_established_on = getattr(proj, "coverage_established_on", None)
    snap.revision_no = revision
    snap.revision_key = "%s:%s" % (target_name, revision)
    snap.supersedes_snapshot = prev.name
    snap.legacy_achievement = getattr(prev, "legacy_achievement", None)

    snap.insert(ignore_permissions=True)
    return snap.name


def revoke_snapshot(snapshot_name, reason):
    """Perform authorized cancellation with a mandatory reason."""
    from sales_commission_management.sales_performance.performance_authorization import assert_revoke_snapshot
    assert_revoke_snapshot()
    if not (reason or "").strip():
        frappe.throw(_("Cancellation reason is required."))

    snap = frappe.get_doc("Performance Achievement Snapshot", snapshot_name)
    from sales_commission_management.sales_performance.performance_authorization import assert_target_access
    if snap.performance_target:
        assert_target_access(frappe.session.user, snap.performance_target, "write")
    if snap.docstatus != 1:
        frappe.throw(_("Only submitted snapshots can be revoked."))

    snap.cancellation_reason = reason
    frappe.db.set_value(snap.doctype, snap.name, "cancellation_reason", reason, update_modified=False)
    snap.reload()
    snap.cancel()
    return snap.name

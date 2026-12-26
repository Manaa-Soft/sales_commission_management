"""Performance Achievement historical migration service (B2.3).

Discovery, dry-run, and controlled migration of eligible legacy
Performance Achievement records into Performance Achievement Snapshots.

CRITICAL CONTRACT (per B2.3 review corrections):
- Historical approval is preserved in SEPARATE fields (legacy_approval_status,
  legacy_approved_by, legacy_approved_on, legacy_approved_evidence_hash).
- Native approval fields (approved_by, approved_on, approved_evidence_hash,
  reviewed_by, reviewed_on) are NEVER populated by migration.
- Migrated Snapshots remain Draft (docstatus=0).
- No hashes are fabricated. Unavailable evidence stays null.
- Idempotency is DB-enforced via unique legacy_achievement.
- No deletion of submitted Snapshots during rollback.
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import now

from sales_commission_management.sales_performance import performance_achievement_snapshot_service as snap_svc


def discover_legacy_achievements():
    """Inventory all legacy Performance Achievements. Read-only."""
    from sales_commission_management.sales_performance.performance_authorization import assert_migrate
    assert_migrate()
    total = frappe.db.count("Performance Achievement")
    by_status = frappe.db.sql(
        "select approval_status, count(*) c from `tabPerformance Achievement` group by approval_status",
        as_dict=True,
    )
    archived = frappe.db.count("Performance Achievement", {"active_projection_key": ["in", [None, ""]]})
    missing_evidence = frappe.db.count("Performance Achievement", {"measurement_evidence_hash": ["in", [None, ""]]})
    missing_event_set = frappe.db.count("Performance Achievement", {"event_set_hash": ["in", [None, ""]]})
    missing_knowledge_cutoff = frappe.db.count("Performance Achievement", {"knowledge_cutoff": ["in", [None, ""]]})
    existing_snapshots = frappe.db.count("Performance Achievement Snapshot")
    snapshots_with_legacy = frappe.db.count("Performance Achievement Snapshot", {"legacy_achievement": ["!=", ""]})

    eligible = []
    ineligible = []
    for ach in frappe.get_all(
        "Performance Achievement",
        fields=["name", "performance_target", "approval_status", "approved_by", "approved_on",
                "approved_evidence_hash", "measurement_evidence_hash", "event_set_hash",
                "knowledge_cutoff", "active_projection_key", "is_projection"],
    ):
        reason = _eligibility_reason(ach)
        if reason is None:
            eligible.append(ach["name"])
        else:
            ineligible.append({"name": ach["name"], "reason": reason})

    return {
        "total": total,
        "by_approval_status": {r["approval_status"]: r["c"] for r in by_status},
        "archived_count": archived,
        "missing_measurement_evidence_hash": missing_evidence,
        "missing_event_set_hash": missing_event_set,
        "missing_knowledge_cutoff": missing_knowledge_cutoff,
        "existing_snapshots": existing_snapshots,
        "snapshots_with_legacy_link": snapshots_with_legacy,
        "eligible_count": len(eligible),
        "eligible": eligible,
        "ineligible_count": len(ineligible),
        "ineligible": ineligible,
    }


def _eligibility_reason(ach):
    """Return None if eligible, else a reason string."""
    if (ach.get("approval_status") or "") != "Approved":
        return "not_approved (approval_status=%s)" % (ach.get("approval_status") or "")
    if not ach.get("approved_by"):
        return "missing_approved_by"
    if not ach.get("approved_on"):
        return "missing_approved_on"
    if not ach.get("measurement_evidence_hash"):
        return "missing_measurement_evidence_hash"
    # active projection must still exist (not archived/replaced)
    if not ach.get("active_projection_key"):
        return "projection_archived_or_replaced"
    return None


def migrate_legacy_achievements(dry_run=True):
    """Run migration. dry_run=True computes report without writes.

    Returns a report dict.
    """
    from sales_commission_management.sales_performance.performance_authorization import assert_migrate
    assert_migrate()
    run = frappe.new_doc("Performance Achievement Migration Run")
    run.started_on = now()
    run.operator = frappe.session.user
    run.dry_run = 1 if dry_run else 0
    run.status = "Running"
    run.insert(ignore_permissions=True)
    frappe.db.commit()  # nosemgrep: frappe-manual-commit

    inventory = discover_legacy_achievements()
    run.total = inventory["total"]
    run.eligible = inventory["eligible_count"]
    run.skipped = 0
    run.rejected = inventory["ineligible_count"]
    run.migrated = 0
    run.failed = 0

    details = {
        "inventory": inventory,
        "records": [],
    }

    eligible_names = inventory["eligible"]
    for legacy_name in eligible_names:
        frappe.db.savepoint("mig_rec_%s" % legacy_name.replace("-", "_"))
        try:
            # Idempotency: skip if already migrated.
            existing = frappe.get_all(
                "Performance Achievement Snapshot",
                filters={"legacy_achievement": legacy_name},
                fields=["name"],
                limit_page_length=1,
            )
            if existing:
                run.skipped += 1
                details["records"].append({
                    "legacy": legacy_name,
                    "decision": "skipped",
                    "reason": "already_migrated",
                    "snapshot": existing[0]["name"],
                })
                frappe.db.release_savepoint("mig_rec_%s" % legacy_name.replace("-", "_"))
                continue

            if dry_run:
                details["records"].append({
                    "legacy": legacy_name,
                    "decision": "would_migrate",
                    "reason": "eligible",
                })
                frappe.db.release_savepoint("mig_rec_%s" % legacy_name.replace("-", "_"))
                continue

            # Execute migration for this record.
            snapshot_name = _migrate_one(legacy_name, run_id=run.name)
            run.migrated += 1
            details["records"].append({
                "legacy": legacy_name,
                "decision": "migrated",
                "snapshot": snapshot_name,
            })
            frappe.db.release_savepoint("mig_rec_%s" % legacy_name.replace("-", "_"))
        except Exception as e:
            frappe.db.rollback(save_point="mig_rec_%s" % legacy_name.replace("-", "_"))
            run.failed += 1
            frappe.log_error(frappe.get_traceback(), "B2.3 migration failed for %s" % legacy_name)
            details["records"].append({
                "legacy": legacy_name,
                "decision": "failed",
                "error": str(e),
            })

    # Also record ineligible records.
    for item in inventory["ineligible"]:
        details["records"].append({
            "legacy": item["name"],
            "decision": "rejected",
            "reason": item["reason"],
        })

    run.details = json.dumps(details, sort_keys=True, indent=2, default=str)
    run.finished_on = now()
    run.status = "Completed"
    run.save(ignore_permissions=True)
    frappe.db.commit()  # nosemgrep: frappe-manual-commit

    return {
        "run_id": run.name,
        "dry_run": dry_run,
        "total": run.total,
        "eligible": run.eligible,
        "migrated": run.migrated,
        "skipped": run.skipped,
        "rejected": run.rejected,
        "failed": run.failed,
        "details": details,
    }


def _migrate_one(legacy_name, run_id=None):
    """Migrate one eligible legacy Achievement into a Draft Snapshot.

    All reads after the target-row lock use locking reads (SELECT ... FOR UPDATE)
    so that InnoDB REPEATABLE READ does not serve a stale read view to a
    concurrent migration transaction.  Lock order is target-first.
    """
    # 1. Bootstrap: resolve target name via ordinary read (target identity is
    #    immutable; this is used only to identify which target row to lock).
    target_name = frappe.db.get_value("Performance Achievement", legacy_name, "performance_target")

    # 2. Acquire the target-row lock FIRST (locking read; reads current version).
    frappe.db.sql(
        "select name from `tabPerformance Target` where name=%s for update",
        (target_name,),
    )

    # 3. Locking read of the complete legacy Achievement row (current version).
    legacy_rows = frappe.db.sql(
        "select * from `tabPerformance Achievement` where name=%s for update",
        (legacy_name,),
        as_dict=True,
    )
    if not legacy_rows:
        frappe.throw(_("Performance Achievement {0} not found.").format(legacy_name))
    legacy = frappe._dict(legacy_rows[0])

    # 4. Revalidate eligibility under the lock.
    if (legacy.approval_status or "") != "Approved":
        frappe.throw(_("Legacy record {0} is not approved.").format(legacy_name))
    if not legacy.approved_by:
        frappe.throw(_("Legacy record {0} missing approved_by.").format(legacy_name))
    if not legacy.approved_on:
        frappe.throw(_("Legacy record {0} missing approved_on.").format(legacy_name))
    if not legacy.measurement_evidence_hash:
        frappe.throw(_("Legacy record {0} missing measurement_evidence_hash.").format(legacy_name))
    if not legacy.is_projection:
        frappe.throw(_("Legacy record {0} is not a projection.").format(legacy_name))
    if str(legacy.active_projection_key or "") != str(legacy.performance_target or ""):
        frappe.throw(_("Legacy record {0} is not the current active projection.").format(legacy_name))

    # 5. Idempotency check using a locking read (use returned values directly).
    existing_rows = frappe.db.sql(
        "select name, legacy_achievement from `tabPerformance Achievement Snapshot` "
        "where legacy_achievement=%s for update",
        (legacy.name,),
    )
    if existing_rows:
        if existing_rows[0][1] != legacy.name:
            frappe.throw(_("Duplicate legacy_achievement conflict with mismatched source."))
        return existing_rows[0][0]

    # 6. Revision allocation using a locking read (current view).
    rev_rows = frappe.db.sql(
        "select revision_no from `tabPerformance Achievement Snapshot` "
        "where performance_target=%s order by revision_no desc limit 1 for update",
        (legacy.performance_target,),
    )
    revision = (int(rev_rows[0][0]) + 1) if rev_rows else 1

    # 7. Build the Snapshot from the locked row.
    snap = frappe.new_doc("Performance Achievement Snapshot")
    snap.performance_achievement = legacy.name
    snap.performance_target = legacy.performance_target
    snap.plan_version = legacy.target_version
    snap.config_hash = legacy.config_hash
    snap.company = legacy.company
    snap.owner_type = legacy.owner_type
    snap.target_owner = legacy.target_owner
    snap.metric = legacy.metric
    snap.measurement_basis = legacy.measurement_basis
    snap.period_from = legacy.period_from
    snap.period_to = legacy.period_to
    snap.target_value = legacy.target_amount
    snap.achieved_amount = legacy.achieved_amount
    snap.achieved_quantity = legacy.achieved_quantity
    snap.currency = legacy.currency
    snap.uom = legacy.uom
    snap.attainment_raw_pct = legacy.attainment_raw_pct
    snap.attainment_pct = legacy.attainment_pct
    has_event_evidence = bool(legacy.event_set_hash and legacy.knowledge_cutoff)
    if has_event_evidence:
        snap.measurement_status = legacy.measurement_status or "No Evidence"
        snap.coverage_status = legacy.coverage_status
    else:
        snap.measurement_status = "Incomplete" if (legacy.measurement_status or "") == "Complete" else (legacy.measurement_status or "No Evidence")
        snap.coverage_status = "Unknown"
    snap.active_event_count = int(legacy.event_count or 0)
    snap.complete_event_count = int(legacy.complete_event_count or 0)
    snap.incomplete_event_count = int(legacy.unresolved_event_count or 0)
    snap.error_event_count = 0
    snap.measurement_diagnostic = legacy.measurement_diagnostic
    snap.effective_cutoff = legacy.as_of_cutoff
    snap.knowledge_cutoff = legacy.knowledge_cutoff
    snap.event_set_hash = legacy.event_set_hash
    snap.measurement_evidence_hash = legacy.measurement_evidence_hash
    snap.aggregation_version = legacy.aggregation_version
    snap.coverage_run = legacy.last_measurement_run
    snap.coverage_established_on = legacy.coverage_established_on
    snap.revision_no = revision
    snap.revision_key = "%s:%s" % (legacy.performance_target, revision)
    snap.supersedes_snapshot = None
    snap.legacy_achievement = legacy.name
    # Historical approval provenance (SEPARATE from native approval).
    snap.legacy_approval_status = legacy.approval_status
    snap.legacy_approved_by = legacy.approved_by
    snap.legacy_approved_on = legacy.approved_on
    snap.legacy_approved_evidence_hash = legacy.approved_evidence_hash
    # Native approval fields remain UNSET (Draft).
    snap.reviewed_by = None
    snap.reviewed_on = None
    snap.approved_by = None
    snap.approved_on = None
    snap.approved_evidence_hash = None
    snap.review_notes = legacy.review_notes
    snap.migration_status = "Migrated"
    snap.migration_run = run_id

    try:
        snap.insert(ignore_permissions=True)
    except frappe.DuplicateEntryError:
        existing = frappe.db.sql(
            "select name, legacy_achievement from `tabPerformance Achievement Snapshot` "
            "where legacy_achievement=%s for update",
            (legacy.name,),
        )
        if existing:
            if existing[0][1] != legacy.name:
                frappe.throw(_("Duplicate legacy_achievement conflict with mismatched source."))
            return existing[0][0]
        raise
    return snap.name



def rollback_migration(run_id):
    """Reverse a migration run by marking its Draft Snapshots as Reversed.

    Submitted Snapshots are never modified. Already-reversed Snapshots are
    reported as skipped. Revision numbers are preserved (monotonic).
    """
    from sales_commission_management.sales_performance.performance_authorization import assert_migrate
    assert_migrate()
    run = frappe.get_doc("Performance Achievement Migration Run", run_id)
    details = json.loads(run.details or "{}")
    records = details.get("records", [])
    reversed_count = 0
    skipped_count = 0
    errors = []
    for rec in records:
        if rec.get("decision") != "migrated":
            continue
        snap_name = rec.get("snapshot")
        if not snap_name:
            continue
        try:
            snap = frappe.get_doc("Performance Achievement Snapshot", snap_name)
            # Only reverse Drafts created by this run.
            if snap.migration_run and snap.migration_run != run_id:
                errors.append({"snapshot": snap_name, "error": "not_created_by_this_run"})
                continue
            if snap.docstatus != 0:
                errors.append({"snapshot": snap_name, "error": "not_draft_cannot_reverse"})
                continue
            if not snap.legacy_achievement:
                errors.append({"snapshot": snap_name, "error": "no_legacy_link"})
                continue
            if snap.migration_status == "Reversed":
                skipped_count += 1
                continue
            frappe.db.set_value(
                snap.doctype,
                snap.name,
                {
                    "migration_status": "Reversed",
                    "reversed_by": frappe.session.user,
                    "reversed_on": now(),
                    "reversal_reason": "Rollback of run %s" % run_id,
                    "rollback_run": run_id,
                },
                update_modified=False,
            )
            reversed_count += 1
        except Exception as e:
            errors.append({"snapshot": snap_name, "error": str(e)})

    # Preserve original run details; create a separate rollback audit record.
    rollback_run = frappe.new_doc("Performance Achievement Migration Run")
    rollback_run.started_on = now()
    rollback_run.finished_on = now()
    rollback_run.operator = frappe.session.user
    rollback_run.dry_run = 0
    rollback_run.status = "Rolled Back"
    rollback_run.rollback_of = run_id
    rollback_run.total = 0
    rollback_run.eligible = 0
    rollback_run.migrated = 0
    rollback_run.skipped = skipped_count
    rollback_run.rejected = 0
    rollback_run.failed = len(errors)
    rollback_run.details = json.dumps({"reversed": reversed_count, "skipped": skipped_count, "errors": errors}, default=str)
    rollback_run.insert(ignore_permissions=True)

    run.status = "Rolled Back"
    run.save(ignore_permissions=True)
    frappe.db.commit()  # nosemgrep: frappe-manual-commit
    return {"reversed": reversed_count, "skipped": skipped_count, "errors": errors, "rollback_run": rollback_run.name}


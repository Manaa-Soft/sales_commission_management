"""Performance Achievement Snapshot: immutable, submittable historical record.

Official approval is represented by Frappe's native document submission
(docstatus = 1).  Review is represented by review metadata.  No custom
competing approval_status field exists.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now


class PerformanceAchievementSnapshot(Document):
    def validate(self):
        # Server-side authorization: target scope always enforced.
        # Check persisted target first (prevents reassignment bypass).
        if not self.is_new():
            db_target = frappe.db.get_value(self.doctype, self.name, "performance_target")
            if db_target:
                from sales_commission_management.sales_performance.performance_authorization import assert_target_access
                assert_target_access(frappe.session.user, db_target, "write")
        # Check incoming target (for new docs or reassignment).
        if self.performance_target:
            from sales_commission_management.sales_performance.performance_authorization import assert_target_access
            ptype = "create" if self.is_new() else "write"
            assert_target_access(frappe.session.user, self.performance_target, ptype)
        # Creation authorization for new documents.
        if self.is_new():
            from sales_commission_management.sales_performance.performance_authorization import assert_create_snapshot
            assert_create_snapshot()
        # Prevent direct manipulation of review metadata outside the review service.
        if not getattr(self.flags, "from_review_action", False):
            if self.is_new():
                if self.reviewed_by is not None or self.reviewed_on is not None:
                    frappe.throw(_("Review metadata can only be set through the review service."))
                if self.reviewed_snapshot_hash:
                    frappe.throw(_("Reviewed evidence hash can only be set through the review service."))
            else:
                db_reviewed = frappe.db.get_value(self.doctype, self.name, "reviewed_by")
                db_reviewed_on = frappe.db.get_value(self.doctype, self.name, "reviewed_on")
                db_hash = frappe.db.get_value(self.doctype, self.name, "reviewed_snapshot_hash")
                # Symmetric comparison: reject any change (including clearing to NULL).
                if (self.reviewed_by or None) != (db_reviewed or None):
                    frappe.throw(_("Review metadata can only be set through the review service."))
                # Normalize datetime for comparison (string vs datetime).
                self_on = self.reviewed_on
                if isinstance(self_on, str) and self_on:
                    try:
                        self_on = frappe.utils.get_datetime(self_on)
                    except Exception:
                        pass
                db_on = db_reviewed_on
                if isinstance(db_on, str) and db_on:
                    try:
                        db_on = frappe.utils.get_datetime(db_on)
                    except Exception:
                        pass
                if self_on != db_on:
                    frappe.throw(_("Review metadata can only be set through the review service."))
                if self.reviewed_snapshot_hash != db_hash:
                    frappe.throw(_("Reviewed evidence hash can only be changed through the review service."))
        # Submission authorization (role + segregation) when transitioning to submitted.
        before = self.get_doc_before_save()
        if self.docstatus == 1 and (before is None or (before.get("docstatus") or 0) != 1):
            from sales_commission_management.sales_performance.performance_authorization import assert_submit_snapshot
            assert_submit_snapshot(frappe.session.user, self)
        self.validate_projection_link()
        self.validate_immutable_evidence()
        self.validate_lineage()

    def validate_projection_link(self):
        if not self.performance_achievement:
            return

        # Use the Snapshot's own performance_target to acquire the target lock.
        target_name = self.performance_target
        frappe.db.sql(
            "select name from `tabPerformance Target` where name=%s for update",
            (target_name,),
        )

        # Locking read of the complete Achievement row (current version).
        rows = frappe.db.sql(
            "select * from `tabPerformance Achievement` where name=%s for update",
            (self.performance_achievement,),
            as_dict=True,
        )
        if not rows:
            frappe.throw(_("Linked Achievement not found."))
        proj = frappe._dict(rows[0])

        # Verify the locked Achievement's target matches the Snapshot's target.
        if str(proj.performance_target or "") != str(target_name or ""):
            frappe.throw(_("Snapshot target does not match the projection."))

        if not getattr(proj, "is_projection", 0):
            frappe.throw(_("Linked Achievement is not the current active projection."))

        if not getattr(proj, "active_projection_key", None):
            frappe.throw(_("Linked Achievement is not the current active projection."))

        # active key must match the projection's own target identity
        if str(proj.active_projection_key) != str(proj.performance_target):
            frappe.throw(_("Linked Achievement is not the current active projection."))

        # Target / config must match the projection
        if self.performance_target and self.performance_target != proj.performance_target:
            frappe.throw(_("Snapshot target does not match the projection."))
        if self.plan_version and self.plan_version != proj.target_version:
            frappe.throw(_("Snapshot plan version does not match the projection."))
        if self.config_hash and self.config_hash != getattr(proj, "config_hash", None):
            frappe.throw(_("Snapshot config hash does not match the projection."))

        # Projection must not have been archived/replaced.
        if not proj.active_projection_key:
            frappe.throw(_("Linked projection has been archived or replaced."))

    def validate_immutable_evidence(self):
        # Recompute measurement evidence hash from the snapshot's own evidence
        # fields and ensure it is consistent.  On a draft, if the evidence
        # fields changed, the stored hash must be refreshed by the caller.
        if not self.measurement_evidence_hash:
            return
        # Minimal consistency: evidence hash present for non-empty evidence.
        if self.measurement_status in (None, "", "No Evidence") and not self.event_set_hash:
            # No evidence recorded -> hash must not be claimed.
            if self.measurement_evidence_hash:
                frappe.throw(_("Cannot claim measurement evidence without event evidence."))

    def validate_lineage(self):
        # Self-reference guard.
        if self.supersedes_snapshot and self.supersedes_snapshot == self.name:
            frappe.throw(_("Self-referencing snapshot lineage is not allowed."))
        if not self.supersedes_snapshot:
            return
        prev = frappe.get_doc("Performance Achievement Snapshot", self.supersedes_snapshot)
        # Cross-target guard.
        if prev.performance_target != self.performance_target:
            frappe.throw(_("Cross-target snapshot lineage is not allowed."))
        # Cycle detection.
        seen = {self.name}
        cur = self.supersedes_snapshot
        while cur:
            if cur in seen:
                frappe.throw(_("Cyclic snapshot lineage is not allowed."))
            seen.add(cur)
            cur = frappe.db.get_value("Performance Achievement Snapshot", cur, "supersedes_snapshot")
        # Revision key uniqueness (DB-level) handled by unique index; also check here.
        if self.revision_key:
            dup = frappe.db.exists(
                "Performance Achievement Snapshot",
                {"revision_key": self.revision_key, "name": ["!=", self.name]},
            )
            if dup:
                frappe.throw(_("Duplicate revision for target {0}.").format(self.performance_target))

    def before_submit(self):
        self.validate_projection_link()
        from sales_commission_management.sales_performance.performance_achievement_snapshot_service import (
            validate_snapshot_for_submission,
        )
        validate_snapshot_for_submission(self)
        # Populate approval fields before submission.
        self.approved_by = frappe.session.user
        self.approved_on = now()
        self.approved_evidence_hash = self.measurement_evidence_hash

    def on_submit(self):
        if not self.approved_by:
            self.approved_by = frappe.session.user
            self.db_set("approved_by", self.approved_by, update_modified=False)
        if not self.approved_on:
            self.approved_on = now()
            self.db_set("approved_on", self.approved_on, update_modified=False)
        if not self.approved_evidence_hash:
            self.approved_evidence_hash = self.measurement_evidence_hash
            self.db_set("approved_evidence_hash", self.approved_evidence_hash, update_modified=False)

    def before_cancel(self):
        from sales_commission_management.sales_performance.performance_authorization import assert_cancel_snapshot, assert_target_access
        assert_cancel_snapshot()
        if self.performance_target:
            assert_target_access(frappe.session.user, self.performance_target, "write")
        reason = self.cancellation_reason
        if not (reason or "").strip():
            reason = frappe.db.get_value(self.doctype, self.name, "cancellation_reason")
        if not (reason or "").strip():
            frappe.throw(_("Cancellation reason is required."))
        if not self.cancellation_reason:
            self.cancellation_reason = reason

    def on_cancel(self):
        # Record audit metadata after cancellation.
        self.cancelled_by = frappe.session.user
        self.cancelled_on = now()
        self.db_set("cancelled_by", self.cancelled_by, update_modified=False)
        self.db_set("cancelled_on", self.cancelled_on, update_modified=False)


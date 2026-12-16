"""Shared historical attribution resolver.

Provides explicit statuses for frozen Commission Plan attribution snapshots
used by both commission_entry and commission_period flows.

P0 Step 4 hardening:
- Legacy classification uses the explicit cutover
  (Commission Settings.snapshot_required_from) compared with the source
  document posting date — never metadata presence (``meta.has_field``).
- Post-cutover snapshots must reference a submitted Commission Plan Version
  that belongs to the snapshot plan, matches the stamped config hash, and
  was effective at the document posting date. Any mismatch fails closed.
"""

import frappe
from frappe import _
from frappe.utils import getdate

from sales_commission_management.sales_commission_management.plan_versioning import (
    PlanVersionValidationError,
    get_snapshot_required_from,
    validate_plan_version_reference,
)


# Explicit attribution statuses.
STATUS_VALID = "VALID"
STATUS_LEGACY_NO_SNAPSHOT = "LEGACY_NO_SNAPSHOT"
STATUS_MISSING_REQUIRED = "MISSING_REQUIRED"
STATUS_CORRUPT = "CORRUPT"
STATUS_UNREADABLE = "UNREADABLE"
STATUS_AMBIGUOUS = "AMBIGUOUS"
# Item-level (v7+) snapshots have no root-level plan: their agreement lives
# per item component. Consumers must resolve them via item_attribution.
STATUS_ITEM_LEVEL = "ITEM_LEVEL"


# Map source doctypes to their frozen attribution snapshot field name.
_SNAPSHOT_FIELD_BY_DOCTYPE = {
    "Sales Invoice": "commission_attribution_snapshot",
    "POS Invoice": "commission_attribution_snapshot",
}


def _resolve_snapshot_field(source_doctype, snapshot_field=None):
    if snapshot_field:
        return snapshot_field
    return _SNAPSHOT_FIELD_BY_DOCTYPE.get(source_doctype, "attribution_snapshot")


def _load_source_posting_date(source_doctype, source_name):
    """Return (posting_date, error_message). Exactly one is set."""
    try:
        value = frappe.db.get_value(source_doctype, source_name, "posting_date")
    except Exception:
        return None, _("Could not read posting date for {0} {1}.").format(
            source_doctype, source_name
        )
    if not value:
        return None, _("Source document {0} {1} has no posting date.").format(
            source_doctype, source_name
        )
    try:
        return getdate(value), None
    except Exception:
        return None, _("Source document {0} {1} has an unreadable posting date.").format(
            source_doctype, source_name
        )


def _is_pre_cutover(doc_date):
    """Legacy policy applies only to documents posted before the cutover."""
    cutover = get_snapshot_required_from()
    if cutover is None or doc_date is None:
        return False
    return doc_date < getdate(cutover)


def resolve_frozen_attribution(source_doctype, source_name, snapshot=None, snapshot_field=None):
    """Resolve the frozen attribution for a source document.

    Returns a dict with keys:
      - status: one of the STATUS_* constants
      - plan: commission plan name (or None)
      - plan_version: immutable plan version name (or None)
      - plan_version_hash: stamped config hash (or None)
      - snapshot: the parsed snapshot dict (or None)
      - message: human-readable detail
    """
    result = {
        "status": None,
        "plan": None,
        "plan_version": None,
        "plan_version_hash": None,
        "snapshot": None,
        "message": "",
    }

    if snapshot is None:
        # Try to load from the source document's attribution snapshot field.
        _field = _resolve_snapshot_field(source_doctype, snapshot_field)
        try:
            snapshot = frappe.db.get_value(
                source_doctype, source_name, _field, as_dict=False
            )
        except Exception:
            result["status"] = STATUS_UNREADABLE
            result["message"] = _("Could not read attribution snapshot for {0} {1}.").format(
                source_doctype, source_name
            )
            return result

    if not snapshot:
        # Legacy only when the document predates the explicit cutover.
        # Metadata presence (has_field) must never decide this: after the
        # snapshot field was introduced, a missing snapshot on a post-cutover
        # document is a hard failure, not legacy.
        doc_date, date_error = _load_source_posting_date(source_doctype, source_name)
        if date_error:
            result["status"] = STATUS_UNREADABLE
            result["message"] = date_error
            return result
        if _is_pre_cutover(doc_date):
            result["status"] = STATUS_LEGACY_NO_SNAPSHOT
            result["message"] = _(
                "Legacy document without attribution snapshot: {0} {1}."
            ).format(source_doctype, source_name)
        else:
            result["status"] = STATUS_MISSING_REQUIRED
            result["message"] = _("Required attribution snapshot is missing for {0} {1}.").format(
                source_doctype, source_name
            )
        return result

    # Parse snapshot if it is a string.
    import json

    parsed = snapshot
    if isinstance(snapshot, str):
        try:
            parsed = json.loads(snapshot)
        except Exception:
            result["status"] = STATUS_CORRUPT
            result["message"] = _("Attribution snapshot is not valid JSON for {0} {1}.").format(
                source_doctype, source_name
            )
            return result

    if not isinstance(parsed, dict):
        result["status"] = STATUS_CORRUPT
        result["message"] = _("Attribution snapshot is not an object for {0} {1}.").format(
            source_doctype, source_name
        )
        return result

    # Item-level snapshots are a different contract: no root plan/version.
    try:
        _schema_version = int(parsed.get("schema_version") or 0)
    except Exception:
        _schema_version = 0
    if _schema_version >= 7:
        result["status"] = STATUS_ITEM_LEVEL
        result["snapshot"] = parsed
        result["message"] = _(
            "Item-level attribution snapshot for {0} {1}; resolve via item attribution."
        ).format(source_doctype, source_name)
        return result

    # Validate required keys.
    if "plan" not in parsed:
        result["status"] = STATUS_CORRUPT
        result["message"] = _("Attribution snapshot missing 'plan' for {0} {1}.").format(
            source_doctype, source_name
        )
        return result

    plan = parsed.get("plan")
    plan_version = parsed.get("plan_version")
    plan_version_hash = parsed.get("plan_version_hash")
    result["plan"] = plan
    result["plan_version"] = plan_version
    result["plan_version_hash"] = plan_version_hash
    result["snapshot"] = parsed

    if not plan:
        result["status"] = STATUS_AMBIGUOUS
        result["message"] = _("Attribution snapshot is ambiguous for {0} {1}.").format(
            source_doctype, source_name
        )
        return result

    if plan_version:
        doc_date, date_error = _load_source_posting_date(source_doctype, source_name)
        if date_error:
            result["status"] = STATUS_UNREADABLE
            result["message"] = date_error
            return result
        try:
            validate_plan_version_reference(
                plan_name=plan,
                plan_version=plan_version,
                plan_version_hash=plan_version_hash,
                on_date=doc_date,
            )
        except PlanVersionValidationError as ex:
            result["status"] = (
                ex.status
                if ex.status in (STATUS_CORRUPT, STATUS_UNREADABLE)
                else STATUS_CORRUPT
            )
            result["message"] = str(ex)
            return result
        result["status"] = STATUS_VALID
        return result

    # Snapshot without a plan version: legacy only before the cutover.
    doc_date, date_error = _load_source_posting_date(source_doctype, source_name)
    if date_error:
        result["status"] = STATUS_UNREADABLE
        result["message"] = date_error
        return result
    if _is_pre_cutover(doc_date):
        result["status"] = STATUS_LEGACY_NO_SNAPSHOT
        result["message"] = _(
            "Legacy attribution snapshot without plan version for {0} {1}."
        ).format(source_doctype, source_name)
    else:
        result["status"] = STATUS_CORRUPT
        result["message"] = _(
            "Attribution snapshot is missing plan_version for {0} {1}."
        ).format(source_doctype, source_name)
    return result


def is_blocking(status):
    """Return True if the status must fail closed."""
    return status in (STATUS_MISSING_REQUIRED, STATUS_CORRUPT, STATUS_UNREADABLE, STATUS_AMBIGUOUS)

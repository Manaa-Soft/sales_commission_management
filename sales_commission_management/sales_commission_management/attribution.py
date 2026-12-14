"""Shared historical attribution resolver.

Provides explicit statuses for frozen Commission Plan attribution snapshots
used by both commission_entry and commission_period flows.
"""

import frappe
from frappe import _


# Explicit attribution statuses.
STATUS_VALID = "VALID"
STATUS_LEGACY_NO_SNAPSHOT = "LEGACY_NO_SNAPSHOT"
STATUS_MISSING_REQUIRED = "MISSING_REQUIRED"
STATUS_CORRUPT = "CORRUPT"
STATUS_UNREADABLE = "UNREADABLE"
STATUS_AMBIGUOUS = "AMBIGUOUS"


# Map source doctypes to their frozen attribution snapshot field name.
_SNAPSHOT_FIELD_BY_DOCTYPE = {
    "Sales Invoice": "commission_attribution_snapshot",
    "POS Invoice": "commission_attribution_snapshot",
}


def _resolve_snapshot_field(source_doctype, snapshot_field=None):
    if snapshot_field:
        return snapshot_field
    return _SNAPSHOT_FIELD_BY_DOCTYPE.get(source_doctype, "attribution_snapshot")


def resolve_frozen_attribution(source_doctype, source_name, snapshot=None, snapshot_field=None):
    """Resolve the frozen attribution for a source document.

    Returns a dict with keys:
      - status: one of the STATUS_* constants
      - plan: commission plan name (or None)
      - plan_version: immutable plan version name (or None)
      - snapshot: the parsed snapshot dict (or None)
      - message: human-readable detail
    """
    result = {
        "status": None,
        "plan": None,
        "plan_version": None,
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
        # Distinguish legacy (no snapshot field present at all) from missing.
        try:
            _field = _resolve_snapshot_field(source_doctype, snapshot_field)
            has_field = frappe.get_meta(source_doctype).has_field(_field)
        except Exception:
            result["status"] = STATUS_UNREADABLE
            result["message"] = _("Could not read metadata for {0}.").format(source_doctype)
            return result
        if has_field:
            result["status"] = STATUS_MISSING_REQUIRED
            result["message"] = _("Required attribution snapshot is missing for {0} {1}.").format(
                source_doctype, source_name
            )
        else:
            result["status"] = STATUS_LEGACY_NO_SNAPSHOT
            result["message"] = _("Legacy document without attribution snapshot: {0} {1}.").format(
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

    # Validate required keys.
    if "plan" not in parsed:
        result["status"] = STATUS_CORRUPT
        result["message"] = _("Attribution snapshot missing 'plan' for {0} {1}.").format(
            source_doctype, source_name
        )
        return result

    plan = parsed.get("plan")
    plan_version = parsed.get("plan_version")

    if plan and plan_version:
        result["status"] = STATUS_VALID
    elif plan and not plan_version:
        # Legacy snapshot without version -> legacy policy.
        result["status"] = STATUS_LEGACY_NO_SNAPSHOT
    else:
        result["status"] = STATUS_AMBIGUOUS
        result["message"] = _("Attribution snapshot is ambiguous for {0} {1}.").format(
            source_doctype, source_name
        )

    result["plan"] = plan
    result["plan_version"] = plan_version
    result["snapshot"] = parsed
    return result


def is_blocking(status):
    """Return True if the status must fail closed."""
    return status in (STATUS_MISSING_REQUIRED, STATUS_CORRUPT, STATUS_UNREADABLE, STATUS_AMBIGUOUS)
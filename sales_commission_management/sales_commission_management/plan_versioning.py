"""Immutable Commission Plan Versioning (P0 Step 4).

Freezes the commission-calculation configuration of a Commission Plan into
submitted, hashed ``Commission Plan Version`` records so historical
attribution snapshots can reference the exact agreement in force at invoice
time instead of the live, editable plan.

Public API:
- build_plan_config_snapshot(plan) -> dict
- compute_plan_config_hash(config) -> str
- freeze_commission_plan_version(plan) -> str (version doc name)
- resolve_effective_plan_version(plan_name, on_date) -> dict | None
- resolve_snapshot_plan_version(plan_name, on_date) -> dict | None (throws post-cutover)
- validate_plan_version_reference(...) -> dict (raises PlanVersionValidationError)
- get_snapshot_required_from() -> date | None
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import cint, getdate, now_datetime, nowdate


PLAN_CALC_VERSION = "1"
# Schema of the frozen config stored on Commission Plan Version. This is
# independent of the invoice attribution schema (v6 legacy / v7 item-level):
# only the numeric value may coincide, never the validation/migration policy.
# v7 adds priority/enabled/contributor_source to the frozen header.
PLAN_VERSION_CONFIG_SCHEMA_VERSION = 7
SNAPSHOT_SCHEMA_VERSION = PLAN_VERSION_CONFIG_SCHEMA_VERSION  # back-compat alias

_HEADER_FIELDS = (
    "company",
    "enabled",
    "priority",
    "contributor_source",
    "valid_from",
    "valid_to",
    "applies_to",
    "customer",
    "customer_group",
    "territory",
    "beneficiary_type",
    "commission_period",
    "slab_calculation_method",
    "earning_event",
    "payout_basis",
    "hold_days",
    "target_metric",
    "stacking_policy",
    "commission_currency_policy",
    "commission_currency",
)

_CHILD_TABLES = ("rules", "slabs", "contributors", "targets")
_PARENT_LINK_FIELDS = ("parent", "parenttype", "parentfield")


class PlanVersionValidationError(Exception):
    """Snapshot plan-version reference failed validation.

    ``status`` is the attribution resolver status to report
    (``CORRUPT`` or ``UNREADABLE``).
    """

    def __init__(self, message, status="CORRUPT"):
        super().__init__(message)
        self.status = status


def _plan_get(plan, fieldname, default=None):
    if isinstance(plan, dict):
        return plan.get(fieldname, default)
    getter = getattr(plan, "get", None)
    if callable(getter):
        try:
            return getter(fieldname, default)
        except TypeError:
            return getter(fieldname)
    return getattr(plan, fieldname, default)


def _child_rows(plan, fieldname):
    rows = _plan_get(plan, fieldname, []) or []
    normalized = []
    for row in rows:
        if hasattr(row, "as_dict"):
            data = row.as_dict()
        else:
            data = dict(row)
        if isinstance(data, dict):
            data = dict(data)
            for stray in _PARENT_LINK_FIELDS:
                data.pop(stray, None)
        normalized.append(data)

    def _sort_key(item):
        idx = item.get("idx") if isinstance(item, dict) else None
        name = item.get("name") if isinstance(item, dict) else None
        return (idx if isinstance(idx, (int, float)) else 10**9, name or "")

    return sorted(normalized, key=_sort_key)


def build_plan_config_snapshot(plan):
    """Return the canonical frozen-config dict for a Commission Plan."""
    config = {
        "plan": _plan_get(plan, "name"),
        "header": {field: _plan_get(plan, field) for field in _HEADER_FIELDS},
    }
    for table in _CHILD_TABLES:
        config[table] = _child_rows(plan, table)
    # Normalize dates/decimals etc. to JSON-native values so hashing and
    # storage are byte-stable across reads.
    return json.loads(json.dumps(config, default=str))


def compute_plan_config_hash(config):
    canonical = json.dumps(config, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_snapshot_required_from():
    """Return the explicit legacy cutover date, or None when unset/unreadable."""
    try:
        value = frappe.db.get_single_value(
            "Commission Settings", "snapshot_required_from"
        )
    except Exception:
        return None
    if not value:
        return None
    try:
        parsed_date = getdate(value)
    except Exception:
        return None
    # Unset Date singles can surface as 0001-01-01; treat as unset so the
    # resolver fails closed instead of comparing against year 1.
    if parsed_date.year < 2000:
        return None
    return parsed_date


def freeze_commission_plan_version(plan, effective_from=None):
    """Create and submit a new Commission Plan Version if config changed.

    Idempotent: when the latest submitted version already carries the
    current config hash, its name is returned unchanged. The plan row is
    locked FOR UPDATE first so concurrent saves serialize version numbering.

    ``effective_from`` defaults to today. Upgrade preflight passes the
    attribution cutover so the version boundary agrees with the legacy
    boundary instead of the day the upgrade happens to run.
    """
    plan_name = _plan_get(plan, "name")
    if not plan_name:
        frappe.throw(_("Commission Plan is required to freeze a plan version."))

    effective_from = getdate(effective_from) if effective_from else None
    config = build_plan_config_snapshot(plan)
    config_hash = compute_plan_config_hash(config)

    locked = frappe.db.sql(
        "SELECT name FROM `tabCommission Plan` WHERE name = %s FOR UPDATE",
        (plan_name,),
    )
    if not locked:
        frappe.throw(
            _("Commission Plan {0} not found; cannot freeze plan version.").format(plan_name)
        )

    latest = frappe.get_all(
        "Commission Plan Version",
        filters={"commission_plan": plan_name, "docstatus": 1},
        fields=["name", "config_hash", "calc_version", "schema_version", "effective_from"],
        order_by="version_no desc",
        limit=1,
    )
    if latest:
        latest_row = latest[0]

        def _row_value(fieldname):
            if isinstance(latest_row, dict):
                return latest_row.get(fieldname)
            return getattr(latest_row, fieldname, None)

        # Reuse only when the frozen agreement AND the calculation contract
        # (calc/schema version) are identical: a calculation-engine bump must
        # never silently reuse a version created under an older contract.
        # A version that starts AFTER the requested boundary cannot represent
        # it either, so it is superseded by an earlier-dated one.
        _latest_from = _row_value("effective_from")
        _starts_in_time = (
            effective_from is None
            or not _latest_from
            or getdate(_latest_from) <= effective_from
        )
        if (
            _row_value("config_hash") == config_hash
            and str(_row_value("calc_version") or "") == str(PLAN_CALC_VERSION)
            and str(_row_value("schema_version") or "") == str(PLAN_VERSION_CONFIG_SCHEMA_VERSION)
            and _starts_in_time
        ):
            return _row_value("name")

    existing_numbers = frappe.get_all(
        "Commission Plan Version",
        filters={"commission_plan": plan_name},
        pluck="version_no",
        order_by="version_no desc",
        limit=1,
    )
    max_version_no = cint(existing_numbers[0]) if existing_numbers else 0

    version_doc = frappe.get_doc(
        {
            "doctype": "Commission Plan Version",
            "naming_series": "CPV-.YYYY.-.####",
            "commission_plan": plan_name,
            "version_no": max_version_no + 1,
            "effective_from": effective_from or nowdate(),
            "effective_to": _plan_get(plan, "valid_to"),
            "config_hash": config_hash,
            "config_snapshot": frappe.as_json(config),
            "calc_version": PLAN_CALC_VERSION,
            "schema_version": PLAN_VERSION_CONFIG_SCHEMA_VERSION,
            "approved_by": frappe.session.user,
            "approved_on": now_datetime(),
        }
    )
    version_doc.insert(ignore_permissions=True)
    version_doc.submit()
    return version_doc.name


def get_plan_version_config(plan_version_name, require_current_schema=False):
    """Return the parsed frozen config dict for a plan version, or None.

    The stored JSON is re-hashed and compared with the version's recorded
    config_hash: direct database edits or corruption cannot smuggle a
    configuration that the frozen hash never approved. Raises
    PlanVersionValidationError(UNREADABLE/CORRUPT); returns None only when
    the version record/config does not exist.

    ``require_current_schema=True`` (new v7 processing) rejects frozen
    configurations written under an older schema contract instead of
    silently interpreting missing fields. Historical versions are never
    edited; active plans are re-frozen under the current contract through
    ``refreeze_commission_plan_versions()``.
    """
    if not plan_version_name:
        return None
    try:
        row = frappe.db.get_value(
            "Commission Plan Version",
            plan_version_name,
            ["config_snapshot", "config_hash", "schema_version"],
            as_dict=True,
        )
    except Exception as ex:
        raise PlanVersionValidationError(
            _("Could not read Commission Plan Version {0}: {1}").format(plan_version_name, ex),
            status="UNREADABLE",
        )
    raw = row.get("config_snapshot") if isinstance(row, dict) else getattr(row, "config_snapshot", None)
    stored_hash = row.get("config_hash") if isinstance(row, dict) else getattr(row, "config_hash", None)
    stored_schema = row.get("schema_version") if isinstance(row, dict) else getattr(row, "schema_version", None)
    if not raw:
        return None
    if require_current_schema and cint(stored_schema) != PLAN_VERSION_CONFIG_SCHEMA_VERSION:
        raise PlanVersionValidationError(
            _(
                "Commission Plan Version {0} uses config schema {1}; current "
                "processing requires schema {2}. Re-freeze active plans."
            ).format(plan_version_name, stored_schema, PLAN_VERSION_CONFIG_SCHEMA_VERSION),
            status="UNSUPPORTED_SCHEMA",
        )
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception as ex:
        raise PlanVersionValidationError(
            _("Commission Plan Version {0} config is not valid JSON: {1}").format(
                plan_version_name, ex
            ),
            status="CORRUPT",
        )
    if not isinstance(parsed, dict):
        raise PlanVersionValidationError(
            _("Commission Plan Version {0} config is not an object.").format(plan_version_name),
            status="CORRUPT",
        )
    if not stored_hash or compute_plan_config_hash(parsed) != stored_hash:
        raise PlanVersionValidationError(
            _(
                "Commission Plan Version {0} frozen configuration does not "
                "match its recorded hash; the stored agreement is corrupt "
                "or was modified."
            ).format(plan_version_name),
            status="CORRUPT",
        )
    return parsed


def plan_namespace_from_config(config):
    """Build a plan-like object from a frozen config snapshot.

    Uses frappe._dict so both attribute access (``plan.rules``) and
    ``plan.get(...)`` work exactly as they do for a Commission Plan deck.
    Targets and the fixed commission currency are part of the frozen
    agreement: target values/periods/UOM feed slab attainment, so they must
    not be read from the live plan at execution time.
    """
    namespace = frappe._dict()
    namespace.name = (config or {}).get("plan")
    for key, value in ((config or {}).get("header") or {}).items():
        namespace[key] = value
    for table in ("rules", "slabs", "contributors", "targets"):
        rows = []
        for row in (config or {}).get(table) or []:
            rows.append(frappe._dict(row) if isinstance(row, dict) else row)
        namespace[table] = rows
    return namespace


def resolve_effective_plan_version(plan_name, on_date):
    """Latest submitted version effective at ``on_date``, or None."""
    if not plan_name or not on_date:
        return None
    rows = frappe.get_all(
        "Commission Plan Version",
        filters={
            "commission_plan": plan_name,
            "docstatus": 1,
            "effective_from": ["<=", getdate(on_date)],
        },
        fields=["name", "version_no", "config_hash", "effective_from", "effective_to"],
        order_by="effective_from desc, version_no desc",
    )
    on_date_value = getdate(on_date)
    row = None
    for candidate in rows or []:
        effective_to = (
            candidate.get("effective_to")
            if isinstance(candidate, dict)
            else getattr(candidate, "effective_to", None)
        )
        # An expired version is never effective for a later document.
        if effective_to and getdate(effective_to) < on_date_value:
            continue
        row = candidate
        break
    if row is None:
        return None
    if isinstance(row, dict):
        return dict(row)
    return {
        "name": getattr(row, "name", None),
        "version_no": getattr(row, "version_no", None),
        "config_hash": getattr(row, "config_hash", None),
        "effective_from": getattr(row, "effective_from", None),
        "effective_to": getattr(row, "effective_to", None),
    }


def resolve_snapshot_plan_version(plan_name, on_date):
    """Effective version for a new snapshot, failing closed post-cutover."""
    version = resolve_effective_plan_version(plan_name, on_date)
    if version:
        return version
    cutover = get_snapshot_required_from()
    if cutover and on_date and getdate(on_date) >= getdate(cutover):
        frappe.throw(
            _(
                "No effective Commission Plan Version for {0} on {1}; "
                "freeze the plan before generating post-cutover commission."
            ).format(plan_name, on_date)
        )
    return None


@frappe.whitelist()
def refreeze_commission_plan_versions(effective_from=None) -> dict:
    """Re-freeze enabled plans under the current calc/schema contract.

    Creates NEW versions dated today; historical versions are never edited.
    Run after migrate: ``bench --site <site> execute
    sales_commission_management.sales_commission_management.plan_versioning.refreeze_commission_plan_versions``
    """
    if frappe.session.user == "Guest":
        frappe.throw(_("Authentication required."), frappe.PermissionError)
    roles = set(frappe.get_roles(frappe.session.user))
    if not ({"System Manager", "Commission Manager"} & roles):
        frappe.throw(
            _("Not permitted to re-freeze Commission Plan Versions."),
            frappe.PermissionError,
        )
    results = {}
    for plan_name in frappe.get_all("Commission Plan", filters={"enabled": 1}, pluck="name"):
        # Pass the boundary only when given: the default re-freeze stays at
        # today, while the upgrade remediation can name the reviewed date.
        kwargs = {"effective_from": effective_from} if effective_from else {}
        results[plan_name] = freeze_commission_plan_version(
            frappe.get_doc("Commission Plan", plan_name), **kwargs
        )
    return results


def _first_version_effective_from(plan_name):
    """Earliest effective_from among submitted versions of a plan, or None."""
    rows = frappe.get_all(
        "Commission Plan Version",
        filters={"commission_plan": plan_name, "docstatus": 1},
        pluck="effective_from",
        order_by="effective_from asc",
        limit=1,
    )
    return rows[0] if rows else None


def ensure_active_plan_versions(cutover=None):
    """Ensure every enabled plan has a current-schema version effective at cutover.

    Missing versions are frozen at *today*, never at a boundary in the past:
    today's live configuration cannot be asserted to have governed historical
    invoices. A plan that postdates the cutover, or a cutover still in the
    future, is therefore frozen at today (effective before the cutover and
    superseded by later saves through version_no). A plan that existed at a
    historical cutover without a version is reported for manual review
    instead. Plans that expired before the cutover are not applicable.

    Read-only for plans that are already ready. Any plan that cannot be made
    ready is collected and the whole preflight fails with one sanitized
    report, aborting migrate instead of leaving a site that migrated but
    cannot process invoices.
    """
    cutover = getdate(cutover) if cutover else get_snapshot_required_from()
    if not cutover:
        frappe.throw(
            _("Commission Plan Version preflight requires the snapshot cutover date.")
        )
    report = {
        "cutover": str(cutover),
        "ready": [],
        "frozen": [],
        "not_applicable": [],
        "failed": {},
    }
    for plan_name in frappe.get_all("Commission Plan", filters={"enabled": 1}, pluck="name"):
        try:
            version = resolve_effective_plan_version(plan_name, cutover)
            if version:
                try:
                    get_plan_version_config(version.get("name"), require_current_schema=True)
                    report["ready"].append(plan_name)
                    continue
                except PlanVersionValidationError:
                    # Old-schema or corrupt version: supersede it below.
                    pass
            plan = frappe.get_doc("Commission Plan", plan_name)
            valid_to = getattr(plan, "valid_to", None)
            if valid_to and getdate(valid_to) < cutover:
                # Could not match a document at or after the cutover.
                report["not_applicable"].append(plan_name)
                continue
            first_from = _first_version_effective_from(plan_name)
            postdates_cutover = bool(first_from) and getdate(first_from) > cutover
            today = getdate(nowdate())
            if cutover < today and not postdates_cutover:
                raise PlanVersionValidationError(
                    _(
                        "No current-schema version is effective at the historical "
                        "cutover {0}; refusing to backdate the live plan "
                        "configuration. After review, re-freeze with an explicit "
                        "effective date: bench --site <site> execute "
                        "sales_commission_management.sales_commission_management."
                        "plan_versioning.refreeze_commission_plan_versions "
                        "--kwargs '{{\"effective_from\": \"{0}\"}}'"
                    ).format(cutover),
                    status="MISSING",
                )
            freeze_commission_plan_version(plan, effective_from=today)
            verify_on = today if postdates_cutover else cutover
            version = resolve_effective_plan_version(plan_name, verify_on)
            if not version:
                raise PlanVersionValidationError(
                    _("No effective version for {0} after freezing.").format(plan_name),
                    status="MISSING",
                )
            get_plan_version_config(version.get("name"), require_current_schema=True)
            report["frozen"].append(plan_name)
        except PlanVersionValidationError as ex:
            report["failed"][plan_name] = str(ex)
        except Exception as ex:
            # Never surface raw driver/exception text: log the traceback and
            # report only the class to the operator.
            frappe.logger("sales_commission_management").error(
                "Plan Version preflight failed for %s: %s",
                plan_name,
                frappe.get_traceback(),
            )
            report["failed"][plan_name] = type(ex).__name__
    if report["failed"]:
        frappe.throw(
            _(
                "Commission Plan Version preflight failed at cutover {0}. "
                "Plans without a usable current-schema version: {1}. "
                "Resolve them (see the error log) and re-run migrate."
            ).format(
                report["cutover"],
                "; ".join(
                    "{0}: {1}".format(name, err)
                    for name, err in sorted(report["failed"].items())
                ),
            )
        )
    return report


def validate_plan_version_reference(
    plan_name, plan_version, plan_version_hash, on_date
):
    """Validate a snapshot's plan_version reference against stored versions.

    Returns the version info dict on success. Raises
    PlanVersionValidationError (status CORRUPT/UNREADABLE) otherwise.
    """
    if not plan_version:
        raise PlanVersionValidationError(
            _("Attribution snapshot is missing plan_version."), status="CORRUPT"
        )
    try:
        row = frappe.db.get_value(
            "Commission Plan Version",
            plan_version,
            [
                "commission_plan",
                "docstatus",
                "config_hash",
                "effective_from",
                "effective_to",
                "version_no",
            ],
            as_dict=True,
        )
    except Exception as ex:
        raise PlanVersionValidationError(
            _("Could not read Commission Plan Version {0}: {1}").format(plan_version, ex),
            status="UNREADABLE",
        )
    if not row:
        raise PlanVersionValidationError(
            _("Commission Plan Version {0} not found.").format(plan_version),
            status="CORRUPT",
        )

    def _value(fieldname):
        if isinstance(row, dict):
            return row.get(fieldname)
        return getattr(row, fieldname, None)

    if _value("commission_plan") != plan_name:
        raise PlanVersionValidationError(
            _("Commission Plan Version {0} does not belong to plan {1}.").format(
                plan_version, plan_name
            ),
            status="CORRUPT",
        )
    if cint(_value("docstatus")) != 1:
        raise PlanVersionValidationError(
            _("Commission Plan Version {0} is not submitted/approved.").format(plan_version),
            status="CORRUPT",
        )
    if plan_version_hash and _value("config_hash") != plan_version_hash:
        raise PlanVersionValidationError(
            _("Commission Plan Version {0} config hash mismatch.").format(plan_version),
            status="CORRUPT",
        )
    if on_date:
        doc_date = getdate(on_date)
        effective_from = _value("effective_from")
        effective_to = _value("effective_to")
        if effective_from and doc_date < getdate(effective_from):
            raise PlanVersionValidationError(
                _(
                    "Commission Plan Version {0} is not effective on {1}."
                ).format(plan_version, on_date),
                status="CORRUPT",
            )
        if effective_to and doc_date > getdate(effective_to):
            raise PlanVersionValidationError(
                _(
                    "Commission Plan Version {0} expired before {1}."
                ).format(plan_version, on_date),
                status="CORRUPT",
            )
    return {
        "name": plan_version,
        "version_no": _value("version_no"),
        "config_hash": _value("config_hash"),
        "effective_from": _value("effective_from"),
        "effective_to": _value("effective_to"),
    }

import frappe
import json


_ALLOWED = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")


def _infer_contributor_source(parsed):
    contribs = parsed.get("contributors")
    if isinstance(contribs, list) and contribs:
        return "Plan Contributors"
    return "Sales Invoice Sales Team"


def execute():
    """Normalize invalid/missing contributor_source in frozen attribution snapshots.

    Idempotent: only rewrites snapshots whose contributor_source is missing
    or not one of the allowed values. Infers the intended source from the
    frozen contributor list. Never changes other snapshot fields.
    """
    for dt in ("Sales Invoice", "POS Invoice"):
        if not frappe.db.has_column(dt, "commission_attribution_snapshot"):
            continue
        try:
            names = frappe.get_all(dt, pluck="name", limit_page_length=0)
        except Exception:
            continue
        for name in (names or []):
            try:
                raw = frappe.db.get_value(dt, name, "commission_attribution_snapshot")
            except Exception:
                continue
            if not raw:
                continue
            try:
                parsed = frappe.parse_json(raw)
            except Exception:
                continue
            if not isinstance(parsed, dict):
                continue
            cs = parsed.get("contributor_source")
            if cs in _ALLOWED:
                continue
            inferred = _infer_contributor_source(parsed)
            parsed["contributor_source"] = inferred
            try:
                frappe.db.set_value(
                    dt,
                    name,
                    "commission_attribution_snapshot",
                    frappe.as_json(parsed),
                    update_modified=False,
                )
            except Exception:
                frappe.log_error(
                    "Failed to normalize contributor_source for {0} {1}".format(dt, name),
                    "Commission Attribution",
                )
    # Do not commit here; Frappe manages the transaction for patches/migrate.
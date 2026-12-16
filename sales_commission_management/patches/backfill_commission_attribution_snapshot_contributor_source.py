import frappe
import json


_ALLOWED = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")


def _infer_contributor_source(parsed):
    # Default to Sales Invoice Sales Team; Plan Contributors is an explicit,
    # exceptional choice and must not be inferred from contributor rows.
    return "Sales Invoice Sales Team"


def execute():
    """Normalize invalid/missing contributor_source in frozen attribution snapshots.

    Idempotent: only rewrites snapshots whose contributor_source is missing
    or not one of the allowed values. Defaults to Sales Invoice Sales Team;
    does not infer the source from the frozen contributor list. Never changes
    other snapshot fields.
    """
    failed = []
    for dt in ("Sales Invoice", "POS Invoice"):
        if not frappe.db.has_column(dt, "commission_attribution_snapshot"):
            continue
        start = 0
        batch_size = 500
        while True:
            try:
                rows = frappe.get_all(
                    dt,
                    fields=["name", "commission_attribution_snapshot"],
                    filters={"commission_attribution_snapshot": ["not in", ["", None]]},
                    limit_start=start,
                    limit_page_length=batch_size,
                    order_by="name asc",
                )
            except Exception:
                failed.append((dt, None))
                frappe.log_error(
                    "Failed to read commission_attribution_snapshot batch for {0}".format(dt),
                    "Commission Attribution",
                )
                break
            if not rows:
                break
            for row in rows:
                name = row.get("name")
                raw = row.get("commission_attribution_snapshot")
                if not raw:
                    continue
                try:
                    parsed = frappe.parse_json(raw)
                except Exception:
                    failed.append((dt, name))
                    frappe.log_error(
                        "Failed to parse commission_attribution_snapshot for {0} {1}".format(dt, name),
                        "Commission Attribution",
                    )
                    continue
                if not isinstance(parsed, dict):
                    continue
                cs = parsed.get("contributor_source")
                if cs in _ALLOWED:
                    continue
                inferred = _infer_contributor_source(parsed)
                # Preserve the original invalid/missing contributor_source value
                # so audits can review what was replaced.
                parsed["_original_contributor_source"] = cs
                parsed["contributor_source"] = inferred
                # Flag as ambiguous legacy so downstream engines do not silently
                # reuse the old contributor list as an authoritative allocation.
                parsed["_ambiguous_legacy"] = True
                try:
                    frappe.db.set_value(
                        dt,
                        name,
                        "commission_attribution_snapshot",
                        frappe.as_json(parsed),
                        update_modified=False,
                    )
                except Exception:
                    failed.append((dt, name))
                    frappe.log_error(
                        "Failed to normalize contributor_source for {0} {1}".format(dt, name),
                        "Commission Attribution",
                    )
            if len(rows) < batch_size:
                break
            start += batch_size
    if failed:
        raise Exception(
            "backfill_commission_attribution_snapshot_contributor_source failed for {0} records".format(len(failed))
        )
    # Do not commit here; Frappe manages the transaction for patches/migrate.

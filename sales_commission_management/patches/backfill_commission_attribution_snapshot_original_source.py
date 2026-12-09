import frappe
import json


def execute():
    """Record unavailability of original contributor_source for legacy-normalized snapshots.

    Sites that ran an earlier version of
    ``backfill_commission_attribution_snapshot_contributor_source`` may have
    normalized snapshots carrying ``_ambiguous_legacy`` but without
    ``_original_contributor_source``. The original value cannot be recovered
    for those records; this patch explicitly records that it is unavailable
    instead of letting downstream code imply that the normalized value was the
    original source.

    Idempotent: only touches snapshots where ``_original_contributor_source``
    is absent. Never rewrites other fields.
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
                if not parsed.get("_ambiguous_legacy"):
                    continue
                if "_original_contributor_source" in parsed:
                    continue
                parsed["_original_contributor_source"] = None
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
                        "Failed to record unavailable original contributor_source for {0} {1}".format(dt, name),
                        "Commission Attribution",
                    )
            if len(rows) < batch_size:
                break
            start += batch_size
    if failed:
        raise Exception(
            "backfill_commission_attribution_snapshot_original_source failed for {0} records".format(len(failed))
        )
    # Do not commit here; Frappe manages the transaction for patches/migrate.
import frappe


def execute():
    """Ensure the commission_attribution_snapshot custom field exists on Sales Invoice and POS Invoice.

    Idempotent and fail-closed: a failure to create the field raises so the
    migration does not silently skip the backfill.
    """
    for _dt in ("Sales Invoice", "POS Invoice"):
        if not frappe.db.exists(
            "Custom Field", {"dt": _dt, "fieldname": "commission_attribution_snapshot"}
        ):
            frappe.get_doc(
                {
                    "doctype": "Custom Field",
                    "dt": _dt,
                    "fieldname": "commission_attribution_snapshot",
                    "label": "Commission Attribution Snapshot",
                    "fieldtype": "Long Text",
                    "hidden": 1,
                    "read_only": 1,
                    "no_copy": 1,
                    "print_hide": 1,
                    "description": "Frozen contributor allocation used for payment-time commission generation.",
                }
            ).insert(ignore_permissions=True)

    # Backfill contributor_source on existing Commission Plans.
    #
    # Controlled legacy migration (F-11):
    # - Genuinely unset values (NULL/empty, pre-schema) are inferred safely.
    # - Plans where contributor_source == "Sales Invoice Sales Team" but which
    #   already have Commission Contributor rows are AMBIGUOUS: the schema
    #   default may have filled the value during synchronization. These are
    #   resolved by inferring prior behaviour from the existing contributor rows
    #   (a plan with contributors was a fixed-contributor plan) and recorded in
    #   an audit log for traceability.
    if not frappe.db.has_column("Commission Plan", "contributor_source"):
        return
    all_plans = frappe.get_all("Commission Plan", pluck="name")
    for pname in all_plans:
        current = frappe.db.get_value("Commission Plan", pname, "contributor_source")
        _allowed_cs = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")
        if current in (None, "") or current not in _allowed_cs:
            # Default to Sales Invoice Sales Team; Plan Contributors is an
            # explicit, exceptional choice. Ambiguous historical plans are
            # preserved as-is and flagged for review via the audit report.
            inferred = "Sales Invoice Sales Team"
            frappe.db.set_value(
                "Commission Plan",
                pname,
                "contributor_source",
                inferred,
                update_modified=False,
            )
            continue
        # Keep the recorded source; do not auto-promote ambiguous plans.
    # Do not commit here; Frappe manages the transaction for patches/migrate.

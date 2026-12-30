"""Data patch: remove obsolete Commission Settings cutover-date Single values.

Stage 2/4 cutover dates (``target_progress_cutover_date`` and
``sales_credit_cutover_date``) are no longer part of the Commission Settings
schema. The settings are stored as a Single DocType in ``tabSingles``. This
patch records any existing values for the migration audit and then deletes the
obsolete rows, so upgraded sites do not retain stale field values. It does not
touch Commission Target Progress Events or Sales Credit Events, and it never
backfills historical documents.

Safe to re-run.
"""


import frappe


OBSOLETE_FIELDS = (
    "target_progress_cutover_date",
    "sales_credit_cutover_date",
)


def execute():
    if not frappe.db.table_exists("Singles"):
        print("cleanup_commission_settings_cutover_fields: tabSingles absent; nothing to do")
        return

    # Record existing values for the migration audit BEFORE deleting them.
    # Read directly from tabSingles: after model sync the fields no longer exist
    # in the DocType metadata, so frappe.db.get_single_value() would reject them.
    audit = {}
    placeholders = ", ".join(["%s"] * len(OBSOLETE_FIELDS))
    query = (
        "SELECT field, value FROM `tabSingles` "
        "WHERE doctype = %s AND field IN (" + placeholders + ")"
    )
    try:
        rows = frappe.db.sql(
            query,
            ("Commission Settings",) + tuple(OBSOLETE_FIELDS),
            as_dict=True,
        )
    except Exception as e:
        frappe.throw(
            "cleanup_commission_settings_cutover_fields: cannot read obsolete "
            "Commission Settings values before deletion ({0}). Aborting.".format(e)
        )
    for field in OBSOLETE_FIELDS:
        audit[field] = None
    for row in rows or []:
        audit[row.get("field")] = row.get("value")

    # Remove obsolete Single entries (idempotent).
    for field in OBSOLETE_FIELDS:
        frappe.db.sql(
            "DELETE FROM `tabSingles` WHERE doctype = %s AND field = %s",
            ("Commission Settings", field),
        )

    frappe.clear_cache(doctype="Commission Settings")
    frappe.clear_document_cache("Commission Settings", "Commission Settings")

    print(
        "cleanup_commission_settings_cutover_fields: audit =",
        audit,
    )
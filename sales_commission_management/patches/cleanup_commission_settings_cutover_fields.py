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

    # Record existing values for the migration audit before deleting them.
    audit = {}
    for field in OBSOLETE_FIELDS:
        try:
            value = frappe.db.get_single_value("Commission Settings", field)
        except Exception:
            value = None
        audit[field] = value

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
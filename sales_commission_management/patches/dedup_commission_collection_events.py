"""De-duplicate Commission Collection Event rows by global event_key.

Idempotent: keeps one canonical row per duplicate event_key group and removes
only the extras after logging the full duplicate set for audit review.

This must run before the unique index on event_key is enforced on sites that may
contain historical duplicates.
"""
import frappe


def execute():
    if not frappe.db.exists("DocType", "Commission Collection Event"):
        print("dedup_collection_events: doctype missing, skip")
        return

    duplicates = frappe.db.sql(
        """
        SELECT c.event_key, COUNT(*) AS duplicate_count
        FROM `tabCommission Collection Event` AS c
        WHERE c.event_key IS NOT NULL AND c.event_key != ''
        GROUP BY c.event_key
        HAVING COUNT(*) > 1
        ORDER BY c.event_key
        """,
        as_dict=True,
    )

    if not duplicates:
        print("dedup_collection_events: no duplicate event_key rows found")
        return

    removed = 0
    for dup in duplicates:
        event_key = dup.get("event_key")
        rows = frappe.db.sql(
            """
            SELECT
                c.name,
                c.parent,
                c.parenttype,
                c.creation,
                c.event_key,
                ce.docstatus AS parent_docstatus
            FROM `tabCommission Collection Event` AS c
            LEFT JOIN `tabCommission Entry` AS ce
                ON ce.name = c.parent AND c.parenttype = 'Commission Entry'
            WHERE c.event_key = %s
            ORDER BY
                CASE WHEN ce.docstatus = 1 THEN 0 ELSE 1 END ASC,
                c.creation ASC,
                c.name ASC
            """,
            (event_key,),
            as_dict=True,
        )
        if len(rows) < 2:
            continue

        keep = rows[0]
        drop_rows = rows[1:]
        drop_names = [r.get("name") for r in drop_rows if r.get("name")]
        if not drop_names:
            continue

        # Log the duplicate set before deletion so finance can review audit history.
        frappe.log_error(
            title="Commission Collection Event duplicate event_key reconciled",
            message=frappe.as_json(
                {
                    "event_key": event_key,
                    "duplicate_count": len(rows),
                    "kept": {
                        "name": keep.get("name"),
                        "parent": keep.get("parent"),
                        "parenttype": keep.get("parenttype"),
                        "creation": str(keep.get("creation")),
                        "parent_docstatus": keep.get("parent_docstatus"),
                    },
                    "removed": [
                        {
                            "name": r.get("name"),
                            "parent": r.get("parent"),
                            "parenttype": r.get("parenttype"),
                            "creation": str(r.get("creation")),
                            "parent_docstatus": r.get("parent_docstatus"),
                        }
                        for r in drop_rows
                    ],
                },
                indent=2,
            ),
        )

        for name in drop_names:
            frappe.db.delete("Commission Collection Event", {"name": name})
            removed += 1

    print("dedup_collection_events: removed {} duplicate rows across {} keys".format(removed, len(duplicates)))

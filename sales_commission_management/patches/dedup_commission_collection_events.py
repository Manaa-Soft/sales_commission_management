"""Data patch: de-duplicate Commission Collection Event rows by (event_key, parent).

Idempotent: only deletes rows that are exact duplicates beyond the first
(ordered by name/creation). Preserves the earliest record and its audit
history. Required before the unique index on event_key can be enforced.
"""
import frappe


def execute():
    if not frappe.db.exists("DocType", "Commission Collection Event"):
        print("dedup_collection_events: doctype missing, skip")
        return

    duplicates = frappe.db.sql(
        """
        SELECT event_key, parent, COUNT(*) AS c
        FROM `tabCommission Collection Event`
        GROUP BY event_key, parent
        HAVING COUNT(*) > 1
        """,
        as_dict=True,
    )

    removed = 0
    for dup in duplicates or []:
        rows = frappe.get_all(
            "Commission Collection Event",
            filters={"event_key": dup.event_key, "parent": dup.parent},
            fields=["name"],
            order_by="name asc",
        )
        # Keep the first (earliest), delete the rest.
        for r in rows[1:]:
            name = r.get("name") if isinstance(r, dict) else getattr(r, "name", None)
            if name:
                frappe.db.delete("Commission Collection Event", name)
                removed += 1

    if removed:
        frappe.db.commit()
    print("dedup_collection_events: removed {} duplicate rows".format(removed))

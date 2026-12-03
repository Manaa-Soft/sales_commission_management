"""Backfill collection_source_key for legacy Commission Collection Event rows.

Critical 2 (review 4ce6c47): legacy collection events do not have
collection_source_key and can be double-counted across Commission Entries.

This patch is idempotent and auditable. It only fills collection_source_key
when the identity can be derived deterministically from event and parent
Commission Entry fields. Ambiguous or incomplete rows are reported and left
for manual review.
"""

import frappe


def execute():
    if not frappe.db.exists("DocType", "Commission Collection Event"):
        print("backfill_collection_source_keys: doctype missing, skip")
        return
    if not frappe.db.has_column("Commission Collection Event", "collection_source_key"):
        print("backfill_collection_source_keys: column missing, skip")
        return

    rows = frappe.db.sql(
        """
        SELECT
            ev.name,
            ev.parent,
            ev.payment_entry,
            ev.payment_reference,
            ev.is_reversal,
            ev.collection_source_key
        FROM `tabCommission Collection Event` ev
        WHERE IFNULL(ev.collection_source_key, '') = ''
        ORDER BY ev.creation ASC, ev.name ASC
        """,
        as_dict=True,
    )

    updated = 0
    flagged = []
    for ev in rows or []:
        payment_entry = (ev.get("payment_entry") or "").strip()
        payment_reference = (ev.get("payment_reference") or "").strip()
        if not payment_entry or not payment_reference:
            flagged.append((ev.get("name"), "missing payment identity"))
            continue

        parent = ev.get("parent")
        if not parent or not frappe.db.exists("Commission Entry", parent):
            flagged.append((ev.get("name"), "missing parent Commission Entry"))
            continue

        entry = frappe.db.get_value(
            "Commission Entry",
            parent,
            ["sales_invoice", "source_doctype", "source_name"],
            as_dict=True,
        )
        if not entry:
            flagged.append((ev.get("name"), "parent Commission Entry unreadable"))
            continue

        invoice = (entry.get("sales_invoice") or entry.get("source_name") or "").strip()
        rdt = (entry.get("source_doctype") or "").strip()
        if not rdt and entry.get("sales_invoice"):
            rdt = "Sales Invoice"
        if not rdt or not invoice:
            flagged.append((ev.get("name"), "missing invoice/source identity"))
            continue

        event_type_name = "Reversal" if frappe.utils.cint(ev.get("is_reversal")) else "Collection"
        source_key = "|".join([payment_entry, payment_reference, rdt, invoice, event_type_name])

        frappe.db.set_value(
            "Commission Collection Event",
            ev["name"],
            "collection_source_key",
            source_key,
            update_modified=False,
        )
        updated += 1

    if flagged:
        msg_lines = [
            "Backfill collection_source_key flagged ambiguous/incomplete rows for manual review:",
        ]
        for name, reason in flagged[:200]:
            msg_lines.append(f"- {name}: {reason}")
        if len(flagged) > 200:
            msg_lines.append(f"- ... {len(flagged) - 200} more")
        frappe.log_error("\n".join(msg_lines), "Commission Collection Source Key Backfill")

    frappe.db.commit()
    print(
        "backfill_collection_source_keys: updated {}, flagged {}".format(
            updated, len(flagged)
        )
    )

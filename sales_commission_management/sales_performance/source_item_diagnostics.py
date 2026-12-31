"""Read-only per-source-item-row target-progress diagnostics (WP-D).

Iterates source documents and their item rows; resolves applicable Performance
Targets for each row; classifies the attribution status. Performs no writes.
"""

from __future__ import annotations

import frappe
from frappe import _


def diagnose_target_progress_source_items(filters=None):
    """Return one diagnostic row per source item.

    Each row contains:
        source_doctype, source_name, source_row, applicable_plans,
        target_rows, attribution_status, reason.

    attribution_status is one of: missing_event, incomplete_source,
    invalid_mapping, valid_zero, valid.

    Read-only: no writes, no cache side effects.
    """
    filters = frappe._dict(filters or {})
    source_doctype = filters.get("source_doctype") or "Sales Invoice"
    company = filters.get("company")
    limit = int(filters.get("limit") or 100)

    if not frappe.db.table_exists("Performance Target"):
        return []

    # Load source documents.
    if source_doctype == "Sales Invoice":
        src_filters = {"docstatus": 1}
        if company:
            src_filters["company"] = company
        sources = frappe.get_all(
            "Sales Invoice",
            filters=src_filters,
            fields=["name", "company", "posting_date", "customer", "customer_group"],
            order_by="posting_date desc, name desc",
            limit_page_length=limit,
        )
    else:
        return []

    rows_out = []
    for src in sources:
        items = frappe.get_all(
            "Sales Invoice Item",
            filters={"parent": src.name, "parenttype": "Sales Invoice"},
            fields=["name", "item_code", "item_group"],
        )
        sales_people = {
            r.get("sales_person")
            for r in frappe.get_all(
                "Sales Team",
                filters={"parent": src.name, "parenttype": "Sales Invoice"},
                fields=["sales_person"],
            )
            if r.get("sales_person")
        }
        targets = []
        if sales_people:
            targets = frappe.get_all(
                "Performance Target",
                filters={
                    "docstatus": 1,
                    "company": src.company,
                    "owner_type": "Sales Person",
                    "target_owner": ["in", list(sales_people)],
                },
                fields=["name", "metric", "measurement_basis", "period_from", "period_to"],
                limit_page_length=0,
            )
        for item in items:
            applicable = [t.name for t in targets if _target_applies_to_item(t, item, src)]
            # Check progress events for this source row.
            events = frappe.get_all(
                "Performance Target Progress Event",
                filters={
                    "source_doctype": "Sales Invoice",
                    "source_document": src.name,
                    "source_row": item.name,
                },
                fields=["name", "event_type", "calculation_status"],
                limit_page_length=0,
            )
            if not events:
                status = "missing_event"
                reason = "No Performance Target Progress Event exists for this source row."
            elif any(e.get("calculation_status") != "Complete" for e in events):
                status = "incomplete_source"
                reason = "At least one progress event is incomplete or errored."
            elif not applicable:
                status = "invalid_mapping"
                reason = "No applicable Performance Target for this source row."
            else:
                status = "valid"
                reason = "Source row has matching progress events and applicable targets."
            rows_out.append({
                "source_doctype": "Sales Invoice",
                "source_name": src.name,
                "source_row": item.name,
                "applicable_plans": applicable,
                "target_rows": [t.name for t in targets],
                "attribution_status": status,
                "reason": reason,
            })
    # Deterministic ordering.
    rows_out.sort(key=lambda r: (r["source_name"], r["source_row"]))
    return rows_out


def _target_applies_to_item(target, item, src):
    """Best-effort: target period covers posting date and scope matches item."""
    try:
        if target.get("period_from") and str(src.get("posting_date")) < str(target["period_from"]):
            return False
        if target.get("period_to") and str(src.get("posting_date")) > str(target["period_to"]):
            return False
    except Exception:
        pass
    if target.get("item_code") and target["item_code"] != item.get("item_code"):
        return False
    if target.get("item_group") and target["item_group"] != item.get("item_group"):
        return False
    return True
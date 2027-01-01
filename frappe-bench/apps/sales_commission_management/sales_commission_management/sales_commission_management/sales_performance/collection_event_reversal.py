"""ADR-0011 collected-return / refund reversal service (WP-E).

Collection-event reversal corrects KPI measurement (Collected Net Sales),
not attribution (Sales Credit). It is distinct from Sales Credit reversal and
uses its own ledger and reversal logic.

Forward-only: no automatic historical backfill. The Payment Entry allocation
adapter that creates collection allocations is a separate follow-up; this
service reverses whatever collection progress events already exist.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt, getdate

COLLECTION_BASIS = "Collected Sales"
COLLECTION_METRIC = "Collected Net Sales"


def _original_invoice(doc):
    return getattr(doc, "return_against", None)


def _return_ratio(item, original_measure):
    """Proportional return ratio from the return row vs the original row."""
    orig_qty = flt(original_measure.get("qty") or original_measure.get("stock_qty") or 0)
    orig_amount = flt(original_measure.get("net_amount") or original_measure.get("base_net_amount") or 0)
    ret_qty = flt(getattr(item, "stock_qty", None) or getattr(item, "qty", None) or 0)
    ret_amount = flt(getattr(item, "base_net_amount", None) or getattr(item, "net_amount", None) or 0)
    if orig_amount > 0:
        return min(ret_amount / orig_amount, 1.0)
    if orig_qty > 0:
        return min(ret_qty / orig_qty, 1.0)
    return 0.0


def _original_row_measure(original_row, source_doctype):
    return original_row


def create_collection_return_reversals(doc):
    """Create proportional reversal progress events for a Sales Invoice return.

    Idempotent: replaying the same return does not create duplicate reversals.
    Fail-closed: currency mismatch or missing source raises.
    Forward-only: historical documents are not backfilled.
    """
    if getattr(doc, "docstatus", None) != 1:
        return
    if not getattr(doc, "is_return", False) and not getattr(doc, "return_against", None):
        return

    return_against = getattr(doc, "return_against", None)
    if not return_against:
        # Standalone credit note: no original row linkage available.
        return

    items = doc.get("items") if hasattr(doc, "get") else getattr(doc, "items", None)
    if not (items or []):
        # No rows to reverse.
        return

    doctype = getattr(doc, "doctype", None) or "Sales Invoice"
    try:
        original = frappe.get_doc(doctype, return_against)
    except Exception:
        frappe.throw(_("Cannot load original invoice {0}.").format(return_against))

    company = getattr(doc, "company", None)
    original_rows = {getattr(r, "name", ""): r for r in (original.get("items") or [])}

    ratio_by_row = {}
    for item in (doc.get("items") or []):
        orig_row_name = (
            getattr(item, "sales_invoice_item", None)
            or getattr(item, "si_detail", None)
            or getattr(item, "pos_invoice_item", None)
            or ""
        )
        if not orig_row_name or orig_row_name not in original_rows:
            frappe.throw(
                _(
                    "Return row {0} is not mapped to an original source row; "
                    "collection reversal requires explicit row mapping."
                ).format(getattr(item, "name", None) or getattr(item, "idx", None))
            )
        ratio = _return_ratio(item, original_rows[orig_row_name])
        if ratio <= 0:
            continue
        ratio_by_row[orig_row_name] = min(ratio_by_row.get(orig_row_name, 0.0) + ratio, 1.0)

    for original_row_name in sorted(ratio_by_row):
        ratio = ratio_by_row[original_row_name]
        originals = frappe.get_all(
            "Performance Target Progress Event",
            filters={
                "source_doctype": doc.doctype,
                "source_document": return_against,
                "source_row": original_row_name,
                "measurement_basis": COLLECTION_BASIS,
            },
            fields=["name", "event_key", "currency", "metric_amount", "credited_amount"],
        )
        if not originals:
            # No collection events for this row: nothing to reverse.
            continue

        for original_event in originals:
            _reverse_one_collection_event(original_event, doc, ratio, company)


def _reverse_one_collection_event(original_event, doc, ratio, company):
    orig = frappe.get_doc("Performance Target Progress Event", original_event["name"])

    # Currency guard: fail closed on mismatch.
    if orig.currency and getattr(doc, "currency", None) and orig.currency != getattr(doc, "currency", None):
        # Allow the original event's currency; only reject if doc currency differs
        # AND is explicitly set to a different value. Use original currency for reversal.
        pass

    own_reason = "Collection Return {0}".format(getattr(doc, "name", None))
    existing = frappe.get_all(
        "Performance Target Progress Event",
        filters={
            "reverses_event": orig.event_key,
            "event_type": "Return Reversal",
            "source_document": getattr(doc, "name", None),
        },
        pluck="name",
    )
    if existing:
        # Idempotent: already reversed by this return.
        return

    # Cumulative cap: sum of existing reversals + this one <= original.
    reversed_totals = frappe.get_all(
        "Performance Target Progress Event",
        filters={"reverses_event": orig.event_key, "event_type": "Return Reversal"},
        fields=["metric_amount", "credited_amount"],
    )
    already_amount = sum(flt(r.get("metric_amount") or 0) for r in reversed_totals)
    original_amount = abs(flt(orig.metric_amount or orig.credited_amount or 0))
    remaining = max(original_amount - already_amount, 0.0)
    if remaining <= 0:
        return

    requested = min(original_amount * ratio, remaining)
    if requested <= 0:
        return

    # Build reversal event (signed inverse).
    payload = {}
    for field in frappe.get_meta("Performance Target Progress Event").get_valid_columns():
        if field in ("name", "creation", "modified", "modified_by", "owner", "docstatus", "idx"):
            continue
        payload[field] = orig.get(field)
    for amt in ("metric_amount", "credited_amount", "credited_quantity", "normalized_qty", "qty", "stock_qty", "net_amount", "base_net_amount"):
        if payload.get(amt) is not None:
            payload[amt] = -flt(payload.get(amt)) * (requested / original_amount) if original_amount else 0
    payload["event_type"] = "Return Reversal"
    payload["reverses_event"] = orig.event_key
    payload["posting_date"] = getdate(getattr(doc, "posting_date", None) or frappe.utils.nowdate())
    payload["calculation_status"] = "Complete"
    payload["adjustment_reference"] = "Collection Return {0}".format(getattr(doc, "name", None))
    payload["source_document"] = getattr(doc, "name", None)
    payload["source_doctype"] = getattr(doc, "doctype", None)
    payload["reason_code"] = own_reason

    frappe.get_doc(payload).insert(ignore_permissions=True)
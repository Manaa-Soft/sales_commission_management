"""ADR-0011 collected-return / refund reversal service (WP-E).

Collection-event reversal corrects KPI measurement (Collected Net Sales), not
attribution (Sales Credit). It is distinct from Sales Credit reversal and uses
its own ledger and reversal logic.

Forward-only: no automatic historical backfill. The Payment Entry allocation
adapter that creates collection allocations is a separate follow-up.
"""

from __future__ import annotations

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate

COLLECTION_BASIS = "Collected Sales"
COLLECTION_METRIC = "Collected Net Sales"


def _return_ratio(item, original):
    """Proportional return ratio from the return row vs the original row.

    Normalizes signed amounts: uses absolute values so a negative return
    quantity/amount does not flip the ratio.
    """
    orig_qty = abs(flt(original.get("qty") or original.get("stock_qty") or 0))
    orig_amount = abs(flt(original.get("net_amount") or original.get("base_net_amount") or 0))
    ret_qty = abs(flt(getattr(item, "stock_qty", None) or getattr(item, "qty", None) or 0))
    ret_amount = abs(flt(getattr(item, "base_net_amount", None) or getattr(item, "net_amount", None) or 0))
    if orig_amount > 0:
        return min(ret_amount / orig_amount, 1.0)
    if orig_qty > 0:
        return min(ret_qty / orig_qty, 1.0)
    return 0.0


def _reversal_event_key(original_key, return_name, ratio):
    """Deterministic reversal identity (distinct from the original)."""
    payload = {
        "reverses_event": original_key,
        "return_document": return_name,
        "ratio": ratio,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def create_collection_return_reversals(doc):
    """Create proportional reversal progress events for a Sales Invoice return.

    Idempotent: replaying the same return does not create duplicate reversals.
    Fail-closed: currency mismatch or missing source raises.
    Forward-only: historical documents are not backfilled.
    Row-level locking protects cumulative reversal calculations.
    """
    if getattr(doc, "docstatus", None) != 1:
        return
    if not (getattr(doc, "is_return", False) or getattr(doc, "return_against", None)):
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

    original_rows = {getattr(r, "name", ""): r for r in (original.get("items") or [])}

    # Build ratio per original row.
    ratio_by_row = {}
    for item in (items or []):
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
            _reverse_one_collection_event(original_event, doc, ratio)


def _reverse_one_collection_event(original_event, doc, ratio):
    # Row-level lock on the original event.
    orig_name = getattr(original_event, "name", None) or (original_event.get("name") if hasattr(original_event, "get") else None)
    locked = frappe.db.sql(
        "select name from `tabPerformance Target Progress Event` where name = %s for update",
        (orig_name,),
        as_dict=True,
    )
    if not locked:
        frappe.throw(_("Original collection event {0} not found.").format(orig_name))

    orig = frappe.get_doc("Performance Target Progress Event", orig_name)

    # Currency fail-closed: reject when either side is missing or they differ.
    doc_currency = getattr(doc, "currency", None)
    if not orig.currency or not doc_currency or orig.currency != doc_currency:
        frappe.throw(
            _("Currency mismatch or missing currency between original collection event ({0}) and return ({1}).").format(
                orig.currency, doc_currency
            )
        )

    own_reason = "Collection Return {0}".format(getattr(doc, "name", None))

    # Idempotency: check if this return already reversed this event.
    reversal_key = _reversal_event_key(orig.event_key, getattr(doc, "name", None), ratio)
    # Idempotency: check by deterministic key first, then by reverses_event.
    if frappe.db.exists("Performance Target Progress Event", reversal_key):
        return
    existing = frappe.get_all(
        "Performance Target Progress Event",
        filters={"event_key": reversal_key},
        pluck="name",
    )
    if existing:
        return
    existing = frappe.get_all(
        "Performance Target Progress Event",
        filters={
            "reverses_event": orig.event_key,
            "event_type": "Reversal",
        },
        pluck="name",
    )
    if existing:
        return

    # Cumulative cap (sign-safe): sum of absolute reversal amounts <= original.
    # Locking read so concurrent returns see each other's committed reversals.
    reversed_totals = frappe.db.sql(
        "select metric_amount from `tabPerformance Target Progress Event` "
        "where reverses_event = %s and event_type = %s for update",
        (orig.event_key, "Reversal"),
        as_dict=True,
    )
    already_amount = sum(abs(flt(r.get("metric_amount") or 0)) for r in reversed_totals)
    original_amount = abs(flt(orig.metric_amount or orig.credited_amount or 0))
    remaining = max(original_amount - already_amount, 0.0)
    if remaining <= 0:
        return

    requested = min(original_amount * ratio, remaining)
    if requested <= 0:
        return

    # Build reversal event (signed inverse, new deterministic identity).
    payload = {"doctype": "Performance Target Progress Event"}
    for field in frappe.get_meta("Performance Target Progress Event").get_valid_columns():
        if field in ("name", "creation", "modified", "modified_by", "owner", "docstatus", "idx"):
            continue
        payload[field] = orig.get(field)
    # Reverse signs for amount fields.
    for amt in ("metric_amount", "credited_amount", "credited_quantity", "normalized_qty", "qty", "stock_qty", "net_amount", "base_net_amount"):
        if payload.get(amt) is not None:
            payload[amt] = -flt(payload.get(amt)) * (requested / original_amount) if original_amount else 0
    payload["event_type"] = "Reversal"
    payload["reverses_event"] = orig.event_key
    payload["event_key"] = _reversal_event_key(orig.event_key, getattr(doc, "name", None), ratio)
    payload["posting_date"] = getdate(getattr(doc, "posting_date", None) or frappe.utils.nowdate())
    payload["calculation_status"] = "Complete"
    payload["adjustment_reference"] = "Collection Return {0}".format(getattr(doc, "name", None))
    # Preserve the original event's source reference; the return identity is
    # captured in adjustment_reference and reason_code above.
    payload["reason_code"] = "Collection Return {0}".format(getattr(doc, "name", None))

    try:
        frappe.get_doc(payload).insert(ignore_permissions=True)
    except Exception as e:
        if "Duplicate entry" in str(e) or "1062" in str(e):
            # Idempotent: another concurrent/earlier call already created it.
            return
        raise


def _ensure_collection_return_cancel_allowed(doc, method=None):
    """Guard: a submitted return with posted collection reversals cannot be cancelled.

    Runs in ``before_cancel``, when the document is still submitted
    (docstatus == 1), so the guard must key on the submitted state.
    """
    if getattr(doc, "docstatus", None) != 1:
        return
    reversals = frappe.get_all(
        "Performance Target Progress Event",
        filters={
            "event_type": "Reversal",
            "adjustment_reference": "Collection Return {0}".format(getattr(doc, "name", None)),
        },
        pluck="name",
    )
    if reversals:
        frappe.throw(
            _("Cannot cancel return {0}: collection reversals have been posted.").format(
                getattr(doc, "name", None)
            )
        )
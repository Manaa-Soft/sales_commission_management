# Copyright (c) 2026, Manaa-Soft and contributors
# Neutral posted-cost / source-evidence resolution.
#
# This module owns NO targets, no progress events, and no achievement logic.
# Both Commission Target Performance and Sales Performance may use it.

import json
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, nowdate

def _company_currency(company):
    if not company:
        return None
    try:
        return frappe.get_cached_value("Company", company, "default_currency")
    except Exception:
        return frappe.db.get_value("Company", company, "default_currency")


def _item_group_ancestors(item_group):
    if not item_group:
        return []
    try:
        return frappe.get_ancestors("Item Group", item_group) or []
    except Exception:
        return []


def _conversion_factor_item_to_uom(item_code, from_uom, to_uom):
    if not from_uom or not to_uom or from_uom == to_uom:
        return 1.0
    # Resolve via the item's own UOM conversion factors (UOM -> stock UOM).
    try:
        if item_code:
            stock_uom = frappe.db.get_value("Item", item_code, "stock_uom")
            conversions = frappe.get_all(
                "UOM Conversion Detail",
                filters={"parent": item_code, "parenttype": "Item"},
                fields=["uom", "conversion_factor"],
            ) or []
            factors_to_stock = {}
            if stock_uom:
                factors_to_stock[stock_uom] = 1.0
            for c in conversions:
                uom = c.get("uom")
                factor = flt(c.get("conversion_factor"))
                if uom and factor > 0:
                    # conversion_factor is qty of stock UOM per 1 <uom>
                    factors_to_stock[uom] = factor
            from_factor = factors_to_stock.get(from_uom)
            to_factor = factors_to_stock.get(to_uom)
            if from_factor and to_factor:
                return flt(from_factor) / flt(to_factor)
    except Exception:
        pass
    # Fallback: global UOM conversion table
    try:
        row = frappe.db.get_value(
            "UOM Conversion Factor",
            {"from_uom": from_uom, "to_uom": to_uom},
            "value",
        )
        if row:
            return flt(row)
    except Exception:
        pass
    try:
        # ERPNext helper (path varies by version)
        from erpnext.stock.doctype.item.item import get_conversion_factor

        cf = get_conversion_factor(item_code, from_uom)
        # get_conversion_factor returns conversion factor to stock UOM in some versions;
        # only use when both units resolve through the same helper.
        if cf and cf.get("conversion_factor"):
            from_factor = flt(cf.get("conversion_factor"))
            cf_to = get_conversion_factor(item_code, to_uom)
            if cf_to and cf_to.get("conversion_factor"):
                to_factor = flt(cf_to.get("conversion_factor"))
                if from_factor > 0 and to_factor > 0:
                    return from_factor / to_factor
    except Exception:
        pass
    return None


def _sum_outgoing_sle_cost(filters=None, **kwargs):
    """Backward-compat numeric wrapper (exact outgoing SLE row).

    Accepts the legacy dict-based interface and forwards keyword args to
    _resolve_outgoing_sle_cost(). Returns resolved company-currency amount,
    None when unresolved, or raises RuntimeError on resolver error.
    """
    if isinstance(filters, dict):
        params = dict(filters)
        params.update(kwargs)
    elif filters is None:
        params = dict(kwargs)
    else:
        # Legacy positional misuse; fail loudly rather than silently resolving nothing.
        raise TypeError("sum_outgoing_sle_cost expects a filters dict or keyword arguments")

    # Backward compat: older callers may omit voucher identity keys.
    for k in ("voucher_type", "voucher_no", "voucher_detail_no", "row_qty", "valuation_voucher_type", "valuation_voucher_no"):
        params.setdefault(k, None)

    res = _resolve_outgoing_sle_cost(**params)
    if not isinstance(res, dict):
        return None
    if res.get("resolution_status") == "Resolved" and res.get("amount_company") is not None:
        return flt(res.get("amount_company"), 6)
    if res.get("resolution_status") == "Error":
        raise RuntimeError(res.get("reason_code") or "sle_cost_error")
    return None


# Product-policy defaults (explicit). Fail-closed is safer for commission.
DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED = True
NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED = True


def _get_sle_stream(company, item_code, warehouse):
    """Request-scoped cache for SLE rows by (company,item_code,warehouse).

    ERPNext Gross Profit caches SLE rows per (item_code,warehouse) in-process;
    we cache per request to avoid repeated DB reads while keeping correctness.
    Cache is best-effort (ignored when frappe.local is unavailable, and disabled
    during tests so mocked SLE streams remain deterministic).
    """
    key = (cstr(company), cstr(item_code), cstr(warehouse))
    cache = None
    in_test = bool(getattr(getattr(frappe, "flags", None), "in_test", False))
    if not in_test:
        try:
            cache = getattr(frappe.local, "_scm_sle_stream_cache", None)
            if cache is None:
                cache = {}
                frappe.local._scm_sle_stream_cache = cache
        except Exception:
            cache = None
    if cache is not None and key in cache:
        return cache[key]

    sle_rows = frappe.get_all(
        "Stock Ledger Entry",
        filters={
            "company": company,
            "item_code": item_code,
            "warehouse": warehouse,
            "is_cancelled": 0,
        },
        fields=[
            "name",
            "stock_value",
            "stock_value_difference",
            "actual_qty",
            "posting_datetime",
            "creation",
            "warehouse",
            "voucher_type",
            "voucher_no",
            "voucher_detail_no",
            "item_code",
        ],
        order_by="posting_datetime desc, creation desc",
    ) or []
    positions = {}
    for i, entry in enumerate(sle_rows):
        pos_key = (entry.get("voucher_type"), entry.get("voucher_no"), entry.get("voucher_detail_no"))
        # setdefault: first match in desc order (ERPNext parity)
        positions.setdefault(pos_key, i)
    result = (sle_rows, positions)
    if cache is not None:
        cache[key] = result
    return result


def _resolve_outgoing_sle_cost(
    *,
    item_code,
    warehouse,
    company,
    voucher_type,
    voucher_no,
    voucher_detail_no,
    row_qty=None,
    row=None,
    source_doctype=None,
    valuation_voucher_type=None,
    valuation_voucher_no=None,
):
    """ERPNext-style SLE buying amount for an exact voucher detail row.

    Parity with GrossProfitGenerator.get_stock_ledger_entries/get_sle_positions/
    calculate_buying_amount_from_sle:
    - SLE stream filtered by company+item_code+warehouse+is_cancelled=0
    - ordered by posting_datetime desc, creation desc (same as ERPNext)
    - position selected by first match (setdefault) for (voucher_type,voucher_no,voucher_detail_no)
    - previous stock value is the next row in that desc-ordered stream (i+1)
    - falsy previous stock value => valuation/average-buying-rate fallback

    SLE lookup identity (voucher_type/no/detail_no) is kept separate from
    valuation fallback identity: when a DN SLE is matched for an SI row,
    pass the original SI voucher context via valuation_voucher_type/no so
    _get_incoming_rate() sees the invoice context (ERPNext parity).
    Returns structured result.
    """
    if not item_code or not warehouse or not company or not voucher_type or not voucher_no or not voucher_detail_no:
        return {
            "resolution_status": "Unresolved",
            "reason_code": "sle_lookup_missing_inputs",
            "amount_company": None,
            "source": "sle",
            "inputs": {
                "item_code": item_code,
                "warehouse": warehouse,
                "company": company,
                "voucher_type": voucher_type,
                "voucher_no": voucher_no,
                "voucher_detail_no": voucher_detail_no,
            },
        }

    try:
        sle_rows, positions = _get_sle_stream(company, item_code, warehouse)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "resolve_outgoing_sle_cost")
        raise

    idx = positions.get((voucher_type, voucher_no, voucher_detail_no))
    if idx is None:
        return {
            "resolution_status": "Unresolved",
            "reason_code": "sle_not_found",
            "amount_company": None,
            "source": "sle",
            "inputs": {
                "item_code": item_code,
                "warehouse": warehouse,
                "voucher_type": voucher_type,
                "voucher_no": voucher_no,
                "voucher_detail_no": voucher_detail_no,
            },
        }

    sle = sle_rows[idx]
    sle_qty = abs(flt(sle.get("actual_qty")))
    # Preserve sign for returns/credit notes (ERPNext uses signed row.qty).
    if row_qty is not None:
        qty_basis = flt(row_qty)
    else:
        qty_basis = flt(sle.get("actual_qty"))
    if not qty_basis:
        qty_basis = flt(sle.get("actual_qty"))

    previous_stock_value = flt((sle_rows[idx + 1] or {}).get("stock_value")) if len(sle_rows) > idx + 1 else 0.0

    if previous_stock_value:
        if not sle_qty:
            return {
                "resolution_status": "Unresolved",
                "reason_code": "sle_zero_qty",
                "amount_company": None,
                "source": "sle",
                "inputs": {"sle": sle.get("name"), "warehouse": sle.get("warehouse")},
            }
        amount = abs(flt(previous_stock_value) - flt(sle.get("stock_value"))) * flt(qty_basis) / sle_qty
        return {
            "resolution_status": "Resolved",
            "amount_company": flt(amount, 6),
            "source": "sle",
            "reason_code": None,
            "inputs": {
                "sle": sle.get("name"),
                "previous_stock_value": previous_stock_value,
                "sle_stock_value": flt(sle.get("stock_value")),
                "sle_qty": sle_qty,
                "row_qty": qty_basis,
                "warehouse": sle.get("warehouse"),
                "voucher_type": voucher_type,
                "voucher_no": voucher_no,
                "voucher_detail_no": voucher_detail_no,
                "stream_index": idx,
            },
        }

    # Fallback: when there is no prior stock value but the SLE recorded a
    # stock_value_difference, use that as the cost basis (ERPNext parity for
    # first outgoing entries / POS invoices without valuation rate).
    svd = flt(sle.get("stock_value_difference"))
    if svd and sle_qty:
        amount = abs(svd) * abs(flt(qty_basis)) / sle_qty
        return {
            "resolution_status": "Resolved",
            "amount_company": flt(amount, 6),
            "source": "sle",
            "reason_code": None,
            "inputs": {
                "sle": sle.get("name"),
                "previous_stock_value": previous_stock_value,
                "sle_stock_value": flt(sle.get("stock_value")),
                "sle_qty": sle_qty,
                "row_qty": qty_basis,
                "warehouse": sle.get("warehouse"),
                "voucher_type": voucher_type,
                "voucher_no": voucher_no,
                "voucher_detail_no": voucher_detail_no,
                "stream_index": idx,
                "fallback": "stock_value_difference",
            },
        }

    # Falsy previous stock value => valuation/average-buying-rate fallback (ERPNext parity).
    # Preserve original invoice voucher context for valuation when SLE lookup used a DN identity.
    val_voucher_type = valuation_voucher_type or source_doctype
    val_voucher_no = valuation_voucher_no or voucher_no
    if row is not None and company and val_voucher_no and val_voucher_type:
        amount = _historical_valuation_cost(row, company, None, val_voucher_no, val_voucher_type)
        if amount is not None:
            return {
                "resolution_status": "Resolved",
                "amount_company": flt(amount, 6),
                "source": "valuation_fallback",
                "reason_code": "previous_stock_value_falsy",
                "inputs": {
                    "sle": sle.get("name"),
                    "warehouse": sle.get("warehouse"),
                    "row_qty": qty_basis,
                    "valuation_voucher_type": val_voucher_type,
                    "valuation_voucher_no": val_voucher_no,
                },
            }
    return {
        "resolution_status": "Unresolved",
        "reason_code": "previous_stock_value_falsy_no_valuation",
        "amount_company": None,
        "source": "sle",
        "inputs": {"sle": sle.get("name"), "warehouse": sle.get("warehouse"), "row_qty": qty_basis},
    }


def _posting_datetime_for_item(item, voucher_no, source_doctype):
    pd = getattr(item, "posting_date", None)
    pt = getattr(item, "posting_time", None) or "00:00:00"
    if pd:
        return pd, pt
    if voucher_no and source_doctype in ("Sales Invoice", "POS Invoice"):
        try:
            row = frappe.db.get_value(
                source_doctype, voucher_no, ["posting_date", "posting_time"], as_dict=True
            )
            if row:
                pd = row.get("posting_date") if isinstance(row, dict) else getattr(row, "posting_date", None)
                pt = (row.get("posting_time") if isinstance(row, dict) else getattr(row, "posting_time", None)) or "00:00:00"
                if pd:
                    return pd, pt
        except Exception:
            pass
    return None, "00:00:00" 


def _stock_qty_for_item(item):
    stock_qty = getattr(item, "stock_qty", None)
    if stock_qty is not None:
        try:
            return flt(stock_qty)
        except Exception:
            pass
    qty = flt(getattr(item, "qty", 0) or 0)
    cf = getattr(item, "conversion_factor", None)
    if cf:
        try:
            return flt(qty * flt(cf))
        except Exception:
            pass
    return qty


def _erpnext_incoming_rate(args):
    """Adapter around ERPNext private _get_incoming_rate.

    Returns (rate, error_reason). rate is numeric (including 0) on success.
    On import/signature/runtime failure returns (None, reason) so callers can
    classify as Error (not not-found). Missing inputs are handled by caller.

    Compatibility: inspected ERPNext v15/v16/develop currently expose the same
    signature, but this adapter still probes with inspect.signature() and prefers
    the no-raise form so missing valuation is classified as unavailable (not a
    runtime error). Real bench probe is still required for full version parity proof.
    """
    try:
        from erpnext.stock.utils import _get_incoming_rate
    except Exception:
        frappe.log_error(frappe.get_traceback(), "resolve_posted_cost incoming_rate_import")
        return None, "incoming_rate_import_error"
    try:
        import inspect

        try:
            sig = inspect.signature(_get_incoming_rate)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "resolve_posted_cost incoming_rate_signature_uninspectable")
            return None, "incoming_rate_signature_uninspectable"

        def _can_bind(**kwargs):
            try:
                sig.bind(args, **kwargs)
                return True
            except TypeError:
                return False

        # Prefer explicit "no throw on missing rate" form when supported.
        if _can_bind(raise_error_if_no_rate=False, fallbacks=True):
            rate = _get_incoming_rate(args, raise_error_if_no_rate=False, fallbacks=True)
        elif _can_bind(raise_error_if_no_rate=False):
            rate = _get_incoming_rate(args, raise_error_if_no_rate=False)
        elif _can_bind():
            rate = _get_incoming_rate(args)
        else:
            return None, "incoming_rate_signature_unsupported"

        if rate is None:
            # None means unavailable; caller decides unresolved vs error context.
            return None, "incoming_rate_unavailable"
        return flt(rate), None
    except Exception:
        frappe.log_error(frappe.get_traceback(), "resolve_posted_cost historical_valuation")
        return None, "incoming_rate_runtime_error"


def _historical_valuation_cost(item, company, company_currency, voucher_no, source_doctype):
    """ERPNext-compatible historical valuation fallback for stock items.

    Uses ERPNext's valuation logic (FIFO/Moving Average/Standard Cost/etc.) to
    resolve the average buying rate at the original invoice date/time, instead
    of requiring a directly linked outgoing Stock Ledger Entry. Returns cost in
    company currency, or None when no valuation can be resolved.
    """
    item_code = getattr(item, "item_code", None)
    if not item_code:
        return None
    warehouse = getattr(item, "delivered_warehouse", None) or getattr(item, "warehouse", None)
    posting_date, posting_time = _posting_datetime_for_item(item, voucher_no, source_doctype)
    if not warehouse or not posting_date:
        return None
    qty = _stock_qty_for_item(item)
    if not qty:
        return None
    args = frappe._dict(
        {
            "item_code": item_code,
            "warehouse": warehouse,
            "posting_date": posting_date,
            "posting_time": posting_time,
            "voucher_type": source_doctype or "Sales Invoice",
            "voucher_no": voucher_no,
            "qty": qty,
            "company": company,
            "allow_zero_valuation": True,
        }
    )
    if getattr(item, "serial_and_batch_bundle", None):
        args.serial_and_batch_bundle = item.serial_and_batch_bundle
    if getattr(item, "batch_no", None):
        args.batch_no = item.batch_no
    if getattr(item, "serial_no", None):
        args.serial_no = item.serial_no
    rate, err = _erpnext_incoming_rate(args)
    if err == "incoming_rate_unavailable":
        return None
    if err:
        raise RuntimeError(err)
    # Legitimate zero is accepted (allow_zero_valuation=True).
    return flt(qty * flt(rate), 6)


def _last_purchase_rate(item_code, project, cost_center, to_date):
    """Last purchase rate for a non-stock item (ERPNext Gross Profit logic).

    Returns float rate when a purchase row is found, or None when not found.
    Caller decides explicit zero-rate policy.
    """
    try:
        purchase_invoice = frappe.qb.DocType("Purchase Invoice")
        purchase_invoice_item = frappe.qb.DocType("Purchase Invoice Item")
        query = (
            frappe.qb.from_(purchase_invoice_item)
            .inner_join(purchase_invoice)
            .on(purchase_invoice.name == purchase_invoice_item.parent)
            .select(purchase_invoice_item.base_net_rate / purchase_invoice_item.conversion_factor)
            .where(purchase_invoice.docstatus == 1)
            .where(purchase_invoice.posting_date <= to_date)
            .where(purchase_invoice_item.item_code == item_code)
            .where(purchase_invoice.is_return == 0)
            .where(purchase_invoice_item.parenttype == "Purchase Invoice")
        )
        if project:
            query = query.where(purchase_invoice_item.project == project)
        if cost_center:
            query = query.where(purchase_invoice_item.cost_center == cost_center)
        query = query.orderby(purchase_invoice.posting_date, order=frappe.qb.desc).orderby(
            purchase_invoice.name, order=frappe.qb.desc
        ).limit(1)
        res = query.run()
        if res:
            return flt(res[0][0])
    except Exception:
        frappe.log_error(frappe.get_traceback(), "resolve_posted_cost last_purchase_rate")
        raise
    return None


def _resolve_non_stock_cost(item, item_code, company, company_currency, voucher_no, doc=None, source_doctype=None):
    project = getattr(item, "project", None)
    if not project and doc is not None:
        project = getattr(doc, "project", None)
    cost_center = getattr(item, "cost_center", None)
    if not cost_center and doc is not None:
        cost_center = getattr(doc, "cost_center", None)
    if not (project or cost_center):
        return {"resolution_status": "Unresolved", "reason_code": "non_stock_missing_project_cost_center"}
    resolved_source_doctype = (
        source_doctype
        or getattr(item, "source_doctype", None)
        or (getattr(doc, "doctype", None) if doc is not None else None)
        or "Sales Invoice"
    )
    posting_date, _ = _posting_datetime_for_item(item, voucher_no, resolved_source_doctype)
    to_date = posting_date
    if not to_date:
        # Invoice-time snapshot policy: no nowdate() fallback.
        return {"resolution_status": "Unresolved", "reason_code": "missing_posting_date"}
    rate = _last_purchase_rate(item_code, project, cost_center, to_date)
    if rate is None:
        return {"resolution_status": "Unresolved", "reason_code": "non_stock_cost_not_found"}
    # Explicit zero-rate policy: a found zero purchase rate is treated as unresolved
    # (ambiguous for commission GP) rather than silently giving full GP.
    # Policy constant: NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED (default True).
    if flt(rate) == 0 and NON_STOCK_ZERO_PURCHASE_RATE_FAIL_CLOSED:
        return {"resolution_status": "Unresolved", "reason_code": "purchase_rate_zero"}
    # ERPNext uses stock-UOM row qty; _stock_qty_for_item prefers stock_qty.
    qty = _stock_qty_for_item(item)
    if not qty:
        return {"resolution_status": "Unresolved", "reason_code": "missing_stock_qty"}
    return {"resolution_status": "Resolved", "amount_company": flt(qty * flt(rate), 6), "reason_code": None, "inputs": {"rate": flt(rate), "qty": flt(qty), "to_date": str(to_date)}}


COST_RESOLVER_CONTRACT_VERSION = "cost-resolver-v1"


def _cost_result(status, amount=None, source="ERPNext-compatible resolver", reason=None, inputs=None, currency=None):
    return {
        "resolution_status": status,
        "amount_company": (flt(amount, 6) if amount is not None else None),
        "source": source,
        "reason_code": reason,
        "inputs": inputs or {},
        "currency": currency,
        "resolver_version": COST_RESOLVER_CONTRACT_VERSION,
    }


def resolve_posted_cost_result(item_obj, company, company_currency, doc=None, _skip_bundle_expansion=False):
    """Structured ERPNext-compatible COGS resolver for a Sales/POS Invoice Item row.

    Status: Resolved | Unresolved | Error. Amount is company-currency COGS.
    Fail closed on ambiguity/missing cost. Private ERPNext APIs are wrapped.
    """
    item = item_obj
    item_code = getattr(item, "item_code", None)
    if not item_code:
        return _cost_result("Unresolved", source="validation", reason="missing_item_code", currency=company_currency)
    if not company:
        return _cost_result("Unresolved", source="validation", reason="missing_company", currency=company_currency, inputs={"item_code": item_code})

    # ERPNext Gross Profit parity: debit notes (including rate-adjustment debit notes with no
    # stock movement) use buying_amount 0. Do not guess COGS for debit notes.
    if doc is not None and cint(getattr(doc, "is_debit_note", 0)):
        return _cost_result(
            "Resolved",
            amount=0.0,
            source="debit_note",
            reason="debit_note_buying_amount_zero",
            currency=company_currency,
            inputs={"item_code": item_code, "voucher_no": getattr(item, "parent", None) or getattr(item, "_parent", None)},
        )

    # Drop-ship: try ERPNext PI/PO buying-rate parity first; fail closed if unresolved.
    # (Stricter than ERPNext which may fall through to valuation; commission cost must not guess.
    #  Product policy: keep fail-closed for unresolved drop-ship cost. Real bench cases required:
    #  PI partial, PO-only not invoiced, missing so_detail, zero-stock-qty edge.)
    if cint(getattr(item, "delivered_by_supplier", 0)):
        so_detail = getattr(item, "so_detail", None)
        rate = None
        source = "dropship"
        reason = "dropship_cost_unresolved_fail_closed"
        if so_detail:
            try:
                from frappe.query_builder.functions import NullIf, Sum

                poi = frappe.qb.DocType("Purchase Order Item")
                pii = frappe.qb.DocType("Purchase Invoice Item")
                rows = (
                    frappe.qb.from_(poi)
                    .left_join(pii)
                    .on((pii.po_detail == poi.name) & (pii.docstatus == 1))
                    .select(
                        (Sum(pii.qty * pii.base_net_rate) / NullIf(Sum(pii.stock_qty), 0)).as_("buying_rate"),
                        Sum(pii.stock_qty).as_("stock_qty"),
                    )
                    .where((poi.sales_order_item == so_detail) & (poi.docstatus == 1))
                ).run(as_dict=True)
                row0 = (rows or [{}])[0] if rows else {}
                if row0.get("buying_rate") is not None:
                    rate = flt(row0.get("buying_rate"))
                    source = "dropship_pi"
                else:
                    # PO fallback when supplier not invoiced yet (ERPNext parity)
                    po_rows = (
                        frappe.qb.from_(poi)
                        .select(
                            (Sum(poi.base_net_amount) / NullIf(Sum(poi.stock_qty), 0)).as_("buying_rate"),
                            Sum(poi.stock_qty).as_("stock_qty"),
                        )
                        .where((poi.sales_order_item == so_detail) & (poi.docstatus == 1))
                    ).run(as_dict=True)
                    po0 = (po_rows or [{}])[0] if po_rows else {}
                    if po0.get("buying_rate") is not None:
                        rate = flt(po0.get("buying_rate"))
                        source = "dropship_po"
                    elif flt((po0 or {}).get("stock_qty")) == 0 and (po_rows or row0.get("stock_qty") is not None):
                        # Explicit fail-closed policy: zero/ambiguous qty means we cannot trust rate.
                        reason = "dropship_zero_stock_qty_fail_closed"
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost dropship")
                return _cost_result("Error", source="dropship", reason="dropship_lookup_error", currency=company_currency, inputs={"item_code": item_code, "so_detail": so_detail})
        else:
            reason = "dropship_missing_so_detail_fail_closed"
        if rate is not None:
            qty = _stock_qty_for_item(item)
            return _cost_result(
                "Resolved",
                amount=flt(qty) * flt(rate),
                source=source,
                reason=None,
                currency=company_currency,
                inputs={"item_code": item_code, "so_detail": so_detail, "buying_rate": rate, "row_qty": qty},
            )
        if DROP_SHIP_FAIL_CLOSED_ON_UNRESOLVED:
            return _cost_result(
                "Unresolved",
                source=source,
                reason=reason,
                currency=company_currency,
                inputs={"item_code": item_code, "so_detail": so_detail, "row_qty": _stock_qty_for_item(item)},
            )
        # Policy override: allow downstream stock/valuation resolution when explicitly configured.

    try:
        is_stock = frappe.get_cached_value("Item", item_code, "is_stock_item")
    except Exception:
        frappe.log_error(frappe.get_traceback(), "resolve_posted_cost is_stock_item")
        return _cost_result("Error", source="item_lookup", reason="item_lookup_error", currency=company_currency, inputs={"item_code": item_code})
    # get_cached_value returns None when item does not exist; fail closed (do not
    # misroute missing items into non-stock purchase-rate path).
    if is_stock is None:
        item_exists = None
        try:
            item_exists = frappe.db.exists("Item", item_code)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "resolve_posted_cost item_exists")
            return _cost_result("Error", source="item_lookup", reason="item_exists_lookup_error", currency=company_currency, inputs={"item_code": item_code})
        if not item_exists:
            return _cost_result("Unresolved", source="item_lookup", reason="item_not_found", currency=company_currency, inputs={"item_code": item_code})
        # Item exists but cache returned None - fetch actual value; fail closed on ambiguity.
        try:
            is_stock = frappe.db.get_value("Item", item_code, "is_stock_item")
        except Exception:
            frappe.log_error(frappe.get_traceback(), "resolve_posted_cost is_stock_item_value")
            return _cost_result("Error", source="item_lookup", reason="item_stock_flag_lookup_error", currency=company_currency, inputs={"item_code": item_code})
        if is_stock is None:
            return _cost_result("Unresolved", source="item_lookup", reason="item_stock_flag_missing", currency=company_currency, inputs={"item_code": item_code})

    voucher_no = getattr(item, "_parent", None) or getattr(item, "parent", None)
    item_row_name = getattr(item, "name", None)

    # Product bundle rows: attempt packed-item component cost resolution (ERPNext parity).
    # Fail closed when components cannot be fully resolved.
    bundle_components = []
    is_bundle_row = False
    if not _skip_bundle_expansion:
        if doc is not None and item_row_name:
            for pi in (getattr(doc, "packed_items", None) or []):
                pdn = getattr(pi, "parent_detail_docname", None)
                if pdn is None and isinstance(pi, dict):
                    pdn = pi.get("parent_detail_docname")
                if pdn == item_row_name:
                    bundle_components.append(pi)
        is_bundle_row = bool(bundle_components) or bool(getattr(item, "product_bundle", None)) or cint(getattr(item, "is_product_bundle", 0)) == 1
        # ERPNext parity: packed items are stored in Packed Item table (docstatus=1). If not present on doc,
        # do a scoped lookup by parent row identity (fail closed on error).
        if is_bundle_row and not bundle_components and doc is not None and item_row_name:
            try:
                parenttype = getattr(doc, "doctype", None) or getattr(item, "source_doctype", None)
                if parenttype and voucher_no:
                    bundle_components = frappe.get_all(
                        "Packed Item",
                        filters={
                            "parenttype": parenttype,
                            "parent": voucher_no,
                            "parent_detail_docname": item_row_name,
                            "docstatus": 1,
                        },
                        fields=["name", "item_code", "warehouse", "qty", "rate", "parent_detail_docname", "serial_and_batch_bundle", "serial_no", "batch_no"],
                    ) or []
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost bundle_packed_items_lookup")
                return _cost_result("Error", source="bundle", reason="bundle_packed_items_lookup_error", currency=company_currency)
    if not _skip_bundle_expansion and is_bundle_row:
        # DN-delivered bundle parity: if SI row has no packed_items but was delivered by DN,
        # resolve packed items from the Delivery Note's packed_items for the bundle item.
        bundle_deliveries = []  # list of dict(delivery_note, dn_detail, delivered_qty, packed_items)
        discovery_mode = None  # direct_dn_detail | si_detail | so_detail
        if not bundle_components:
            dn_detail_for_bundle = getattr(item, "dn_detail", None)
            dn_name_for_bundle = getattr(item, "delivery_note", None)
            if dn_detail_for_bundle and not dn_name_for_bundle:
                try:
                    dn_name_for_bundle = frappe.db.get_value("Delivery Note Item", dn_detail_for_bundle, "parent")
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "resolve_posted_cost bundle_dn_lookup")
                    return _cost_result("Error", source="bundle", reason="bundle_dn_lookup_error", currency=company_currency)
            dn_delivery_rows = []
            if dn_name_for_bundle and dn_detail_for_bundle:
                dn_delivery_rows = [{"name": dn_detail_for_bundle, "parent": dn_name_for_bundle, "stock_qty": None}]
                discovery_mode = "direct_dn_detail"
            else:
                # DN-delivery discovery parity (ERPNext Gross Profit load_bundle_deliveries):
                # SI-linked DN rows only: si_detail + against_sales_invoice => billed share 1 per delivery.
                # (SO-linked-only rows without si_detail are intentionally NOT expanded.)
                try:
                    if voucher_no and item_row_name:
                        dn_filters = {
                            "docstatus": 1,
                            "against_sales_invoice": voucher_no,
                            "si_detail": item_row_name,
                        }
                        if item_code:
                            dn_filters["item_code"] = item_code
                        dn_delivery_rows = frappe.get_all(
                            "Delivery Note Item",
                            filters=dn_filters,
                            fields=["name", "parent", "stock_qty", "qty", "so_detail", "against_sales_order", "item_code", "against_sales_invoice"],
                            order_by="creation asc, idx asc",
                        ) or []
                        if dn_delivery_rows:
                            discovery_mode = "si_detail"
                    # ERPNext Gross Profit does NOT expand bundle packed components via SO-linked-only
                    # DN rows (load_bundle_deliveries maps by si_detail + against_sales_invoice only).
                    # Do not guess component expansion here; fail closed when no si_detail/direct-DN mapping.
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "resolve_posted_cost bundle_dn_discovery")
                    return _cost_result("Error", source="bundle", reason="bundle_dn_discovery_error", currency=company_currency)

            for dn_row in (dn_delivery_rows or []):
                dn_name = dn_row.get("parent") if isinstance(dn_row, dict) else getattr(dn_row, "parent", None)
                dn_detail = dn_row.get("name") if isinstance(dn_row, dict) else getattr(dn_row, "name", None)
                if not dn_name or not dn_detail:
                    continue
                try:
                    dn_packed = frappe.get_all(
                        "Packed Item",
                        filters={
                            "parenttype": "Delivery Note",
                            "parent": dn_name,
                            "parent_item": item_code,
                            "docstatus": 1,
                        },
                        fields=[
                            "name",
                            "item_code",
                            "warehouse",
                            "qty",
                            "rate",
                            "parent_detail_docname",
                            "serial_and_batch_bundle",
                            "serial_no",
                            "batch_no",
                        ],
                    )
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "resolve_posted_cost bundle_dn_packed_items")
                    return _cost_result("Error", source="bundle", reason="bundle_dn_packed_items_error", currency=company_currency)
                matched = []
                for pi in (dn_packed or []):
                    if (pi.get("parent_detail_docname") or None) == dn_detail:
                        pi = dict(pi)
                        pi["qty"] = flt(pi.get("qty"))
                        matched.append(pi)
                if matched:
                    delivered_qty = dn_row.get("stock_qty") if isinstance(dn_row, dict) else getattr(dn_row, "stock_qty", None)
                    if delivered_qty is None:
                        try:
                            delivered_qty = frappe.db.get_value("Delivery Note Item", dn_detail, "stock_qty")
                        except Exception:
                            frappe.log_error(frappe.get_traceback(), "resolve_posted_cost bundle_billed_share")
                            return _cost_result("Error", source="bundle", reason="bundle_billed_share_lookup_error", currency=company_currency)
                    bundle_deliveries.append({
                        "delivery_note": dn_name,
                        "dn_detail": dn_detail,
                        "delivered_qty": flt(delivered_qty),
                        "packed_items": matched,
                    })
            # Fallback: if discovery found nothing but we had a direct dn pair with no packed items matched,
            # keep fail-closed below.
        if not bundle_components and not bundle_deliveries:
            return _cost_result(
                "Unresolved",
                source="bundle",
                reason="bundle_components_not_found_fail_closed",
                currency=company_currency,
                inputs={"item_code": item_code, "voucher_no": voucher_no, "item_row_name": item_row_name},
            )
        # Resolve bundle component costs with ERPNext Gross Profit parity.
        # Paths:
        # - direct SI bundle (update_stock): use original SI item row identity for SLE; share 1.
        # - direct dn_detail link: use DN item row for SLE; billed_share = SI row stock qty / DN stock qty.
        # - si_detail-discovered DN deliveries: billed_share 1 per delivery; sum delivery component costs.
        # - so_detail-discovered DN deliveries: billed_share 1 per delivery; amount = SI row stock qty *
        #   (total component cost across deliveries / total delivered stock qty).
        bundle_row_qty = _stock_qty_for_item(item)

        def _resolve_bundle_components(packed_items, *, billed_share, dn_detail, delivery_note):
            total_cost = 0.0
            count = 0
            for comp in (packed_items or []):
                comp_item_code = getattr(comp, "item_code", None) if not isinstance(comp, dict) else comp.get("item_code")
                comp_wh = (getattr(comp, "warehouse", None) if not isinstance(comp, dict) else comp.get("warehouse")) or getattr(item, "warehouse", None) or getattr(item, "delivered_warehouse", None)
                comp_qty_raw = comp.get("qty") if isinstance(comp, dict) else getattr(comp, "qty", 0)
                comp_qty = flt(comp_qty_raw) * flt(billed_share)
                comp_name = getattr(comp, "name", None) if not isinstance(comp, dict) else comp.get("name")
                if not comp_name:
                    return None, _cost_result(
                        "Unresolved",
                        source="bundle",
                        reason="bundle_component_missing_identity",
                        currency=company_currency,
                        inputs={"item_code": item_code, "component_item_code": comp_item_code},
                    )
                if not comp_item_code or not comp_qty:
                    return None, _cost_result(
                        "Unresolved",
                        source="bundle",
                        reason="bundle_component_missing_inputs",
                        currency=company_currency,
                        inputs={"item_code": item_code, "component_item_code": comp_item_code, "component_qty": comp_qty},
                    )
                # SLE identity parity:
                # - Direct SI update_stock bundle components use the packed item row identity.
                # - DN-delivered components use the DN item row (dn_detail) for SLE lookup.
                voucher_detail_identity = comp_name
                comp_obj = frappe._dict({
                    "item_code": comp_item_code,
                    "warehouse": comp_wh,
                    "delivered_warehouse": None,
                    "qty": comp_qty,
                    "stock_qty": comp_qty,
                    "conversion_factor": 1,
                    "name": voucher_detail_identity,
                    "packed_item_name": comp_name,
                    "_parent": voucher_no,
                    "parent": voucher_no,
                    "dn_detail": dn_detail,
                    "delivery_note": delivery_note,
                    "so_detail": getattr(item, "so_detail", None),
                    "sales_order": getattr(item, "sales_order", None),
                    "posting_date": getattr(item, "posting_date", None),
                    "posting_time": getattr(item, "posting_time", None),
                    "source_doctype": getattr(item, "source_doctype", None) or (getattr(doc, "doctype", None) if doc is not None else None),
                    "update_stock": getattr(item, "update_stock", None) if getattr(item, "update_stock", None) is not None else (getattr(doc, "update_stock", None) if doc is not None else None),
                    "serial_and_batch_bundle": getattr(comp, "serial_and_batch_bundle", None) if not isinstance(comp, dict) else comp.get("serial_and_batch_bundle"),
                    "serial_no": getattr(comp, "serial_no", None) if not isinstance(comp, dict) else comp.get("serial_no"),
                    "batch_no": getattr(comp, "batch_no", None) if not isinstance(comp, dict) else comp.get("batch_no"),
                })
                comp_res = resolve_posted_cost_result(comp_obj, company, company_currency, doc=doc, _skip_bundle_expansion=True)
                if not isinstance(comp_res, dict) or comp_res.get("resolution_status") != "Resolved" or comp_res.get("amount_company") is None:
                    return None, _cost_result(
                        "Unresolved",
                        source="bundle",
                        reason="bundle_component_unresolved_fail_closed",
                        currency=company_currency,
                        inputs={"item_code": item_code, "component_item_code": comp_item_code, "component_reason": (comp_res or {}).get("reason_code") if isinstance(comp_res, dict) else "invalid_result", "dn_detail": dn_detail, "delivery_note": delivery_note},
                    )
                total_cost += flt(comp_res.get("amount_company"), 6)
                count += 1
            return {"total_cost": flt(total_cost, 6), "component_count": count}, None

        if bundle_components:
            # SI packed_items (update_stock) or direct DN-detail matched packed items.
            billed_share = 1.0
            dn_detail_for_bundle = getattr(item, "dn_detail", None)
            delivery_note_for_bundle = getattr(item, "delivery_note", None)
            if dn_detail_for_bundle:
                try:
                    delivered_qty = flt(frappe.db.get_value("Delivery Note Item", dn_detail_for_bundle, "stock_qty"))
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "resolve_posted_cost bundle_billed_share")
                    return _cost_result("Error", source="bundle", reason="bundle_billed_share_lookup_error", currency=company_currency)
                billed_share = (flt(bundle_row_qty) / delivered_qty) if delivered_qty else 1.0
            resolved, err = _resolve_bundle_components(
                bundle_components,
                billed_share=billed_share,
                dn_detail=dn_detail_for_bundle,
                delivery_note=delivery_note_for_bundle,
            )
            if err:
                return err
            return _cost_result(
                "Resolved",
                amount=flt(resolved["total_cost"], 6),
                source="bundle",
                reason=None,
                currency=company_currency,
                inputs={"item_code": item_code, "component_count": resolved["component_count"], "delivery_count": 1, "billed_share": billed_share},
            )

        # si_detail discovery or direct_dn_detail fallback (ERPNext-supported mappings only).
        # si_detail-linked deliveries: billed share 1 per matching delivery (sum across deliveries).
        # direct_dn_detail: billed share = SI row stock qty / DN delivered stock qty.
        total = 0.0
        total_components = 0
        billed_shares = []
        for delivery in bundle_deliveries:
            delivered_qty = flt(delivery.get("delivered_qty"))
            if discovery_mode == "direct_dn_detail":
                if not delivered_qty:
                    return _cost_result("Unresolved", source="bundle", reason="bundle_delivery_qty_missing", currency=company_currency, inputs={"item_code": item_code, "dn_detail": delivery.get("dn_detail")})
                billed_share = (flt(bundle_row_qty) / delivered_qty) if delivered_qty else 1.0
            else:
                # si_detail-linked DN discovery: share is 1 per matching delivery.
                billed_share = 1.0
            billed_shares.append(billed_share)
            resolved, err = _resolve_bundle_components(
                delivery.get("packed_items") or [],
                billed_share=billed_share,
                dn_detail=delivery.get("dn_detail"),
                delivery_note=delivery.get("delivery_note"),
            )
            if err:
                return err
            total += flt(resolved["total_cost"], 6)
            total_components += cint(resolved["component_count"])
        return _cost_result(
            "Resolved",
            amount=flt(total, 6),
            source="bundle",
            reason=None,
            currency=company_currency,
            inputs={"item_code": item_code, "component_count": total_components, "delivery_count": len(bundle_deliveries), "billed_shares": billed_shares, "discovery_mode": discovery_mode},
        )
    if not voucher_no or not item_row_name:
        return _cost_result("Unresolved", source="validation", reason="missing_voucher_or_row", currency=company_currency)

    source_doctype = getattr(item, "source_doctype", None)
    if source_doctype not in ("Sales Invoice", "POS Invoice"):
        source_doctype = None
        try:
            if frappe.db.exists("Sales Invoice", voucher_no):
                source_doctype = "Sales Invoice"
        except Exception:
            frappe.log_error(frappe.get_traceback(), "resolve_posted_cost source_doctype_lookup")
            return _cost_result("Error", source="source_lookup", reason="source_doctype_lookup_error", currency=company_currency)
        if not source_doctype:
            try:
                if frappe.db.exists("POS Invoice", voucher_no):
                    source_doctype = "POS Invoice"
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost source_doctype_lookup")
                return _cost_result("Error", source="source_lookup", reason="source_doctype_lookup_error", currency=company_currency)

    if not is_stock:
        try:
            ns = _resolve_non_stock_cost(
                item,
                item_code,
                company,
                company_currency,
                voucher_no,
                doc=doc,
                source_doctype=getattr(item, "source_doctype", None) or (getattr(doc, "doctype", None) if doc is not None else None),
            )
        except Exception:
            frappe.log_error(frappe.get_traceback(), "resolve_posted_cost non_stock")
            return _cost_result("Error", source="purchase_rate", reason="non_stock_cost_error", currency=company_currency)
        if not isinstance(ns, dict) or ns.get("resolution_status") != "Resolved":
            reason = (ns or {}).get("reason_code") if isinstance(ns, dict) else "non_stock_cost_not_found"
            return _cost_result("Unresolved", source="purchase_rate", reason=reason, currency=company_currency, inputs={"item_code": item_code, "voucher_no": voucher_no})
        inputs = ns.get("inputs") if isinstance(ns.get("inputs"), dict) else {}
        inputs.update({"item_code": item_code, "voucher_no": voucher_no})
        return _cost_result("Resolved", amount=ns.get("amount_company"), source="purchase_rate", reason=None, currency=company_currency, inputs=inputs)

    row_qty = _stock_qty_for_item(item)

    if source_doctype == "Sales Invoice":
        dn_detail = getattr(item, "dn_detail", None)
        item_delivery_note = getattr(item, "delivery_note", None)
        if (not dn_detail or not item_delivery_note) and item_row_name:
            try:
                row_info = frappe.db.get_value("Sales Invoice Item", item_row_name, ["dn_detail", "delivery_note"], as_dict=True)
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost si_row_lookup")
                return _cost_result("Error", source="dn_lookup", reason="si_row_lookup_error", currency=company_currency)
            if row_info:
                dn_detail = dn_detail or row_info.get("dn_detail")
                item_delivery_note = item_delivery_note or row_info.get("delivery_note")

        if dn_detail and not getattr(item, "delivered_warehouse", None):
            try:
                _dn_wh = frappe.db.get_value("Delivery Note Item", dn_detail, "warehouse")
                if _dn_wh:
                    try:
                        item.delivered_warehouse = _dn_wh
                    except Exception:
                        pass
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost dn_warehouse_lookup")
                return _cost_result("Error", source="dn_lookup", reason="dn_warehouse_lookup_error", currency=company_currency)

        dn_name = item_delivery_note
        if dn_detail and not dn_name:
            try:
                dn_name = frappe.db.get_value("Delivery Note Item", dn_detail, "parent")
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost dn_name_lookup")
                return _cost_result("Error", source="dn_lookup", reason="dn_name_lookup_error", currency=company_currency)

        sle_found_but_unvalued = False
        if dn_detail and dn_name:
            warehouse = getattr(item, "delivered_warehouse", None) or getattr(item, "warehouse", None)
            sle_res = _resolve_outgoing_sle_cost(
                item_code=item_code,
                warehouse=warehouse,
                company=company,
                voucher_type="Delivery Note",
                voucher_no=dn_name,
                voucher_detail_no=dn_detail,
                row_qty=row_qty,
                row=item,
                source_doctype="Delivery Note",
                # SLE is on DN, but valuation fallback must use original SI context (ERPNext parity).
                valuation_voucher_type="Sales Invoice",
                valuation_voucher_no=voucher_no,
            )
            sle_res["source"] = "dn_sle" if sle_res.get("source") == "sle" else sle_res.get("source")
            if sle_res.get("resolution_status") == "Resolved":
                sle_res["currency"] = company_currency
                return sle_res
            # ERPNext parity: DN aggregate fallback is used when SLE row is not found
            # (no SLE path result), not when an SLE row was found but could not be valued.
            sle_found_but_unvalued = (
                sle_res.get("resolution_status") == "Unresolved"
                and sle_res.get("reason_code") in ("sle_zero_qty", "previous_stock_value_falsy_no_valuation")
            )
            if not sle_found_but_unvalued:
                # DN aggregate fallback (SI-linked) when mapping exists but no SLE resolved.
                # ERPNext parity: aggregate DN Items by si_detail (SI item row) across DNs.
                try:
                    from frappe.query_builder.functions import NullIf, Sum

                    dni = frappe.qb.DocType("Delivery Note Item")
                    conditions = (
                        (dni.docstatus == 1)
                        & (dni.si_detail == item_row_name)
                        & (dni.si_detail.isnotnull())
                        & (dni.si_detail != "")
                    )
                    # Tighten row identity when voucher is known (ERPNext delivery_notes map is SI-scoped).
                    if voucher_no:
                        conditions = conditions & (dni.against_sales_invoice == voucher_no)
                    dn_rows = (
                        frappe.qb.from_(dni)
                        .select(
                            (Sum(dni.stock_qty * dni.incoming_rate) / NullIf(Sum(dni.stock_qty), 0)).as_("incoming_rate"),
                            Sum(dni.stock_qty).as_("total_qty"),
                        )
                        .where(conditions)
                        .groupby(dni.si_detail)
                    ).run(as_dict=True)
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "resolve_posted_cost dn_aggregate_lookup")
                    return _cost_result("Error", source="dn_si_aggregate", reason="dn_aggregate_lookup_error", currency=company_currency)
                dn_agg = (dn_rows or [None])[0] or {}
                incoming_rate = flt(dn_agg.get("incoming_rate")) if dn_agg.get("incoming_rate") is not None else None
                dn_qty = flt(dn_agg.get("total_qty")) if dn_agg.get("total_qty") is not None else None
                if incoming_rate is not None and dn_qty:
                    return _cost_result(
                        "Resolved",
                        amount=flt(row_qty) * incoming_rate,
                        source="dn_si_aggregate",
                        reason=None,
                        currency=company_currency,
                        inputs={"si_detail": item_row_name, "dn_detail": dn_detail, "dn": dn_name, "incoming_rate": incoming_rate, "total_qty": dn_qty, "row_qty": row_qty},
                    )
            # ambiguous/unavailable DN aggregate or SLE-found-but-unvalued => continue to valuation fallback (documented)

        if not (dn_detail or dn_name):
            # ERPNext parity: for SI rows with no DN link, try SI SLE only when
            # update_stock is set (SI itself posts stock). Otherwise prefer
            # si_detail-based DN aggregate, then SO/DN aggregate, then valuation.
            update_stock = cint(getattr(item, "update_stock", 0))
            if not update_stock and doc is not None:
                try:
                    update_stock = cint(getattr(doc, "update_stock", 0))
                except Exception:
                    update_stock = 0

            if update_stock:
                warehouse = getattr(item, "warehouse", None) or getattr(item, "delivered_warehouse", None)
                if not warehouse and item_row_name:
                    try:
                        warehouse = frappe.db.get_value("Sales Invoice Item", item_row_name, "warehouse")
                    except Exception:
                        frappe.log_error(frappe.get_traceback(), "resolve_posted_cost si_warehouse_lookup")
                        return _cost_result("Error", source="si_lookup", reason="si_warehouse_lookup_error", currency=company_currency)
                if not warehouse and voucher_no and item_row_name:
                    try:
                        warehouse = frappe.db.get_value(
                            "Stock Ledger Entry",
                            {"company": company, "item_code": item_code, "voucher_type": "Sales Invoice", "voucher_no": voucher_no, "voucher_detail_no": item_row_name, "is_cancelled": 0},
                            "warehouse",
                        )
                    except Exception:
                        frappe.log_error(frappe.get_traceback(), "resolve_posted_cost si_sle_warehouse_lookup")
                        return _cost_result("Error", source="si_lookup", reason="si_sle_warehouse_lookup_error", currency=company_currency)
                sle_res = _resolve_outgoing_sle_cost(
                    item_code=item_code,
                    warehouse=warehouse,
                    company=company,
                    voucher_type="Sales Invoice",
                    voucher_no=voucher_no,
                    voucher_detail_no=item_row_name,
                    row_qty=row_qty,
                    row=item,
                    source_doctype="Sales Invoice",
                )
                if sle_res.get("source") == "sle":
                    sle_res["source"] = "invoice_sle"
                if sle_res.get("resolution_status") == "Resolved":
                    sle_res["currency"] = company_currency
                    return sle_res
                sle_found_but_unvalued = (
                    sle_res.get("resolution_status") == "Unresolved"
                    and sle_res.get("reason_code") in ("sle_zero_qty", "previous_stock_value_falsy_no_valuation")
                )
            else:
                sle_found_but_unvalued = False

            # DN aggregate fallback by si_detail (ERPNext delivery_notes map parity)
            # when no direct dn_detail link is present on the SI row.
            if not sle_found_but_unvalued:
                try:
                    from frappe.query_builder.functions import NullIf, Sum

                    dni = frappe.qb.DocType("Delivery Note Item")
                    conditions = (
                        (dni.docstatus == 1)
                        & (dni.si_detail == item_row_name)
                        & (dni.si_detail.isnotnull())
                        & (dni.si_detail != "")
                    )
                    # Tighten row identity when voucher is known (ERPNext delivery_notes map is SI-scoped).
                    if voucher_no:
                        conditions = conditions & (dni.against_sales_invoice == voucher_no)
                    dn_rows = (
                        frappe.qb.from_(dni)
                        .select(
                            (Sum(dni.stock_qty * dni.incoming_rate) / NullIf(Sum(dni.stock_qty), 0)).as_("incoming_rate"),
                            Sum(dni.stock_qty).as_("total_qty"),
                        )
                        .where(conditions)
                        .groupby(dni.si_detail)
                    ).run(as_dict=True)
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "resolve_posted_cost dn_si_aggregate_lookup")
                    return _cost_result("Error", source="dn_si_aggregate", reason="dn_aggregate_lookup_error", currency=company_currency)
                dn_agg = (dn_rows or [None])[0] or {}
                incoming_rate = flt(dn_agg.get("incoming_rate")) if dn_agg.get("incoming_rate") is not None else None
                dn_qty = flt(dn_agg.get("total_qty")) if dn_agg.get("total_qty") is not None else None
                if incoming_rate is not None and dn_qty:
                    return _cost_result(
                        "Resolved",
                        amount=flt(row_qty) * incoming_rate,
                        source="dn_si_aggregate",
                        reason=None,
                        currency=company_currency,
                        inputs={"si_detail": item_row_name, "incoming_rate": incoming_rate, "total_qty": dn_qty, "row_qty": row_qty},
                    )

        # ERPNext parity: when an SLE row was found but could not be valued (falsy previous
        # stock value / zero qty), do not use SO-DN aggregate; fall back to valuation/average
        # buying rate like calculate_buying_amount_from_sle.
        if sle_found_but_unvalued:
            try:
                amount = _historical_valuation_cost(item, company, company_currency, voucher_no, "Sales Invoice")
            except Exception:
                return _cost_result("Error", source="valuation", reason="historical_valuation_error", currency=company_currency)
            if amount is None:
                return _cost_result("Unresolved", source="valuation", reason="valuation_not_found", currency=company_currency)
            return _cost_result("Resolved", amount=amount, source="valuation", reason=None, currency=company_currency)

        # SO-linked DN aggregate fallback (ERPNext get_buying_amount_from_so_dn).
        so_detail = getattr(item, "so_detail", None)
        sales_order = getattr(item, "sales_order", None)
        if sales_order and so_detail:
            try:
                from frappe.query_builder.functions import NullIf, Sum

                delivery_note_item = frappe.qb.DocType("Delivery Note Item")
                query = (
                    frappe.qb.from_(delivery_note_item)
                    .select(
                        Sum(delivery_note_item.incoming_rate * delivery_note_item.stock_qty)
                        / NullIf(Sum(delivery_note_item.stock_qty), 0)
                    )
                    .where(
                        (delivery_note_item.docstatus == 1)
                        & (delivery_note_item.item_code == item_code)
                        & (delivery_note_item.against_sales_order == sales_order)
                        & (delivery_note_item.so_detail == so_detail)
                        & (delivery_note_item.parenttype == "Delivery Note")
                    )
                    .groupby(delivery_note_item.item_code)
                )
                res = query.run()
                incoming_amount = flt(res[0][0]) if res and res[0] and res[0][0] is not None else None
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost so_dn_aggregate")
                return _cost_result("Error", source="dn_so_aggregate", reason="so_dn_aggregate_error", currency=company_currency)
            # ERPNext parity: falsy/zero incoming_amount falls through to next fallback.
            if incoming_amount:
                return _cost_result(
                    "Resolved",
                    amount=flt(row_qty) * incoming_amount,
                    source="dn_so_aggregate",
                    reason=None,
                    currency=company_currency,
                    inputs={"sales_order": sales_order, "so_detail": so_detail, "incoming_amount": incoming_amount, "row_qty": row_qty},
                )

        try:
            amount = _historical_valuation_cost(item, company, company_currency, voucher_no, "Sales Invoice")
        except Exception:
            return _cost_result("Error", source="valuation", reason="historical_valuation_error", currency=company_currency)
        if amount is None:
            return _cost_result("Unresolved", source="valuation", reason="valuation_not_found", currency=company_currency)
        return _cost_result("Resolved", amount=amount, source="valuation", reason=None, currency=company_currency)

    if source_doctype == "POS Invoice":
        warehouse = getattr(item, "warehouse", None) or getattr(item, "delivered_warehouse", None)
        if not warehouse and item_row_name:
            try:
                warehouse = frappe.db.get_value("POS Invoice Item", item_row_name, "warehouse")
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost pos_warehouse_lookup")
                return _cost_result("Error", source="pos_lookup", reason="pos_warehouse_lookup_error", currency=company_currency)
        if not warehouse and voucher_no and item_row_name:
            try:
                warehouse = frappe.db.get_value(
                    "Stock Ledger Entry",
                    {"company": company, "item_code": item_code, "voucher_type": "POS Invoice", "voucher_no": voucher_no, "voucher_detail_no": item_row_name, "is_cancelled": 0},
                    "warehouse",
                )
            except Exception:
                frappe.log_error(frappe.get_traceback(), "resolve_posted_cost pos_sle_warehouse_lookup")
                return _cost_result("Error", source="pos_lookup", reason="pos_sle_warehouse_lookup_error", currency=company_currency)
        sle_res = _resolve_outgoing_sle_cost(
            item_code=item_code,
            warehouse=warehouse,
            company=company,
            voucher_type="POS Invoice",
            voucher_no=voucher_no,
            voucher_detail_no=item_row_name,
            row_qty=row_qty,
            row=item,
            source_doctype="POS Invoice",
        )
        if sle_res.get("source") == "sle":
            sle_res["source"] = "pos_invoice_sle"
        if sle_res.get("resolution_status") == "Resolved":
            sle_res["currency"] = company_currency
            return sle_res
        try:
            amount = _historical_valuation_cost(item, company, company_currency, voucher_no, "POS Invoice")
        except Exception:
            return _cost_result("Error", source="valuation", reason="historical_valuation_error", currency=company_currency)
        if amount is None:
            return _cost_result("Unresolved", source="valuation", reason="valuation_not_found", currency=company_currency)
        return _cost_result("Resolved", amount=amount, source="valuation", reason=None, currency=company_currency)

    try:
        amount = _historical_valuation_cost(item, company, company_currency, voucher_no, source_doctype or "Sales Invoice")
    except Exception:
        return _cost_result("Error", source="valuation", reason="historical_valuation_error", currency=company_currency)
    if amount is None:
        return _cost_result("Unresolved", source="valuation", reason="unsupported_source_no_valuation", currency=company_currency)
    return _cost_result("Resolved", amount=amount, source="valuation", reason=None, currency=company_currency)


def resolve_posted_cost(item_obj, company, company_currency, doc=None):
    """Public numeric wrapper for backward compatibility."""
    res = resolve_posted_cost_result(item_obj, company, company_currency, doc=doc)
    if not isinstance(res, dict):
        return None
    if res.get("resolution_status") == "Resolved" and res.get("amount_company") is not None:
        return flt(res.get("amount_company"), 6)
    if res.get("resolution_status") == "Error":
        raise RuntimeError(res.get("reason_code") or "posted_cost_error")
    return None


# _resolve_posted_cost is aliased to resolve_posted_cost at module bottom for backward compatibility.



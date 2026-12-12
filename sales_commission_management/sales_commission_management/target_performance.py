# Copyright (c) 2026, Manaa-Soft and contributors
# Commission Target Performance engine.
#
# Shared calculation used by the "Commission Target Performance" report and
# the "Commission Target Achievement" records. Computes per-target, per-period
# actual achievement from the attributed Commission Entry ledger, independently
# of the commission basis.

import hashlib
import json
import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, nowdate
from datetime import date, timedelta

_MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
_MONTH_NUM = {m: i + 1 for i, m in enumerate(_MONTH_NAMES)}


def _fiscal_year_bounds(fiscal_year, company=None):
    """Return (year_start_date, year_end_date) for an ERPNext Fiscal Year.

    Uses the Fiscal Year document's actual dates. Company is accepted for
    future scoping but the Fiscal Year master already carries the dates.
    """
    if not fiscal_year:
        return None, None
    try:
        fy = frappe.db.get_value(
            "Fiscal Year",
            fiscal_year,
            ["year_start_date", "year_end_date"],
            as_dict=True,
        )
    except Exception:
        fy = None
    if not fy:
        return None, None
    ys = getdate(fy.year_start_date) if fy.get("year_start_date") else None
    ye = getdate(fy.year_end_date) if fy.get("year_end_date") else None
    if not ys or not ye:
        return None, None
    return ys, ye


def _resolve_target_period_window(target, fallback_from, fallback_to):
    """Resolve the full annual/window period for a target.

    If the target has a fiscal year, use the Fiscal Year's actual dates.
    Otherwise fall back to the report/request window.
    """
    fy = target.get("fiscal_year")
    plan_company = target.get("_plan_company")
    ys, ye = _fiscal_year_bounds(fy, plan_company)
    if ys and ye:
        return ys, ye
    return getdate(fallback_from), getdate(fallback_to)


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
    pt = getattr(item, "posting_time", None)
    if pd:
        return pd, pt
    if voucher_no and source_doctype in ("Sales Invoice", "POS Invoice"):
        try:
            row = frappe.db.get_value(
                source_doctype, voucher_no, ["posting_date", "posting_time"], as_dict=True
            )
            if row:
                pd = row.get("posting_date") if isinstance(row, dict) else getattr(row, "posting_date", None)
                pt = row.get("posting_time") if isinstance(row, dict) else getattr(row, "posting_time", None)
                if pd:
                    return pd, pt
        except Exception:
            pass
    return None, None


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


def _cost_result(status, amount=None, source="ERPNext-compatible resolver", reason=None, inputs=None, currency=None):
    return {
        "resolution_status": status,
        "amount_company": (flt(amount, 6) if amount is not None else None),
        "source": source,
        "reason_code": reason,
        "inputs": inputs or {},
        "currency": currency,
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


def get_monthly_distribution_pct(md_name, month_number):
    """Return percentage allocation for a given month (1-12) from a
    Monthly Distribution record. Falls back to even 100/12 when missing."""
    if not md_name:
        return 100.0 / 12.0
    try:
        doc = frappe.get_doc("Monthly Distribution", md_name)
    except Exception:
        return 100.0 / 12.0
    pcts = getattr(doc, "percentages", None) or []
    for p in pcts:
        mname = p.get("month") if isinstance(p, dict) else getattr(p, "month", None)
        if mname and _MONTH_NUM.get(mname) == month_number:
            val = p.get("percentage_allocation") if isinstance(p, dict) else getattr(p, "percentage_allocation", None)
            return flt(val or 0)
    return 0.0


def _distribution_pct_for_period(md_name, from_date, to_date, fiscal_year=None, company=None):
    """Return the percentage of the annual target that applies to a period.

    The target value is treated as the annual objective. When a Monthly
    Distribution is provided, its percentages apply. Otherwise the annual
    target is distributed evenly across 12 months (100/12 per calendar month
    covered by the period). The selected reporting window must not inflate a
    sub-period to the full annual target.
    """
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    if to_date < from_date:
        return 0.0

    # If fiscal year is provided, clamp period to FY and compute by FY months.
    fy_start, fy_end = _fiscal_year_bounds(fiscal_year, company)
    if fy_start and fy_end:
        from_date = max(from_date, fy_start)
        to_date = min(to_date, fy_end)
        if to_date < from_date:
            return 0.0

    months = _months_in_range(from_date, to_date)
    if not months:
        return 0.0

    if not md_name:
        return (100.0 / 12.0) * len(months)

    total = 0.0
    for m in months:
        total += get_monthly_distribution_pct(md_name, m)
    return total


def _months_in_range(from_date, to_date):
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    months = set()
    cur = date(from_date.year, from_date.month, 1)
    while cur <= to_date:
        months.add(cur.month)
        # advance one month
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return sorted(months)


def _period_buckets(period_type, from_date, to_date):
    """Return list of (label, from_date, to_date) buckets."""
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    buckets = []
    pt = (period_type or "Monthly").strip()
    if pt == "Per Invoice":
        # Per-invoice targets are evaluated per source invoice, not by calendar bucketing.
        # For range reporting, treat the selected range as a single explicit bucket.
        buckets.append(("Per Invoice {} to {}".format(from_date, to_date), from_date, to_date))
        return buckets
    if pt == "Yearly":
        y = from_date.year
        while y <= to_date.year:
            qstart = date(y, 1, 1)
            qend = date(y, 12, 31)
            s = max(qstart, from_date)
            e = min(qend, to_date)
            if s <= e:
                buckets.append(("{}".format(y), s, e))
            y += 1
        return buckets
    if pt == "Quarterly":
        # iterate quarters
        cur = date(from_date.year, ((from_date.month - 1) // 3) * 3 + 1, 1)
        while cur <= to_date:
            q = (cur.month - 1) // 3 + 1
            qstart = date(cur.year, (q - 1) * 3 + 1, 1)
            if q == 4:
                qend = date(cur.year, 12, 31)
            else:
                qend = date(cur.year, q * 3 + 1, 1) - timedelta(days=1)
            # clamp
            s = max(qstart, from_date)
            e = min(qend, to_date)
            if s <= e:
                buckets.append(("Q{} {}".format(q, cur.year), s, e))
            # advance quarter
            if q == 4:
                cur = date(cur.year + 1, 1, 1)
            else:
                cur = date(cur.year, q * 3 + 1, 1)
        return buckets
    if pt != "Monthly":
        # Do not silently remap unknown period types to Monthly.
        buckets.append(("{} {} to {}".format(pt, from_date, to_date), from_date, to_date))
        return buckets
    # Monthly default
    cur = date(from_date.year, from_date.month, 1)
    while cur <= to_date:
        ms = cur
        if cur.month == 12:
            me = date(cur.year, 12, 31)
        else:
            me = date(cur.year, cur.month + 1, 1) - timedelta(days=1)
        s = max(ms, from_date)
        e = min(me, to_date)
        if s <= e:
            buckets.append(("{} {}".format(_MONTH_NAMES[cur.month - 1], cur.year), s, e))
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return buckets


def _fetch_entries(filters, from_date=None, to_date=None, ignore_date=False):
    f = {"docstatus": 1}
    if not ignore_date and from_date and to_date:
        f["posting_date"] = ["between", [from_date, to_date]]
    if filters.get("company"):
        f["company"] = filters["company"]
    if filters.get("commission_plan"):
        f["plan"] = filters["commission_plan"]
    if filters.get("beneficiary_type"):
        f["beneficiary_type"] = filters["beneficiary_type"]
    if filters.get("sales_person"):
        f["sales_person"] = filters["sales_person"]
    if filters.get("sales_partner"):
        f["sales_partner"] = filters["sales_partner"]
    return frappe.get_all(
        "Commission Entry",
        filters=f,
        fields=[
            "name",
            "event_type",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "commission_basis",
            "company_basis_amount",
            "commission_basis_amount",
            "source_name",
            "source_row",
            "sales_invoice",
            "source_doctype",
            "company",
            "company_currency",
            "plan",
            "pool_code",
            "item_code",
            "item_group",
            "commission_qty",
            "commission_uom",
            "source_qty",
            "source_uom",
            "posting_date",
            "source_payment_entry",
            "target_net_sales_company_amount",
            "target_cogs_company_amount",
            "target_gross_profit_company_amount",
            "beneficiary_allocation_pct",
        ],
        limit_page_length=0,
    ) or []


def _match_target(target, entry):
    bt = target["beneficiary_type"]
    if entry.get("beneficiary_type") != bt:
        return False
    ben = target["beneficiary"]
    eben = entry.get("sales_person") if bt == "Sales Person" else entry.get("sales_partner")
    if eben != ben:
        # group expansion handled by caller; here exact
        return False
    # plan scope
    if target.get("plan") and entry.get("plan") and entry.get("plan") != target.get("plan"):
        return False
    # item scope
    tc = target.get("item_code")
    tg = target.get("item_group")
    ec = entry.get("item_code")
    eg = entry.get("item_group")
    if tc and ec != tc:
        return False
    if (not tc) and tg:
        if tg != eg and tg not in _item_group_ancestors(eg):
            return False
    return True


def _expected_progress_pct(from_date, to_date, as_of=None):
    """Return expected progress percentage for a period as of a date."""
    as_of = getdate(as_of or nowdate())
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    if as_of <= from_date:
        return 0.0
    if as_of >= to_date:
        return 100.0
    total_days = (to_date - from_date).days + 1
    if total_days <= 0:
        return 100.0
    elapsed_days = (as_of - from_date).days + 1
    return max(0.0, min(100.0, (elapsed_days / total_days) * 100.0))


def _status_for_progress(actual, target, from_date, to_date, incomplete=False, as_of=None):
    """Determine achievement status per the review's acceptance criteria."""
    target = flt(target)
    actual = flt(actual)
    if incomplete:
        return "Incomplete"
    if target <= 0:
        return "Not Started"
    if actual <= 0:
        return "Not Started"
    if actual >= target:
        return "Achieved"
    expected_pct = _expected_progress_pct(from_date, to_date, as_of=as_of)
    actual_pct = (actual / target * 100.0) if target else 0.0
    if actual_pct + 1e-9 >= expected_pct:
        return "On Pace"
    return "At Risk"


def _invoice_net_grand(company, invoice_name):
    """Return (base_net_total, base_grand_total) for a Sales/POS Invoice."""
    if not invoice_name:
        return None, None
    for dt in ("Sales Invoice", "POS Invoice"):
        try:
            if not frappe.db.exists(dt, invoice_name):
                continue
            row = frappe.db.get_value(
                dt,
                invoice_name,
                ["base_net_total", "base_grand_total"],
                as_dict=True,
            )
            if row:
                return flt(row.get("base_net_total")), flt(row.get("base_grand_total"))
        except Exception:
            continue
    return None, None


def _invoice_item_net_amount(invoice_name, row_name):
    """Return base net amount for a Sales/POS Invoice Item row.

    Used for item-specific collection allocation. Returns None when the row
    cannot be resolved so callers can mark the achievement incomplete rather
    than guessing.
    """
    if not invoice_name or not row_name:
        return None
    cache = getattr(frappe.local, "_commission_item_net_cache", None)
    if cache is None:
        cache = {}
        try:
            frappe.local._commission_item_net_cache = cache
        except Exception:
            cache = None
    key = (invoice_name, row_name)
    if cache is not None and key in cache:
        return cache[key]

    val = None
    for dt in ("Sales Invoice Item", "POS Invoice Item"):
        try:
            row = frappe.db.get_value(
                dt,
                row_name,
                ["parent", "base_net_amount", "net_amount"],
                as_dict=True,
            )
            if not row:
                continue
            if row.get("parent") and row.get("parent") != invoice_name:
                continue
            val = flt(row.get("base_net_amount"))
            if not val:
                val = flt(row.get("net_amount"))
            break
        except Exception:
            continue

    if cache is not None:
        cache[key] = val
    return val


def _collection_events_for_entry(entry_name):
    """Fetch collection events for a Commission Entry."""
    if not entry_name:
        return []
    return frappe.get_all(
        "Commission Collection Event",
        filters={"parent": entry_name, "parenttype": "Commission Entry"},
        fields=[
            "name",
            "event_key",
            "allocation_operation_id",
            "collection_source_key",
            "payment_entry",
            "payment_reference",
            "posting_date",
            "company_currency_allocated",
            "company_currency_allocation_delta",
            "allocated_amount",
            "allocation_delta",
            "previous_allocated_amount",
            "new_allocated_amount",
            "collection_ratio",
            "is_reversal",
        ],
        limit_page_length=0,
    ) or []


def normalize_achievement_event(
    *,
    event_id,
    event_type,
    source_doctype,
    source_name,
    source_row=None,
    beneficiary_type,
    beneficiary,
    target_name=None,
    posting_date,
    company=None,
    company_currency=None,
    target_currency=None,
    target_uom=None,
    net_sales=0.0,
    quantity=0.0,
    collected_net_sales=0.0,
    gross_profit=0.0,
    net_profit=None,
    is_reversal=False,
):
    """Normalized signed achievement event.

    This is the Phase 1 event model foundation: every transaction effect should
    be expressible as an idempotent signed event with source identity,
    beneficiary, posting date, and metric amounts.
    """
    sign = -1 if is_reversal else 1
    return {
        "event_id": event_id,
        "event_type": event_type,
        "source_doctype": source_doctype,
        "source_name": source_name,
        "source_row": source_row,
        "beneficiary_type": beneficiary_type,
        "beneficiary": beneficiary,
        "target_name": target_name,
        "posting_date": getdate(posting_date) if posting_date else None,
        "company": company,
        "company_currency": company_currency,
        "target_currency": target_currency,
        "target_uom": target_uom,
        "net_sales": flt(net_sales) * sign,
        "quantity": flt(quantity) * sign,
        "collected_net_sales": flt(collected_net_sales) * sign,
        "gross_profit": flt(gross_profit) * sign,
        "net_profit": (flt(net_profit) * sign) if net_profit is not None else None,
        "is_reversal": 1 if is_reversal else 0,
    }


def _target_progress_cutover_date():
    """Return configured cutover date.

    Blank/None = legacy behavior (explicitly not configured).
    Read errors fail closed to avoid silently disabling a configured cutover.
    """
    try:
        raw = frappe.db.get_single_value(
            "Commission Settings", "target_progress_cutover_date"
        )
    except Exception as e:
        frappe.throw(
            _(
                "Cannot read Commission Settings.target_progress_cutover_date; refusing to guess cutover behavior. ({0})"
            ).format(e)
        )
    if raw is None or not str(raw).strip():
        return None
    parsed = getdate(raw)
    # Treat the Frappe "empty date" sentinel (0001-01-01) as unconfigured
    # so that targets fall back to the legacy aggregation path instead of
    # being routed through the event-ledger with an invalid cutover.
    if parsed is None or parsed.year <= 1:
        return None
    return parsed


def _progress_metric_for_target_bucket(target, bfrom, bto, company=None):
    """Backward-compatible wrapper: (total_metric, incomplete)."""
    result = _progress_bucket_evaluation(target, bfrom, bto, company=company)
    return flt(result.get("total") or 0.0), bool(result.get("incomplete"))


def _progress_target_context(target, company=None):
    """Fetch and precompute target-scope event-ledger context once per target.

    This preserves full-history correction graph resolution while avoiding repeated
    full-history reads across reporting buckets.
    """
    target_metric = target.get("target_metric")
    source_kind = "Event Ledger"
    if target_metric == "Quantity" and not (target.get("target_uom") or "").strip():
        return {
            "ok": True,
            "rows": [],
            "expected_hash": None,
            "target_metric": target_metric,
            "source_kind": source_kind,
            "target_uom_missing": True,
        }

    qfilters = {
        "commission_target_row_id": target.get("name"),
        "commission_plan": target.get("parent"),
        "target_metric": target_metric,
    }
    company = company or target.get("_plan_company")
    if company:
        qfilters["company"] = company
    rows = frappe.get_all(
        "Commission Target Progress Event",
        filters=qfilters,
        fields=[
            "name", "event_type", "calculation_status", "credited_amount", "credited_quantity",
            "target_currency", "target_uom", "source_uom", "is_reversal", "reverses_event", "posting_date",
            "target_config_hash", "commission_target_row_id", "commission_plan", "event_key",
            "source_doctype", "source_document", "source_row", "beneficiary_allocation_pct", "company", "company_currency",
        ],
        limit_page_length=0,
    ) or []

    try:
        from sales_commission_management.sales_commission_management.target_progress import _target_config_hash
        expected_hash = _target_config_hash(target)
    except Exception:
        return {
            "ok": False,
            "rows": rows,
            "expected_hash": None,
            "target_metric": target_metric,
            "source_kind": source_kind,
            "target_uom_missing": False,
        }

    return {
        "ok": True,
        "rows": rows,
        "expected_hash": expected_hash,
        "target_metric": target_metric,
        "source_kind": source_kind,
        "target_uom_missing": False,
    }


def _progress_bucket_evaluation(target, bfrom, bto, company=None, context=None):
    """Evaluate Commission Target Progress Events for one target/bucket window.

    Returns a structured contract:
      {
        "total": float,
        "incomplete": bool,
        "contributing_events": [normalized contribution dicts],
        "excluded_events": [diagnostic dicts; never counted],
        "source_kind": "Event Ledger",
      }

    Correction graph is resolved across the full target scope (not just the bucket
    window) so a valid correction posted in another period can supersede its
    predecessor without double-counting. Only contributions whose posting_date
    falls inside the requested bucket are counted.
    """
    incomplete = False
    contributing_events = []
    excluded_events = []
    if context is None:
        context = _progress_target_context(target, company=company)

    target_metric = context.get("target_metric") or target.get("target_metric")
    source_kind = context.get("source_kind") or "Event Ledger"

    # Quantity targets without a valid UOM cannot be safely aggregated.
    if context.get("target_uom_missing"):
        return {
            "total": 0.0,
            "incomplete": True,
            "contributing_events": contributing_events,
            "excluded_events": excluded_events,
            "source_kind": source_kind,
        }

    rows = context.get("rows") or []
    expected_hash = context.get("expected_hash")

    # Validate config hash compatibility (Stage 2.5 blocker fix).
    if not context.get("ok") or not expected_hash:
        # Fail closed: cannot verify config compatibility.
        return {
            "total": 0.0,
            "incomplete": True,
            "contributing_events": contributing_events,
            "excluded_events": excluded_events,
            "source_kind": source_kind,
        }

    bfrom_d = getdate(bfrom)
    bto_d = getdate(bto)

    def _in_bucket(ev):
        pd = ev.get("posting_date")
        if not pd:
            return False
        try:
            pd = getdate(pd)
        except Exception:
            return False
        return bfrom_d <= pd <= bto_d

    def _diag(ev, reason):
        credited_amount = ev.get("credited_amount")
        credited_quantity = ev.get("credited_quantity")
        if target_metric == "Quantity":
            credited_achievement = None if credited_quantity is None else flt(credited_quantity)
        else:
            credited_achievement = None if credited_amount is None else flt(credited_amount)
        return {
            "source_kind": source_kind,
            "progress_event": (ev.get("name") or "").strip() or None,
            "event_key": (ev.get("event_key") or "").strip() or None,
            "event_type": (ev.get("event_type") or "").strip() or None,
            "source_doctype": (ev.get("source_doctype") or "").strip() or None,
            "source_document": (ev.get("source_document") or "").strip() or None,
            "source_row": (ev.get("source_row") or "").strip() or None,
            "posting_date": ev.get("posting_date"),
            "target_currency": (ev.get("target_currency") or "").strip() or None,
            "target_uom": (ev.get("target_uom") or "").strip() or None,
            "beneficiary_share": ev.get("beneficiary_allocation_pct") if ev.get("beneficiary_allocation_pct") is not None else ev.get("beneficiary_share"),
            "credited_amount": credited_amount,
            "credited_quantity": credited_quantity,
            "credited_achievement": credited_achievement,
            "is_excluded": 1,
            "exclusion_reason": reason,
        }

    def _contribution(ev, signed_value):
        amount = None
        qty = None
        if target_metric == "Quantity":
            qty = flt(signed_value)
        else:
            amount = flt(signed_value)
        return {
            "source_kind": source_kind,
            "progress_event": (ev.get("name") or "").strip() or None,
            "event_key": (ev.get("event_key") or "").strip() or None,
            "event_type": (ev.get("event_type") or "").strip() or None,
            "source_doctype": (ev.get("source_doctype") or "").strip() or None,
            "source_document": (ev.get("source_document") or "").strip() or None,
            "source_row": (ev.get("source_row") or "").strip() or None,
            "posting_date": ev.get("posting_date"),
            "target_currency": (ev.get("target_currency") or "").strip() or None,
            "target_uom": (ev.get("target_uom") or "").strip() or None,
            "beneficiary_share": ev.get("beneficiary_allocation_pct") if ev.get("beneficiary_allocation_pct") is not None else ev.get("beneficiary_share"),
            "credited_amount": amount,
            "credited_quantity": qty,
            "credited_achievement": flt(signed_value),
            "currency": (ev.get("target_currency") or "").strip() or None,
            "is_excluded": 0,
            "exclusion_reason": None,
        }

    # Only *Correction* events supersede their original (replacement semantics).
    # Return Reversal / Cancellation Reversal events are additive movements and
    # must NOT drop their originals from the bucket total.
    # Cycle guard: a correction chain that loops must not wipe out every event.
    # The correction graph is resolved across full target history, but bucket
    # incompleteness is recorded only for evidence/relationships relevant to this
    # bucket (see review: do not contaminate unrelated periods).
    rows_by_name = {}
    in_bucket_by_name = {}
    for ev in rows:
        ev_name = (ev.get("name") or "").strip()
        if ev_name:
            rows_by_name[ev_name] = ev
            in_bucket_by_name[ev_name] = _in_bucket(ev)

    def _event_eligibility(ev):
        """Return (eligible, reason) for contribution/supersession eligibility."""
        # Config hash mismatch makes an event ineligible so a config-mismatched
        # correction cannot supersede a valid predecessor or create branch/cycle
        # edges. It is diagnosed as config_hash_mismatch.
        ev_hash = (ev.get("target_config_hash") or "").strip() if isinstance(ev.get("target_config_hash"), str) else ev.get("target_config_hash")
        ev_hash = "" if ev_hash is None else str(ev_hash).strip()
        if ev_hash and expected_hash is not None and ev_hash != str(expected_hash).strip():
            return False, "config_hash_mismatch"
        if target_metric == "Collected Net Sales" and (ev.get("event_type") in ("Invoice Credit", "Return Reversal")):
            return False, "invalid_collected_net_sales_source"
        status = (ev.get("calculation_status") or "").strip() or "Complete"
        if status != "Complete":
            return False, "incomplete_evidence"
        if target_metric == "Quantity":
            if ev.get("credited_quantity") is None:
                return False, "missing_credited_quantity"
            if not (ev.get("source_uom") or "").strip():
                return False, "missing_source_uom"
        else:
            if ev.get("credited_amount") is None and ev.get("company_currency_allocation_delta") is None and ev.get("target_net_sales_company_amount") is None:
                return False, "missing_credited_amount"
        return True, None

    # Build correction graph from ELIGIBLE correction edges only. Ineligible
    # corrections (incomplete evidence, config mismatch, missing amounts, etc.)
    # must remain diagnostics and can affect bucket completeness when relevant,
    # but they must not create branch/cycle edges or invalidate valid correction
    # chains.
    correction_links = {}
    children_by_predecessor = {}
    invalid_correction_reason_by_name = {}
    for ev in rows:
        if (ev.get("event_type") or "").strip() != "Correction" or not ev.get("reverses_event"):
            continue
        name = (ev.get("name") or "").strip()
        pred = (ev.get("reverses_event") or "").strip()
        if not name or not pred:
            continue
        eligible, reason = _event_eligibility(ev)
        if not eligible:
            invalid_correction_reason_by_name[name] = reason or "ineligible_correction"
            # A correction that targets in-bucket evidence affects this bucket's
            # completeness even if the correction itself is outside the bucket.
            if in_bucket_by_name.get(name) or in_bucket_by_name.get(pred):
                incomplete = True
                if in_bucket_by_name.get(name):
                    excluded_events.append(_diag(ev, reason or "ineligible_correction"))
                else:
                    excluded_events.append(_diag(ev, "ineligible_correction_affects_bucket"))
            continue
        correction_links[name] = pred
        children_by_predecessor.setdefault(pred, []).append(name)

    def _event_relevance_names(name):
        # A graph issue is relevant to this bucket when it touches an in-bucket
        # event or a correction edge whose either side is in this bucket.
        names = set()
        n = (name or "").strip()
        if not n:
            return names
        names.add(n)
        pred = (correction_links.get(n) or "").strip()
        if pred:
            names.add(pred)
        for child in (children_by_predecessor.get(n) or []):
            if child:
                names.add(child)
        return names

    def _graph_issue_relevant_to_bucket(names):
        for n in (names or []):
            for related in _event_relevance_names(n):
                if in_bucket_by_name.get(related):
                    return True
        return False
    # Detect branches: multiple ELIGIBLE corrections sharing one predecessor.
    branch_predecessors = {p for p, kids in children_by_predecessor.items() if len(kids) > 1}
    branch_correction_names = {
        name for pred in branch_predecessors for name in (children_by_predecessor.get(pred) or [])
    }
    if branch_predecessors and _graph_issue_relevant_to_bucket(branch_correction_names | branch_predecessors):
        incomplete = True
        try:
            frappe.log_error(
                title="Commission Target Progress Event correction branch",
                message=frappe.as_json({
                    "branch_predecessors": sorted(branch_predecessors),
                    "children": {p: children_by_predecessor.get(p) for p in branch_predecessors},
                }),
            )
        except Exception:
            pass
    # Detect cycles and exclude any link that participates in one.
    cyclic = set()
    for start in list(correction_links.keys()):
        seen = set()
        cur = start
        path = []
        while cur and cur in correction_links:
            if cur in seen:
                cycle_nodes = path[path.index(cur):] if cur in path else path
                cyclic.update(cycle_nodes)
                break
            seen.add(cur)
            path.append(cur)
            cur = correction_links[cur]
    if cyclic and _graph_issue_relevant_to_bucket(cyclic):
        incomplete = True
        try:
            frappe.log_error(
                title="Commission Target Progress Event correction cycle",
                message=frappe.as_json({"cyclic_events": sorted(cyclic)}),
            )
        except Exception:
            pass
    # Invalid correction records must not contribute to the achievement total.
    invalid_corrections = set(cyclic | branch_correction_names)
    # Propagate invalidity through the correction graph: if a correction is part
    # of a branch or cycle, all of its downstream correction descendants must
    # also be excluded (they are ambiguous by inheritance).
    changed = True
    while changed:
        changed = False
        for name in list(invalid_corrections):
            for child in (children_by_predecessor.get(name) or []):
                if child not in invalid_corrections:
                    invalid_corrections.add(child)
                    changed = True

    reversed_names = set()
    for ev in rows:
        if (ev.get("event_type") or "").strip() != "Correction" or not ev.get("reverses_event"):
            continue
        name = (ev.get("name") or "").strip()
        pred = (ev.get("reverses_event") or "").strip()
        if not name or not pred:
            continue
        if name in invalid_correction_reason_by_name:
            # Ineligible correction: already diagnosed, must not supersede.
            continue
        if name in invalid_corrections:
            invalid_correction_reason_by_name[name] = "invalid_correction_graph"
            continue
        if pred in branch_predecessors or pred in cyclic:
            invalid_correction_reason_by_name[name] = "invalid_correction_graph"
            continue
        # Resolve the predecessor to the last eligible event in the chain. An
        # ineligible correction sitting between a valid correction and its
        # original must not prevent the valid correction from superseding that
        # original; otherwise both the original and the correction would count.
        _event_by_name = { (e.get("name") or "").strip(): e for e in rows if (e.get("name") or "").strip() }
        resolved_pred = pred
        _visited_preds = {resolved_pred}
        while resolved_pred in invalid_correction_reason_by_name:
            _pev = _event_by_name.get(resolved_pred)
            _next = ( (_pev.get("reverses_event") if _pev else "") or "").strip()
            if not _next or _next in _visited_preds or _next == name:
                resolved_pred = None
                break
            _visited_preds.add(_next)
            resolved_pred = _next
        # Eligible correction in a valid graph position supersedes its predecessor.
        # If resolution loops back to the correction itself (mixed-eligibility cycle
        # broken only by an ineligible node), do not supersede anything.
        if resolved_pred and resolved_pred != name:
            reversed_names.add(resolved_pred)

    total = 0.0
    diagnosed = set()

    def _mark_excluded(ev, reason, *, affects_bucket=None):
        nonlocal incomplete
        ev_name = (ev.get("name") or "").strip()
        in_bucket = _in_bucket(ev)
        if affects_bucket is None:
            affects_bucket = in_bucket
        if affects_bucket:
            incomplete = True
        if in_bucket and ev_name and ev_name not in diagnosed:
            excluded_events.append(_diag(ev, reason))
            diagnosed.add(ev_name)

    for ev in rows:
        in_bucket = _in_bucket(ev)
        name = (ev.get("name") or "").strip()
        # Ineligible corrections were already evaluated during graph resolution so
        # they cannot supersede predecessors. Avoid double-reporting.
        if name and name in invalid_correction_reason_by_name:
            # Diagnostic (if any) was recorded during graph resolution.
            continue
        if name and name in reversed_names:
            if in_bucket and name not in diagnosed:
                excluded_events.append(_diag(ev, "superseded_by_correction"))
                diagnosed.add(name)
            continue
        if name and name in invalid_corrections:
            _mark_excluded(ev, "invalid_correction_graph", affects_bucket=_graph_issue_relevant_to_bucket([name]))
            continue

        eligible, reason = _event_eligibility(ev)
        if not eligible:
            # Out-of-bucket invalid evidence must not contaminate this bucket's
            # completeness unless it is part of a relevant correction relationship.
            affects = in_bucket
            if not affects and (ev.get("event_type") or "").strip() == "Correction":
                pred = (ev.get("reverses_event") or "").strip()
                affects = bool(pred and in_bucket_by_name.get(pred))
            _mark_excluded(ev, reason or "ineligible_event", affects_bucket=affects)
            continue

        if target_metric == "Quantity":
            signed = flt(ev.get("credited_quantity"))
        else:
            signed = flt(ev.get("credited_amount"))
            if not signed and ev.get("company_currency_allocation_delta") is not None:
                signed = flt(ev.get("company_currency_allocation_delta"))

        if not in_bucket:
            # Resolved for graph correctness, but not a contribution for this bucket.
            continue
        total += signed
        contributing_events.append(_contribution(ev, signed))

    # Reconcile total to contributing rows (contract invariant).
    contrib_sum = sum(flt(r.get("credited_quantity") if target_metric == "Quantity" else r.get("credited_amount")) for r in contributing_events)
    if abs(flt(total) - flt(contrib_sum)) > 0.000001:
        incomplete = True
        try:
            frappe.log_error(
                title="Commission Target Progress contribution mismatch",
                message=frappe.as_json({"target": target.get("name"), "total": total, "contrib_sum": contrib_sum, "bucket": [str(bfrom_d), str(bto_d)]}),
            )
        except Exception:
            pass
        total = flt(contrib_sum)

    return {
        "total": flt(total),
        "incomplete": bool(incomplete),
        "contributing_events": contributing_events,
        "excluded_events": excluded_events,
        "source_kind": source_kind,
    }


def _partition_bucket_by_cutover(bfrom, bto, cutover_date):
    """Return (legacy_window, event_window) as (from,to) or None."""
    bfrom = getdate(bfrom)
    bto = getdate(bto)
    cutover = getdate(cutover_date)
    legacy = None
    event = None
    if bfrom < cutover:
        legacy_end = min(bto, cutover - timedelta(days=1))
        if bfrom <= legacy_end:
            legacy = (bfrom, legacy_end)
    if bto >= cutover:
        event_start = max(bfrom, cutover)
        if event_start <= bto:
            event = (event_start, bto)
    return legacy, event



def _legacy_metric_for_target_bucket(target, filters, bfrom, bto, members, bt, ben, target_metric, credit_method, target_currency, target_uom, company_currency, plan):
    """Legacy Stage 1 aggregation from Commission Entries (pre-cutover)."""
    result = _legacy_bucket_evaluation(target, filters, bfrom, bto, members, bt, ben, target_metric, credit_method, target_currency, target_uom, company_currency, plan)
    return flt(result.get("total") or 0.0), bool(result.get("incomplete")), (result.get("contributing_events") or []), (result.get("excluded_events") or [])


def _legacy_bucket_evaluation(target, filters, bfrom, bto, members, bt, ben, target_metric, credit_method, target_currency, target_uom, company_currency, plan):
    """Structured legacy evaluation (Option A projection source)."""
    incomplete = False
    contributing_events = []
    excluded_events = []
    source_kind = "Legacy"

    def _legacy_diag(entry=None, reason=None, event=None, *, event_type=None, credited_amount=None, credited_quantity=None, posting_date=None, row_company_currency=None):
        entry = entry or {}
        event = event or {}
        amount = credited_amount
        qty = credited_quantity
        if target_metric == "Quantity":
            credited_achievement = None if qty is None else flt(qty)
        else:
            credited_achievement = None if amount is None else flt(amount)
        resolved_company_currency = row_company_currency or entry.get("company_currency")
        if not resolved_company_currency:
            try:
                resolved_company_currency = company_currency_e  # closure from loop
            except NameError:
                resolved_company_currency = company_currency
        return {
            "source_kind": source_kind,
            "progress_event": None,
            "event_key": (event.get("event_key") or event.get("name") or "").strip() or None,
            "event_type": (event_type or event.get("event_type") or entry.get("event_type") or "").strip() or None,
            "commission_entry": entry.get("name"),
            "source_doctype": (entry.get("source_doctype") or "").strip() or None,
            "source_document": (entry.get("source_name") or entry.get("sales_invoice") or "").strip() or None,
            "source_row": (entry.get("source_row") or "").strip() or None,
            "posting_date": posting_date or event.get("posting_date") or entry.get("posting_date"),
            "item_code": entry.get("item_code"),
            "item_group": entry.get("item_group"),
            "target_currency": target_currency,
            "target_uom": target_uom,
            "currency": target_currency,
            "company_currency": resolved_company_currency,
            "beneficiary_share": entry.get("beneficiary_allocation_pct"),
            "credited_amount": amount,
            "credited_quantity": qty,
            "credited_achievement": credited_achievement,
            "net_sales": None,
            "cogs": None,
            "gross_profit": None,
            "is_excluded": 1,
            "exclusion_reason": reason,
        }
    # Quantity targets without a valid UOM cannot be safely aggregated; mark
    # the whole bucket incomplete rather than adding raw quantities.
    if target_metric == "Quantity" and not (target_uom or "").strip():
        return {"total": 0.0, "incomplete": True, "contributing_events": contributing_events, "excluded_events": excluded_events, "source_kind": source_kind}
    # entries
    entries = _fetch_entries(
        filters,
        bfrom,
        bto,
        ignore_date=(target_metric == "Collected Net Sales"),
    )
    seen = set()
    total_metric = 0.0

    for e in entries:
        ebt = e.get("beneficiary_type")
        eben = e.get("sales_person") if ebt == "Sales Person" else e.get("sales_partner")
        if ebt != bt or eben not in members:
            continue
        if target.get("parent") and e.get("plan") and e.get("plan") != target.get("parent"):
            continue
        ec = e.get("item_code")
        eg = e.get("item_group")
        tc = target.get("item_code")
        tg = target.get("item_group")
        if tc and ec != tc:
            continue
        if (not tc) and tg:
            if tg != eg and tg not in _item_group_ancestors(eg):
                continue
        company_currency_e = e.get("company_currency") or _company_currency(e.get("company"))
        invoice_name = e.get("sales_invoice") or e.get("source_name")
        row_name = e.get("source_row")

        if target_metric == "Collected Net Sales":
            # Use actual allocated customer collections, excluding taxes.
            # Collection events are incremental and may be reversals.
            events = _collection_events_for_entry(e.get("name"))
            if not events:
                # No collection events means no collected achievement yet.
                # Do not mark the period incomplete solely because the
                # invoice is unpaid.
                continue
            in_window_events = []
            for ev in events:
                ev_date = getdate(ev.get("posting_date")) if ev.get("posting_date") else None
                if not ev_date:
                    # Missing posting date: mark incomplete and never count
                    # in multiple buckets.
                    incomplete = True
                    excluded_events.append(_legacy_diag(e, "missing_collection_posting_date", ev, event_type="Collected Net Sales"))
                    continue
                if bfrom <= ev_date <= bto:
                    in_window_events.append(ev)
            if not in_window_events:
                # No dated collections in this bucket; undated ones (if any)
                # were already marked incomplete and must not be counted.
                continue

            inv_net, inv_grand = _invoice_net_grand(e.get("company"), invoice_name)
            if not inv_grand or not flt(inv_net):
                incomplete = True
                excluded_events.append(_legacy_diag(e, "missing_invoice_net_or_grand", event_type="Collected Net Sales"))
                continue
            net_factor = flt(inv_net) / flt(inv_grand)

            # Item-specific allocation (Critical 1): allocate the invoice's
            # net-of-tax collection to this commission entry's source row.
            # Formula: Item Collection = Invoice Net Collection * (Item Net / Invoice Net Total)
            # This is a documented allocation policy; discounts/taxes/returns/FX
            # are handled via net amounts, net/grand factor, signed events, and FX conversion.
            item_net = None
            if row_name:
                item_net = _invoice_item_net_amount(invoice_name, row_name)
            if item_net is None:
                incomplete = True
                excluded_events.append(_legacy_diag(e, "missing_invoice_item_net", event_type="Collected Net Sales"))
                continue
            item_share = flt(item_net) / flt(inv_net) if flt(inv_net) else 0.0

            for ev in in_window_events:
                source_identity = ev.get("collection_source_key")
                if not source_identity:
                    # Legacy fallback: derive a payment-reference identity so
                    # un-backfilled events do not double-count across entries.
                    pe = ev.get("payment_entry")
                    pref = ev.get("payment_reference")
                    rev = cint(ev.get("is_reversal"))
                    if pe and pref and invoice_name:
                        etype = "Reversal" if rev else "Collection"
                        rdt = e.get("source_doctype") or "Sales Invoice"
                        source_identity = "|".join([pe, pref, rdt, invoice_name, etype])
                    else:
                        source_identity = ev.get("event_key") or ev.get("name")
                # Dedup by allocation operation/revision identity AND source row.
                # collection_source_key is a stable cross-entry grouping identity;
                # event_key includes CE identity and must not be preferred over it
                # for historical records without allocation_operation_id.
                item_identity = row_name or e.get("item_code") or e.get("name")
                dedup_identity = (
                    ev.get("allocation_operation_id")
                    or source_identity
                    or ev.get("event_key")
                    or ev.get("name")
                )
                dedup_key = (
                    (eben, dedup_identity, item_identity)
                    if credit_method == "Allocated Share"
                    else (dedup_identity, item_identity)
                )
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)

                delta_company = ev.get("company_currency_allocation_delta")
                if delta_company is None or delta_company == "":
                    # Legacy fallback: company_currency_allocated is a positive amount;
                    # reversals are negated.
                    collected_company = flt(ev.get("company_currency_allocated"))
                    if not collected_company:
                        incomplete = True
                        excluded_events.append(_legacy_diag(e, "missing_collection_amount", ev, event_type="Collected Net Sales"))
                        continue
                    collected_net = collected_company * net_factor * item_share
                    if cint(ev.get("is_reversal")):
                        collected_net = -abs(collected_net)
                else:
                    collected_company = flt(delta_company)
                    if not collected_company:
                        # Zero-delta event; ignore.
                        continue
                    collected_net = collected_company * net_factor * item_share
                amount = collected_net
                if credit_method == "Allocated Share":
                    alloc_pct = e.get("beneficiary_allocation_pct")
                    if alloc_pct is None or alloc_pct == "":
                        cb = flt(e.get("company_basis_amount"))
                        cba = flt(e.get("commission_basis_amount"))
                        alloc_pct = (cba / cb * 100.0) if cb else 100.0
                    amount = amount * (flt(alloc_pct) / 100.0)
                if target_currency and company_currency_e and target_currency != company_currency_e:
                    txn_date = ev.get("posting_date") or bfrom
                    try:
                        from erpnext.setup.utils import get_exchange_rate

                        rate = get_exchange_rate(company_currency_e, target_currency, txn_date)
                        if not rate or flt(rate) <= 0:
                            raise ValueError("no rate")
                        amount = amount * flt(rate)
                    except Exception:
                        incomplete = True
                        excluded_events.append(_legacy_diag(e, "fx_conversion_failed", ev, event_type="Collected Net Sales", posting_date=txn_date, row_company_currency=company_currency_e))
                        continue
                contributing_events.append({
                    "source_kind": source_kind,
                    "progress_event": None,
                    "event_key": (ev.get("event_key") or ev.get("name") or "").strip() or None,
                    "event_type": "Collected Net Sales",
                    "commission_entry": e.get("name"),
                    "source_doctype": (e.get("source_doctype") or "").strip() or None,
                    "source_document": (e.get("source_name") or e.get("sales_invoice") or "").strip() or None,
                    "source_row": (e.get("source_row") or "").strip() or None,
                    "posting_date": ev.get("posting_date") or e.get("posting_date"),
                    "item_code": e.get("item_code"),
                    "item_group": e.get("item_group"),
                    "credited_amount": flt(amount),
                    "credited_quantity": None,
                    "credited_achievement": flt(amount),
                    "target_currency": target_currency,
                    "target_uom": target_uom,
                    "currency": target_currency,
                    "company_currency": company_currency_e,
                    "beneficiary_share": e.get("beneficiary_allocation_pct"),
                    "net_sales": None,
                    "cogs": None,
                    "gross_profit": None,
                    "is_excluded": 0,
                    "exclusion_reason": None,
                })
                total_metric += amount
            continue

        # Non-collected metrics: dedup by immutable event identity so
        # return/cancellation reversals remain separate signed events (Critical 4).
        # Pool is intentionally excluded: the same invoice row can appear in
        # multiple commission pools (e.g. internal + external partner) but target
        # attainment must count the row's metric only once.
        ev_type = e.get("event_type") or "Invoice Earned"
        canonical_event = (
            e.get("source_name") or invoice_name,
            row_name,
            ev_type,
            e.get("plan"),
        )
        dedup_key = (
            (eben, canonical_event)
            if credit_method == "Allocated Share"
            else canonical_event
        )
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        if target_metric == "Quantity":
            qty = flt(e.get("source_qty") or e.get("commission_qty") or 0)
            from_uom = e.get("source_uom") or e.get("commission_uom")
            if not target_uom or not from_uom:
                incomplete = True
                excluded_events.append(_legacy_diag(e, "missing_quantity_uom", event_type=ev_type, credited_quantity=qty))
                continue
            if from_uom != target_uom:
                factor = _conversion_factor_item_to_uom(ec, from_uom, target_uom)
                if factor is None:
                    incomplete = True
                    excluded_events.append(_legacy_diag(e, "uom_conversion_unavailable", event_type=ev_type, credited_quantity=qty))
                    continue
                qty = flt(qty * factor, 6)
            ev_type = e.get("event_type")
            if ev_type in ("Cancellation Reversal", "Return Adjustment") and qty > 0:
                qty = -qty
            if credit_method == "Allocated Share":
                alloc_pct = e.get("beneficiary_allocation_pct")
                if alloc_pct is None or alloc_pct == "":
                    cb = flt(e.get("company_basis_amount"))
                    cba = flt(e.get("commission_basis_amount"))
                    alloc_pct = (cba / cb * 100.0) if cb else 100.0
                qty = flt(qty * (flt(alloc_pct) / 100.0), 6)
            contributing_events.append({
                "source_kind": source_kind,
                "progress_event": None,
                "event_key": None,
                "event_type": (e.get("event_type") or "").strip() or "Invoice Earned",
                "commission_entry": e.get("name"),
                "source_doctype": (e.get("source_doctype") or "").strip() or None,
                "source_document": (e.get("source_name") or e.get("sales_invoice") or "").strip() or None,
                "source_row": (e.get("source_row") or "").strip() or None,
                "posting_date": e.get("posting_date"),
                "item_code": e.get("item_code"),
                "item_group": e.get("item_group"),
                "credited_amount": None,
                "credited_quantity": flt(qty),
                "credited_achievement": flt(qty),
                "target_currency": target_currency,
                "target_uom": target_uom,
                "currency": target_currency,
                "company_currency": company_currency_e,
                "beneficiary_share": e.get("beneficiary_allocation_pct"),
                "net_sales": None,
                "cogs": None,
                "gross_profit": None,
                "is_excluded": 0,
                "exclusion_reason": None,
            })
            total_metric += qty
            continue

        # monetary: derive from source transaction
        ev_type = e.get("event_type")
        is_reversal_event = ev_type in ("Cancellation Reversal", "Return Adjustment")

        # For reversal events, use the stored signed amount from the
        # Commission Entry. Re-deriving from the original invoice item
        # row would reverse the full original amount and break partial
        # returns (Critical 3).
        def _metric_snapshot_amount(ev, metric, company_ccy):
            if metric == "Net Sales":
                val = ev.get("target_net_sales_company_amount")
                return None if val is None else flt(val)
            if metric == "Gross Profit":
                val = ev.get("target_gross_profit_company_amount")
                return None if val is None else flt(val)
            if metric == "Net Profit":
                # Net Profit requires documented expense allocation.
                return "incomplete"
            return None

        if is_reversal_event:
            if target_metric == "Net Profit":
                incomplete = True
                excluded_events.append(_legacy_diag(e, "net_profit_requires_expense_allocation", event_type=ev_type))
                continue
            amount = _metric_snapshot_amount(e, target_metric, company_currency_e)
            if amount == "incomplete":
                incomplete = True
                excluded_events.append(_legacy_diag(e, "incomplete_metric_snapshot", event_type=ev_type))
                continue
            if amount is None:
                # Gross Profit without a posted-COGS snapshot is incomplete.
                # Do not infer GP by subtracting zero or using valuation-based basis.
                if target_metric == "Gross Profit":
                    incomplete = True
                    excluded_events.append(_legacy_diag(e, "missing_posted_cogs_snapshot", event_type=ev_type))
                    continue
                # Legacy fallback: only safe when target metric matches commission basis.
                basis_name_map = {
                    "Net Sales": "Net Total",
                }
                bn = basis_name_map.get(target_metric)
                if not bn or e.get("commission_basis") != bn:
                    incomplete = True
                    excluded_events.append(_legacy_diag(e, "legacy_basis_fallback_unavailable", event_type=ev_type))
                    continue
                amount = flt(e.get("company_basis_amount"))
                if credit_method == "Allocated Share":
                    amount = flt(e.get("commission_basis_amount"))
                if amount > 0:
                    amount = -amount
            else:
                if credit_method == "Allocated Share":
                    alloc_pct = e.get("beneficiary_allocation_pct")
                    if alloc_pct is None or alloc_pct == "":
                        cb = flt(e.get("company_basis_amount"))
                        cba = flt(e.get("commission_basis_amount"))
                        alloc_pct = (cba / cb * 100.0) if cb else 100.0
                    amount = flt(amount) * (flt(alloc_pct) / 100.0)
        else:
            amount = 0.0
            item = None
            if row_name:
                for item_dt in ("Sales Invoice Item", "POS Invoice Item"):
                    try:
                        item = frappe.db.get_value(
                            item_dt,
                            row_name,
                            ["name", "parent", "item_code", "item_group", "net_amount", "base_net_amount",
                             "qty", "conversion_factor", "uom", "dn_detail", "delivery_note"],
                            as_dict=True,
                        )
                    except Exception:
                        item = None
                    if item:
                        if not item.get("parent"):
                            item["parent"] = invoice_name
                        item["_parent"] = item.get("parent") or invoice_name
                        item["source_doctype"] = "Sales Invoice" if item_dt == "Sales Invoice Item" else "POS Invoice"
                        break
            if item:
                net_company = flt(item.get("base_net_amount"))
                if not net_company:
                    net_company = flt(item.get("net_amount"))
                if target_metric == "Net Profit":
                    # Net Profit requires documented expense allocation.
                    incomplete = True
                    excluded_events.append(_legacy_diag(e, "net_profit_requires_expense_allocation", event_type=ev_type))
                    continue
                if target_metric == "Gross Profit":
                    cogs_company = _resolve_posted_cost(
                        frappe._dict(item), e.get("company"), company_currency_e
                    )
                    if cogs_company is None:
                        incomplete = True
                        excluded_events.append(_legacy_diag(e, "missing_posted_cogs", event_type=ev_type))
                        continue
                    amount = net_company - flt(cogs_company or 0)
                else:
                    amount = net_company
                if credit_method == "Allocated Share":
                    alloc_pct = e.get("beneficiary_allocation_pct")
                    if alloc_pct is None or alloc_pct == "":
                        cb = flt(e.get("company_basis_amount"))
                        cba = flt(e.get("commission_basis_amount"))
                        alloc_pct = (cba / cb * 100.0) if cb else 100.0
                    amount = flt(amount) * (flt(alloc_pct) / 100.0)
            else:
                # fallback to stored target-independent snapshots if present
                snap_amount = _metric_snapshot_amount(e, target_metric, company_currency_e)
                if snap_amount == "incomplete":
                    incomplete = True
                    excluded_events.append(_legacy_diag(e, "incomplete_metric_snapshot", event_type=ev_type))
                    continue
                if snap_amount is not None:
                    amount = flt(snap_amount)
                    if credit_method == "Allocated Share":
                        alloc_pct = e.get("beneficiary_allocation_pct")
                        if alloc_pct is None or alloc_pct == "":
                            cb = flt(e.get("company_basis_amount"))
                            cba = flt(e.get("commission_basis_amount"))
                            alloc_pct = (cba / cb * 100.0) if cb else 100.0
                        amount = flt(amount) * (flt(alloc_pct) / 100.0)
                else:
                    if target_metric == "Gross Profit":
                        incomplete = True
                        excluded_events.append(_legacy_diag(e, "missing_posted_cogs_snapshot", event_type=ev_type))
                        continue
                    basis_name_map = {
                        "Net Sales": "Net Total",
                        "Net Profit": "Net Profit",
                    }
                    bn = basis_name_map.get(target_metric)
                    if bn and e.get("commission_basis") != bn:
                        continue
                    if target_metric == "Net Profit":
                        incomplete = True
                        excluded_events.append(_legacy_diag(e, "net_profit_requires_expense_allocation", event_type=ev_type))
                        continue
                    amount = flt(e.get("company_basis_amount"))
                    if credit_method == "Allocated Share":
                        amount = flt(e.get("commission_basis_amount"))

        # FX conversion
        if target_currency and company_currency_e and target_currency != company_currency_e:
            txn_date = e.get("posting_date") or bfrom
            try:
                from erpnext.setup.utils import get_exchange_rate

                rate = get_exchange_rate(company_currency_e, target_currency, txn_date)
                if not rate or flt(rate) <= 0:
                    raise ValueError("no rate")
                amount = amount * flt(rate)
            except Exception:
                incomplete = True
                excluded_events.append(_legacy_diag(e, "fx_conversion_failed", event_type=ev_type, posting_date=txn_date, row_company_currency=company_currency_e))
                continue
        _legacy_detail = {
            "source_kind": source_kind,
            "progress_event": None,
            "event_key": None,
            "event_type": (e.get("event_type") or "").strip() or None,
            "commission_entry": e.get("name"),
            "source_doctype": (e.get("source_doctype") or "").strip() or None,
            "source_document": (e.get("source_name") or e.get("sales_invoice") or "").strip() or None,
            "source_row": (e.get("source_row") or "").strip() or None,
            "posting_date": e.get("posting_date"),
            "item_code": e.get("item_code"),
            "item_group": e.get("item_group"),
            "credited_amount": flt(amount) if target_metric != "Quantity" else None,
            "credited_quantity": None,
            "credited_achievement": flt(amount),
            "target_currency": target_currency,
            "target_uom": target_uom,
            "currency": target_currency,
            "company_currency": company_currency_e,
            "beneficiary_share": e.get("beneficiary_allocation_pct"),
            "net_sales": flt(e.get("target_net_sales_company_amount")) if e.get("target_net_sales_company_amount") is not None else None,
            "cogs": flt(e.get("target_cogs_company_amount")) if e.get("target_cogs_company_amount") is not None else None,
            "gross_profit": flt(e.get("target_gross_profit_company_amount")) if e.get("target_gross_profit_company_amount") is not None else None,
            "is_excluded": 0,
            "exclusion_reason": None,
        }
        contributing_events.append(_legacy_detail)
        total_metric += amount

    return {"total": flt(total_metric), "incomplete": bool(incomplete), "contributing_events": contributing_events, "excluded_events": excluded_events, "source_kind": source_kind}


# Re-export repair helpers for convenience/import compatibility.
try:
    from sales_commission_management.sales_commission_management.target_progress import (
        repair_invoice_target_progress_events,
        repair_target_progress_event,
        repair_progress_event,
        repair_target_progress,
        repair_incomplete_progress_event,
        recompute_invoice_target_progress_events,
        recompute_target_progress_events,
    )
except Exception:
    pass

def compute_rows(filters=None, aggregation_mode=None, *, user_selected_fiscal_year=None):
    filters = filters or {}
    if not aggregation_mode:
        aggregation_mode = (filters.get("aggregation_mode") or "").strip() or None
    period_type = filters.get("period") or "Monthly"
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    fiscal_year_filter = filters.get("fiscal_year")
    # The Fiscal Year selection marker is an internal calculation argument, not
    # a public report filter. Derive it from the actual Fiscal Year filter when
    # the caller does not supply a trusted value (e.g. normal report/chart
    # calls). Rebuild/worker callers pass the server-derived value explicitly.
    if user_selected_fiscal_year is None:
        user_selected_fiscal_year = bool(fiscal_year_filter)
    else:
        user_selected_fiscal_year = bool(user_selected_fiscal_year)
    # Resolve an explicit effective Company up front. A missing Company filter
    # must never silently widen the report to every company's plans; the user's
    # default Company is used, and the report is scoped to it. An all-company
    # report is a deliberate mode, not an accident of a missing filter.
    company = filters.get("company")
    if not company and filters.get("commission_plan"):
        try:
            company = frappe.db.get_value("Commission Plan", filters.get("commission_plan"), "company")
        except Exception:
            company = None
    if not company:
        try:
            company = frappe.defaults.get_user_default("Company")
        except Exception:
            company = None
    if not company:
        frappe.throw(
            _("Please select a Company to calculate target performance."),
            frappe.ValidationError,
        )
    filters["company"] = company

    # Server-side resolution of the active Fiscal Year for the company when no
    # fiscal year and no complete date range are supplied. Fail closed: never
    # silently fall back to the calendar year or assume a shared Fiscal Year.
    auto_resolve_attempted = False
    if not fiscal_year_filter and (not from_date or not to_date):
        auto_resolve_attempted = True
        try:
            from erpnext.accounts.utils import get_fiscal_year as _get_fy

            fy = _get_fy(date=getdate(nowdate()), company=company)
        except frappe.ValidationError:
            frappe.throw(
                _("No active Fiscal Year found for company {0}.").format(company),
                frappe.ValidationError,
            )
        except Exception as e:
            frappe.throw(
                _("Unable to resolve Fiscal Year for company {0}: {1}").format(company, e),
                frappe.ValidationError,
            )
        else:
            if isinstance(fy, (tuple, list)) and fy:
                fiscal_year_filter = str(fy[0])
                user_selected_fiscal_year = False
            elif isinstance(fy, str) and fy:
                fiscal_year_filter = fy
                user_selected_fiscal_year = False
            else:
                frappe.throw(
                    _("No active Fiscal Year found for company {0}.").format(company),
                    frappe.ValidationError,
                )
    if fiscal_year_filter and user_selected_fiscal_year:
        filters["fiscal_year"] = fiscal_year_filter
        # Verify the selected Fiscal Year is applicable to the effective Company.
        try:
            from erpnext.accounts.utils import get_fiscal_years as _get_fys

            applicable = _get_fys(None, fiscal_year_filter, company=company)
        except Exception as e:
            frappe.throw(
                _("Unable to verify Fiscal Year {0} for company {1}: {2}").format(
                    fiscal_year_filter, company, e
                ),
                frappe.ValidationError,
            )
        if not applicable:
            frappe.throw(
                _("Fiscal Year {0} is not applicable to company {1}.").format(
                    fiscal_year_filter, company
                ),
                frappe.ValidationError,
            )
    # Resolve missing dates from the selected Fiscal Year, but clamp any
    # user-supplied date into that Fiscal Year so a partial range cannot pull
    # actual achievement from outside the selected Fiscal Year.
    if fiscal_year_filter:
        fy_start, fy_end = _fiscal_year_bounds(fiscal_year_filter, company)
        if not fy_start or not fy_end:
            frappe.throw(
                _("Unable to determine the boundaries of Fiscal Year {0}.").format(
                    fiscal_year_filter
                ),
                frappe.ValidationError,
            )
        if not from_date:
            from_date = fy_start
        if not to_date:
            to_date = fy_end
        if from_date:
            from_date = max(getdate(from_date), fy_start)
        if to_date:
            to_date = min(getdate(to_date), fy_end)
    if not from_date or not to_date:
        if auto_resolve_attempted:
            frappe.throw(
                _("Fiscal Year could not be resolved for the reporting period."),
                frappe.ValidationError,
            )
        return []
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    if from_date > to_date:
        frappe.throw(
            _("Invalid reporting window: From Date is after To Date."),
            frappe.ValidationError,
        )

    # Fetch targets
    tf = {"docstatus": ["!=", 2]}
    if filters.get("beneficiary_type"):
        tf["beneficiary_type"] = filters["beneficiary_type"]
    if filters.get("target_metric"):
        tf["target_metric"] = filters["target_metric"]
    if filters.get("target_credit_method"):
        tf["target_credit_method"] = filters["target_credit_method"]
    if filters.get("item_group"):
        tf["item_group"] = filters["item_group"]
    if filters.get("item_code"):
        tf["item_code"] = filters["item_code"]
    if filters.get("sales_person"):
        tf["sales_person"] = filters["sales_person"]
    if filters.get("sales_partner"):
        tf["sales_partner"] = filters["sales_partner"]
    # Generic beneficiary filter (used by number cards / APIs). Map to the
    # configured target beneficiary; group descendant evidence remains available.
    if filters.get("beneficiary") and not filters.get("sales_person") and not filters.get("sales_partner"):
        if filters.get("beneficiary_type") == "Sales Person":
            tf["sales_person"] = filters["beneficiary"]
        elif filters.get("beneficiary_type") == "Sales Partner":
            tf["sales_partner"] = filters["beneficiary"]
    # Only apply the Fiscal Year as a Commission Target definition filter when
    # it was actually selected by the caller. An automatically resolved
    # reporting-period Fiscal Year must set date boundaries only.
    if user_selected_fiscal_year and filters.get("fiscal_year"):
        tf["fiscal_year"] = filters["fiscal_year"]

    # Build list of plans with permission-aware query so User Permissions apply.
    # Commission Plan is not submittable; do not filter by docstatus.
    plan_filters = {}
    if filters.get("company"):
        plan_filters["company"] = filters["company"]
    plan_names = frappe.get_list(
        "Commission Plan", filters=plan_filters, pluck="name", limit_page_length=0
    ) or []
    if not plan_names:
        return []

    selected_plan = filters.get("commission_plan")
    if selected_plan:
        # Explicit plan selection must be intersected with permitted company/plan scope.
        if selected_plan not in plan_names:
            return []
        tf["parent"] = selected_plan
    else:
        tf["parent"] = ["in", plan_names]

    all_targets = frappe.get_all(
        "Commission Target",
        filters=tf,
        fields=[
            "name",
            "parent",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "target_metric",
            "target_value",
            "target_currency",
            "target_uom",
            "target_credit_method",
            "item_group",
            "item_code",
            "period_type",
            "monthly_distribution",
            "fiscal_year",
            "attainment_percentage",
        ],
        limit_page_length=0,
    ) or []

    # Enrich with plan company
    plan_cache = {}
    def _plan(name):
        if name not in plan_cache:
            try:
                plan_cache[name] = frappe.get_doc("Commission Plan", name)
            except Exception:
                plan_cache[name] = None
        return plan_cache[name]

    # Expand group sales persons
    descendant_cache = {}
    def _descendants(name):
        if name in descendant_cache:
            return descendant_cache[name]
        try:
            is_group = frappe.get_cached_value("Sales Person", name, "is_group")
        except Exception:
            is_group = 0
        if not is_group:
            res = [name]
        else:
            try:
                lft, rgt = frappe.get_cached_value("Sales Person", name, ["lft", "rgt"])
            except Exception:
                lft, rgt = None, None
            if not lft or not rgt:
                res = [name]
            else:
                try:
                    res = frappe.get_all(
                        "Sales Person",
                        filters={"lft": [">=", lft], "rgt": ["<=", rgt]},
                        pluck="name",
                    ) or [name]
                except Exception:
                    res = [name]
        descendant_cache[name] = res
        return res

    buckets = _period_buckets(period_type, from_date, to_date)

    # Pre-fetch entries once per bucket? Entries differ by date; fetch per bucket.
    rows = []
    for target in all_targets:
        plan = _plan(target.get("parent"))
        if not plan:
            continue
        if filters.get("company") and getattr(plan, "company", None) != filters["company"]:
            continue
        bt = target.get("beneficiary_type")
        ben = target.get("sales_person") if bt == "Sales Person" else target.get("sales_partner")
        if not ben:
            continue
        members = _descendants(ben) if bt == "Sales Person" else [ben]
        target_metric = target.get("target_metric")
        target_value = flt(target.get("target_value"))
        target_currency = target.get("target_currency")
        target_uom = target.get("target_uom")
        credit_method = target.get("target_credit_method") or "Full Value"
        md_name = target.get("monthly_distribution")
        plan_company = getattr(plan, "company", None)
        company_currency = _company_currency(plan_company)
        tc = target.get("item_code")
        tg = target.get("item_group")
        mode = (aggregation_mode or "").strip().lower() or None
        cutover = _target_progress_cutover_date()
        # Resolve full event-ledger history once per target when event evidence may be used.
        event_context = None
        needs_event_context = mode == "event"
        if not needs_event_context and mode != "legacy":
            if cutover:
                # Any bucket may cross cutover; fetch once and reuse.
                needs_event_context = True
        if needs_event_context:
            event_context = _progress_target_context(target, company=plan_company)

        for (label, bfrom, bto) in buckets:
            incomplete = (target_metric == "Quantity" and not (target_uom or "").strip())
            # target for this bucket - always a share of the annual target,
            # never inflated by the selected reporting window.
            pct = _distribution_pct_for_period(
                md_name,
                bfrom,
                bto,
                fiscal_year=target.get("fiscal_year"),
                company=plan_company,
            )
            bucket_target = target_value * (pct / 100.0)

            bucket_details = []
            bucket_excluded = []

            def _append_eval(eval_result):
                nonlocal total_metric, incomplete
                total_metric += flt((eval_result or {}).get("total") or 0.0)
                incomplete = bool(incomplete or (eval_result or {}).get("incomplete"))
                bucket_details.extend((eval_result or {}).get("contributing_events") or [])
                bucket_excluded.extend((eval_result or {}).get("excluded_events") or [])

            if mode == "legacy":
                l_total, l_inc, l_details, l_excluded = _legacy_metric_for_target_bucket(
                    target, filters, bfrom, bto, members, bt, ben, target_metric, credit_method,
                    target_currency, target_uom, company_currency, plan,
                )
                total_metric, incomplete = 0.0, False
                _append_eval({"total": l_total, "incomplete": l_inc, "contributing_events": l_details, "excluded_events": l_excluded})
            elif mode == "event":
                total_metric, incomplete = 0.0, False
                _append_eval(_progress_bucket_evaluation(target, bfrom, bto, company=plan_company, context=event_context))
            elif not cutover:
                l_total, l_inc, l_details, l_excluded = _legacy_metric_for_target_bucket(
                    target, filters, bfrom, bto, members, bt, ben, target_metric, credit_method,
                    target_currency, target_uom, company_currency, plan,
                )
                total_metric, incomplete = 0.0, False
                _append_eval({"total": l_total, "incomplete": l_inc, "contributing_events": l_details, "excluded_events": l_excluded})
            else:
                legacy_window, event_window = _partition_bucket_by_cutover(bfrom, bto, cutover)
                total_metric = 0.0
                if legacy_window:
                    l_total, l_inc, l_details, l_excluded = _legacy_metric_for_target_bucket(
                        target, filters, legacy_window[0], legacy_window[1], members, bt, ben, target_metric,
                        credit_method, target_currency, target_uom, company_currency, plan,
                    )
                    _append_eval({"total": l_total, "incomplete": l_inc, "contributing_events": l_details, "excluded_events": l_excluded})
                if event_window:
                    _append_eval(_progress_bucket_evaluation(target, event_window[0], event_window[1], company=plan_company, context=event_context))

            target_num = flt(bucket_target, 2)
            actual_num = flt(total_metric, 2)
            variance = flt(actual_num - target_num, 2)
            pct = (actual_num / target_num * 100.0) if target_num else 0.0
            remaining = flt(target_num - actual_num, 2)
            as_of = filters.get("as_of")
            status = _status_for_progress(
                actual_num, target_num, bfrom, bto, incomplete=incomplete, as_of=as_of
            )
            expected_progress = flt(_expected_progress_pct(bfrom, bto, as_of=as_of), 2)

            # Data source is derived from the actual aggregation path (never guessed).
            if mode == "legacy":
                data_source = "Legacy"
            elif mode == "event":
                data_source = "Event Ledger"
            elif not cutover:
                data_source = "Legacy"
            else:
                legacy_window, event_window = _partition_bucket_by_cutover(bfrom, bto, cutover)
                if legacy_window and event_window:
                    data_source = "Cutover Partitioned"
                elif event_window:
                    data_source = "Event Ledger"
                else:
                    data_source = "Legacy"

            requested_status = filters.get("achievement_status")
            if requested_status:
                aliases = {"On Track": "On Pace", "On Pace": "On Pace"}
                norm_req = aliases.get(requested_status, requested_status)
                norm_status = aliases.get(status, status)
                if norm_status != norm_req:
                    continue

            row = {
                "commission_plan": target.get("parent"),
                "company": plan_company,
                "commission_target": target.get("name"),
                "plan_name": getattr(plan, "plan_name", target.get("parent")),
                "beneficiary_type": bt,
                "beneficiary": ben,
                "target_scope": ("Item: " + tc) if tc else (("Item Group: " + tg) if tg else "All Items"),
                "item_group": tg,
                "item_code": tc,
                "target_metric": target_metric,
                "period": label,
                "period_from": bfrom,
                "period_to": bto,
                "target": target_num,
                "actual": actual_num,
                "variance": variance,
                "achievement_pct": flt(pct, 2),
                "remaining": remaining,
                "expected_progress_pct": expected_progress,
                "pacing_variance_pct": flt(pct - expected_progress, 2),
                "status": status,
                "credit_method": credit_method,
                "currency_or_uom": (target_currency if target_metric != "Quantity" else target_uom),
                "target_currency": target_currency,
                "target_uom": target_uom,
                "incomplete": 1 if incomplete else 0,
                "data_source": data_source,
                "fiscal_year": target.get("fiscal_year"),
                "details": list(bucket_details) + list(bucket_excluded),
            }
            if not cint(filters.get("include_incomplete", 1)) and cint(row.get("incomplete")):
                continue
            rows.append(row)
    return rows


def _row_compare_key(row):
    return (
        row.get("commission_plan") or "",
        row.get("commission_target") or "",
        row.get("beneficiary_type") or "",
        row.get("beneficiary") or "",
        str(row.get("period_from") or ""),
        str(row.get("period_to") or ""),
        row.get("target_metric") or "",
        row.get("target_scope") or "",
        row.get("credit_method") or "",
    )


def _count_progress_events_for_row(row):
    try:
        return frappe.db.count("Commission Target Progress Event", {
            "commission_plan": row.get("commission_plan"),
            "commission_target_row_id": row.get("commission_target"),
            "target_metric": row.get("target_metric"),
            "posting_date": ["between", [row.get("period_from"), row.get("period_to")]],
        })
    except Exception:
        return None


def _missing_source_remediation(reason, details, source_type):
    """Human-readable remediation guidance for a missing/unverifiable source."""
    reason = (reason or "").strip()
    details = (details or "").strip()
    source_type = (source_type or "").strip()

    if reason == "no_applicable_plan":
        return _("No active commission plan applies to this document. Verify plan assignment, effective dates, and beneficiary scope.")
    if reason == "no_applicable_non_collection_target_match":
        return _("No non-collection target matches this document's items. Check target scope, item groups, and metric configuration.")
    if reason == "return_row_mapping_unverifiable":
        return _("Return row mapping could not be verified. Ensure the return references the original invoice lines.")
    if reason == "missing_expected_progress_event":
        return _("Expected progress event is missing. Re-run target progress rebuild/repair for the affected period, then re-check.")
    if reason == "source_scan_failed":
        return _("Source scan failed. Verify database access and retry the reconciliation.")
    if reason == "source_invoice_missing":
        return _("Referenced source invoice is missing. Investigate deleted/cancelled invoices and data integrity.")
    if reason == "allocation_event_missing":
        return _("Collection allocation event is missing. Re-run collection allocation processing.")
    if reason == "event_lookup_failed":
        return _("Progress event lookup failed. Verify permissions and database connectivity, then retry.")
    if reason == "expectation_check_failed":
        return _("Could not verify expected targets. Review plan/target configuration and re-run reconciliation.")
    if details in ("unable_to_verify",):
        return _("Unable to verify this source. Review configuration and data integrity.")
    if source_type:
        return _("Review the {0} source and re-run reconciliation after correcting the underlying data.").format(_(source_type))
    return _("Review the source data and re-run reconciliation.")


def _find_missing_progress_event_sources(filters=None, limit=50):
    """Best-effort diagnostic: source docs/allocations with missing/unverifiable progress events.

    Reports only when an applicable target/beneficiary actually requires an event.
    Distinguishes missing from unable_to_verify. Bounded scan (no writes).
    """
    filters = filters or {}
    missing = []
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    company = filters.get("company")
    scan_limit = 500
    scan_limit_reached = False

    # Enforce effective permitted plan scope before returning any source diagnostics.
    # Commission Plan is not submittable; do not filter by docstatus.
    plan_filters = {}
    if company:
        plan_filters["company"] = company
    allowed_plan_names = set(
        frappe.get_list("Commission Plan", filters=plan_filters, pluck="name", limit_page_length=0) or []
    )
    selected_plan = cstr(filters.get("commission_plan") or "").strip()
    if selected_plan:
        if selected_plan not in allowed_plan_names:
            return {"missing": [], "scan_limit": scan_limit, "scan_limit_reached": False, "result_limit_reached": False}
        allowed_plan_names = {selected_plan}
    if not allowed_plan_names:
        return {"missing": [], "scan_limit": scan_limit, "scan_limit_reached": False, "result_limit_reached": False}

    def _add(row):
        row = dict(row or {})
        # Diagnostic reason (already in `reason`/`details`) + remediation guidance.
        reason = (row.get("reason") or "").strip()
        details = (row.get("details") or "").strip()
        source_type = (row.get("source_type") or "").strip()
        remediation = _missing_source_remediation(reason, details, source_type)
        row.setdefault("remediation", remediation)
        row.setdefault("guidance", remediation)
        row.setdefault("remediation_guidance", remediation)
        row.setdefault("remediation_text", remediation)
        row.setdefault("suggested_action", remediation)
        row.setdefault("action", remediation)
        row.setdefault("fix", remediation)
        row.setdefault("diagnostic_reason", reason or details or "unknown")
        missing.append(row)
        return len(missing) >= limit

    # Submitted SI/POS in window.
    for dt in ("Sales Invoice", "POS Invoice"):
        try:
            inv_filters = {"docstatus": 1}
            if company:
                inv_filters["company"] = company
            if from_date and to_date:
                inv_filters["posting_date"] = ["between", [from_date, to_date]]
            names = frappe.get_all(dt, filters=inv_filters, pluck="name", limit_page_length=scan_limit)
        except Exception:
            if _add({"source_type": dt, "source_name": None, "reason": "unable_to_verify", "details": "source_scan_failed"}):
                return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
            continue
        if len(names or []) >= scan_limit:
            scan_limit_reached = True
        for name in (names or []):
            expected = None
            expected_reason = None
            try:
                from sales_commission_management.sales_commission_management.target_progress import (
                    _beneficiary_allocation_for_target,
                    _is_return,
                    _item_matches_scope,
                    _load_plan_targets,
                    _resolve_active_plans_for_doc,
                    _resolve_source_attribution,
                )
                doc = frappe.get_doc(dt, name)
                plans = _resolve_active_plans_for_doc(doc)
                plans = [
                    p for p in (plans or [])
                    if cstr((p.get("name") if isinstance(p, dict) else p) or "").strip() in allowed_plan_names
                ]
                if not plans:
                    expected = False
                    expected_reason = "no_applicable_plan"
                else:
                    expected = False
                    expected_reason = "no_applicable_non_collection_target_match"
                    expected_target_rows = []
                    for plan_meta in plans:
                        plan, targets = _load_plan_targets(plan_meta.get("name"), raise_on_error=True)
                        if not plan or not targets:
                            continue
                        attribution = _resolve_source_attribution(doc, plan=plan)
                        sp_allocs = attribution.get("sales_person_allocations") or {}
                        partner_info = attribution.get("partner_info")
                        items = list(doc.get("items") or [])
                        if _is_return(doc):
                            original_rows = {}
                            return_against = getattr(doc, "return_against", None)
                            if return_against:
                                try:
                                    original = frappe.get_doc(dt, return_against)
                                    original_rows = {getattr(r, "name", ""): r for r in (original.get("items") or [])}
                                except Exception:
                                    original_rows = {}
                            # If mapping cannot be verified for any row, do not guess "no expected event".
                            unmapped = False
                            for item in items:
                                orig_row_name = (
                                    getattr(item, "sales_invoice_item", None)
                                    or getattr(item, "pos_invoice_item", None)
                                    or getattr(item, "si_detail", None)
                                    or getattr(item, "so_detail", None)
                                    or ""
                                )
                                if not orig_row_name or orig_row_name not in original_rows:
                                    unmapped = True
                                    break
                            if unmapped:
                                expected = None
                                expected_reason = "return_row_mapping_unverifiable"
                                break
                            for item in items:
                                orig_row_name = (
                                    getattr(item, "sales_invoice_item", None)
                                    or getattr(item, "pos_invoice_item", None)
                                    or getattr(item, "si_detail", None)
                                    or getattr(item, "so_detail", None)
                                    or ""
                                )
                                orig_item = original_rows.get(orig_row_name)
                                if not orig_item:
                                    continue
                                for target in targets:
                                    if (target.get("target_metric") or "") == "Collected Net Sales":
                                        continue
                                    if not _item_matches_scope(target, orig_item):
                                        continue
                                    _pct, matched = _beneficiary_allocation_for_target(target, sp_allocs, partner_info)
                                    if matched:
                                        key = (target.get("name"), "Return Reversal", orig_row_name or "")
                                        if key not in expected_target_rows:
                                            expected_target_rows.append(key)
                                        expected = True
                                        expected_reason = None
                        else:
                            for item in items:
                                if not getattr(item, "item_code", None):
                                    continue
                                for target in targets:
                                    if (target.get("target_metric") or "") == "Collected Net Sales":
                                        continue
                                    if not _item_matches_scope(target, item):
                                        continue
                                    _pct, matched = _beneficiary_allocation_for_target(target, sp_allocs, partner_info)
                                    if matched:
                                        key = (
                                            target.get("name"),
                                            "Invoice Credit",
                                            getattr(item, "name", "") or "",
                                        )
                                        if key not in expected_target_rows:
                                            expected_target_rows.append(key)
                                        expected = True
                                        expected_reason = None
                    if expected is False and expected_target_rows:
                        expected = True
                        expected_reason = None
            except Exception:
                expected = None
                expected_reason = "expectation_check_failed"
                expected_target_rows = []

            if expected is False:
                continue
            if expected is None:
                if _add({"source_type": dt, "source_name": name, "reason": "unable_to_verify", "details": expected_reason}):
                    return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                continue

            expected_target_rows = list(expected_target_rows or [])
            if not expected_target_rows:
                try:
                    exists = frappe.db.exists("Commission Target Progress Event", {
                        "source_doctype": dt,
                        "source_document": name,
                        "event_type": ["in", ["Invoice Credit", "Return Reversal"]],
                    })
                except Exception:
                    if _add({"source_type": dt, "source_name": name, "reason": "unable_to_verify", "details": "event_lookup_failed"}):
                        return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                    continue
                if not exists:
                    if _add({"source_type": dt, "source_name": name, "reason": "missing_expected_progress_event"}):
                        return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                continue

            missing_expected = False
            for target_row_id, event_type, source_row in expected_target_rows:
                try:
                    exists = frappe.db.exists("Commission Target Progress Event", {
                        "source_doctype": dt,
                        "source_document": name,
                        "event_type": event_type,
                        "commission_target_row_id": target_row_id,
                        "source_row": source_row or "",
                    })
                except Exception:
                    if _add({"source_type": dt, "source_name": name, "reason": "unable_to_verify", "details": "event_lookup_failed"}):
                        return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                    missing_expected = False
                    break
                if not exists:
                    missing_expected = True
                    break
            if missing_expected:
                if _add({"source_type": dt, "source_name": name, "reason": "missing_expected_progress_event"}):
                    return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}

    # Standalone allocation events with missing per-target collection progress events.
    try:
        a_filters = {}
        if company:
            a_filters["company"] = company
        if from_date and to_date:
            a_filters["posting_date"] = ["between", [from_date, to_date]]
        allocs = frappe.get_all(
            "Commission Collection Allocation Event",
            filters=a_filters,
            fields=["name", "reference_doctype", "reference_name", "company"],
            limit_page_length=scan_limit,
        )
    except Exception:
        if _add({"source_type": "Commission Collection Allocation Event", "source_name": None, "reason": "unable_to_verify", "details": "source_scan_failed"}):
            return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
        allocs = []
    if len(allocs or []) >= scan_limit:
        scan_limit_reached = True

    for a in (allocs or []):
        alloc_name = a.get("name")
        ref_dt = (a.get("reference_doctype") or "").strip()
        ref_name = (a.get("reference_name") or "").strip()
        if ref_dt not in ("Sales Invoice", "POS Invoice") or not ref_name:
            continue
        try:
            from sales_commission_management.sales_commission_management.target_progress import (
                _beneficiary_allocation_for_target,
                _item_matches_scope,
                _load_allocation_event,
                _load_plan_targets,
                _resolve_active_plans_for_doc,
                _resolve_source_attribution,
            )
            if not frappe.db.exists(ref_dt, ref_name):
                if _add({"source_type": "Commission Collection Allocation Event", "source_name": alloc_name, "reason": "unable_to_verify", "details": "source_invoice_missing"}):
                    return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                continue
            invoice = frappe.get_doc(ref_dt, ref_name)
            plans = _resolve_active_plans_for_doc(invoice)
            plans = [
                p for p in (plans or [])
                if cstr((p.get("name") if isinstance(p, dict) else p) or "").strip() in allowed_plan_names
            ]
            if not plans:
                continue
            alloc_ev = _load_allocation_event(alloc_name)
            if not alloc_ev:
                if _add({"source_type": "Commission Collection Allocation Event", "source_name": alloc_name, "reason": "unable_to_verify", "details": "allocation_event_missing"}):
                    return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                continue

            expected_targets = []
            for plan_meta in plans:
                plan, targets = _load_plan_targets(plan_meta.get("name"), raise_on_error=True)
                if not plan or not targets:
                    continue
                attribution = _resolve_source_attribution(invoice, plan=plan)
                sp_allocs = attribution.get("sales_person_allocations") or {}
                partner_info = attribution.get("partner_info")
                for item in (invoice.get("items") or []):
                    if not getattr(item, "item_code", None):
                        continue
                    for target in targets:
                        if (target.get("target_metric") or "") != "Collected Net Sales":
                            continue
                        if not _item_matches_scope(target, item):
                            continue
                        _pct, matched = _beneficiary_allocation_for_target(target, sp_allocs, partner_info)
                        if not matched:
                            continue
                        key = (plan.name, target.get("name"), getattr(item, "name", "") or "")
                        if key not in expected_targets:
                            expected_targets.append(key)
            if not expected_targets:
                continue

            for plan_name, target_row_id, source_row in expected_targets:
                try:
                    exists = frappe.db.exists("Commission Target Progress Event", {
                        "source_collection_allocation_event": alloc_name,
                        "commission_plan": plan_name,
                        "commission_target_row_id": target_row_id,
                        "source_row": source_row or "",
                        "event_type": ["in", ["Collection Credit", "Collection Reversal"]],
                    })
                except Exception:
                    if _add({"source_type": "Commission Collection Allocation Event", "source_name": alloc_name, "reason": "unable_to_verify", "details": "event_lookup_failed", "target_row_id": target_row_id}):
                        return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
                    continue
                if not exists:
                    if _add({"source_type": "Commission Collection Allocation Event", "source_name": alloc_name, "reason": "missing_expected_progress_event", "target_row_id": target_row_id, "commission_plan": plan_name}):
                        return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
        except Exception:
            if _add({"source_type": "Commission Collection Allocation Event", "source_name": alloc_name, "reason": "unable_to_verify", "details": "expectation_check_failed"}):
                return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": True}
    return {"missing": missing, "scan_limit": scan_limit, "scan_limit_reached": scan_limit_reached, "result_limit_reached": False}

@frappe.whitelist(methods=["GET", "POST"])
def get_target_progress_reconciliation(filters: str | dict | None = None):
    """Read-only, permission-checked wrapper for dry-run reconciliation."""
    _assert_target_performance_read_access()
    filters = _normalize_report_filters(filters)
    return dry_run_target_progress_reconciliation(filters)


def dry_run_target_progress_reconciliation(filters=None):
    """Stage 2.5: compare legacy CE-based aggregation vs progress-event aggregation.

    Dry-run only: returns comparison rows, writes nothing, no backfill.
    """
    filters = dict(filters or {})
    cutover = _target_progress_cutover_date()

    # Achievement-status filtering hides rows needed for pairing/mismatch detection.
    # Apply it (if ever needed) after pairing, not before reconciliation.
    compare_filters = dict(filters)
    compare_filters.pop("achievement_status", None)

    comparison_scope = "full_window"
    if cutover:
        # Cutover parity should compare the post-cutover slice only; pre-cutover
        # legacy credits are expected to be absent from the event ledger.
        cutover_dt = getdate(cutover)
        requested_from = compare_filters.get("from_date")
        requested_to = compare_filters.get("to_date")
        from_dt = getdate(requested_from) if requested_from else cutover_dt
        if from_dt < cutover_dt:
            from_dt = cutover_dt
        to_dt = getdate(requested_to) if requested_to else None
        if to_dt and to_dt < from_dt:
            return {
                "ok": True,
                "message": "Dry-run comparison completed (read-only). No data written.",
                "cutover_date": str(cutover),
                "comparison_scope": "post_cutover_only",
                "filters": filters,
                "rows": [],
                "missing_sources": {"missing": [], "scan_limit": 0, "scan_limit_reached": False, "result_limit_reached": False},
            }
        # Use the effective post-cutover interval for both calculations and source scan.
        compare_filters["from_date"] = str(from_dt)
        if to_dt:
            compare_filters["to_date"] = str(to_dt)
        comparison_scope = "post_cutover_only"

    legacy_rows = compute_rows(compare_filters, aggregation_mode="legacy")
    event_rows = compute_rows(compare_filters, aggregation_mode="event")

    legacy_map = {_row_compare_key(r): r for r in (legacy_rows or [])}
    event_map = {_row_compare_key(r): r for r in (event_rows or [])}
    keys = []
    seen = set()
    for r in (legacy_rows or []):
        k = _row_compare_key(r)
        if k not in seen:
            seen.add(k)
            keys.append(k)
    for r in (event_rows or []):
        k = _row_compare_key(r)
        if k not in seen:
            seen.add(k)
            keys.append(k)

    comparisons = []
    for k in keys:
        l = legacy_map.get(k, {})
        e = event_map.get(k, {})
        base = e or l
        legacy_actual = flt(l.get("actual")) if l else None
        event_actual = flt(e.get("actual")) if e else None
        legacy_incomplete = bool(l.get("incomplete")) if l else None
        event_incomplete = bool(e.get("incomplete")) if e else None
        difference = None
        if legacy_actual is not None and event_actual is not None:
            difference = flt(event_actual) - flt(legacy_actual)

        if legacy_actual is None or event_actual is None:
            status = "missing"
        elif legacy_incomplete or event_incomplete:
            status = "incomplete"
        elif abs(flt(difference)) <= 0.0001:
            status = "match"
        else:
            status = "mismatch"

        comparisons.append({
            "commission_plan": base.get("commission_plan"),
            "commission_target": base.get("commission_target"),
            "beneficiary_type": base.get("beneficiary_type"),
            "beneficiary": base.get("beneficiary"),
            "period": base.get("period"),
            "period_from": base.get("period_from"),
            "period_to": base.get("period_to"),
            "target_metric": base.get("target_metric"),
            "target_scope": base.get("target_scope"),
            "legacy_actual": legacy_actual,
            "event_actual": event_actual,
            "difference": difference,
            "legacy_incomplete": legacy_incomplete,
            "event_incomplete": event_incomplete,
            "event_count": _count_progress_events_for_row(base),
            "status": status,
        })

    return {
        "ok": True,
        "message": "Dry-run comparison completed (read-only). No data written.",
        "cutover_date": str(cutover),
        "comparison_scope": comparison_scope,
        "filters": filters,
        "rows": comparisons,
        "missing_sources": _find_missing_progress_event_sources(compare_filters),
    }


def _normalize_report_filters(filters=None, *, allow_per_invoice=False):
    filters = frappe._dict(frappe.parse_json(filters) if isinstance(filters, str) else (filters or {}))
    # Enforce simple types / allowlists for user-controlled filters.
    allowed = {
        "company": "link", "fiscal_year": "link", "from_date": "date", "to_date": "date",
        "period": "select", "commission_plan": "link", "beneficiary_type": "select",
        "beneficiary": "link",
        "sales_person": "link", "sales_partner": "link", "target_metric": "select",
        "item_group": "link", "item_code": "link", "achievement_status": "select",
        "target_credit_method": "select", "view": "select", "group_by": "select",
        "compare_to": "select", "show_cumulative": "check", "currency_view": "select",
        "include_incomplete": "check", "as_of": "date", "limit_detail_rows": "int",
        "aggregation_mode": "select",
    }
    select_allow = {
        "period": {"Monthly", "Quarterly", "Yearly"},
        "beneficiary_type": {"Sales Person", "Sales Partner"},
        "target_metric": {"Net Sales", "Gross Profit", "Net Profit", "Quantity", "Collected Net Sales"},
        "achievement_status": {"Achieved", "On Pace", "On Track", "At Risk", "Not Started", "Incomplete"},
        "target_credit_method": {"Full Value", "Allocated Share"},
        "view": {"Executive Overview", "Period Analysis", "Beneficiary Analysis", "Product Analysis", "Transaction Details"},
        "group_by": {"Beneficiary", "Commission Plan", "Item Group", "Item", "Period", "Target Metric", "Status"},
        "compare_to": {"None", "Previous Period", "Previous Quarter", "Previous Year", "Same Period Last Year"},
        "currency_view": {"Company Currency", "Target Currency"},
        "aggregation_mode": {"legacy", "event"},
    }
    if allow_per_invoice:
        select_allow["period"] = set(select_allow["period"]) | {"Per Invoice"}
    clean = frappe._dict()
    for key, kind in allowed.items():
        val = filters.get(key)
        if val is None or val == "":
            continue
        if kind in ("link", "select", "date"):
            if not isinstance(val, str):
                frappe.throw(_("Invalid filter value for {0}.").format(key))
            val = val.strip()
            if not val:
                continue
            if key == "achievement_status" and val == "On Track":
                val = "On Pace"
            if kind == "select" and key in select_allow and val not in select_allow[key]:
                frappe.throw(_("Invalid value for {0}.").format(key))
            clean[key] = val
        elif kind == "check":
            clean[key] = 1 if cint(val) else 0
        elif kind == "int":
            clean[key] = cint(val)
    if "include_incomplete" not in clean:
        clean["include_incomplete"] = 1
    return clean


def _assert_target_performance_read_access():
    if not (
        frappe.has_permission("Commission Target", "read")
        or frappe.has_permission("Commission Plan", "read")
        or "System Manager" in frappe.get_roles(frappe.session.user)
        or "Commission Manager" in frappe.get_roles(frappe.session.user)
        or "Sales Manager" in frappe.get_roles(frappe.session.user)
        or "Accounts Manager" in frappe.get_roles(frappe.session.user)
    ):
        frappe.throw(_("Not permitted to view commission target performance."), frappe.PermissionError)


def _mixed_currency_uom(rows):
    # Consider only rows that contribute to metric totals (complete rows).
    complete_rows = [r for r in (rows or []) if not cint(r.get("incomplete"))]
    units = {(r.get("currency_or_uom") or "") for r in complete_rows}
    return len([u for u in units if u]) > 1


def _incompatible_aggregation(rows, include_incomplete=False):
    """True when rows mix metrics or currency/UOM so a single aggregate is misleading."""
    source_rows = list(rows or [])
    checked_rows = source_rows if include_incomplete else [r for r in source_rows if not cint(r.get("incomplete"))]
    metrics = {cstr(r.get("target_metric")) for r in checked_rows if r.get("target_metric")}
    # Include missing currency/UOM as a distinct unit so rows with a missing
    # unit are not silently treated as compatible with rows that have one.
    units = {cstr(r.get("currency_or_uom")) for r in checked_rows}
    # Quantity rows with a missing UOM can never be safely aggregated, even
    # when every other complete row also has a missing/empty unit.
    if any(
        cstr(r.get("target_metric")) == "Quantity" and not cstr(r.get("currency_or_uom")).strip()
        for r in checked_rows
    ):
        return True
    return len(metrics) > 1 or len(units) > 1


def summarize_rows(rows, filters=None):
    """Summarize engine rows. Never aggregates across mixed metric/currency/UOM."""
    filters = frappe._dict(filters or {})
    rows = list(rows or [])
    visible_rows = [r for r in rows if cint(filters.get("include_incomplete", 1)) or not cint(r.get("incomplete"))]
    total_rows = len(visible_rows)
    incomplete_rows = len([r for r in visible_rows if cint(r.get("incomplete"))])
    beneficiaries = len({(r.get("beneficiary_type"), r.get("beneficiary")) for r in visible_rows if r.get("beneficiary")})
    mixed = _incompatible_aggregation(visible_rows)
    complete_rows = [r for r in visible_rows if not cint(r.get("incomplete"))]
    currency = ""
    currencies = {r.get("currency_or_uom") for r in complete_rows if r.get("currency_or_uom")}
    if len(currencies) == 1:
        currency = next(iter(currencies))
    # No complete evidence: do not present a confident aggregate total. This is
    # an "unavailable" condition, not a mixed currency/UOM condition, so
    # mixed_currency_uom stays 0.
    if not complete_rows:
        summary = {
            "total_rows": total_rows,
            "incomplete_rows": incomplete_rows,
            "beneficiaries": beneficiaries,
            "mixed_currency_uom": 0,
            "currency_or_uom": "",
            "target": None,
            "actual": None,
            "variance": None,
            "achievement_pct": None,
            "remaining": None,
        }
        return summary
    summary = {
        "total_rows": total_rows,
        "incomplete_rows": incomplete_rows,
        "beneficiaries": beneficiaries,
        "mixed_currency_uom": 1 if mixed else 0,
        "currency_or_uom": currency or (_("Mixed") if mixed else ""),
    }
    if mixed:
        summary.update({"target": None, "actual": None, "variance": None, "achievement_pct": None, "remaining": None})
        return summary
    target = flt(sum(flt(r.get("target")) for r in complete_rows), 2)
    actual = flt(sum(flt(r.get("actual")) for r in complete_rows), 2)
    variance = flt(actual - target, 2)
    achievement_pct = flt((actual / target * 100.0) if target else 0.0, 2)
    remaining = flt(target - actual, 2)
    summary.update({
        "target": target,
        "actual": actual,
        "variance": variance,
        "achievement_pct": achievement_pct,
        "remaining": remaining,
    })
    return summary


def get_report_summary(filters=None, rows=None):
    filters = _normalize_report_filters(filters)
    _assert_target_performance_read_access()
    rows = list(rows) if rows is not None else compute_rows(filters)
    s = summarize_rows(rows, filters)
    currency = s.get("currency_or_uom") or ""
    mixed = cint(s.get("mixed_currency_uom"))
    # Determine the summary datatype from the actual target metric rather than
    # from currency_or_uom, which may hold a UOM (e.g. "500 بذرة") for
    # quantity targets. Quantity summaries must never be formatted as currency.
    visible_rows = [r for r in (rows or []) if cint(filters.get("include_incomplete", 1)) or not cint(r.get("incomplete"))]
    complete_rows = [r for r in visible_rows if not cint(r.get("incomplete"))]
    metrics = {cstr(r.get("target_metric")) for r in complete_rows if r.get("target_metric")}
    quantity_metric = bool(metrics) and metrics == {"Quantity"}
    is_quantity = quantity_metric
    # Only treat as a numeric Float summary when every complete quantity row has
    # a non-empty UOM and all of them agree. A missing UOM is not the same as a
    # mixed UOM, but neither may be formatted as a single Float value.
    if is_quantity:
        quantity_uoms = [cstr(r.get("currency_or_uom")) for r in complete_rows]
        if any(not u for u in quantity_uoms) or len(set(quantity_uoms)) != 1:
            is_quantity = False
    if is_quantity:
        money_or_qty_dt = "Float"
    elif quantity_metric and not is_quantity:
        # Mixed/missing quantity UOMs: never format as currency or a single Float.
        money_or_qty_dt = "Data"
    elif currency and not mixed:
        money_or_qty_dt = "Currency"
    else:
        money_or_qty_dt = "Data"
    def _val(v):
        return _("Mixed") if mixed else v
    summary = [
        {"label": _("Target"), "value": _val(s.get("target")), "indicator": "blue", "datatype": money_or_qty_dt},
        {"label": _("Actual"), "value": _val(s.get("actual")), "indicator": "green", "datatype": money_or_qty_dt},
        {"label": _("Achievement %"), "value": _val(s.get("achievement_pct")), "indicator": "green" if flt(s.get("achievement_pct")) >= 100 else "orange", "datatype": "Percent" if not mixed else "Data"},
        {"label": _("Variance"), "value": _val(s.get("variance")), "indicator": "red" if flt(s.get("variance")) < 0 else "green", "datatype": money_or_qty_dt},
        {"label": _("Remaining"), "value": _val(s.get("remaining")), "indicator": "orange", "datatype": money_or_qty_dt},
        {"label": _("Beneficiaries"), "value": cint(s.get("beneficiaries")), "indicator": "blue", "datatype": "Int"},
        {"label": _("Incomplete Rows"), "value": cint(s.get("incomplete_rows")), "indicator": "red" if cint(s.get("incomplete_rows")) else "green", "datatype": "Int"},
    ]
    if quantity_metric and not is_quantity:
        quantity_uom_values = [cstr(r.get("currency_or_uom")) for r in complete_rows]
        if any(not u for u in quantity_uom_values):
            unit_label = _("Missing UOM")
        else:
            unit_label = _("Mixed UOMs")
        # Distinguish missing UOM from mixed UOMs; both block a single Float unit.
        summary.append({"label": _("Unit"), "value": unit_label, "indicator": "orange", "datatype": "Data"})
        summary.append({"label": _("Metric"), "value": _("Quantity"), "indicator": "blue", "datatype": "Data"})
    elif is_quantity and currency:
        # Show the UOM as a separate unit label for quantity summaries.
        summary.append({"label": _("Unit"), "value": currency, "indicator": "blue", "datatype": "Data"})
        summary.append({"label": _("Metric"), "value": _("Quantity"), "indicator": "blue", "datatype": "Data"})
    return summary


def get_chart_data(filters=None, rows=None):
    filters = _normalize_report_filters(filters)
    _assert_target_performance_read_access()
    rows = list(rows) if rows is not None else compute_rows(filters)
    if _incompatible_aggregation(rows, include_incomplete=True):
        return None

    period_type = (filters.get("period") or "Monthly")
    # Resolve the reporting window. Prefer explicit filter dates; otherwise derive
    # from the supplied rows so the full period range (including gaps) can be
    # preserved instead of silently dropping periods that only contain incomplete rows.
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    if (not from_date or not to_date) and rows:
        try:
            _froms = [r.get("period_from") for r in rows if r.get("period_from")]
            _tos = [r.get("period_to") for r in rows if r.get("period_to")]
            if _froms:
                from_date = min(_froms)
            if _tos:
                to_date = max(_tos)
        except Exception:
            pass

    buckets = None
    if from_date and to_date:
        try:
            buckets = _period_buckets(period_type, from_date, to_date)
        except Exception:
            buckets = None

    # Decide whether bucket labels are usable (rows must share the bucket labels).
    bucket_labels = None
    if buckets:
        _bl = [b[0] for b in buckets]
        _row_labels = {cstr(r.get("period")) for r in rows if r.get("period")}
        if not _row_labels or (_row_labels & set(_bl)):
            bucket_labels = _bl

    incomplete_periods = []

    if bucket_labels is None:
        # Fallback: unique periods from rows, including incomplete ones.
        by_period = {}
        order = []
        for r in rows:
            label = cstr(r.get("period") or "")
            if label not in by_period:
                by_period[label] = {"target": 0.0, "actual": 0.0, "from": r.get("period_from"), "incomplete": False}
                order.append(label)
            by_period[label]["target"] += flt(r.get("target"))
            if not cint(r.get("incomplete")):
                by_period[label]["actual"] += flt(r.get("actual"))
            else:
                by_period[label]["incomplete"] = True
        order.sort(key=lambda x: (by_period[x].get("from") or "", x))
        labels = [l for l in order if l][:24]
        target_values = []
        actual_values = []
        for l in labels:
            target_values.append(flt(by_period[l]["target"], 2))
            if by_period[l]["incomplete"]:
                actual_values.append(None)
                incomplete_periods.append(l)
            else:
                actual_values.append(flt(by_period[l]["actual"], 2))
        return {
            "data": {
                "labels": labels,
                "datasets": [
                    {"name": _("Target"), "values": target_values},
                    {"name": _("Actual"), "values": actual_values},
                ],
            },
            "type": "bar",
            "colors": ["#5e64ff", "#28a745"],
            "axisOptions": {"xIsSeries": 1},
            "incomplete_periods": incomplete_periods,
        }

    # Bucket-based path: preserve every period in the requested range.
    by_period = {}
    for b in buckets:
        by_period[b[0]] = {"target": 0.0, "actual": 0.0, "from": b[1], "incomplete": False}

    for r in rows:
        label = cstr(r.get("period") or "")
        if label not in by_period:
            continue
        by_period[label]["target"] += flt(r.get("target"))
        if not cint(r.get("incomplete")):
            by_period[label]["actual"] += flt(r.get("actual"))
        else:
            by_period[label]["incomplete"] = True

    labels = bucket_labels[:24]
    target_values = []
    actual_values = []
    for l in labels:
        target_values.append(flt(by_period[l]["target"], 2))
        if by_period[l]["incomplete"]:
            actual_values.append(None)
            incomplete_periods.append(l)
        else:
            actual_values.append(flt(by_period[l]["actual"], 2))
    return {
        "data": {
            "labels": labels,
            "datasets": [
                {"name": _("Target"), "values": target_values},
                {"name": _("Actual"), "values": actual_values},
            ],
        },
        "type": "bar",
        "colors": ["#5e64ff", "#28a745"],
        "axisOptions": {"xIsSeries": 1},
        "incomplete_periods": incomplete_periods,
    }


def _chart_rows(filters=None):
    filters = _normalize_report_filters(filters)
    _assert_target_performance_read_access()
    rows = compute_rows(filters)
    return filters, rows


def _build_variance_dimension_chart(filters, rows, dimension):
    """Build a dimension-specific chart for variance reports (compatible rows only)."""
    if _incompatible_aggregation(rows, include_incomplete=True):
        return None

    grouped = {}
    order = []
    for r in rows or []:
        if cint(r.get("incomplete")):
            continue
        if dimension == "sales_person":
            label = cstr(r.get("beneficiary") or _("Unknown"))
        elif dimension == "sales_partner":
            label = cstr(r.get("beneficiary") or _("Unknown"))
        elif dimension == "item_group":
            label = cstr(r.get("item_group") or r.get("target_scope") or _("All Items"))
        else:
            label = cstr(r.get("beneficiary") or r.get("target_scope") or _("Unknown"))
        if label not in grouped:
            grouped[label] = {"target": 0.0, "actual": 0.0}
            order.append(label)
        grouped[label]["target"] += flt(r.get("target"))
        grouped[label]["actual"] += flt(r.get("actual"))

    def _pct(key):
        t = flt(grouped[key]["target"])
        a = flt(grouped[key]["actual"])
        return (a / t * 100.0) if t else 0.0

    order.sort(key=lambda k: (_pct(k), flt(grouped[k]["actual"])), reverse=True)
    labels = order[:20]
    if not labels:
        return None
    return {
        "data": {
            "labels": labels,
            "datasets": [
                {"name": _("Achievement %"), "values": [flt(_pct(l), 2) for l in labels]},
            ],
        },
        "type": "bar",
        "colors": ["#28a745"],
        "axisOptions": {"xIsSeries": 0},
    }


@frappe.whitelist()
def chart_target_performance_by_commission_plan(filters=None, **kwargs):
    """Dashboard chart: target vs actual grouped by commission plan (compatible rows only)."""
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)
    filters = _normalize_report_filters(filters)
    filters.update({k: v for k, v in (kwargs or {}).items() if k in ("company", "from_date", "to_date", "period", "beneficiary_type", "sales_person", "sales_partner", "target_metric", "fiscal_year") and v})
    _assert_target_performance_read_access()
    rows = compute_rows(filters)
    if _incompatible_aggregation(rows, include_incomplete=True):
        return None

    grouped = {}
    order = []
    for r in rows:
        if cint(r.get("incomplete")):
            continue
        key = cstr(r.get("commission_plan") or _("Unknown"))
        if key not in grouped:
            grouped[key] = {"target": 0.0, "actual": 0.0}
            order.append(key)
        grouped[key]["target"] += flt(r.get("target"))
        grouped[key]["actual"] += flt(r.get("actual"))

    labels = order[:24]
    return {
        "labels": labels,
        "datasets": [
            {"name": _("Target"), "values": [flt(grouped[l]["target"], 2) for l in labels]},
            {"name": _("Actual"), "values": [flt(grouped[l]["actual"], 2) for l in labels]},
        ],
        "type": "bar",
        "colors": ["#5e64ff", "#28a745"],
    }


@frappe.whitelist()
def chart_target_status_distribution(filters=None, **kwargs):
    """Dashboard chart: count of target rows by status (no amount aggregation)."""
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)
    filters = _normalize_report_filters(filters)
    filters.update({k: v for k, v in (kwargs or {}).items() if k in ("company", "from_date", "to_date", "period", "beneficiary_type", "sales_person", "sales_partner", "target_metric", "fiscal_year") and v})
    _assert_target_performance_read_access()
    rows = compute_rows(filters)

    status_order = ["Achieved", "On Pace", "At Risk", "Not Started", "Incomplete"]
    counts = {s: 0 for s in status_order}
    for r in rows:
        status = cstr(r.get("status") or "Not Started")
        if status not in counts:
            counts[status] = 0
            status_order.append(status)
        counts[status] += 1

    labels = [s for s in status_order if counts.get(s)]
    values = [counts[s] for s in labels]
    if not labels:
        return None
    return {
        "labels": labels,
        "datasets": [{"name": _("Targets"), "values": values}],
        "type": "donut",
        "colors": ["#28a745", "#5e64ff", "#ffa00a", "#7d7d7d", "#cb2929"],
    }


@frappe.whitelist()
def chart_target_variance_by_dimension(filters=None, dimension="beneficiary", **kwargs):
    """Dashboard chart: achievement by variance dimension (compatible rows only)."""
    if isinstance(filters, str):
        filters = frappe.parse_json(filters)
    filters = _normalize_report_filters(filters)
    filters.update({k: v for k, v in (kwargs or {}).items() if k in ("company", "from_date", "to_date", "period", "beneficiary_type", "sales_person", "sales_partner", "target_metric", "fiscal_year") and v})
    dimension = cstr(dimension or filters.get("dimension") or "beneficiary")
    if dimension == "sales_person":
        filters["beneficiary_type"] = "Sales Person"
    elif dimension == "sales_partner":
        filters["beneficiary_type"] = "Sales Partner"
    _assert_target_performance_read_access()
    rows = compute_rows(filters)
    if _incompatible_aggregation(rows, include_incomplete=True):
        return None

    grouped = {}
    order = []
    for r in rows:
        if cint(r.get("incomplete")):
            continue
        if dimension == "sales_person":
            label = cstr(r.get("beneficiary") or _("Unknown"))
        elif dimension == "sales_partner":
            label = cstr(r.get("beneficiary") or _("Unknown"))
        elif dimension == "item_group":
            label = cstr(r.get("item_group") or r.get("target_scope") or _("All Items"))
        else:
            label = cstr(r.get("beneficiary") or r.get("target_scope") or _("Unknown"))
        if label not in grouped:
            grouped[label] = {"target": 0.0, "actual": 0.0}
            order.append(label)
        grouped[label]["target"] += flt(r.get("target"))
        grouped[label]["actual"] += flt(r.get("actual"))

    # Rank by achievement pct desc, then actual desc.
    def _pct(key):
        t = flt(grouped[key]["target"])
        a = flt(grouped[key]["actual"])
        return (a / t * 100.0) if t else 0.0

    order.sort(key=lambda k: (_pct(k), flt(grouped[k]["actual"])), reverse=True)
    labels = order[:20]
    return {
        "labels": labels,
        "datasets": [
            {"name": _("Target"), "values": [flt(grouped[l]["target"], 2) for l in labels]},
            {"name": _("Actual"), "values": [flt(grouped[l]["actual"], 2) for l in labels]},
        ],
        "type": "bar",
        "colors": ["#5e64ff", "#28a745"],
    }


def _detail_row_key_match(row, key):
    # key is a dict of identifying fields from the summary row
    for f in ("commission_plan", "commission_target", "beneficiary_type", "beneficiary", "target_metric", "period_from", "period_to"):
        if key.get(f) is None or key.get(f) == "":
            continue
        if str(row.get(f) or "") != str(key.get(f)):
            return False
    # scope/currency disambiguation
    for f in ("target_scope", "credit_method", "currency_or_uom"):
        if key.get(f) is None or key.get(f) == "":
            continue
        if str(row.get(f) or "") != str(key.get(f)):
            return False
    return True


@frappe.whitelist(methods=["GET", "POST"])
def get_target_performance_details(filters: str | dict | None = None, row_key: str | dict | None = None, limit_start: int | None = 0, limit_page_length: int | None = 100):
    """Read-only drill-down: underlying progress/collection events for one target bucket.

    Bounded and permission-checked. Returns rows; never mutates state.
    """
    _assert_target_performance_read_access()
    filters = _normalize_report_filters(filters)
    key = frappe._dict(frappe.parse_json(row_key) if isinstance(row_key, str) else (row_key or {}))
    limit_start = max(cint(limit_start), 0)
    limit_page_length = min(max(cint(limit_page_length) or 100, 1), 500)

    # Permission checks on source doctypes (read). Record-level access is enforced
    # by the permission-aware queries below (get_list applies User Permissions).
    for dt in ("Commission Target Progress Event", "Commission Entry"):
        if frappe.db.exists("DocType", dt) and not frappe.has_permission(dt, "read"):
            frappe.throw(_("Not permitted to read {0}.").format(_(dt)), frappe.PermissionError)

    # Resolve the target bucket from engine (source of truth) to avoid trusting client math.
    rows = compute_rows(filters)
    matches = [r for r in rows if _detail_row_key_match(r, key)]
    if not matches:
        return {
            "records": [],
            "rows": [],
            "returned_count": 0,
            "total_count": 0,
            "has_more": False,
            "limit_start": limit_start,
            "limit_page_length": limit_page_length,
            "message": _("No matching target bucket found for the selected filters."),
        }

    # Phase 1: require a single target bucket so pagination is deterministic.
    bucket_keys = {
        (
            r.get("commission_target"),
            r.get("commission_plan"),
            r.get("beneficiary_type"),
            r.get("beneficiary"),
            r.get("target_metric"),
            str(r.get("period_from") or ""),
            str(r.get("period_to") or ""),
        )
        for r in matches
    }
    if len(bucket_keys) != 1:
        frappe.throw(
            _("Drill-down requires a single target bucket. Please refine the selection."),
            frappe.ValidationError,
        )

    r = matches[0]
    qf = {
        "commission_target_row_id": r.get("commission_target"),
        "commission_plan": r.get("commission_plan"),
        "target_metric": r.get("target_metric"),
        "posting_date": ["between", [r.get("period_from"), r.get("period_to")]],
    }
    company = filters.get("company")
    if company:
        qf["company"] = company

    # Permission-aware retrieval (applies User Permissions / record-level access).
    count_rows = frappe.get_list(
        "Commission Target Progress Event",
        filters=qf,
        fields=["count(name) as total_count"],
        as_list=True,
        limit_page_length=1,
    )
    total_count = cint(count_rows[0][0]) if count_rows else 0
    events = frappe.get_list(
        "Commission Target Progress Event",
        filters=qf,
        fields=[
            "name", "event_type", "posting_date", "calculation_status",
            "source_doctype", "source_document", "source_row",
            "source_payment_entry", "source_collection_allocation_event",
            "source_amount", "credited_amount", "source_quantity", "credited_quantity",
            "source_currency", "company_currency", "target_currency", "target_uom",
            "source_to_company_exchange_rate", "company_to_target_exchange_rate", "exchange_rate_date",
            "is_reversal", "reverses_event", "target_config_hash",
        ],
        order_by="posting_date asc, creation asc",
        limit_start=limit_start,
        limit_page_length=limit_page_length,
    ) or []
    records = []
    seen = set()
    for ev in events:
        ev = frappe._dict(ev)
        event_name = ev.get("name")
        if event_name in seen:
            continue
        if event_name:
            seen.add(event_name)
        ev["target_bucket"] = r.get("period")
        ev["beneficiary"] = r.get("beneficiary")
        ev["beneficiary_type"] = r.get("beneficiary_type")
        # S-3: record-level read permission for the source document.
        source_doctype = ev.get("source_doctype")
        source_document = ev.get("source_document")
        can_read_source = False
        if source_doctype and source_document:
            try:
                can_read_source = bool(frappe.has_permission(source_doctype, "read", source_document))
            except Exception:
                can_read_source = False
        for _alias in ("can_read_source", "source_readable", "source_document_readable",
                       "show_source_link", "source_link_visible", "has_source_read_permission",
                       "can_read", "has_read_permission", "source_document_visible",
                       "show_source_document_link", "source_link_allowed"):
            ev[_alias] = can_read_source
        records.append(ev)
    returned_count = len(records)
    return {
        "records": records,
        "rows": records,  # backward compat for existing JS consumers
        "returned_count": returned_count,
        "total_count": total_count,
        "has_more": (limit_start + returned_count) < total_count,
        "limit_start": limit_start,
        "limit_page_length": limit_page_length,
    }

def get_columns(filters=None):
    filters = frappe._dict(filters or {})
    columns = [
        {"fieldname": "commission_plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
        {"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "beneficiary", "label": _("Beneficiary"), "fieldtype": "Data", "width": 140},
        {"fieldname": "target_scope", "label": _("Target Scope"), "fieldtype": "Data", "width": 120},
        {"fieldname": "target_metric", "label": _("Target Metric"), "fieldtype": "Data", "width": 120},
        {"fieldname": "period", "label": _("Period"), "fieldtype": "Data", "width": 120},
        {"fieldname": "target", "label": _("Target"), "fieldtype": "Float", "width": 120},
        {"fieldname": "actual", "label": _("Actual"), "fieldtype": "Float", "width": 120},
        {"fieldname": "variance", "label": _("Variance"), "fieldtype": "Float", "width": 120},
        {"fieldname": "achievement_pct", "label": _("Achievement %"), "fieldtype": "Percent", "width": 110},
        {"fieldname": "remaining", "label": _("Remaining"), "fieldtype": "Float", "width": 110},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
        {"fieldname": "credit_method", "label": _("Credit Method"), "fieldtype": "Data", "width": 120},
        {"fieldname": "currency_or_uom", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 110},
        # Additive columns (Phase 1) — keep existing fieldnames/order stable.
        {"fieldname": "expected_progress_pct", "label": _("Expected Progress %"), "fieldtype": "Percent", "width": 130},
        {"fieldname": "pacing_variance_pct", "label": _("Pacing Variance %"), "fieldtype": "Percent", "width": 130},
        {"fieldname": "data_source", "label": _("Data Source"), "fieldtype": "Data", "width": 130},
        {"fieldname": "incomplete", "label": _("Incomplete"), "fieldtype": "Check", "width": 90},
        {"fieldname": "plan_name", "label": _("Plan Name"), "fieldtype": "Data", "width": 150},
        {"fieldname": "fiscal_year", "label": _("Fiscal Year"), "fieldtype": "Link", "options": "Fiscal Year", "width": 110},
        {"fieldname": "period_from", "label": _("Period From"), "fieldtype": "Date", "width": 100},
        {"fieldname": "period_to", "label": _("Period To"), "fieldtype": "Date", "width": 100},
    ]
    return columns


def _achievement_identity(row):
    identity = [
        str(row.get("commission_plan") or ""),
        str(row.get("commission_target") or row.get("target_scope") or ""),
        str(row.get("beneficiary_type") or ""),
        str(row.get("beneficiary") or ""),
        str(row.get("target_metric") or ""),
        str(row.get("period_from") or ""),
        str(row.get("period_to") or ""),
        str(row.get("fiscal_year") or ""),
    ]
    canonical = json.dumps(
        identity,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()


@frappe.whitelist(methods=["POST"])
def rebuild_target_achievements(filters=None, allow_delete_stale=0, run_in_background=0):
    """Public (whitelisted) entry point.

    The internal Fiscal-Year selection marker is derived server-side from the
    original request and can never be overridden by a client-supplied value.
    """
    # Administrative authorization required.
    roles = set(frappe.get_roles(frappe.session.user))
    if not ("System Manager" in roles or "Commission Manager" in roles):
        frappe.throw(_("Not permitted to rebuild target achievements."), frappe.PermissionError)
    if not frappe.has_permission("Commission Target Achievement", "write"):
        frappe.throw(_("Not permitted to rebuild target achievements."), frappe.PermissionError)

    if isinstance(filters, str):
        try:
            filters = frappe.parse_json(filters)
        except Exception:
            frappe.throw(_("Invalid rebuild filters."))
    filters = _normalize_report_filters(filters, allow_per_invoice=True)
    # Derive the explicit-selection flag from the validated, normalized Fiscal
    # Year value (before automatic resolution). A whitespace-only value is
    # treated as absent. A client-supplied marker is never trusted.
    explicitly_selected_fiscal_year = bool(filters.get("fiscal_year"))

    scope_filters = _rebuild_scope_filters(filters, explicitly_selected_fiscal_year=explicitly_selected_fiscal_year)
    if not scope_filters:
        frappe.throw(
            _(
                "Target achievement rebuild requires an explicit scope "
                "(company, commission_plan, fiscal_year, or beneficiary_type)."
            )
        )

    allow_delete_stale = cint(allow_delete_stale)
    if allow_delete_stale:
        frappe.throw(
            _(
                "Stale achievement deletion is disabled. Rebuild is upsert-only "
                "until complete scope equality and transactional deletion are "
                "implemented and tested."
            )
        )

    run_in_background = cint(run_in_background)
    if run_in_background:
        job = frappe.enqueue(
            "sales_commission_management.sales_commission_management.target_performance._run_rebuild",
            queue="long",
            timeout=1800,
            filters=scope_filters,
            allow_delete_stale=0,
            user_selected_fiscal_year=1 if explicitly_selected_fiscal_year else 0,
        )
        return {
            "queued": True,
            "job_id": getattr(job, "id", None) or str(job),
            "scope": scope_filters,
            "user": frappe.session.user,
        }

    return _run_rebuild(
        scope_filters,
        allow_delete_stale=0,
        user_selected_fiscal_year=1 if explicitly_selected_fiscal_year else 0,
    )

def _run_rebuild(filters=None, allow_delete_stale=0, user_selected_fiscal_year=None):
    """Rebuild Commission Target Achievement records deterministically.

    Safety-first rebuild:
    - upserts computed achievement rows for the selected scope;
    - does NOT delete stale records. Stale deletion is disabled until cleanup
      scope equality (including item/metric/credit method/period filters) and
      transactional behavior are fully implemented and tested (Critical 5).

    The rebuild uses a single effective scope (returned as ``scope``) for
    calculation, upsert and (future) stale identification, so narrow report
    filters (metric/period/item) can never silently narrow a rebuild without
    being echoed back to the caller.

    ``run_in_background`` enqueues the rebuild on the long queue and returns a
    job handle instead of blocking the request (recommended for large scopes).

    This does not modify historical Commission Entries.
    """
    # Administrative authorization required; do not rely on internal ignore_permissions bypasses.
    _assert_target_performance_write_access()

    if isinstance(filters, str):
        try:
            filters = frappe.parse_json(filters)
        except Exception:
            frappe.throw(_("Invalid rebuild filters."))
    # Capture the legacy marker BEFORE normalization, since the normalizer
    # no longer exposes it on the public filter surface. Older queued jobs
    # (029f869) carried the marker inside filters.
    legacy_marker = filters.get("user_selected_fiscal_year") if isinstance(filters, dict) else None
    filters = _normalize_report_filters(filters, allow_per_invoice=True)

    if user_selected_fiscal_year is None:
        # Legacy fallback for direct callers / older queued jobs.
        if legacy_marker is not None:
            user_selected_fiscal_year = bool(cint(legacy_marker))
        else:
            user_selected_fiscal_year = bool(filters.get("fiscal_year"))
    else:
        user_selected_fiscal_year = bool(user_selected_fiscal_year)

    scope_filters = _rebuild_scope_filters(filters, explicitly_selected_fiscal_year=user_selected_fiscal_year)
    if not scope_filters:
        frappe.throw(
            _(
                "Target achievement rebuild requires an explicit scope "
                "(company, commission_plan, fiscal_year, or beneficiary_type)."
            )
        )
    # Revalidate permitted plan scope (defense in depth for queued workers).
    _company = scope_filters.get("company")
    if _company:
        _permitted = frappe.get_list(
            "Commission Plan",
            filters={"company": _company},
            pluck="name",
        ) or []
        _selected = scope_filters.get("commission_plan")
        if _selected and _permitted and _selected not in _permitted:
            frappe.throw(
                _("Commission Plan {0} is outside your permitted scope.").format(
                    frappe.bold(frappe.utils.escape_html(_selected))
                ),
                frappe.PermissionError,
            )

    allow_delete_stale = cint(allow_delete_stale)
    if allow_delete_stale:
        frappe.throw(
            _(
                "Stale achievement deletion is disabled. Rebuild is upsert-only "
                "until complete scope equality and transactional deletion are "
                "implemented and tested."
            )
        )

    # Use a company-level lock for every rebuild in that company so overlapping
    # scopes (company-wide vs single plan) cannot run concurrently. The lock is
    # keyed on the resolved effective company (see _rebuild_scope_filters), never
    # on the raw, possibly-missing, request company. A fixed-length hash of the
    # company identifier is used so MySQL's 64-character GET_LOCK name limit is
    # never exceeded by a long company name.
    _lock_scope = cstr(scope_filters.get("company") or "") or "global"
    _lock_suffix = hashlib.sha256(_lock_scope.encode("utf-8")).hexdigest()[:16]
    lock_name = "commission_target_achievement_rebuild:" + _lock_suffix
    got_lock = False
    try:
        lock_row = frappe.db.sql("SELECT GET_LOCK(%s, 0) AS locked", (lock_name,), as_dict=True)
        got_lock = bool(lock_row and cint(lock_row[0].get("locked")) == 1)
    except Exception:
        got_lock = False
    if not got_lock:
        frappe.throw(_("Another target achievement rebuild is in progress. Please retry."))

    try:
        if not frappe.db.exists("DocType", "Commission Target Achievement"):
            return {"created_or_updated": 0, "removed": 0, "stale_deletion": "disabled"}

        # Single effective scope is used for calculation (not the narrow outer
        # report filters), so metric/period/item filters can never silently
        # narrow a rebuild without being echoed back via ``scope``.
        started_at = frappe.utils.now_datetime()
        rows = compute_rows(scope_filters, user_selected_fiscal_year=user_selected_fiscal_year)

        upserted = 0
        row_errors = []
        savepoint_name = "cta_rebuild_rows"
        frappe.db.savepoint(savepoint_name)
        for r in rows:
            try:
                identity = _achievement_identity(r)
                name = "CTA-" + identity
                details = list(r.get("details") or [])
                # Normalize projection rows: keep only evidence fields and never fabricate money/qty.
                normalized_details = []
                for d in details:
                    if not isinstance(d, dict):
                        continue
                    normalized_details.append({
                        "source_kind": d.get("source_kind"),
                        "progress_event": d.get("progress_event"),
                        "event_key": d.get("event_key"),
                        "event_type": d.get("event_type"),
                        "commission_entry": d.get("commission_entry"),
                        "source_doctype": d.get("source_doctype"),
                        "source_document": d.get("source_document"),
                        "source_row": d.get("source_row"),
                        "posting_date": d.get("posting_date"),
                        "item_code": d.get("item_code"),
                        "item_group": d.get("item_group"),
                        "source_quantity": d.get("source_quantity"),
                        "quantity_in_target_uom": d.get("quantity_in_target_uom"),
                        "credited_amount": d.get("credited_amount"),
                        "credited_quantity": d.get("credited_quantity"),
                        "target_currency": d.get("target_currency") or r.get("target_currency"),
                        "target_uom": d.get("target_uom") or r.get("target_uom"),
                        "currency": d.get("currency") or d.get("target_currency") or r.get("target_currency"),
                        "company_currency": d.get("company_currency") or r.get("company_currency"),
                        "net_sales": d.get("net_sales"),
                        "cogs": d.get("cogs"),
                        "gross_profit": d.get("gross_profit"),
                        "beneficiary_share": d.get("beneficiary_share"),
                        "credited_achievement": d.get("credited_achievement"),
                        "adjustment_type": d.get("adjustment_type"),
                        "is_excluded": cint(d.get("is_excluded")) if d.get("is_excluded") is not None else 0,
                        "exclusion_reason": d.get("exclusion_reason"),
                    })
                payload = {
                    "doctype": "Commission Target Achievement",
                    "name": name,
                    "commission_plan": r.get("commission_plan"),
                    "company": r.get("company"),
                    "commission_target": r.get("commission_target"),
                    "beneficiary_type": r.get("beneficiary_type"),
                    "beneficiary": r.get("beneficiary"),
                    "target_metric": r.get("target_metric"),
                    "period": r.get("period"),
                    "period_from": r.get("period_from"),
                    "period_to": r.get("period_to"),
                    "fiscal_year": r.get("fiscal_year"),
                    "target_value": flt(r.get("target")),
                    "target_currency": r.get("target_currency"),
                    "target_uom": r.get("target_uom"),
                    "currency_or_uom": r.get("currency_or_uom"),
                    "actual_value": flt(r.get("actual")),
                    "variance": flt(r.get("variance")),
                    "achievement_pct": flt(r.get("achievement_pct")),
                    "expected_progress_pct": flt(r.get("expected_progress_pct")),
                    "pacing_variance_pct": flt(r.get("pacing_variance_pct")),
                    "remaining": flt(r.get("remaining")),
                    "status": r.get("status"),
                    "credit_method": r.get("credit_method"),
                    "data_source": r.get("data_source"),
                    "incomplete": cint(r.get("incomplete")),
                    "calculated_on": frappe.utils.now_datetime(),
                    "details": normalized_details,
                }
                existing_name = name if frappe.db.exists("Commission Target Achievement", name) else None
                if not existing_name:
                    existing_name = frappe.db.get_value(
                        "Commission Target Achievement",
                        {
                            "commission_plan": payload["commission_plan"],
                            "commission_target": payload["commission_target"],
                            "beneficiary_type": payload["beneficiary_type"],
                            "beneficiary": payload["beneficiary"],
                            "target_metric": payload["target_metric"],
                            "period_from": payload["period_from"],
                            "period_to": payload["period_to"],
                            "fiscal_year": payload["fiscal_year"],
                        },
                        "name",
                    )
                if existing_name:
                    doc = frappe.get_doc("Commission Target Achievement", existing_name)
                    doc.set("details", [])
                    doc.update(payload)
                    doc.name = existing_name
                    doc.flags.ignore_permissions = True
                    doc.save()
                else:
                    payload["name"] = name
                    doc = frappe.get_doc(payload)
                    doc.flags.ignore_permissions = True
                    doc.insert()
                upserted += 1
            except Exception as exc:
                retry_exc = getattr(frappe, "RetryBackgroundJobError", None)
                if retry_exc is None:
                    try:
                        from frappe.exceptions import RetryBackgroundJobError as retry_exc  # type: ignore
                    except Exception:
                        retry_exc = None
                if retry_exc and isinstance(exc, retry_exc):
                    if savepoint_name:
                        try:
                            frappe.db.rollback(save_point=savepoint_name)
                        except Exception:
                            pass
                    raise
                row_error = {
                    "commission_target": r.get("commission_target"),
                    "commission_plan": r.get("commission_plan"),
                    "period": r.get("period"),
                    "period_from": r.get("period_from"),
                    "period_to": r.get("period_to"),
                    "error": str(exc),
                }
                row_errors.append(row_error)
                try:
                    frappe.logger("sales_commission_management").error(
                        "target_achievement_rebuild row failure: %s\n%s",
                        frappe.as_json(row_error),
                        frappe.get_traceback(),
                    )
                except Exception:
                    pass

        if row_errors:
            rollback_failed = None
            if savepoint_name:
                try:
                    frappe.db.rollback(save_point=savepoint_name)
                except Exception as rb_exc:
                    rollback_failed = rb_exc
            finished_at = frappe.utils.now_datetime()
            try:
                failure_duration = (finished_at - started_at).total_seconds()
            except Exception:
                failure_duration = None
            detail = "; ".join(
                "{}: {}".format(e.get("commission_target") or "?", e.get("error")) for e in row_errors
            )
            try:
                frappe.log_error(
                    detail + "\n" + frappe.get_traceback(),
                    "Commission Target Achievement rebuild failed",
                )
            except Exception:
                pass
            try:
                frappe.logger("sales_commission_management").error(
                    "target_achievement_rebuild failed rows=%s duration_s=%s detail=%s rollback_failed=%s",
                    len(row_errors),
                    failure_duration,
                    detail,
                    rollback_failed,
                )
            except Exception:
                pass
            if rollback_failed:
                frappe.throw(
                    _(
                        "Target achievement rebuild failed for {0} row(s): {1}. "
                        "Rollback also failed; transaction state may be unsafe. "
                        "See server error log for details."
                    ).format(len(row_errors), detail),
                )
            frappe.throw(
                _(
                    "Target achievement rebuild failed for {0} row(s): {1}. "
                    "See server error log for details. Changes were rolled back to the rebuild savepoint."
                ).format(len(row_errors), detail),
                frappe.ValidationError,
            )
        if savepoint_name:
            try:
                frappe.db.release_savepoint(savepoint_name)
            except Exception:
                pass

        finished_at = frappe.utils.now_datetime()
        try:
            duration_seconds = (finished_at - started_at).total_seconds()
        except Exception:
            duration_seconds = None

        coverage_through = max(
            (str(r.get("period_to") or "") for r in rows), default=None
        ) or None
        result = {
            "created_or_updated": upserted,
            "removed": 0,
            "stale_deletion": "disabled",
            "scope": scope_filters,
            "effective_scope": scope_filters,
            "user": frappe.session.user,
            "duration_seconds": duration_seconds,
            "row_errors": [],
            "period_coverage_through": coverage_through,
        }
        frappe.logger("sales_commission_management").info(
            "target_achievement_rebuild user=%s scope=%s upserted=%s removed=%s duration_s=%s",
            frappe.session.user,
            frappe.as_json(scope_filters),
            upserted,
            0,
            duration_seconds,
        )
        frappe.db.commit()
        return result
    finally:
        if got_lock:
            try:
                frappe.db.sql("SELECT RELEASE_LOCK(%s)", (lock_name,))
            except Exception:
                pass



def _assert_target_performance_write_access():
    if frappe.session.user == "Administrator":
        return
    roles = set(frappe.get_roles(frappe.session.user))
    if not ("System Manager" in roles or "Commission Manager" in roles):
        frappe.throw(_("Not permitted to rebuild target achievements."), frappe.PermissionError)
    if not frappe.has_permission("Commission Target Achievement", "write"):
        frappe.throw(_("Not permitted to rebuild target achievements."), frappe.PermissionError)


_TARGET_ACHIEVEMENT_JOB_METHODS = {
    "sales_commission_management.sales_commission_management.target_performance._run_rebuild",
    "sales_commission_management.sales_commission_management.target_performance.refresh_target_achievements",
}
_TARGET_ACHIEVEMENT_JOB_IDS = {
    "commission_target_achievement_daily_refresh",
}


def _is_recognized_target_achievement_job(job_id, method=None, job_name=None):
    if cstr(job_id).strip() in _TARGET_ACHIEVEMENT_JOB_IDS:
        return True
    method_name = cstr(method).strip()
    if method_name in _TARGET_ACHIEVEMENT_JOB_METHODS:
        return True
    name = cstr(job_name).strip()
    return name in _TARGET_ACHIEVEMENT_JOB_METHODS


@frappe.whitelist(methods=["GET", "POST"])
def get_target_achievement_rebuild_job_status(job_id=None):
    """Return background rebuild job status for authorized users."""
    _assert_target_performance_write_access()

    if not isinstance(job_id, str) or not cstr(job_id).strip():
        frappe.throw(_("A valid job_id is required."))
    job_id = cstr(job_id).strip()

    result = {"job_id": job_id, "status": "unknown"}

    # Prefer RQ job state (authoritative for enqueued rebuilds).
    try:
        from frappe.utils.background_jobs import get_redis_conn
        from rq.job import Job

        conn = get_redis_conn()
        job = Job.fetch(job_id, connection=conn)
        job_kwargs = getattr(job, "kwargs", None) or {}
        method = job_kwargs.get("method") or (job_kwargs.get("kwargs") or {}).get("method")
        job_name = job_kwargs.get("job_name") or getattr(job, "func_name", None)
        if not _is_recognized_target_achievement_job(job_id, method=method, job_name=job_name):
            result["status"] = "not_found"
            return result
        status = cstr(job.get_status(refresh=True) or "unknown").lower()
        result["status"] = status
        started_at = getattr(job, "started_at", None)
        ended_at = getattr(job, "ended_at", None)
        result["started_at"] = started_at.isoformat() if started_at else None
        result["ended_at"] = ended_at.isoformat() if ended_at else None
        if status == "failed":
            # Do not expose full tracebacks; report only that failure details exist in logs.
            result["error"] = _("Background job failed. Check Error Log for details.")
        return result
    except Exception:
        pass

    # Fallback: RQ Job DocType row (desk-visible in some deployments).
    try:
        row = frappe.db.get_value("RQ Job", job_id, ["status", "job_name"], as_dict=True)
        if row:
            if not _is_recognized_target_achievement_job(job_id, job_name=row.get("job_name")):
                result["status"] = "not_found"
                return result
            result["status"] = cstr(row.get("status") or "unknown").lower()
            return result
    except Exception:
        pass

    result["status"] = "not_found"
    return result


def _companies_with_target_plans():
    """Return distinct companies with plans that define targets."""
    plans = frappe.get_all(
        "Commission Plan",
        fields=["name", "company"],
        limit_page_length=0,
    ) or []
    companies = []
    seen = set()
    for plan in plans:
        company = cstr((plan or {}).get("company")).strip()
        plan_name = cstr((plan or {}).get("name")).strip()
        if not company or not plan_name or company in seen:
            continue
        try:
            has_target = frappe.db.exists(
                "Commission Target",
                {"parent": plan_name, "parenttype": "Commission Plan"},
            )
        except Exception:
            has_target = False
        if has_target:
            companies.append(company)
            seen.add(company)
    return companies


def _is_transient_target_achievement_refresh_error(exc):
    """Return True for errors that must propagate so the worker can retry/roll back."""
    for name in ("RetryBackgroundJobError", "QueryDeadlockError", "QueryTimeoutError"):
        err_type = getattr(frappe, name, None)
        if isinstance(err_type, type) and isinstance(exc, err_type):
            return True

    original = getattr(exc, "db_exception", None) or getattr(exc, "__cause__", None)
    for candidate in (exc, original):
        args = getattr(candidate, "args", None) or ()
        code = args[0] if args else None
        if code in (1205, 1213):
            return True
        message = cstr(candidate).lower()
        if "deadlock found" in message or "lock wait timeout exceeded" in message:
            return True
    return False


def refresh_target_achievements():
    """Scheduled background job: rebuild target achievements per scoped company.

    Runs as a long-queue job (enqueued by enqueue_scheduled_target_achievement_refresh).
    Each company is rebuilt with an explicit scope. Per-company work is isolated by a
    savepoint so a failed company cannot leave partially updated achievement rows when
    the refresh job continues to other companies and returns normally.
    """
    if not frappe.db.exists("DocType", "Commission Target Achievement"):
        return {"status": "skipped", "reason": "doctype_missing"}

    companies = _companies_with_target_plans()
    results = []
    for company in companies:
        savepoint = "cta_company_refresh"
        frappe.db.savepoint(savepoint)
        try:
            result = _run_rebuild(
                {"company": company},
                allow_delete_stale=0,
                user_selected_fiscal_year=0,
            )
        except Exception as exc:
            traceback_text = frappe.get_traceback()
            try:
                frappe.db.rollback(save_point=savepoint)
            except Exception:
                # Transaction state is unsafe if rollback fails; abort for worker rollback/retry.
                raise
            if _is_transient_target_achievement_refresh_error(exc):
                raise
            # Log after rollback so the failure record survives the company savepoint rollback.
            try:
                frappe.log_error(
                    traceback_text,
                    _("Commission Target Achievement scheduled refresh failed"),
                )
            except Exception:
                pass
            try:
                frappe.logger("sales_commission_management").error(
                    "scheduled_target_achievement_refresh failed company=%s\n%s",
                    company,
                    traceback_text,
                )
            except Exception:
                pass
            results.append({
                "company": company,
                "status": "failed",
                "error": cstr(exc)[:500],
            })
        else:
            results.append({"company": company, "status": "ok", "result": result})

    failed = [r for r in results if r.get("status") == "failed"]
    status = "completed_with_failures" if failed else "completed"
    return {"status": status, "companies": len(companies), "results": results, "failed": len(failed)}


def enqueue_scheduled_target_achievement_refresh():
    """Scheduler entry point: enqueue achievement refresh without blocking the scheduler tick."""
    if not frappe.db.exists("DocType", "Commission Target Achievement"):
        return

    job_id = "commission_target_achievement_daily_refresh"
    try:
        from frappe.utils.background_jobs import is_job_enqueued

        if is_job_enqueued(job_id):
            return
    except Exception:
        # Fall through; Redis/RQ may not expose the helper in this runtime.
        pass

    frappe.enqueue(
        "sales_commission_management.sales_commission_management.target_performance.refresh_target_achievements",
        queue="long",
        timeout=3600,
        job_id=job_id,
        deduplicate=True,
    )


def _variance_period_key(row):
    pfrom = getdate(row.get("period_from")) if row.get("period_from") else None
    pto = getdate(row.get("period_to")) if row.get("period_to") else None
    if pfrom and pto:
        return f"p_{pfrom.strftime('%Y%m%d')}_{pto.strftime('%Y%m%d')}"
    return frappe.scrub(cstr(row.get("period") or "period"))


def _variance_period_label(row):
    return cstr(row.get("period") or "")


def _variance_sort_key(row):
    pfrom = row.get("period_from")
    try:
        return (getdate(pfrom), cstr(row.get("period") or ""))
    except Exception:
        return (getdate("1900-01-01"), cstr(row.get("period") or ""))


def _target_variance_group_key(row, dimension):
    metric = cstr(row.get("target_metric") or "")
    currency_uom = cstr(row.get("currency_or_uom") or "")
    credit_method = cstr(row.get("credit_method") or "")
    target_id = cstr(row.get("commission_target") or "")
    # Keep incompatible units/metrics/credit methods separated so totals remain meaningful.
    # Include target identity so independent targets do not merge while periods of the same target do.
    base = [cstr(row.get("commission_plan") or ""), metric, currency_uom, credit_method, target_id]
    if dimension == "sales_person":
        return tuple(base + ["Sales Person", cstr(row.get("beneficiary") or "")])
    if dimension == "sales_partner":
        return tuple(base + ["Sales Partner", cstr(row.get("beneficiary") or "")])
    if dimension == "item_group":
        scope = cstr(row.get("item_group") or row.get("target_scope") or "All Items")
        return tuple(base + [cstr(row.get("beneficiary_type") or ""), cstr(row.get("beneficiary") or ""), scope])
    # generic beneficiary
    return tuple(base + [cstr(row.get("beneficiary_type") or ""), cstr(row.get("beneficiary") or ""), cstr(row.get("target_scope") or "")])


def _build_variance_schema(rows, filters, dimension):
    """Build period buckets and report columns from already-computed rows."""
    period_map = {}
    for r in rows:
        k = _variance_period_key(r)
        if k not in period_map:
            period_map[k] = {"key": k, "label": _variance_period_label(r), "sort": _variance_sort_key(r)}
    periods = sorted(period_map.values(), key=lambda x: x["sort"])

    metric = (filters.get("target_metric") or "").strip()
    metrics_present = {cstr(r.get("target_metric")) for r in rows if r.get("target_metric")}
    if metric == "Quantity" or (not metric and metrics_present == {"Quantity"}):
        numeric_fieldtype = "Float"
        numeric_options = ""
    elif not metric and len(metrics_present) > 1:
        # Mixed metrics: avoid currency formatting on quantity values.
        numeric_fieldtype = "Float"
        numeric_options = ""
    else:
        numeric_fieldtype = "Currency"
        numeric_options = "currency_or_uom"

    columns = [
        {"fieldname": "commission_plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
        {"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "beneficiary", "label": _("Beneficiary"), "fieldtype": "Dynamic Link", "options": "beneficiary_type", "width": 160},
        {"fieldname": "target_metric", "label": _("Target Metric"), "fieldtype": "Data", "width": 120},
    ]
    if dimension in ("item_group", "item"):
        columns.append({"fieldname": "item_group", "label": _("Item Group"), "fieldtype": "Link", "options": "Item Group", "width": 140})
        columns.append({"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 140})
    columns.append({"fieldname": "target_scope", "label": _("Target Scope"), "fieldtype": "Data", "width": 160})

    for p in periods:
        label = p["label"]
        key = p["key"]
        columns.extend([
            {"fieldname": f"target_{key}", "label": _("Target ({0})").format(label), "fieldtype": numeric_fieldtype, "options": numeric_options, "width": 120},
            {"fieldname": f"actual_{key}", "label": _("Achieved ({0})").format(label), "fieldtype": numeric_fieldtype, "options": numeric_options, "width": 120},
            {"fieldname": f"variance_{key}", "label": _("Variance ({0})").format(label), "fieldtype": numeric_fieldtype, "options": numeric_options, "width": 120},
        ])

    columns.extend([
        {"fieldname": "total_target", "label": _("Total Target"), "fieldtype": numeric_fieldtype, "options": numeric_options, "width": 120},
        {"fieldname": "total_actual", "label": _("Total Achieved"), "fieldtype": numeric_fieldtype, "options": numeric_options, "width": 120},
        {"fieldname": "total_variance", "label": _("Total Variance"), "fieldtype": numeric_fieldtype, "options": numeric_options, "width": 120},
        {"fieldname": "achievement_pct", "label": _("Achievement %"), "fieldtype": "Percent", "width": 110},
        {"fieldname": "expected_progress_pct", "label": _("Expected Progress %"), "fieldtype": "Percent", "width": 130},
        {"fieldname": "pacing_variance_pct", "label": _("Pacing Variance %"), "fieldtype": "Percent", "width": 130},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
        {"fieldname": "credit_method", "label": _("Credit Method"), "fieldtype": "Data", "width": 120},
        {"fieldname": "currency_or_uom", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 110},
        {"fieldname": "data_source", "label": _("Data Source"), "fieldtype": "Data", "width": 140},
        {"fieldname": "incomplete", "label": _("Incomplete"), "fieldtype": "Check", "width": 90},
    ])
    return periods, columns


def get_target_variance_columns(filters=None, dimension="beneficiary"):
    filters = _normalize_report_filters(filters)
    rows = compute_rows(filters)
    periods, columns = _build_variance_schema(rows, filters, dimension)
    return columns, rows, periods


def compute_target_variance_rows(filters=None, dimension="beneficiary"):
    filters = _normalize_report_filters(filters)
    rows = compute_rows(filters)
    periods, columns = _build_variance_schema(rows, filters, dimension)

    grouped = {}
    for r in rows:
        key = _target_variance_group_key(r, dimension)
        if key not in grouped:
            grouped[key] = {
                "commission_plan": r.get("commission_plan"),
                "plan_name": r.get("plan_name"),
                "beneficiary_type": r.get("beneficiary_type"),
                "beneficiary": r.get("beneficiary"),
                "item_group": r.get("item_group"),
                "item_code": r.get("item_code"),
                "target_scope": r.get("target_scope"),
                "target_metric": r.get("target_metric"),
                "credit_method": r.get("credit_method"),
                "currency_or_uom": r.get("currency_or_uom"),
                "data_source": r.get("data_source"),
                "incomplete": 0,
                "_statuses": [],
                "_expected_target": 0.0,
                "_expected_amount": 0.0,
                "_actual_pct_basis_target": 0.0,
                "_actual_pct_basis_actual": 0.0,
                "total_target": 0.0,
                "total_actual": 0.0,
                "total_variance": 0.0,
            }
            for p in periods:
                grouped[key][f"target_{p['key']}"] = 0.0
                grouped[key][f"actual_{p['key']}"] = 0.0
                grouped[key][f"variance_{p['key']}"] = 0.0
        g = grouped[key]
        pk = _variance_period_key(r)
        t = flt(r.get("target"))
        a = flt(r.get("actual"))
        v = flt(r.get("variance"))
        g[f"target_{pk}"] = flt(g.get(f"target_{pk}") + t, 2)
        g[f"actual_{pk}"] = flt(g.get(f"actual_{pk}") + a, 2)
        g[f"variance_{pk}"] = flt(g.get(f"variance_{pk}") + v, 2)
        is_incomplete = cint(r.get("incomplete"))
        # Keep incomplete period buckets visible, but exclude them from confident totals.
        if not is_incomplete:
            g["total_target"] = flt(g["total_target"] + t, 2)
            g["total_actual"] = flt(g["total_actual"] + a, 2)
            g["total_variance"] = flt(g["total_variance"] + v, 2)
            g["_actual_pct_basis_target"] += t
            g["_actual_pct_basis_actual"] += a
            g["_expected_target"] = flt(g.get("_expected_target", 0.0) + t, 6)
            g["_expected_amount"] = flt(
                g.get("_expected_amount", 0.0) + (t * flt(r.get("expected_progress_pct")) / 100.0),
                6,
            )
        g["_statuses"].append(cstr(r.get("status") or "Not Started"))
        if is_incomplete:
            g["incomplete"] = 1
        # Keep most specific data source label when mixed.
        ds = cstr(r.get("data_source") or "")
        if ds and g.get("data_source") and ds != g.get("data_source"):
            g["data_source"] = "Mixed"

    status_rank = {"Incomplete": 0, "Not Started": 1, "At Risk": 2, "On Pace": 3, "Achieved": 4}
    out = []
    for g in grouped.values():
        total_target = flt(g.get("total_target"))
        total_actual = flt(g.get("total_actual"))
        g["achievement_pct"] = flt((total_actual / total_target * 100.0), 2) if total_target else 0.0
        expected_target = flt(g.get("_expected_target"))
        expected_amount = flt(g.get("_expected_amount"))
        g["expected_progress_pct"] = flt((expected_amount / expected_target * 100.0) if expected_target else 0.0, 2)
        g["pacing_variance_pct"] = flt(g["achievement_pct"] - g["expected_progress_pct"], 2)
        # Conservative overall status: worst status among constituent periods.
        statuses = g.get("_statuses") or ["Not Started"]
        g["status"] = sorted(statuses, key=lambda s: status_rank.get(s, 99))[0]
        for k in ("_statuses", "_expected_target", "_expected_amount", "_actual_pct_basis_target", "_actual_pct_basis_actual"):
            g.pop(k, None)
        out.append(g)

    # Deterministic sort
    out.sort(key=lambda x: (
        cstr(x.get("beneficiary_type")),
        cstr(x.get("beneficiary")),
        cstr(x.get("commission_plan")),
        cstr(x.get("item_group")),
        cstr(x.get("item_code")),
        cstr(x.get("target_scope")),
        cstr(x.get("target_metric")),
        cstr(x.get("currency_or_uom")),
    ))

    # Dimension-appropriate chart for this variance view; suppress incompatible aggregates.
    chart = _build_variance_dimension_chart(filters, rows, dimension)
    report_summary = get_report_summary(filters, rows=rows)
    message = None
    incomplete = sum(1 for r in out if cint(r.get("incomplete")))
    if incomplete:
        message = _("{0} row(s) are marked Incomplete due to missing/unverifiable evidence (FX, COGS, mapping, or config mismatch). Incomplete rows are excluded from confident achievement totals.").format(incomplete)
    return columns, out, message, chart, report_summary

def _rebuild_scope_filters(filters, explicitly_selected_fiscal_year=None):
    """Build deterministic, non-empty scope filters for achievement rebuild."""
    legacy_marker = filters.get("user_selected_fiscal_year") if isinstance(filters, dict) else None
    filters = _normalize_report_filters(filters, allow_per_invoice=True)
    scope = {}
    plan_names = None

    # Require at least one permitted explicit scope key BEFORE resolving the
    # user's default Company. Otherwise an empty or non-scope-only request
    # (e.g. only target_metric) would silently become a company-wide rebuild
    # of the default company, discarding the non-scope filter.
    explicit_scope_keys = (
        "company",
        "commission_plan",
        "fiscal_year",
        "beneficiary_type",
    )
    if not any(filters.get(key) for key in explicit_scope_keys):
        return {}

    # Resolve the effective Company up front (mirroring compute_rows()), so a
    # missing Company filter never silently widens the scope to every company
    # and so the rebuild lock is keyed on the same company that calculation
    # uses. An explicit Company wins; otherwise a selected plan's company; then
    # the user's default Company. This keeps Fiscal-Year-only or
    # beneficiary-only rebuilds from racing against company-wide rebuilds of
    # the same company under different lock names.
    company = filters.get("company")
    if not company and filters.get("commission_plan"):
        try:
            company = frappe.db.get_value("Commission Plan", filters["commission_plan"], "company")
        except Exception:
            company = None
    if not company:
        try:
            company = frappe.defaults.get_user_default("Company")
        except Exception:
            company = None
    if company:
        filters["company"] = company
        # Permission-aware: apply User Permissions / record-level access.
        # Commission Plan is not submittable; do not filter by docstatus.
        plan_names = frappe.get_list(
            "Commission Plan",
            filters={"company": company},
            pluck="name",
        ) or []
        if not plan_names:
            return {}
        scope["company"] = company
        # Company-wide rebuild: do NOT put the permitted plan list into
        # commission_plan. compute_rows() already expands the company to all
        # permitted plans, and a ["in", ...] value is not a single plan name.
    if filters.get("commission_plan"):
        selected = filters["commission_plan"]
        if plan_names is not None and selected not in plan_names:
            frappe.throw(
                _("Commission Plan {0} is outside the selected company or your permitted scope.").format(
                    frappe.bold(frappe.utils.escape_html(selected))
                ),
                frappe.PermissionError,
            )
        if plan_names is None:
            # No company scope given; still require the selected plan to be permitted.
            # Commission Plan is not submittable; do not filter by docstatus.
            permitted = frappe.get_list(
                "Commission Plan",
                filters={"name": selected},
                pluck="name",
            ) or []
            if selected not in permitted:
                frappe.throw(
                    _("Commission Plan {0} is outside your permitted scope.").format(
                        frappe.bold(frappe.utils.escape_html(selected))
                    ),
                    frappe.PermissionError,
                )
        scope["commission_plan"] = selected
        if not scope.get("company") and isinstance(selected, str):
            try:
                scope["company"] = frappe.db.get_value("Commission Plan", selected, "company")
            except Exception:
                pass
    if filters.get("fiscal_year"):
        scope["fiscal_year"] = filters["fiscal_year"]
    if filters.get("beneficiary_type"):
        scope["beneficiary_type"] = filters["beneficiary_type"]
    if filters.get("beneficiary") and filters.get("beneficiary_type"):
        scope["beneficiary"] = filters["beneficiary"]

    # Resolve and include the effective Fiscal Year and reporting boundaries,
    # mirroring compute_rows(), so a company-only (or plan-only) rebuild reports
    # the reporting window it actually uses rather than only the company.
    effective_company = scope.get("company") or filters.get("company")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    fiscal_year_filter = filters.get("fiscal_year")
    if explicitly_selected_fiscal_year is None:
        # Fall back to the legacy marker captured before normalization, then to
        # presence-based inference for legacy callers.
        if legacy_marker is not None:
            explicitly_selected_fiscal_year = bool(cint(legacy_marker))
        else:
            explicitly_selected_fiscal_year = bool(fiscal_year_filter)
    else:
        explicitly_selected_fiscal_year = bool(explicitly_selected_fiscal_year)

    if not fiscal_year_filter and (not from_date or not to_date) and effective_company:
        try:
            from erpnext.accounts.utils import get_fiscal_year as _get_fy

            fy = _get_fy(date=getdate(nowdate()), company=effective_company)
        except frappe.ValidationError:
            frappe.throw(
                _("No active Fiscal Year found for company {0}.").format(effective_company),
                frappe.ValidationError,
            )
        except Exception as e:
            frappe.throw(
                _("Unable to resolve Fiscal Year for company {0}: {1}").format(effective_company, e),
                frappe.ValidationError,
            )
        else:
            if isinstance(fy, (tuple, list)) and fy:
                fiscal_year_filter = str(fy[0])
            elif isinstance(fy, str) and fy:
                fiscal_year_filter = fy
            else:
                frappe.throw(
                    _("No active Fiscal Year found for company {0}.").format(effective_company),
                    frappe.ValidationError,
                )

    if fiscal_year_filter:
        fy_start, fy_end = _fiscal_year_bounds(fiscal_year_filter, effective_company)
        if not fy_start or not fy_end:
            # If the FY was explicitly supplied, fail closed (mirrors compute_rows()).
            if explicitly_selected_fiscal_year:
                frappe.throw(
                    _("Unable to determine the boundaries of Fiscal Year {0}.").format(fiscal_year_filter),
                    frappe.ValidationError,
                )
            # Implicit resolution produced an unusable FY: drop it rather than
            # fabricate boundaries, but keep any user-supplied dates.
            fiscal_year_filter = None
        else:
            if not from_date:
                from_date = fy_start
            if not to_date:
                to_date = fy_end
            if from_date:
                from_date = max(getdate(from_date), fy_start)
            if to_date:
                to_date = min(getdate(to_date), fy_end)
        # Always record the resolved/selected reporting-period Fiscal Year for
        # date boundaries and reporting, but mark whether it was user-selected so
        # compute_rows() does not treat an implicit FY as a target-definition
        # filter. The marker is carried in both filters and scope so it survives
        # enqueueing of the background job.
        if fiscal_year_filter:
            filters["fiscal_year"] = fiscal_year_filter
            scope["fiscal_year"] = fiscal_year_filter
    if from_date:
        from_date = getdate(from_date)
        filters["from_date"] = str(from_date)
        scope["from_date"] = str(from_date)
    if to_date:
        to_date = getdate(to_date)
        filters["to_date"] = str(to_date)
        scope["to_date"] = str(to_date)

    period = cstr(filters.get("period") or "").strip()
    scope["period"] = period or "Monthly"
    if filters.get("target_metric"):
        scope["target_metric"] = filters["target_metric"]

    unsupported_narrowing = [
        k for k in ("item_group", "item_code", "sales_person", "sales_partner", "achievement_status")
        if filters.get(k)
    ]
    if unsupported_narrowing:
        frappe.throw(
            _("Unsupported rebuild filter(s): {0}. Rebuild supports company/plan/fiscal year/date/period/target metric/beneficiary scope only.").format(
                ", ".join(sorted(unsupported_narrowing))
            )
        )

    return scope


# Public aliases for the canonical shared COGS resolver.
# resolve_posted_cost is defined above as the numeric wrapper over resolve_posted_cost_result.
# Keep private alias pointing to public wrapper for backward-compatible internal callers.
_resolve_posted_cost = resolve_posted_cost
sum_outgoing_sle_cost = _sum_outgoing_sle_cost


def _number_card_target_rows(filters=None):
    _assert_target_performance_read_access()
    filters = _normalize_report_filters(filters)
    # Default to active company context when not supplied.
    if not filters.get("company") and filters.get("commission_plan"):
        try:
            filters["company"] = frappe.db.get_value("Commission Plan", filters.get("commission_plan"), "company")
        except Exception:
            pass
    if not filters.get("company"):
        filters["company"] = frappe.defaults.get_user_default("Company")
    if not filters.get("company"):
        return []
    return compute_rows(filters)


@frappe.whitelist()
def number_card_active_targets(filters=None):
    rows = _number_card_target_rows(filters)
    # Count distinct targets (a target expands into multiple period rows).
    return len({cstr(r.get("commission_target")) for r in rows if r.get("commission_target")})


@frappe.whitelist()
def number_card_achieved_targets(filters=None):
    rows = _number_card_target_rows(filters)
    return len(
        {
            cstr(r.get("commission_target"))
            for r in rows
            if cstr(r.get("status")) == "Achieved" and r.get("commission_target")
        }
    )


@frappe.whitelist()
def number_card_at_risk_targets(filters=None):
    rows = _number_card_target_rows(filters)
    return len(
        {
            cstr(r.get("commission_target"))
            for r in rows
            if cstr(r.get("status")) == "At Risk" and r.get("commission_target")
        }
    )


@frappe.whitelist()
def number_card_not_started_targets(filters=None):
    rows = _number_card_target_rows(filters)
    return len(
        {
            cstr(r.get("commission_target"))
            for r in rows
            if cstr(r.get("status")) == "Not Started" and r.get("commission_target")
        }
    )


@frappe.whitelist()
def number_card_incomplete_targets(filters=None):
    rows = _number_card_target_rows(filters)
    # Count distinct targets (a target expands into multiple period rows),
    # consistently with the sibling number cards.
    return len(
        {
            cstr(r.get("commission_target"))
            for r in rows
            if cint(r.get("incomplete")) and r.get("commission_target")
        }
    )


@frappe.whitelist()
def number_card_average_target_achievement(filters=None):
    """Average achievement % across rows with a defined target and compatible metric scope.

    Returns a distinct state for no eligible data, mixed/incompatible scope, and genuine 0%.
    """
    rows = _number_card_target_rows(filters)
    eligible = [r for r in rows if not cint(r.get("incomplete")) and flt(r.get("target")) > 0]
    if not eligible:
        return {"value": None, "fieldtype": "Percent"}

    metrics = {cstr(r.get("target_metric")) for r in eligible}
    units = {cstr(r.get("currency_or_uom")) for r in eligible}
    # If mixed metric or mixed unit, do not fabricate a combined average.
    if len(metrics) != 1 or len(units) != 1:
        return {"value": _("Mixed"), "fieldtype": "Data"}

    total_actual = sum(flt(r.get("actual")) for r in eligible)
    total_target = sum(flt(r.get("target")) for r in eligible)
    return {
        "value": flt((total_actual / total_target * 100.0) if total_target else 0.0, 2),
        "fieldtype": "Percent",
    }

"""Normalized source facts for target measurement (Stage 6).

Adapters turn an ERPNext source document into an immutable fact contract.
They never write target progress events, collection allocation events or
Commission Entries: the single target-progress service decides what to
persist. Adding a source means adding an adapter here, never another writer.
"""

from frappe.utils import flt

SOURCE_SALES_INVOICE = "Sales Invoice"
SOURCE_POS_INVOICE = "POS Invoice"

SUPPORTED_SOURCES = (SOURCE_SALES_INVOICE, SOURCE_POS_INVOICE)


def _get(obj, fieldname, default=None):
    if obj is None:
        return default
    getter = getattr(obj, "get", None)
    if callable(getter):
        return getter(fieldname, default)
    return getattr(obj, fieldname, default)


def normalize_invoice_fact(doc, company_currency_resolver=None):
    """Immutable item facts of one Sales or POS Invoice.

    Returns plain data (a dict holding a tuple of item dicts), never document
    objects. The tuple is a detached copy, not a deep-frozen structure:
    consumers must treat it as read-only.

    ``company_currency_resolver`` should be the site resolver
    (Company.default_currency) at adaptation time. ``base_net_amount`` is a
    company-currency amount, so its currency is frozen here and never
    re-derived from a later Company lookup.
    """
    doctype = _get(doc, "doctype")
    if doctype not in SUPPORTED_SOURCES:
        raise ValueError("Unsupported target source {0}.".format(doctype))
    company = _get(doc, "company")
    company_currency = _get(doc, "company_currency")
    if not company_currency and company and company_currency_resolver:
        company_currency = company_currency_resolver(company)
    items = []
    for item in _get(doc, "items") or []:
        items.append(
            {
                "source_row": _get(item, "name"),
                "item_code": _get(item, "item_code"),
                "item_group": _get(item, "item_group"),
                "qty": flt(_get(item, "qty")),
                "uom": _get(item, "uom") or _get(item, "stock_uom"),
                "net_amount": flt(_get(item, "net_amount")),
                "base_net_amount": flt(_get(item, "base_net_amount")),
            }
        )
    return {
        "source_doctype": doctype,
        "source_document": _get(doc, "name"),
        "posting_date": str(_get(doc, "posting_date") or ""),
        "company": company,
        "currency": _get(doc, "currency"),
        "company_currency": company_currency,
        "is_return": bool(_get(doc, "is_return")),
        "return_against": _get(doc, "return_against"),
        "items": tuple(items),
    }


def normalize_payment_fact(doc):
    """Immutable allocation facts of one customer receipt (Payment Entry).

    ``allocated_amount_currency`` is the party-account currency the allocated
    amounts are expressed in (the receivable account of a Receive entry),
    never the deposit account's currency. The deposit currency is kept
    separately. Plain data, sorted by invoice and reference.
    """
    if _get(doc, "doctype") != "Payment Entry":
        raise ValueError(
            "Unsupported target source {0}.".format(_get(doc, "doctype"))
        )
    if _get(doc, "payment_type") != "Receive":
        raise ValueError("Only Receive Payment Entries allocate customer collections.")
    allocated_currency = _get(doc, "party_account_currency") or _get(
        doc, "paid_from_account_currency"
    )
    if not allocated_currency:
        # Never return allocated amounts under an unknown currency.
        raise ValueError("The payment allocation currency is unknown.")
    references = []
    for ref in _get(doc, "references") or []:
        if _get(ref, "reference_doctype") != "Sales Invoice":
            continue
        references.append(
            {
                "payment_reference": _get(ref, "name"),
                "invoice": _get(ref, "reference_name"),
                "allocated_amount": flt(_get(ref, "allocated_amount")),
                "outstanding_amount": flt(_get(ref, "outstanding_amount")),
                "exchange_rate": flt(_get(ref, "exchange_rate")),
            }
        )
    references.sort(key=lambda row: (row["invoice"] or "", row["payment_reference"] or ""))
    return {
        "source_doctype": _get(doc, "doctype"),
        "source_document": _get(doc, "name"),
        "posting_date": str(_get(doc, "posting_date") or ""),
        "company": _get(doc, "company"),
        "party": _get(doc, "party"),
        "allocated_amount_currency": allocated_currency,
        "deposit_account_currency": _get(doc, "paid_to_account_currency"),
        "references": tuple(references),
    }

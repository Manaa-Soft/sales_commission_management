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


def normalize_invoice_fact(doc):
    """Immutable item facts of one Sales or POS Invoice.

    Returns plain data (a dict holding a tuple of item dicts), never document
    objects, so a later write cannot silently follow a mutated document.
    """
    doctype = _get(doc, "doctype")
    if doctype not in SUPPORTED_SOURCES:
        raise ValueError("Unsupported target source {0}.".format(doctype))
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
        "company": _get(doc, "company"),
        "currency": _get(doc, "currency"),
        "is_return": bool(_get(doc, "is_return")),
        "return_against": _get(doc, "return_against"),
        "items": tuple(items),
    }

"""Hook adapter for collection-event reversal (avoids package-path issues)."""


def create_collection_return_reversals(doc, method=None):
    from sales_commission_management.sales_performance import collection_event_reversal as cer

    return cer.create_collection_return_reversals(doc, method=method)


def _ensure_collection_return_cancel_allowed(doc, method=None):
    from sales_commission_management.sales_performance import collection_event_reversal as cer

    return cer._ensure_collection_return_cancel_allowed(doc, method=method)
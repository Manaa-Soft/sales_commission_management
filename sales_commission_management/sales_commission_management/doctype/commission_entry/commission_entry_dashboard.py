from frappe import _


def get_data():
    """Dashboard connections for Commission Entry."""
    import frappe

    internal_links = {
        "Commission Settlement": ["entries", "commission_ledger_entry"],
        "Commission Accrual Batch": ["entries", "commission_ledger_entry"],
    }
    return {
        "fieldname": "name",
        "internal_links": internal_links,
        "transactions": [
            {"label": _("Settlement & Payout"), "items": ["Commission Settlement", "Commission Payout Event"]},
            {"label": _("Accrual"), "items": ["Commission Accrual Batch"]},
        ],
    }

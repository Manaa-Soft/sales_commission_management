from frappe import _


def get_data():
    """Dashboard connections for Commission Plan."""
    return {
        "fieldname": "name",
        "transactions": [
            {"label": _("Commission"), "items": ["Commission Entry"]},
        ],
    }

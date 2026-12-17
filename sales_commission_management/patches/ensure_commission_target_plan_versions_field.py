import frappe


def execute():
    """Ensure the commission_target_plan_versions custom field exists.

    The frozen target-plan version set is persisted with the invoice when its
    target evidence is first generated, so replay, repair and returns never
    rediscover today's applicable plans. Idempotent.
    """
    for _dt in ("Sales Invoice", "POS Invoice"):
        if not frappe.db.exists(
            "Custom Field",
            {"dt": _dt, "fieldname": "commission_target_plan_versions"},
        ):
            frappe.get_doc(
                {
                    "doctype": "Custom Field",
                    "dt": _dt,
                    "fieldname": "commission_target_plan_versions",
                    "label": "Commission Target Plan Versions",
                    "fieldtype": "Long Text",
                    "hidden": 1,
                    "read_only": 1,
                    "no_copy": 1,
                    "print_hide": 1,
                    "description": (
                        "Frozen target plan versions used for target progress "
                        "evidence. Never rewritten."
                    ),
                }
            ).insert(ignore_permissions=True)

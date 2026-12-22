"""Read-only diagnostic for one Performance Target (Phase 3).

Uses the authoritative performance_measurement service. No second calculation
path; no Commission Target Progress/Entry dependency.
"""

import frappe
from frappe import _

from sales_commission_management.sales_performance.performance_measurement import (
    _assert_performance_target_access,
    _measure_performance_target,
    _sanitize_measurement_result_for_user,
)


def execute(filters=None):
    filters = frappe._dict(filters or {})
    columns = [
        {"label": _("Field"), "fieldname": "field", "fieldtype": "Data", "width": 220},
        {"label": _("Value"), "fieldname": "value", "fieldtype": "Data", "width": 500},
    ]
    if not filters.get("performance_target"):
        return columns, []

    frappe.only_for(
        (
            "System Manager",
            "Sales Performance Manager",
            "Sales Performance User",
            "Commission Manager",
            "Accounts Manager",
        )
    )
    _assert_performance_target_access(filters.performance_target, ptype="read")
    result = _sanitize_measurement_result_for_user(
        _measure_performance_target(filters.performance_target, filters.get("as_of_cutoff"))
    )
    data = []
    for key in [
        "performance_target", "target_version", "as_of_cutoff", "coverage_status",
        "measurement_status", "achieved_amount", "achieved_quantity", "currency", "uom",
    ]:
        data.append({"field": key, "value": result.get(key)})
    for i, diag in enumerate(result.get("diagnostics") or [], 1):
        data.append({
            "field": f"diagnostic_{i}",
            "value": f"{diag.get('reason_code')} | {diag.get('source_doctype')} {diag.get('source_document')} {diag.get('source_row')} | {diag.get('resolution_status')} | {diag.get('message','')}".strip(),
        })
    return columns, data

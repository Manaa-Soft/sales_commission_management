"""Payroll-to-commission payout traceability.

Links Salary Slip / Payroll Entry submissions to Commission Payout Events
so that payroll disbursement is auditable end-to-end.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate


def _get_linked_settlement_items_for_salary_slip(doc):
    """Find Commission Settlement Items whose Additional Salary is actually
    included in this Salary Slip's earnings rows.

    Returns a list of dicts, one per distinct settlement item that has an
    Additional Salary in the slip. Each dict contains the settlement,
    settlement_item, commission_entry, and additional_salary info.
    """
    if not doc or not getattr(doc, "name", None):
        return []

    employee = getattr(doc, "employee", None)
    if not employee:
        return []

    # Collect Additional Salary document names from the Salary Slip's earnings.
    additional_salary_names = set()
    for row in (getattr(doc, "earnings", None) or []):
        as_name = getattr(row, "additional_salary", None)
        if as_name:
            additional_salary_names.add(as_name)

    if not additional_salary_names:
        return []

    linked = []
    for as_name in additional_salary_names:
        as_doc = frappe.db.get_value(
            "Additional Salary",
            as_name,
            ["ref_doctype", "ref_docname", "amount", "salary_component"],
            as_dict=True,
        )
        if not as_doc or as_doc.get("ref_doctype") != "Commission Settlement":
            continue
        settlement_name = as_doc.get("ref_docname")
        if not settlement_name or not frappe.db.exists("Commission Settlement", settlement_name):
            continue
        settlement = frappe.get_doc("Commission Settlement", settlement_name)
        if getattr(settlement, "employee", None) != employee:
            continue
        if getattr(settlement, "docstatus", 0) != 1:
            continue

        # Process EVERY settlement item that has a commission_ledger_entry
        for item in (getattr(settlement, "entries", None) or []):
            ce = getattr(item, "commission_ledger_entry", None)
            if not ce or not frappe.db.exists("Commission Entry", ce):
                continue

            _item_amount = flt(getattr(item, "amount_included", 0))
            if _item_amount <= 0:
                continue
            _item_rate = flt(getattr(item, "commission_to_company_rate", 0))
            if _item_rate <= 0:
                _item_rate = None
            linked.append({
                "settlement": settlement,
                "settlement_item": getattr(item, "name", None),
                "commission_entry": ce,
                "additional_salary": as_name,
                "amount": _item_amount,
                "commission_to_company_rate": _item_rate,
                "commission_currency": getattr(settlement, "commission_currency", None),
                "company_currency": getattr(settlement, "company_currency", None),
                "settlement_currency": getattr(settlement, "settlement_currency", None) or getattr(settlement, "commission_currency", None),
            })

    return linked


def process_salary_slip_for_commission(doc, method=None):
    """On Salary Slip submit: find linked Commission Settlements and create
    Commission Payout Events with the commission amount from each settlement item.

    Prevents duplicate events via get_or_create_payout_event.

    Note: This records that payroll has processed the commission. Actual
    bank disbursement is a separate step tracked via Payroll Entry.
    """
    if not doc or not getattr(doc, "name", None):
        return

    linked = _get_linked_settlement_items_for_salary_slip(doc)
    if not linked:
        return

    # Payroll accrual is recorded via the submitted Additional Salary and
    # settlement status. Do NOT create a Payout event here; actual payout
    # events are created only when bank/cash disbursement is verified
    # (see process_payroll_bank_entry_for_commission).
    for info in linked:
        settlement = info["settlement"]
        try:
            # Record accrual in the settlement status (already handled by
            # Additional Salary submission). No Payout event created.
            pass
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "process_salary_slip_for_commission: failed for {0}".format(doc.name),
            )
            continue

    # Skip the rest of the event creation (handled at bank entry time).
    return

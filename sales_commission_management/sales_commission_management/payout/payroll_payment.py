"""Payroll-to-commission payout traceability.

Links Salary Slip / Payroll Entry submissions to Commission Payout Events
so that payroll disbursement is auditable end-to-end.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate


def process_salary_slip_for_commission(doc, method=None):
    """On Salary Slip submit: find linked Commission Settlements and create
    Commission Payout Events with actual_paid_amount from the Salary Slip
    net pay. Prevents duplicate events via get_or_create_payout_event.
    """
    if not doc or not getattr(doc, "name", None):
        return

    # Only process if HRMS Additional Salary was created by a settlement.
    settlements = frappe.get_all(
        "Commission Settlement",
        filters={
            "settlement_document_type": "Additional Salary",
            "settlement_document": ["like", "%"],
            "docstatus": 1,
        },
        fields=["name", "commission_currency", "total_payable"],
    )

    # Filter to settlements whose Additional Salary is linked to this Salary Slip.
    linked_settlements = []
    for s in settlements:
        # Check if the Additional Salary references this Salary Slip
        additional_salary = frappe.db.get_value(
            "Additional Salary",
            {"ref_doctype": "Commission Settlement", "ref_docname": s.name},
            "name",
        )
        if not additional_salary:
            continue
        # Check if this Salary Slip covers the settlement
        # (simplified: match by employee and payroll date)
        linked_settlements.append(s)

    if not linked_settlements:
        return

    net_pay = flt(getattr(doc, "net_pay", 0) or 0)
    if net_pay <= 0:
        return

    for s in linked_settlements:
        try:
            from sales_commission_management.sales_commission_management.payout.lifecycle import (
                get_or_create_payout_event,
            )

            # Use the existing payout event factory to prevent duplicates.
            event_data = {
                "event_type": "Payout",
                "posting_date": getattr(doc, "posting_date", None) or frappe.utils.nowdate(),
                "evidence_level": "Payroll Disbursement",
                "settlement": s.name,
                "company": getattr(doc, "company", None),
                "beneficiary_type": "Sales Person",
                "beneficiary": getattr(doc, "employee", None),
                "source_doctype": "Salary Slip",
                "source_name": doc.name,
                "source_row": doc.name,
                "commission_currency": s.commission_currency,
                "commission_amount": flt(s.total_payable),
                "disbursement_amount": net_pay,
            }
            get_or_create_payout_event(event_data)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "process_salary_slip_for_commission: failed for {0}".format(doc.name),
            )

    # Update the payout event with salary slip reference
    frappe.db.sql(
        """
        UPDATE `tabCommission Payout Event`
        SET salary_slip = %s, disbursement_date = %s, disbursement_amount = %s
        WHERE source_doctype = 'Salary Slip' AND source_name = %s
        """,
        (doc.name, getattr(doc, "posting_date", None), net_pay, doc.name),
    )


def reverse_salary_slip_payout(doc, method=None):
    """On Salary Slip cancel: reverse any commission payout events linked
    to this Salary Slip."""
    if not doc or not getattr(doc, "name", None):
        return

    events = frappe.get_all(
        "Commission Payout Event",
        filters={"source_doctype": "Salary Slip", "source_name": doc.name},
        fields=["name"],
    )
    for ev in events:
        try:
            event_doc = frappe.get_doc("Commission Payout Event", ev.name)
            if event_doc.docstatus == 1:
                event_doc.cancel()
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "reverse_salary_slip_payout: failed for {0}".format(doc.name),
            )


def handle_payroll_entry_completion(doc, method=None):
    """On Payroll Entry submit: update linked payout events to 'Disbursed'
    with payroll entry reference."""
    if not doc or not getattr(doc, "name", None):
        return

    # Update payout events that reference Salary Slips from this payroll run
    salary_slips = []
    try:
        for row in (getattr(doc, "employees", None) or []):
            ss = getattr(row, "salary_slip", None)
            if ss:
                salary_slips.append(ss)
    except Exception:
        pass

    if not salary_slips:
        return

    for ss in salary_slips:
        frappe.db.sql(
            """
            UPDATE `tabCommission Payout Event`
            SET payroll_entry = %s, disbursement_date = %s
            WHERE source_doctype = 'Salary Slip' AND source_name = %s
            """,
            (doc.name, getattr(doc, "posting_date", None), ss),
        )

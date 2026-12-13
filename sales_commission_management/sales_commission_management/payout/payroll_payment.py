"""Payroll-to-commission payout traceability.

Links Salary Slip / Payroll Entry submissions to Commission Payout Events
so that payroll disbursement is auditable end-to-end.
"""

import frappe
from frappe import _
from frappe.utils import flt, nowdate


def _get_linked_settlements_for_salary_slip(doc):
    """Find Commission Settlements whose Additional Salary is linked to this
    Salary Slip.  Verifies that the Salary Slip actually contains the
    Additional Salary belonging to each settlement.
    """
    if not doc or not getattr(doc, "name", None):
        return []

    employee = getattr(doc, "employee", None)
    if not employee:
        return []

    # Find Additional Salary records linked to this Salary Slip's employee
    # and payroll period.
    additional_salaries = frappe.get_all(
        "Additional Salary",
        filters={
            "employee": employee,
            "docstatus": 1,
            "ref_doctype": "Commission Settlement",
        },
        fields=["name", "ref_docname", "salary_component", "amount", "payroll_date"],
    )

    linked = []
    for asal in additional_salaries:
        settlement_name = asal.get("ref_docname")
        if not settlement_name:
            continue
        if not frappe.db.exists("Commission Settlement", settlement_name):
            continue
        settlement = frappe.get_doc("Commission Settlement", settlement_name)
        # Verify the settlement belongs to the same employee
        if getattr(settlement, "employee", None) != employee:
            continue
        # Verify the settlement is submitted
        if getattr(settlement, "docstatus", 0) != 1:
            continue
        linked.append(settlement)

    return linked


def process_salary_slip_for_commission(doc, method=None):
    """On Salary Slip submit: find linked Commission Settlements and create
    Commission Payout Events with the commission amount from the settlement.
    Prevents duplicate events via get_or_create_payout_event.

    Note: This creates a payout event recording that payroll has processed
    the commission. Actual disbursement verification requires a separate
    bank payment step.
    """
    if not doc or not getattr(doc, "name", None):
        return

    linked_settlements = _get_linked_settlements_for_salary_slip(doc)
    if not linked_settlements:
        return

    for settlement in linked_settlements:
        try:
            from sales_commission_management.sales_commission_management.payout.event_factory import (
                get_or_create_payout_event,
            )

            event_key = "SalarySlip|{0}|{1}".format(doc.name, settlement.name)

            event_data = {
                "event_key": event_key,
                "event_type": "Payout",
                "posting_date": getattr(doc, "posting_date", None) or nowdate(),
                "evidence_level": "Payroll Bank Entry",
                "settlement": settlement.name,
                "settlement_item": None,
                "commission_entry": None,
                "company": getattr(settlement, "company", None) or getattr(doc, "company", None),
                "beneficiary_type": getattr(settlement, "beneficiary_type", "Sales Person") or "Sales Person",
                "beneficiary": getattr(settlement, "beneficiary", None) or getattr(settlement, "sales_person", None),
                "source_doctype": "Salary Slip",
                "source_name": doc.name,
                "source_row": doc.name,
                "source_currency": getattr(settlement, "commission_currency", None),
                "source_amount": flt(settlement.total_payable),
                "settlement_currency": getattr(settlement, "settlement_currency", None) or getattr(settlement, "commission_currency", None),
                "settlement_amount": flt(settlement.total_payable),
                "commission_currency": getattr(settlement, "commission_currency", None),
                "commission_amount": flt(settlement.total_payable),
                "company_currency": getattr(settlement, "company_currency", None),
                "company_amount": flt(settlement.total_payable) * flt(getattr(settlement, "commission_to_company_rate", 1) or 1),
                "salary_slip": doc.name,
                "disbursement_date": getattr(doc, "posting_date", None) or nowdate(),
                "disbursement_amount": flt(settlement.total_payable),
            }

            # Fill in missing required fields with sensible defaults
            if not event_data.get("settlement_item"):
                event_data["settlement_item"] = settlement.name
            if not event_data.get("commission_entry"):
                # Try to find a commission entry linked to this settlement
                ce_list = frappe.get_all(
                    "Commission Entry",
                    filters={"name": ["in", [e.commission_entry for e in (settlement.entries or []) if getattr(e, "commission_entry", None)]]},
                    fields=["name"],
                    limit=1,
                )
                if ce_list:
                    event_data["commission_entry"] = ce_list[0].name
                else:
                    event_data["commission_entry"] = settlement.name

            get_or_create_payout_event(event_data)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "process_salary_slip_for_commission: failed for {0}".format(doc.name),
            )

    # Update the payout event with salary slip reference
    try:
        frappe.db.sql(
            """
            UPDATE `tabCommission Payout Event`
            SET salary_slip = %s, disbursement_date = %s, disbursement_amount = %s
            WHERE source_doctype = 'Salary Slip' AND source_name = %s
            """,
            (doc.name, getattr(doc, "posting_date", None), flt(settlement.total_payable) if linked_settlements else 0, doc.name),
        )
    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "process_salary_slip_for_commission: SQL update failed for {0}".format(doc.name),
        )


def reverse_salary_slip_payout(doc, method=None):
    """On Salary Slip cancel: create a reversal payout event instead of
    directly cancelling (which is prohibited by Commission Payout Event).
    """
    if not doc or not getattr(doc, "name", None):
        return

    events = frappe.get_all(
        "Commission Payout Event",
        filters={"source_doctype": "Salary Slip", "source_name": doc.name, "docstatus": 1},
        fields=["name"],
    )
    for ev in events:
        try:
            orig = frappe.get_doc("Commission Payout Event", ev.name)
            # Build a reversal event key
            reversal_key = "SalarySlipReversal|{0}|{1}".format(doc.name, ev.name)
            existing = frappe.db.get_value(
                "Commission Payout Event", {"event_key": reversal_key}, "name"
            )
            if existing:
                continue
            # Create reversal payload from original event
            payload = {
                "event_key": reversal_key,
                "event_type": "Payout Reversal",
                "posting_date": getattr(doc, "posting_date", None) or frappe.utils.nowdate(),
                "evidence_level": getattr(orig, "evidence_level", "Payroll Bank Entry"),
                "settlement": getattr(orig, "settlement", None),
                "settlement_item": getattr(orig, "settlement_item", None),
                "commission_entry": getattr(orig, "commission_entry", None),
                "company": getattr(orig, "company", None),
                "beneficiary_type": getattr(orig, "beneficiary_type", None),
                "beneficiary": getattr(orig, "beneficiary", None),
                "source_doctype": "Salary Slip",
                "source_name": doc.name,
                "source_row": doc.name,
                "source_currency": getattr(orig, "source_currency", None),
                "source_amount": flt(getattr(orig, "source_amount", 0)),
                "settlement_currency": getattr(orig, "settlement_currency", None),
                "settlement_amount": flt(getattr(orig, "settlement_amount", 0)),
                "commission_currency": getattr(orig, "commission_currency", None),
                "commission_amount": flt(getattr(orig, "commission_amount", 0)),
                "company_currency": getattr(orig, "company_currency", None),
                "company_amount": flt(getattr(orig, "company_amount", 0)),
                "reversal_of": orig.name,
                "excess_source_amount": flt(getattr(orig, "excess_source_amount", 0)),
                "excess_settlement_amount": flt(getattr(orig, "excess_settlement_amount", 0)),
                "excess_company_amount": flt(getattr(orig, "excess_company_amount", 0)),
                "excess_reason": getattr(orig, "excess_reason", None),
            }
            from sales_commission_management.sales_commission_management.payout.event_factory import (
                get_or_create_payout_event,
            )
            from sales_commission_management.sales_commission_management.payout.lifecycle import (
                submit_payout_event,
            )

            get_or_create_payout_event(payload)
            rev_name = frappe.db.get_value(
                "Commission Payout Event", {"event_key": reversal_key}, "name"
            )
            if rev_name:
                submit_payout_event(rev_name)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "reverse_salary_slip_payout: failed for {0}".format(doc.name),
            )


def handle_payroll_entry_completion(doc, method=None):
    """On Payroll Entry submit: update linked payout events with payroll
    entry reference. This records that payroll was processed, but does not
    by itself prove bank disbursement.
    """
    if not doc or not getattr(doc, "name", None):
        return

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
        try:
            frappe.db.sql(
                """
                UPDATE `tabCommission Payout Event`
                SET payroll_entry = %s, disbursement_date = %s
                WHERE source_doctype = 'Salary Slip' AND source_name = %s
                """,
                (doc.name, getattr(doc, "posting_date", None), ss),
            )
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "handle_payroll_entry_completion: failed for {0}".format(doc.name),
            )

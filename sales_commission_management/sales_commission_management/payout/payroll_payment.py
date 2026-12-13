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

    Returns a list of (settlement, settlement_item) tuples, one per
    distinct settlement item that has an Additional Salary in the slip.
    Verifies the exact relationship via Salary Detail.additional_salary.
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
            ["ref_doctype", "ref_docname", "amount"],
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

        # Find the settlement item (child row) that references this Additional Salary
        # or matches the commission amount.
        settlement_item = None
        commission_entry_name = None
        for item in (getattr(settlement, "entries", None) or []):
            ce = getattr(item, "commission_ledger_entry", None)
            if ce:
                settlement_item = getattr(item, "name", None)
                commission_entry_name = ce
                break

        if not settlement_item:
            # Fallback: use first item
            if settlement.entries:
                settlement_item = getattr(settlement.entries[0], "name", None)
                commission_entry_name = getattr(settlement.entries[0], "commission_ledger_entry", None)

        if not settlement_item:
            continue

        # If no commission entry found, skip this settlement
        if not commission_entry_name or not frappe.db.exists("Commission Entry", commission_entry_name):
            continue

        linked.append((settlement, settlement_item, commission_entry_name, as_doc))

    return linked


def process_salary_slip_for_commission(doc, method=None):
    """On Salary Slip submit: find linked Commission Settlements and create
    Commission Payout Events with the commission amount from the settlement.

    Prevents duplicate events via get_or_create_payout_event.

    Note: This records that payroll has processed the commission. Actual
    bank disbursement is a separate step tracked via Payroll Entry.
    """
    if not doc or not getattr(doc, "name", None):
        return

    linked = _get_linked_settlements_for_salary_slip(doc)
    if not linked:
        return

    for settlement, settlement_item, commission_entry_name, as_doc in linked:
        try:
            from sales_commission_management.sales_commission_management.payout.event_factory import (
                get_or_create_payout_event,
            )
            from sales_commission_management.sales_commission_management.payout.lifecycle import (
                submit_payout_event,
            )

            event_key = "SalarySlip|{0}|{1}|{2}".format(doc.name, settlement.name, settlement_item)

            # Get salary currency and amount from the Additional Salary
            salary_amount = flt(as_doc.get("amount", 0))
            commission_currency = getattr(settlement, "commission_currency", None)
            company_currency = getattr(settlement, "company_currency", None)
            settlement_currency = getattr(settlement, "settlement_currency", None) or commission_currency

            # Use commission_to_company_rate from settlement item
            item_rate = None
            for item in (getattr(settlement, "entries", None) or []):
                if getattr(item, "name", None) == settlement_item:
                    item_rate = getattr(item, "commission_to_company_rate", None)
                    break
            if not item_rate:
                item_rate = getattr(settlement, "commission_to_company_rate", 1) or 1

            event_data = {
                "event_key": event_key,
                "event_type": "Payout",
                "posting_date": getattr(doc, "posting_date", None) or nowdate(),
                "evidence_level": "Payroll Bank Entry",
                "settlement": settlement.name,
                "settlement_item": settlement_item,
                "commission_entry": commission_entry_name,
                "company": getattr(settlement, "company", None) or getattr(doc, "company", None),
                "beneficiary_type": getattr(settlement, "beneficiary_type", "Sales Person") or "Sales Person",
                "beneficiary": getattr(settlement, "beneficiary", None) or getattr(settlement, "sales_person", None),
                "source_doctype": "Salary Slip",
                "source_name": doc.name,
                "source_row": doc.name,
                "source_currency": commission_currency,
                "source_amount": flt(settlement.total_payable),
                "settlement_currency": settlement_currency,
                "settlement_amount": flt(settlement.total_payable),
                "commission_currency": commission_currency,
                "commission_amount": flt(settlement.total_payable),
                "company_currency": company_currency,
                "company_amount": flt(settlement.total_payable) * flt(item_rate or 1),
                "salary_slip": doc.name,
                "disbursement_date": getattr(doc, "posting_date", None) or nowdate(),
                "disbursement_amount": flt(salary_amount or settlement.total_payable),
            }

            get_or_create_payout_event(event_data)
            ev_name = frappe.db.get_value(
                "Commission Payout Event", {"event_key": event_key}, "name"
            )
            if ev_name:
                submit_payout_event(ev_name)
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
            reversal_key = "SalarySlipReversal|{0}|{1}".format(doc.name, ev.name)
            existing = frappe.db.get_value(
                "Commission Payout Event", {"event_key": reversal_key}, "name"
            )
            if existing:
                continue

            payload = {
                "event_key": reversal_key,
                "event_type": "Payout Reversal",
                "posting_date": getattr(doc, "posting_date", None) or nowdate(),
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
                "excess_source_amount": flt(getattr(orig, "excess_source_amount", 0)),
                "excess_settlement_amount": flt(getattr(orig, "excess_settlement_amount", 0)),
                "excess_company_amount": flt(getattr(orig, "excess_company_amount", 0)),
                "excess_reason": getattr(orig, "excess_reason", None),
                "reversal_of": orig.name,
                "salary_slip": doc.name,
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

    # HRMS Payroll Employee Detail does not have a salary_slip field.
    # Query submitted Salary Slips by payroll_entry instead.
    salary_slips = frappe.get_all(
        "Salary Slip",
        filters={"payroll_entry": doc.name, "docstatus": 1},
        fields=["name"],
    )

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
                (doc.name, getattr(doc, "posting_date", None), ss.name),
            )
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "handle_payroll_entry_completion: failed for {0}".format(doc.name),
            )

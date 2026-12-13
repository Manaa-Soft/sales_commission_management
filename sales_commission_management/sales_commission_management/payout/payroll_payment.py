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

    for info in linked:
        settlement = info["settlement"]
        try:
            from sales_commission_management.sales_commission_management.payout.event_factory import (
                get_or_create_payout_event,
            )
            from sales_commission_management.sales_commission_management.payout.lifecycle import (
                submit_payout_event,
            )

            event_key = "SalarySlip|{0}|{1}|{2}".format(
                doc.name, settlement.name, info["settlement_item"]
            )

            amount = info["amount"]
            rate = info["commission_to_company_rate"]
            comm_currency = info["commission_currency"]
            comp_currency = info["company_currency"]
            sett_currency = info["settlement_currency"]

            # Fail closed: require a valid commission-to-company rate.
            if flt(rate) <= 0:
                rate = None

            event_data = {
                "event_key": event_key,
                "event_type": "Payout",
                "posting_date": getattr(doc, "posting_date", None) or nowdate(),
                "evidence_level": "Payroll Accrued",
                "settlement": settlement.name,
                "settlement_item": info["settlement_item"],
                "commission_entry": info["commission_entry"],
                "company": getattr(settlement, "company", None) or getattr(doc, "company", None),
                "beneficiary_type": getattr(settlement, "beneficiary_type", "Sales Person") or "Sales Person",
                "beneficiary": getattr(settlement, "beneficiary", None) or getattr(settlement, "sales_person", None),
                "source_doctype": "Salary Slip",
                "source_name": doc.name,
                "source_row": doc.name,
                "source_currency": comm_currency,
                "source_amount": flt(amount),
                "settlement_currency": sett_currency,
                "settlement_amount": flt(amount),
                "commission_currency": comm_currency,
                "commission_amount": flt(amount),
                "company_currency": comp_currency,
                "company_amount": (flt(amount) * flt(rate)) if rate else None,
                "salary_slip": doc.name,
                "disbursement_date": getattr(doc, "posting_date", None) or nowdate(),
                "disbursement_amount": flt(amount),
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

    # Update payout events with salary slip reference (per-event amounts)
    try:
        for info in linked:
            frappe.db.sql(
                """
                UPDATE `tabCommission Payout Event`
                SET salary_slip = %s, disbursement_date = %s, disbursement_amount = %s
                WHERE source_doctype = 'Salary Slip' AND source_name = %s
                  AND settlement = %s
                  AND settlement_item = %s
                """,
                (doc.name, getattr(doc, "posting_date", None), info["amount"], doc.name, info["settlement"].name, info["settlement_item"]),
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
    entry reference and upgrade evidence level only when a verified
    bank/cash Journal Entry is linked to the Payroll Entry.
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
            # Check for a linked submitted bank/cash Journal Entry.
            bank_entry = frappe.db.get_value(
                "Journal Entry Account",
                {"reference_type": "Payroll Entry", "reference_name": doc.name},
                "parent",
            )
            evidence_level = "Payroll Accrued"
            if bank_entry:
                je_status = frappe.db.get_value("Journal Entry", bank_entry, "docstatus")
                voucher_type = frappe.db.get_value("Journal Entry", bank_entry, "voucher_type")
                if je_status == 1 and voucher_type in ("Bank Entry", "Cash Entry"):
                    evidence_level = "Payroll Bank Entry"
            frappe.db.sql(
                """
                UPDATE `tabCommission Payout Event`
                SET payroll_entry = %s, disbursement_date = %s, evidence_level = %s
                WHERE source_doctype = 'Salary Slip' AND source_name = %s
                """,
                (doc.name, getattr(doc, "posting_date", None), evidence_level, ss.name),
            )
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "handle_payroll_entry_completion: failed for {0}".format(doc.name),
            )

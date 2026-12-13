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

def process_payroll_bank_entry_for_commission(doc, method=None):
    """On Bank/Cash Journal Entry submit: find Payroll Entries referenced
    in the Journal Entry Account rows and create verified Payout events
    for linked Commission Settlements.

    This creates the actual Payout event only when bank disbursement
    has been verified, rather than at Salary Slip submission time.
    """
    if not doc or not getattr(doc, "name", None):
        return
    voucher_type = getattr(doc, "voucher_type", None)
    if voucher_type not in ("Bank Entry", "Cash Entry"):
        return
    if getattr(doc, "docstatus", 0) != 1:
        return

    company = getattr(doc, "company", None)
    posting_date = getattr(doc, "posting_date", None) or nowdate()

    # Find Payroll Entry references in Journal Entry Account rows.
    payroll_entries = set()
    for row in (getattr(doc, "accounts", None) or []):
        if getattr(row, "reference_type", None) == "Payroll Entry":
            pe_name = getattr(row, "reference_name", None)
            if pe_name and frappe.db.exists("Payroll Entry", pe_name):
                payroll_entries.add(pe_name)

    if not payroll_entries:
        return

    for pe_name in payroll_entries:
        try:
            pe_doc = frappe.get_doc("Payroll Entry", pe_name)
            if pe_doc.docstatus != 1:
                continue
            if company and getattr(pe_doc, "company", None) != company:
                continue

            # --- Disbursement allocation (P0-1) ---
            # Amount actually disbursed for this Payroll Entry through the
            # current Bank/Cash Journal Entry. Sum the rows that reference the
            # Payroll Entry; the row amount is the payroll payable debit (money
            # leaving the bank/payable) for that entry.
            current_pe_disbursed = 0.0
            for row in (getattr(doc, "accounts", None) or []):
                if getattr(row, "reference_type", None) == "Payroll Entry" and getattr(row, "reference_name", None) == pe_name:
                    _acct = getattr(row, "account", None)
                    _d = flt(getattr(row, "debit", 0))
                    # Fail closed: require matching payable account and positive debit.
                    # Do not accept credit rows as disbursements.
                    if _acct != getattr(pe_doc, "payroll_payable_account", None):
                        continue
                    if _d <= 0:
                        continue
                    current_pe_disbursed += _d
            if current_pe_disbursed <= 0:
                # No disbursement amount recorded for this entry; skip to avoid
                # overstating payout.
                continue

            # Fail closed: if there are multiple salary slips (employees) but
            # the JE rows do not identify individual employees (no party), we
            # cannot attribute disbursement per employee. Reject.
            _distinct_employees = set()
            for ss in (salary_slips or []):
                _emp = ss.get("employee") if isinstance(ss, dict) else getattr(ss, "employee", None)
                if _emp:
                    _distinct_employees.add(_emp)
            if len(_distinct_employees) > 1:
                _has_employee_party = False
                for row in (getattr(doc, "accounts", None) or []):
                    if getattr(row, "reference_type", None) == "Payroll Entry" and getattr(row, "reference_name", None) == pe_name:
                        if getattr(row, "party_type", None) == "Employee" and getattr(row, "party", None):
                            _has_employee_party = True
                            break
                if not _has_employee_party:
                    frappe.throw(
                        _("Cannot reconcile payroll disbursement for Payroll Entry {0}: "
                          "multiple employees but Journal Entry does not identify "
                          "individual employees.").format(pe_name)
                    )

            # Total payroll net for this Payroll Entry (sum of submitted slips).
            salary_slips = frappe.get_all(
                "Salary Slip",
                filters={"payroll_entry": pe_name, "docstatus": 1},
                fields=["name", "employee", "net_pay"],
            )
            total_pe_net = 0.0
            for ss in (salary_slips or []):
                _ss_net = flt(ss.get("net_pay") if isinstance(ss, dict) else getattr(ss, "net_pay", 0))
                _ss_curr = ss.get("currency") if isinstance(ss, dict) else getattr(ss, "currency", None)
                # Fail closed: require currency match with company currency.
                if _ss_curr and company and _ss_curr != frappe.get_cached_value("Company", company, "default_currency"):
                    frappe.throw(
                        _("Salary Slip {0} currency ({1}) does not match company currency.").format(
                            ss.get("name") if isinstance(ss, dict) else getattr(ss, "name", None), _ss_curr
                        )
                    )
                total_pe_net += _ss_net
            if total_pe_net <= 0:
                total_pe_net = 0.0

            # Prior disbursed payroll for this PE across OTHER submitted
            # Bank/Cash Journal Entries (excluding the current document).
            prior_pe_disbursed = 0.0
            prior_je_names = frappe.get_all(
                "Journal Entry",
                filters={
                    "company": company,
                    "docstatus": 1,
                    "voucher_type": ["in", ("Bank Entry", "Cash Entry")],
                },
                fields=["name"],
            ) if company else frappe.get_all(
                "Journal Entry",
                filters={"docstatus": 1, "voucher_type": ["in", ("Bank Entry", "Cash Entry")]},
                fields=["name"],
            )
            for pje in (prior_je_names or []):
                pje_name = pje.get("name") if isinstance(pje, dict) else getattr(pje, "name", None)
                if not pje_name or pje_name == doc.name:
                    continue
                try:
                    pje_doc = frappe.get_doc("Journal Entry", pje_name)
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "process_payroll_bank_entry: failed to load JE {0}".format(pje_name))
                    raise
                for row in (getattr(pje_doc, "accounts", None) or []):
                    if getattr(row, "reference_type", None) == "Payroll Entry" and getattr(row, "reference_name", None) == pe_name:
                        _acct = getattr(row, "account", None)
                        _d = flt(getattr(row, "debit", 0))
                        # Fail closed: require matching payable account and positive debit.
                        if _acct != getattr(pe_doc, "payroll_payable_account", None):
                            continue
                        if _d <= 0:
                            continue
                        prior_pe_disbursed += _d

            if total_pe_net <= 0:
                # Fail closed: cannot compute disbursement fraction without
                # a verified payroll net denominator.
                frappe.throw(
                    _("Cannot reconcile payroll disbursement for Payroll Entry {0}: "
                      "total payroll net is zero or unavailable.").format(pe_name)
                )
            fraction_before = min(1.0, prior_pe_disbursed / total_pe_net)
            fraction_after = min(1.0, (prior_pe_disbursed + current_pe_disbursed) / total_pe_net)
            incremental_fraction = max(0.0, fraction_after - fraction_before)
            if incremental_fraction <= 0:
                # Nothing new disbursed relative to prior state.
                continue

            for ss in salary_slips:
                ss_name = ss.get("name") if isinstance(ss, dict) else getattr(ss, "name", None)
                employee = ss.get("employee") if isinstance(ss, dict) else getattr(ss, "employee", None)
                if not ss_name:
                    continue

                # Reuse the existing linked settlement lookup.
                linked = _get_linked_settlement_items_for_salary_slip(
                    frappe.get_doc("Salary Slip", ss_name)
                )
                if not linked:
                    continue

                # Concurrency protection: lock every distinct Commission Settlement
                # touched by this disbursement (shared allocation identity) before
                # reading net paid / creating the next payout.
                _linked_sett_names = sorted({
                    getattr(
                        info.get("settlement") if isinstance(info, dict) else getattr(info, "settlement", None),
                        "name", None,
                    )
                    for info in (linked or [])
                } - {None})
                if _linked_sett_names:
                    # Fail closed: locking is mandatory for shared settlement
                    # allocation identity. A missing lock helper must abort the
                    # disbursement rather than silently proceeding unlocked.
                    from sales_commission_management.sales_commission_management.payout.supplier_payment import (
                        lock_commission_settlements,
                    )

                    lock_commission_settlements(_linked_sett_names)

                for info in linked:
                    settlement = info["settlement"]
                    try:
                        from sales_commission_management.sales_commission_management.payout.event_factory import (
                            get_or_create_payout_event,
                        )
                        from sales_commission_management.sales_commission_management.payout.lifecycle import (
                            submit_payout_event,
                        )

                        # Check if a verified Payout event already exists.
                        existing_key = "PayrollBankEntry|{0}|{1}|{2}".format(
                            doc.name, settlement.name, info["settlement_item"]
                        )
                        if frappe.db.exists("Commission Payout Event", {"event_key": existing_key}):
                            continue

                        item_amount = flt(info["amount"])
                        rate = info["commission_to_company_rate"]
                        comm_currency = info["commission_currency"]
                        comp_currency = info["company_currency"]
                        sett_currency = info["settlement_currency"]

                        # Fail closed: require valid rate and company amount.
                        if not rate or flt(rate) <= 0:
                            frappe.throw(_("Missing or invalid commission-to-company rate for settlement {0}.").format(settlement.name))

                        # Cumulative allocation / overpayment protection:
                        # net paid = submitted Payouts - submitted Payout Reversals.
                        already_paid = 0.0
                        prior_payouts = frappe.get_all(
                            "Commission Payout Event",
                            filters={
                                "settlement": settlement.name,
                                "settlement_item": info["settlement_item"],
                                "event_type": "Payout",
                                "docstatus": 1,
                            },
                            fields=["name", "commission_amount"],
                        )
                        for pev in (prior_payouts or []):
                            already_paid += flt(
                                pev.get("commission_amount") if isinstance(pev, dict) else getattr(pev, "commission_amount", 0)
                            )
                        prior_reversals = frappe.get_all(
                            "Commission Payout Event",
                            filters={
                                "settlement": settlement.name,
                                "settlement_item": info["settlement_item"],
                                "event_type": "Payout Reversal",
                                "docstatus": 1,
                            },
                            fields=["commission_amount", "reversal_of"],
                        )
                        for rev in (prior_reversals or []):
                            already_paid -= flt(
                                rev.get("commission_amount") if isinstance(rev, dict) else getattr(rev, "commission_amount", 0)
                            )
                        if already_paid < 0:
                            already_paid = 0.0
                        remaining = item_amount - already_paid
                        if remaining <= 0:
                            # Fully paid already; skip.
                            continue

                        # Scale the settlement item amount by the incremental
                        # disbursement fraction, then cap at remaining.
                        amount = flt(item_amount) * incremental_fraction
                        if amount > remaining:
                            amount = remaining
                        if amount <= 0:
                            continue

                        company_amount = flt(amount) * flt(rate)
                        if company_amount <= 0:
                            continue

                        event_data = {
                            "event_key": existing_key,
                            "event_type": "Payout",
                            "posting_date": posting_date,
                            "evidence_level": "Payroll Bank Entry",
                            "settlement": settlement.name,
                            "settlement_item": info["settlement_item"],
                            "commission_entry": info["commission_entry"],
                            "company": company or getattr(settlement, "company", None),
                            "beneficiary_type": getattr(settlement, "beneficiary_type", "Sales Person") or "Sales Person",
                            "beneficiary": getattr(settlement, "beneficiary", None) or getattr(settlement, "sales_person", None),
                            "source_doctype": "Journal Entry",
                            "source_name": doc.name,
                            "source_row": info["settlement_item"],
                            "source_currency": comm_currency,
                            "source_amount": flt(amount),
                            "settlement_currency": sett_currency,
                            "settlement_amount": flt(amount),
                            "commission_currency": comm_currency,
                            "commission_amount": flt(amount),
                            "company_currency": comp_currency,
                            "company_amount": company_amount,
                            "salary_slip": ss_name,
                            "payroll_entry": pe_name,
                            "disbursement_date": posting_date,
                            "disbursement_amount": flt(amount),
                        }

                        get_or_create_payout_event(event_data)
                        ev_name = frappe.db.get_value(
                            "Commission Payout Event", {"event_key": existing_key}, "name"
                        )
                        if ev_name:
                            submit_payout_event(ev_name)
                    except Exception:
                        frappe.log_error(
                            frappe.get_traceback(),
                            "process_payroll_bank_entry_for_commission: failed for {0}".format(settlement.name),
                        )
                        raise
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "process_payroll_bank_entry_for_commission: failed for {0}".format(pe_name),
            )
            raise


def reverse_payroll_bank_entry_for_commission(doc, method=None):
    """On Bank/Cash Journal Entry cancel: create immutable Payout Reversal
    events for any Payout events that originated from this Journal Entry.
    """
    if not doc or not getattr(doc, "name", None):
        return

    # Find all submitted Payout events originating from this JE.
    events = frappe.get_all(
        "Commission Payout Event",
        filters={
            "source_doctype": "Journal Entry",
            "source_name": doc.name,
            "event_type": "Payout",
            "docstatus": 1,
        },
        fields=["name", "event_key"],
    )

    for ev in events:
        try:
            orig = frappe.get_doc("Commission Payout Event", ev.name)
            reversal_key = "PayrollBankEntryReversal|{0}|{1}".format(doc.name, ev.name)
            if frappe.db.exists("Commission Payout Event", {"event_key": reversal_key}):
                continue

            from sales_commission_management.sales_commission_management.payout.event_factory import (
                get_or_create_payout_event,
            )
            from sales_commission_management.sales_commission_management.payout.lifecycle import (
                submit_payout_event,
            )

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
                "source_doctype": "Journal Entry",
                "source_name": doc.name,
                "source_row": getattr(orig, "source_row", None) or getattr(orig, "settlement_item", None),
                "source_currency": getattr(orig, "source_currency", None),
                "source_amount": flt(getattr(orig, "source_amount", 0)),
                "settlement_currency": getattr(orig, "settlement_currency", None),
                "settlement_amount": flt(getattr(orig, "settlement_amount", 0)),
                "commission_currency": getattr(orig, "commission_currency", None),
                "commission_amount": flt(getattr(orig, "commission_amount", 0)),
                "company_currency": getattr(orig, "company_currency", None),
                "company_amount": flt(getattr(orig, "company_amount", 0)),
                "reversal_of": orig.name,
            }
            get_or_create_payout_event(payload)
            rev_name = frappe.db.get_value(
                "Commission Payout Event", {"event_key": reversal_key}, "name"
            )
            if rev_name:
                submit_payout_event(rev_name)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "reverse_payroll_bank_entry_for_commission: failed for {0}".format(doc.name),
            )
            raise

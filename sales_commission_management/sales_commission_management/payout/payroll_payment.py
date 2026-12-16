"""Payroll-to-commission payout traceability.

Links Salary Slip / Payroll Entry submissions to Commission Payout Events
so that payroll disbursement is auditable end-to-end.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate


def _currency_precision(currency):
    try:
        from frappe.utils import get_currency_precision

        return get_currency_precision(currency) or 2
    except Exception:
        return 2


def _resolve_salary_detail_row_for_additional_salary(doc, additional_salary_name):
    """Return the exact Salary Detail earning row for an Additional Salary.

    Fail closed if missing or ambiguous.
    """
    matches = []
    for row in (getattr(doc, "earnings", None) or []):
        if getattr(row, "additional_salary", None) == additional_salary_name:
            matches.append(row)
    if not matches:
        frappe.throw(
            _("Salary Slip {0} is missing Salary Detail row for Additional Salary {1}.").format(
                getattr(doc, "name", None), additional_salary_name
            )
        )
    if len(matches) > 1:
        frappe.throw(
            _("Salary Slip {0} has ambiguous Salary Detail rows for Additional Salary {1}.").format(
                getattr(doc, "name", None), additional_salary_name
            )
        )
    row = matches[0]
    row_name = getattr(row, "name", None)
    if not row_name:
        frappe.throw(
            _("Salary Slip {0} Salary Detail row for Additional Salary {1} is missing row identity.").format(
                getattr(doc, "name", None), additional_salary_name
            )
        )
    return row


def _resolve_je_payable_debit(row, *, company=None, company_currency=None) -> float:
    """Resolve payable-side JE debit amount with strict currency safety.

    Prefer base `debit`. Fallback to `debit_in_account_currency` only when the
    account currency is explicitly the same as company currency.
    """
    _d = flt(getattr(row, "debit", 0))
    if _d:
        return _d
    _d_acct = flt(getattr(row, "debit_in_account_currency", 0))
    if not (_d_acct > 0):
        return 0.0
    _acct = getattr(row, "account", None)
    _account_currency = (
        frappe.get_cached_value("Account", _acct, "account_currency")
        if _acct
        else None
    )
    _company_currency = company_currency or (
        frappe.get_cached_value("Company", company, "default_currency") if company else None
    )
    if _company_currency and _account_currency and _account_currency == _company_currency:
        return _d_acct
    return 0.0


def _load_locked_salary_allocations(as_name, settlement_name):
    if not frappe.db.exists("DocType", "Commission Salary Allocation"):
        frappe.throw(
            _("Commission Salary Allocation DocType is missing; cannot prove Additional Salary allocation for {0}.").format(as_name)
        )
    alloc_names = frappe.get_all(
        "Commission Salary Allocation",
        filters={"additional_salary": as_name, "commission_settlement": settlement_name},
        pluck="name",
        order_by="allocation_sequence asc, creation asc, name asc",
    )
    if not alloc_names:
        frappe.throw(
            _("No Commission Salary Allocation rows found for Additional Salary {0} (Settlement {1}).").format(
                as_name, settlement_name
            )
        )
    locked_allocs = frappe.db.sql(
        """
        SELECT name, commission_settlement, settlement_item, allocation_sequence, commission_ledger_entry, additional_salary,
               employee, company, commission_amount, commission_currency, salary_amount, salary_currency,
               commission_to_salary_rate, salary_slip, salary_detail, salary_component, status
        FROM `tabCommission Salary Allocation`
        WHERE additional_salary = %s AND commission_settlement = %s
        ORDER BY allocation_sequence asc, creation asc, name asc
        FOR UPDATE
        """,
        (as_name, settlement_name),
        as_dict=True,
    )
    if not locked_allocs:
        frappe.throw(
            _("No Commission Salary Allocation rows found for Additional Salary {0} (Settlement {1}).").format(
                as_name, settlement_name
            )
        )
    return locked_allocs


def _validate_salary_allocations_for_slip(*, doc, as_doc, settlement, locked_allocs, sd_row, bind):
    """Validate allocations against AS/settlement/slip and optionally reserve them.

    bind=False: require allocations already reserved for this slip.
    bind=True: reserve unbound allocations for this slip (fail if bound to different slip).
    """
    as_name = as_doc.get("name")
    settlement_name = settlement.name
    employee = getattr(doc, "employee", None)
    slip_name = getattr(doc, "name", None)
    sd_row_name = getattr(sd_row, "name", None)
    sd_amount = flt(getattr(sd_row, "amount", 0))
    sd_component = getattr(sd_row, "salary_component", None)
    _as_amount = flt(as_doc.get("amount", 0))
    _as_component = as_doc.get("salary_component")
    _as_currency = as_doc.get("currency")

    if not _as_currency:
        frappe.throw(_("Additional Salary {0} is missing currency.").format(as_name))
    slip_currency = getattr(doc, "currency", None) or frappe.db.get_value("Salary Slip", slip_name, "currency")
    if not slip_currency:
        frappe.throw(_("Salary Slip {0} is missing currency.").format(slip_name))
    if slip_currency != _as_currency:
        frappe.throw(_("Salary Slip currency ({0}) does not match Additional Salary currency ({1}) for {2}.").format(slip_currency, _as_currency, as_name))
    if _as_amount <= 0:
        frappe.throw(_("Additional Salary {0} has invalid amount.").format(as_name))
    if sd_amount <= 0:
        frappe.throw(_("Salary Slip {0} Salary Detail row for Additional Salary {1} has invalid amount.").format(slip_name, as_name))
    if not _as_component or not sd_component:
        frappe.throw(_("Additional Salary/Salary Detail component is missing for {0}.").format(as_name))
    if _as_component != sd_component:
        frappe.throw(_("Salary component mismatch for Additional Salary {0} (AS: {1}, Salary Detail: {2}).").format(as_name, _as_component, sd_component))

    settlement_commission_currency = getattr(settlement, "commission_currency", None)
    if not settlement_commission_currency:
        frappe.throw(_("Commission Settlement {0} is missing commission currency.").format(settlement_name))
    if not getattr(settlement, "company", None):
        frappe.throw(_("Commission Settlement {0} is missing company.").format(settlement_name))
    if not as_doc.get("company"):
        frappe.throw(_("Additional Salary {0} is missing company.").format(as_name))
    if not getattr(doc, "company", None):
        frappe.throw(_("Salary Slip {0} is missing company.").format(slip_name))
    if getattr(settlement, "company") != getattr(doc, "company"):
        frappe.throw(_("Settlement {0} company does not match Salary Slip company.").format(settlement_name))
    if as_doc.get("company") != getattr(settlement, "company"):
        frappe.throw(_("Additional Salary {0} company does not match settlement company.").format(as_name))
    if as_doc.get("company") != getattr(doc, "company"):
        frappe.throw(_("Additional Salary {0} company does not match Salary Slip company.").format(as_name))

    salary_precision = _currency_precision(_as_currency)
    as_precision = _currency_precision(_as_currency)

    for _a in locked_allocs:
        if not _a.get("employee") or _a.get("employee") != employee:
            frappe.throw(_("Allocation {0} employee does not match Salary Slip employee.").format(_a.get("name")))
        if not _a.get("company") or _a.get("company") != getattr(settlement, "company"):
            frappe.throw(_("Allocation {0} company does not match settlement company.").format(_a.get("name")))
        if _a.get("salary_currency") != _as_currency:
            frappe.throw(_("Allocation {0} salary currency does not match Additional Salary currency.").format(_a.get("name")))
        if _a.get("commission_currency") != settlement_commission_currency:
            frappe.throw(_("Allocation {0} commission currency does not match settlement commission currency.").format(_a.get("name")))
        if not _a.get("commission_ledger_entry"):
            frappe.throw(_("Allocation {0} is missing Commission Entry.").format(_a.get("name")))
        if not _a.get("settlement_item"):
            frappe.throw(_("Allocation {0} is missing settlement item.").format(_a.get("name")))

    alloc_salary_total = flt(sum(flt(r.get("salary_amount", 0), salary_precision) for r in locked_allocs), salary_precision)
    normalized_as_amount = flt(_as_amount, as_precision)
    normalized_sd_amount = flt(sd_amount, salary_precision)
    if flt(alloc_salary_total, as_precision) != normalized_as_amount:
        frappe.throw(
            _("Allocation salary total ({0}) does not match Additional Salary amount ({1}) for {2}.").format(
                alloc_salary_total, normalized_as_amount, as_name
            )
        )
    if flt(alloc_salary_total, salary_precision) != normalized_sd_amount:
        frappe.throw(
            _("Allocation salary total ({0}) does not match Salary Detail amount ({1}) for Additional Salary {2} on Salary Slip {3}.").format(
                alloc_salary_total, normalized_sd_amount, as_name, slip_name
            )
        )

    settlement_items_by_name = {getattr(item, "name", None): item for item in (getattr(settlement, "entries", None) or [])}
    seen_alloc_items = set()
    result = []

    for idx, alloc in enumerate(locked_allocs):
        item_name = alloc.get("settlement_item")
        if item_name in seen_alloc_items:
            frappe.throw(_("Duplicate allocation row for settlement item {0} in Additional Salary {1}.").format(item_name, as_name))
        seen_alloc_items.add(item_name)

        item = settlement_items_by_name.get(item_name)
        if not item:
            frappe.throw(_("Settlement item {0} referenced by allocation {1} was not found in settlement {2}.").format(item_name, alloc.get("name"), settlement_name))

        ce = getattr(item, "commission_ledger_entry", None)
        if not ce or not frappe.db.exists("Commission Entry", ce):
            frappe.throw(_("Settlement item {0} is missing a valid Commission Entry.").format(item_name))
        if alloc.get("commission_ledger_entry") != ce:
            frappe.throw(_("Allocation {0} Commission Entry mismatch for settlement item {1}.").format(alloc.get("name"), item_name))

        commission_currency = alloc.get("commission_currency")
        commission_precision = _currency_precision(commission_currency)
        alloc_commission_amount = flt(alloc.get("commission_amount", 0), commission_precision)
        item_amount = flt(getattr(item, "amount_included", 0), commission_precision)
        if alloc_commission_amount <= 0 or item_amount <= 0:
            frappe.throw(_("Allocation/settlement item amount must be positive for allocation {0} (item {1}).").format(alloc.get("name"), item_name))
        if flt(alloc_commission_amount, commission_precision) != flt(item_amount, commission_precision):
            frappe.throw(_("Allocation {0} commission amount ({1}) does not match settlement item {2} amount ({3}).").format(alloc.get("name"), alloc_commission_amount, item_name, item_amount))

        rate = flt(alloc.get("commission_to_salary_rate", 0))
        if rate <= 0:
            frappe.throw(_("Allocation {0} is missing commission-to-salary rate.").format(alloc.get("name")))
        alloc_salary = flt(alloc.get("salary_amount", 0), salary_precision)
        is_last = (idx == len(locked_allocs) - 1)
        if is_last:
            prev_sum = flt(sum(flt(r.get("salary_amount", 0), salary_precision) for r in locked_allocs[:-1]), salary_precision)
            expected_last = flt(normalized_as_amount - prev_sum, salary_precision)
            if alloc_salary != expected_last:
                frappe.throw(_("Allocation {0} last-row salary amount ({1}) does not match deterministic remainder ({2}).").format(alloc.get("name"), alloc_salary, expected_last))
        else:
            expected_salary = flt(alloc_commission_amount * rate, salary_precision)
            if alloc_salary != expected_salary:
                frappe.throw(_("Allocation {0} salary amount ({1}) is inconsistent with commission amount/rate (expected {2}).").format(alloc.get("name"), alloc_salary, expected_salary))

        existing_slip = alloc.get("salary_slip")
        existing_detail = alloc.get("salary_detail")
        if existing_slip and existing_detail:
            if existing_slip != slip_name or existing_detail != sd_row_name:
                frappe.throw(_("Allocation {0} is already resolved to a different Salary Slip/Detail ({1} / {2}).").format(alloc.get("name"), existing_slip, existing_detail))
        else:
            if not bind:
                frappe.throw(_("Allocation {0} is not reserved for Salary Slip {1}; submit the Salary Slip to reserve commission allocations.").format(alloc.get("name"), slip_name))
            frappe.db.set_value(
                "Commission Salary Allocation",
                alloc.get("name"),
                {
                    "salary_slip": slip_name,
                    "salary_detail": sd_row_name,
                    "salary_component": _as_component,
                    "status": "Resolved",
                },
                update_modified=False,
            )

        result.append({
            "settlement": settlement,
            "settlement_item": item_name,
            "commission_entry": ce,
            "additional_salary": as_name,
            "salary_slip": slip_name,
            "employee": employee,
            "amount": alloc_commission_amount,
            "commission_to_company_rate": flt(getattr(item, "commission_to_company_rate", 0)) or None,
            "commission_currency": commission_currency,
            "company_currency": getattr(settlement, "company_currency", None),
            "settlement_currency": getattr(settlement, "settlement_currency", None) or getattr(settlement, "commission_currency", None),
            "additional_salary_amount": _as_amount,
            "additional_salary_component": _as_component,
            "salary_detail": sd_row_name,
            "salary_amount": alloc_salary,
            "salary_currency": _as_currency,
        })

    return result


def _iter_commission_additional_salaries_for_slip(doc):
    additional_salary_names = []
    seen_as = set()
    for row in (getattr(doc, "earnings", None) or []):
        as_name = getattr(row, "additional_salary", None)
        if as_name and as_name not in seen_as:
            seen_as.add(as_name)
            additional_salary_names.append(as_name)
    return additional_salary_names


def _resolve_commission_salary_allocations(doc, *, bind):
    if not doc or not getattr(doc, "name", None):
        return []
    employee = getattr(doc, "employee", None)
    if not employee:
        return []

    linked = []
    _seen_items = set()
    for as_name in _iter_commission_additional_salaries_for_slip(doc):
        as_doc = frappe.db.get_value(
            "Additional Salary",
            as_name,
            ["name", "ref_doctype", "ref_docname", "amount", "salary_component", "currency", "employee", "company", "docstatus"],
            as_dict=True,
        )
        if not as_doc or as_doc.get("ref_doctype") != "Commission Settlement":
            continue
        settlement_name = as_doc.get("ref_docname")
        if not settlement_name:
            frappe.throw(_("Additional Salary {0} references Commission Settlement but has no settlement name.").format(as_name))
        if not frappe.db.exists("Commission Settlement", settlement_name):
            frappe.throw(_("Additional Salary {0} references missing Commission Settlement {1}.").format(as_name, settlement_name))
        settlement = frappe.get_doc("Commission Settlement", settlement_name)
        if getattr(settlement, "employee", None) != employee:
            frappe.throw(_("Additional Salary {0} belongs to settlement {1} for employee {2}, but Salary Slip employee is {3}.").format(as_name, settlement_name, getattr(settlement, "employee", None), employee))
        if getattr(settlement, "docstatus", 0) != 1:
            frappe.throw(_("Commission Settlement {0} referenced by Additional Salary {1} is not submitted.").format(settlement_name, as_name))
        if cint(as_doc.get("docstatus", 0)) != 1:
            frappe.throw(_("Additional Salary {0} is not submitted.").format(as_name))
        if as_doc.get("employee") and as_doc.get("employee") != employee:
            frappe.throw(_("Additional Salary {0} employee ({1}) does not match Salary Slip employee ({2}).").format(as_name, as_doc.get("employee"), employee))

        sd_row = _resolve_salary_detail_row_for_additional_salary(doc, as_name)
        locked_allocs = _load_locked_salary_allocations(as_name, settlement_name)
        rows = _validate_salary_allocations_for_slip(doc=doc, as_doc=as_doc, settlement=settlement, locked_allocs=locked_allocs, sd_row=sd_row, bind=bind)
        for row in rows:
            dedup = (row.get("commission_entry"), row.get("settlement_item"))
            if dedup in _seen_items:
                frappe.throw(_("Duplicate commission allocation mapping for settlement item {0}.").format(row.get("settlement_item")))
            _seen_items.add(dedup)
            linked.append(row)

    return linked


def _get_linked_settlement_items_for_salary_slip(doc):
    """Return commission settlement allocations linked to a Salary Slip.

    Step 2: allocations must already be reserved for this slip (Salary Slip
    before_submit). Bank-entry processing only reads/validates them.
    """
    return _resolve_commission_salary_allocations(doc, bind=False)


def reserve_salary_slip_commission_allocations(doc, method=None):
    """Salary Slip before_submit: validate and reserve commission allocations.

    Prevents cross-slip double consumption before bank disbursement.
    """
    if not doc or not getattr(doc, "name", None):
        return
    _resolve_commission_salary_allocations(doc, bind=True)


def release_salary_slip_commission_allocations(doc, method=None):
    """Salary Slip before_cancel: block cancel after payout; release reservation otherwise.

    Registered as before_cancel so the payout-exists guard prevents cancellation
    (on_cancel is too late because docstatus is already set to cancelled).
    """
    if not doc or not getattr(doc, "name", None):
        return
    alloc_names = frappe.get_all(
        "Commission Salary Allocation",
        filters={"salary_slip": doc.name},
        pluck="name",
    )
    if not alloc_names:
        return
    # Lock and validate. Locking reads (FOR UPDATE) are deliberate: plain
    # SELECTs run under the transaction's REPEATABLE READ snapshot and can
    # miss a payout event committed by a concurrent transaction while this
    # transaction waited for the allocation lock (payout-vs-cancel race).
    # FOR UPDATE reads observe the latest committed state. Allocation rows
    # are locked in the same deterministic order used by bank-entry
    # processing to avoid lock-ordering deadlocks.
    allocs = frappe.db.sql(
        """
        SELECT name, commission_settlement, settlement_item, additional_salary, salary_slip, salary_detail
        FROM `tabCommission Salary Allocation`
        WHERE salary_slip = %s
        ORDER BY allocation_sequence asc, creation asc, name asc
        FOR UPDATE
        """,
        (doc.name,),
        as_dict=True,
    )
    for alloc in allocs:
        # Fail closed if any paid payout event exists for this settlement item.
        paid_rows = frappe.db.sql(
            """
            SELECT name
            FROM `tabCommission Payout Event`
            WHERE settlement = %s AND settlement_item = %s AND event_type = 'Payout'
            FOR UPDATE
            """,
            (alloc.get("commission_settlement"), alloc.get("settlement_item")),
            as_dict=True,
        )
        if paid_rows:
            frappe.throw(
                _("Cannot release commission allocation {0}: payout event already exists for settlement item {1}. Use reversal flow.").format(
                    alloc.get("name"), alloc.get("settlement_item")
                )
            )
        frappe.db.set_value(
            "Commission Salary Allocation",
            alloc.get("name"),
            {"salary_slip": None, "salary_detail": None, "status": "Allocated"},
            update_modified=False,
        )


def _resolve_payroll_je_party(pe_name, row, salary_slips, distinct_employees):
    """Strictly resolve the employee attributed to a Journal Entry row for a
    Payroll Entry disbursement.

    Shared by current and historical row processing so that both paths apply
    identical validation. Invalid rows raise instead of being silently dropped
    or mis-attributed to the only employee in the Payroll Entry.
    """
    _party = getattr(row, "party", None)
    _party_type = getattr(row, "party_type", None)
    _valid_employees = {
        (ss.get("employee") if isinstance(ss, dict) else getattr(ss, "employee", None))
        for ss in (salary_slips or [])
    }
    _valid_employees = {e for e in _valid_employees if e}

    # Employee-attributed row: party must be a submitted Salary Slip employee.
    if _party_type == "Employee" and _party:
        if _party not in _valid_employees:
            frappe.throw(
                _("Journal Entry row party {0} does not belong to "
                  "the submitted Salary Slips of Payroll Entry {1}.").format(
                    _party, pe_name
                )
            )
        return _party

    # Aggregated row (no party info): only valid for a single employee.
    if not _party_type and not _party:
        if len(distinct_employees) > 1:
            frappe.throw(
                _("Journal Entry row for Payroll Entry {0} does not "
                  "identify an individual employee, but multiple "
                  "employees exist.").format(pe_name)
            )
        if len(distinct_employees) == 1:
            return next(iter(distinct_employees))
        frappe.throw(
            _("Journal Entry row for Payroll Entry {0} has no employee "
              "attribution and no submitted Salary Slips.").format(pe_name)
        )

    # Partially populated or non-Employee party (e.g. Supplier): reject.
    frappe.throw(
        _("Journal Entry row for Payroll Entry {0} has invalid "
          "party attribution (party_type={1}, party={2}).").format(
            pe_name, _party_type, _party
        )
    )


def _summarize_payroll_je_disbursement(
    rows,
    *,
    pe_name,
    salary_slips,
    distinct_employees,
    payable_account,
    company=None,
    company_currency=None,
    accepted_rows=None,
):
    """Sum payable-side JE disbursement, in total and per employee.

    Both the current and the historical Journal Entry paths use this so a row
    whose amount lives only in ``debit_in_account_currency`` is treated
    identically no matter when it was posted. ``accepted_rows`` optionally
    collects the rows that passed the account/amount checks.
    """
    total = 0.0
    by_employee = {}
    for row in (rows or []):
        if getattr(row, "account", None) != payable_account:
            continue
        amount = _resolve_je_payable_debit(
            row, company=company, company_currency=company_currency
        )
        if amount <= 0:
            continue
        if accepted_rows is not None:
            accepted_rows.append(row)
        employee = _resolve_payroll_je_party(
            pe_name, row, salary_slips, distinct_employees
        )
        total += amount
        if employee:
            by_employee[employee] = by_employee.get(employee, 0.0) + amount
    return total, by_employee


def _compute_incremental_fractions_by_employee(
    expected_payable_by_employee,
    prior_disbursed_by_employee,
    current_disbursed_by_employee,
    *,
    payroll_entry_name=None,
):
    """Per-employee incremental disbursement fractions.

    F_e = min(1, (P_before,e + P_current,e) / N_e) - min(1, P_before,e / N_e),
    clamped to [0, 1], where N_e is the HRMS bank-entry payable for the
    employee. N_e <= 0 fails closed only when the employee has actual
    disbursement in this Payroll Entry (prior or current); unrelated
    zero-payable employees are skipped.
    """
    fractions = {}
    for _emp, _net in (expected_payable_by_employee or {}).items():
        _net = flt(_net)
        if _net <= 0:
            if flt((current_disbursed_by_employee or {}).get(_emp, 0.0)) > 0 or flt(
                (prior_disbursed_by_employee or {}).get(_emp, 0.0)
            ) > 0:
                frappe.throw(
                    _("Cannot reconcile payroll disbursement for employee {0} in Payroll Entry {1}: "
                      "HRMS expected payable is zero or unavailable.").format(_emp, payroll_entry_name)
                )
            continue
        _prior = flt((prior_disbursed_by_employee or {}).get(_emp, 0.0))
        _current = flt((current_disbursed_by_employee or {}).get(_emp, 0.0))
        _before = min(1.0, _prior / _net)
        _after = min(1.0, (_prior + _current) / _net)
        fractions[_emp] = max(0.0, _after - _before)
    return fractions


def _get_net_paid_commission_amount(settlement_name, settlement_item):
    """Net submitted Payout minus Payout Reversal amount (commission currency).

    Uses a locking (FOR UPDATE) read so that, once the caller holds the
    settlement/allocation locks, this observes the latest committed payout
    events rather than a stale REPEATABLE READ snapshot (same pattern as
    supplier_payment._previously_paid_for_item). Negative nets (reversal
    inconsistency) are clamped to zero, preserving prior payroll behavior.
    """
    rows = frappe.db.sql(
        """
        SELECT event_type, commission_amount
        FROM `tabCommission Payout Event`
        WHERE settlement = %s AND settlement_item = %s AND docstatus = 1
          AND event_type IN ('Payout', 'Payout Reversal')
        FOR UPDATE
        """,
        (settlement_name, settlement_item),
        as_dict=True,
    )
    paid = 0.0
    for row in (rows or []):
        event_type = row.get("event_type") if isinstance(row, dict) else getattr(row, "event_type", None)
        amount = flt(row.get("commission_amount") if isinstance(row, dict) else getattr(row, "commission_amount", 0))
        if event_type == "Payout":
            paid += amount
        elif event_type == "Payout Reversal":
            paid -= amount
    return max(0.0, paid)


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

            # Query Salary Slips BEFORE any guard reads them.
            salary_slips = frappe.get_all(
                "Salary Slip",
                filters={"payroll_entry": pe_name, "docstatus": 1},
                fields=["name", "employee", "net_pay", "currency", "status"],
            )

            # Classify normal vs withheld scope (fail closed on ambiguity).
            from sales_commission_management.sales_commission_management.payout.hrms_payroll_adapter import (
                classify_bank_entry_payroll_scope,
                get_hrms_payable_by_employee,
            )

            scope_info = classify_bank_entry_payroll_scope(doc, pe_doc, salary_slips)
            scope = scope_info.get("scope")
            for_withheld_salaries = scope == "withheld"
            scope_slip_names = set(scope_info.get("salary_slip_names") or [])

            # Filter slips to the classified scope (JE-linkage based, not mutable status).
            salary_slips = [
                ss for ss in (salary_slips or [])
                if (ss.get("name") if isinstance(ss, dict) else getattr(ss, "name", None)) in scope_slip_names
            ]

            if not salary_slips:
                continue

            # HRMS-correct expected payable per employee (NOT net_pay).
            payable_info = get_hrms_payable_by_employee(
                pe_doc,
                for_withheld_salaries=for_withheld_salaries,
                salary_slip_names=sorted(scope_slip_names),
            )
            expected_payable_by_employee = {
                emp: flt((info or {}).get("expected_payable"))
                for emp, info in (payable_info.get("by_employee") or {}).items()
            }
            company_currency = payable_info.get("currency") or (frappe.get_cached_value("Company", company, "default_currency") if company else None)

            _distinct_employees = set()
            for ss in (salary_slips or []):
                _ss_curr = ss.get("currency") if isinstance(ss, dict) else getattr(ss, "currency", None)
                # Fail closed: require currency match with company currency.
                _company_currency = company_currency or (frappe.get_cached_value("Company", company, "default_currency") if company else None)
                if _ss_curr and _company_currency and _ss_curr != _company_currency:
                    frappe.throw(
                        _("Salary Slip {0} currency ({1}) does not match company currency ({2}).").format(
                            ss.get("name") if isinstance(ss, dict) else getattr(ss, "name", None),
                            _ss_curr,
                            _company_currency,
                        )
                    )
                _emp = ss.get("employee") if isinstance(ss, dict) else getattr(ss, "employee", None)
                if _emp:
                    _distinct_employees.add(_emp)

            # --- Disbursement allocation (P0-1) ---
            # Amount actually disbursed for this Payroll Entry through the
            # current Bank/Cash Journal Entry. Sum the rows that reference the
            # Payroll Entry; the row amount is the payroll payable debit (money
            # leaving the bank/payable) for that entry.
            # Per-employee disbursement tracking.
            current_disbursed_by_employee = {}
            current_pe_disbursed = 0.0
            _referencing_rows = []
            current_pe_disbursed, current_disbursed_by_employee = _summarize_payroll_je_disbursement(
                [
                    row for row in (getattr(doc, "accounts", None) or [])
                    if getattr(row, "reference_type", None) == "Payroll Entry"
                    and getattr(row, "reference_name", None) == pe_name
                ],
                pe_name=pe_name,
                salary_slips=salary_slips,
                distinct_employees=_distinct_employees,
                payable_account=getattr(pe_doc, "payroll_payable_account", None),
                company=company,
                company_currency=company_currency,
                accepted_rows=_referencing_rows,
            )
            if current_pe_disbursed <= 0:
                # No disbursement amount recorded for this entry; skip to avoid
                # overstating payout.
                continue

            # Fail closed: reject mixed employee-specific and aggregated rows.
            # An entry that contains both an Employee-party row and an
            # aggregated (no party) row leaves the aggregated amount unattributed.
            _employee_party_rows = [
                r for r in _referencing_rows
                if getattr(r, "party_type", None) == "Employee" and getattr(r, "party", None)
            ]
            _aggregated_rows = [
                r for r in _referencing_rows
                if not (getattr(r, "party_type", None) == "Employee" and getattr(r, "party", None))
            ]
            if _employee_party_rows and _aggregated_rows:
                frappe.throw(
                    _("Cannot reconcile payroll disbursement for Payroll Entry {0}: "
                      "mixed employee-specific and aggregated Journal Entry rows are not allowed.").format(pe_name)
                )
            # Fail closed: if there are multiple employees but the JE rows do not
            # identify individual employees (no party), we cannot attribute
            # disbursement per employee. Reject.
            if len(_distinct_employees) > 1 and not _employee_party_rows:
                frappe.throw(
                    _("Cannot reconcile payroll disbursement for Payroll Entry {0}: "
                      "multiple employees but Journal Entry does not identify "
                      "individual employees.").format(pe_name)
                )

            # Acquire locks on all affected Commission Settlements BEFORE any
            # historical reads, calculations or event creation. Collect the
            # settlement names from the Salary Slips linked to this Payroll Entry.
            _all_settlement_names = set()
            for _ss in (salary_slips or []):
                _ss_name = _ss.get("name") if isinstance(_ss, dict) else getattr(_ss, "name", None)
                if not _ss_name:
                    continue
                try:
                    _linked = _get_linked_settlement_items_for_salary_slip(
                        frappe.get_doc("Salary Slip", _ss_name)
                    )
                except Exception:
                    frappe.log_error(
                        frappe.get_traceback(),
                        "Payroll settlement lock discovery failed",
                    )
                    raise
                for _info in (_linked or []):
                    _sett = _info.get("settlement") if isinstance(_info, dict) else getattr(_info, "settlement", None)
                    _sett_name = getattr(_sett, "name", None) if _sett is not None else None
                    if _sett_name:
                        _all_settlement_names.add(_sett_name)
            if _all_settlement_names:
                from sales_commission_management.sales_commission_management.payout.supplier_payment import (
                    lock_commission_settlements,
                )

                lock_commission_settlements(sorted(_all_settlement_names))

            # Prior disbursed payroll for this PE across OTHER submitted
            # Bank/Cash Journal Entries (excluding the current document).
            prior_pe_disbursed = 0.0
            prior_disbursed_by_employee = {}
            # Narrow historical retrieval: only Journal Entries whose Account
            # rows reference this Payroll Entry and payable account. Prefer the
            # Query Builder on the child table instead of loading every JE.
            _payable_account = getattr(pe_doc, "payroll_payable_account", None)
            _je_account_rows = frappe.get_all(
                "Journal Entry Account",
                filters={
                    "reference_type": "Payroll Entry",
                    "reference_name": pe_name,
                    "account": _payable_account,
                },
                fields=["parent"],
            ) if _payable_account else []
            _prior_je_names = set()
            for _jar in (_je_account_rows or []):
                _parent = _jar.get("parent") if isinstance(_jar, dict) else getattr(_jar, "parent", None)
                if _parent and _parent != doc.name:
                    _prior_je_names.add(_parent)
            for pje_name in sorted(_prior_je_names):
                try:
                    pje_doc = frappe.get_doc("Journal Entry", pje_name)
                except Exception:
                    frappe.log_error(frappe.get_traceback(), "process_payroll_bank_entry: failed to load JE {0}".format(pje_name))
                    raise
                if getattr(pje_doc, "docstatus", 0) != 1:
                    continue
                if company and getattr(pje_doc, "company", None) != company:
                    continue
                if getattr(pje_doc, "voucher_type", None) not in ("Bank Entry", "Cash Entry"):
                    continue
                # Only count prior JEs of the same withholding scope.
                try:
                    _prior_scope = classify_bank_entry_payroll_scope(pje_doc, pe_doc, salary_slips)
                except Exception:
                    # If we cannot classify a prior JE, fail closed.
                    frappe.log_error(
                        frappe.get_traceback(),
                        "process_payroll_bank_entry: failed to classify prior JE {0}".format(pje_name),
                    )
                    raise
                if bool(_prior_scope.get("scope") == "withheld") != bool(for_withheld_salaries):
                    continue
                _prior_total, _prior_by_employee = _summarize_payroll_je_disbursement(
                    [
                        row for row in (getattr(pje_doc, "accounts", None) or [])
                        if getattr(row, "reference_type", None) == "Payroll Entry"
                        and getattr(row, "reference_name", None) == pe_name
                    ],
                    pe_name=pe_name,
                    salary_slips=salary_slips,
                    distinct_employees=_distinct_employees,
                    payable_account=_payable_account,
                    company=company,
                    company_currency=company_currency,
                )
                prior_pe_disbursed += _prior_total
                for _emp, _amt in _prior_by_employee.items():
                    prior_disbursed_by_employee[_emp] = (
                        prior_disbursed_by_employee.get(_emp, 0.0) + _amt
                    )

            # Per-employee HRMS-expected payable denominator (N_e).
            # Do NOT use Salary Slip.net_pay.
            if not expected_payable_by_employee:
                frappe.throw(
                    _("Cannot reconcile payroll disbursement for Payroll Entry {0}: "
                      "HRMS expected payable amounts are unavailable.").format(pe_name)
                )

            # Per-employee incremental fraction.
            fractions_by_employee = _compute_incremental_fractions_by_employee(
                expected_payable_by_employee,
                prior_disbursed_by_employee,
                current_disbursed_by_employee,
                payroll_entry_name=pe_name,
            )

            # If no per-employee fractions computed, skip.
            if not fractions_by_employee:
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

                # Settlements for this Salary Slip were already locked globally
                # above (see _all_settlement_names). Do not re-acquire.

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
                        # Locking read: settlement/allocation locks are already
                        # held, so this observes payouts committed by concurrent
                        # transactions that waited on those locks.
                        already_paid = _get_net_paid_commission_amount(
                            settlement.name, info["settlement_item"]
                        )
                        remaining = item_amount - already_paid
                        if remaining <= 0:
                            # Fully paid already; skip.
                            continue

                        # Determine the employee for this settlement item.
                        _info_slip = info.get("salary_slip") if isinstance(info, dict) else getattr(info, "salary_slip", None)
                        _info_employee = info.get("employee") if isinstance(info, dict) else getattr(info, "employee", None)
                        _item_employee = _info_employee
                        if not _item_employee:
                            for _ss in (salary_slips or []):
                                _ss_name = _ss.get("name") if isinstance(_ss, dict) else getattr(_ss, "name", None)
                                if _ss_name and _ss_name == _info_slip:
                                    _item_employee = _ss.get("employee") if isinstance(_ss, dict) else getattr(_ss, "employee", None)
                                    break
                        if not _item_employee:
                            _item_employee = getattr(settlement, "employee", None)

                        # Use per-employee fraction.
                        incremental_fraction = fractions_by_employee.get(_item_employee, 0.0)
                        if incremental_fraction <= 0:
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

    _event_filters = {
        "source_doctype": "Journal Entry",
        "source_name": doc.name,
        "event_type": "Payout",
        "docstatus": 1,
    }

    # 1. Discover affected settlements from the originally submitted Payout
    # events (source-document inspection before locking).
    events = frappe.get_all(
        "Commission Payout Event",
        filters=_event_filters,
        fields=["name", "event_key", "settlement"],
    )

    # 2. Lock the affected settlements in sorted order.
    _rev_settlements = sorted(
        {ev.get("settlement") if isinstance(ev, dict) else getattr(ev, "settlement", None) for ev in (events or [])}
        - {None}
    )
    if _rev_settlements:
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            lock_commission_settlements,
        )

        lock_commission_settlements(_rev_settlements)

    # 3. Re-query the submitted Payout events after locking so that any
    # concurrent change is observed under the lock. This must be a locking
    # (FOR UPDATE) read: a plain SELECT would reuse the transaction snapshot
    # from before the settlement lock was acquired and could miss events
    # committed while waiting for that lock, defeating the consistency
    # check in step 4.
    events = frappe.db.sql(
        """
        SELECT name, event_key, settlement
        FROM `tabCommission Payout Event`
        WHERE source_doctype = %s AND source_name = %s AND event_type = %s AND docstatus = %s
        FOR UPDATE
        """,
        (
            _event_filters["source_doctype"],
            _event_filters["source_name"],
            _event_filters["event_type"],
            _event_filters["docstatus"],
        ),
        as_dict=True,
    )

    # 4. Validate that the re-queried events are consistent with the lock.
    _post_lock_settlements = sorted(
        {ev.get("settlement") if isinstance(ev, dict) else getattr(ev, "settlement", None) for ev in (events or [])}
        - {None}
    )
    if _post_lock_settlements != _rev_settlements:
        frappe.throw(
            _("Payroll reversal settlement set changed after locking for "
              "Journal Entry {0}; aborting to avoid an inconsistent "
              "reversal.").format(doc.name)
        )

    # 5. Create the reversal events.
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

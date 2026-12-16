"""Supplier Payment Entry payout allocation engine (P3.2.1).

This module is intentionally free of Payment Entry hooks and payout-event
creation. It only:

* identifies which submitted supplier Payment Entries belong to which
  submitted Commission Settlements (via their linked Purchase Invoice);
* resolves the multi-currency amounts for such a payment reference; and
* allocates a payment reference across the Commission Settlement Items of
  the linked settlement.

All three concerns are kept separate and independently testable.
"""

import math

import frappe
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_commission_management.utils import (
    currency_precision as _cp,
)

try:
    from sales_commission_management.sales_commission_management.payout.event_factory import (
        generate_event_key,
    )
except Exception:  # pragma: no cover
    generate_event_key = None

try:
    from sales_commission_management.sales_commission_management.payout.lifecycle import (
        create_and_submit_payout_event,
    )
except Exception:  # pragma: no cover
    create_and_submit_payout_event = None


class NoRemainingItemBalancesError(ValueError):
    """Payment reference has no commission-attributable balance remaining."""



def _company_currency(company):
    if not company:
        return None
    try:
        return frappe.get_cached_value("Company", company, "default_currency")
    except Exception:
        return None


def _get_attr(obj, name, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _is_finite(value):
    try:
        f = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f)


def _is_finite_positive(value):
    return _is_finite(value) and float(value) > 0


def _minor_unit(prec):
    if prec <= 0:
        return 1.0
    return 10 ** (-prec)


def _to_minor(value, prec):
    return int(round(flt(value, prec) / _minor_unit(prec)))


def _from_minor(minor, prec):
    return flt(minor * _minor_unit(prec), prec)


def _largest_remainder_distribution(total_minor, weights, prec):
    """Distribute ``total_minor`` integer units across items proportionally to
    ``weights`` using the largest-remainder method.

    Returns a list of integer minor-unit allocations aligned with ``weights``.
    """
    n = len(weights)
    if n == 0:
        return []
    if total_minor <= 0:
        return [0] * n

    total_weight = sum(w for w in weights)
    if total_weight <= 0:
        raise ValueError("Allocation weights must be positive.")

    # Exact (possibly fractional) shares.
    exact = [total_minor * w / total_weight for w in weights]
    floors = [int(math.floor(x)) for x in exact]
    remainders = [x - floors[i] for i, x in enumerate(exact)]
    allocated = sum(floors)
    leftover = total_minor - allocated

    # Distribute leftover units to items with largest remainders (stable by
    # original index on ties).
    order = sorted(range(n), key=lambda i: (-remainders[i], i))
    bonus = [0] * n
    for k in range(leftover):
        bonus[order[k % n]] += 1

    return [floors[i] + bonus[i] for i in range(n)]


def _pe_references(payment_entry):
    refs = _get_attr(payment_entry, "references", None)
    if refs is None:
        refs = _get_attr(payment_entry, "payment_entry_references", None)
    if refs is None:
        refs = []
    return list(refs)


def get_supplier_settlement_for_reference(payment_entry, payment_reference):
    """Return the single submitted Commission Settlement linked to a supplier
    Payment Entry Reference, or ``None`` when no match exists.

    A missing match (zero candidates) is a legitimate non-match and returns
    ``None``. Multiple matching submitted settlements are a data-integrity
    error and raise via ``frappe.throw``. Unrelated supplier payments are
    ignored.

    The reference must actually belong to the supplied Payment Entry.
    """
    if payment_entry is None or payment_reference is None:
        return None

    pe_name = _get_attr(payment_entry, "name", None)
    if not pe_name:
        return None

    # --- Reference must belong to this Payment Entry. ---
    if _get_attr(payment_reference, "parent", None) != pe_name:
        return None

    # The reference row must exist among the Payment Entry's references.
    # Fail closed when the reference collection is missing or empty.
    refs = _pe_references(payment_entry)
    if not refs:
        return None

    ref_identity_ok = False
    pr_name = _get_attr(payment_reference, "name", None)
    pr_doctype = _get_attr(payment_reference, "reference_doctype", None)
    pr_refname = _get_attr(payment_reference, "reference_name", None)
    pr_allocated = flt(_get_attr(payment_reference, "allocated_amount", 0))

    if pr_name:
        for r in refs:
            if _get_attr(r, "name", None) == pr_name:
                # The supplied row must also agree with the actual child row's
                # doctype, reference name, and allocated amount.
                if (
                    _get_attr(r, "reference_doctype", None) == pr_doctype
                    and _get_attr(r, "reference_name", None) == pr_refname
                    and flt(_get_attr(r, "allocated_amount", 0)) == pr_allocated
                ):
                    ref_identity_ok = True
                break
    else:
        for r in refs:
            if (
                _get_attr(r, "reference_doctype", None) == pr_doctype
                and _get_attr(r, "reference_name", None) == pr_refname
                and flt(_get_attr(r, "allocated_amount", 0)) == pr_allocated
            ):
                ref_identity_ok = True
                break

    if not ref_identity_ok:
        return None
    # --- Payment Entry must be submitted. ---
    if _get_attr(payment_entry, "docstatus", None) != 1:
        return None
    if _get_attr(payment_entry, "payment_type", None) != "Pay":
        return None
    if _get_attr(payment_entry, "party_type", None) != "Supplier":
        return None

    # --- Reference must be a Purchase Invoice with a positive allocation. ---
    if pr_doctype != "Purchase Invoice":
        return None
    pi_name = pr_refname
    if not pi_name:
        return None
    allocated = pr_allocated
    if allocated <= 0:
        return None

    # --- Purchase Invoice must be submitted. ---
    pi_docstatus = frappe.db.get_value("Purchase Invoice", pi_name, "docstatus")
    if pi_docstatus != 1:
        return None

    pe_company = _get_attr(payment_entry, "company", None)
    pe_supplier = _get_attr(payment_entry, "party", None)

    pi_company = frappe.db.get_value("Purchase Invoice", pi_name, "company")
    pi_supplier = frappe.db.get_value("Purchase Invoice", pi_name, "supplier")
    if pi_company != pe_company:
        return None
    if pi_supplier != pe_supplier:
        return None

    # --- Resolve the linked Commission Settlement. ---
    # F-39: Prefer the PI's own commission_settlement link (supports multiple
    # PIs per settlement). Fall back to the legacy settlement_document field.
    pi_settlement = None
    try:
        pi_settlement = frappe.db.get_value("Purchase Invoice", pi_name, "commission_settlement")
    except Exception:
        pi_settlement = None

    rows = []
    if pi_settlement:
        # Direct link from PI to settlement.
        sett_doc = frappe.db.get_value(
            "Commission Settlement", pi_settlement,
            ["name", "settlement_method", "company", "supplier", "docstatus"],
            as_dict=True,
        )
        if sett_doc and getattr(sett_doc, "docstatus", 0) == 1:
            rows = [sett_doc]
    else:
        # Legacy fallback: settlement_document field.
        rows = frappe.get_all(
            "Commission Settlement",
            filters={
                "docstatus": 1,
                "settlement_document_type": "Purchase Invoice",
                "settlement_document": pi_name,
            },
            fields=["name", "settlement_method", "company", "supplier"],
        )

    candidates = []
    for r in rows or []:
        if _get_attr(r, "settlement_method", None) != "Supplier Purchase Invoice":
            continue
        if _get_attr(r, "company", None) != pe_company:
            continue
        if _get_attr(r, "supplier", None) != pe_supplier:
            continue
        candidates.append(r)

    if len(candidates) == 0:
        # Legitimate non-match: no submitted Commission Settlement links this PI.
        return None
    if len(candidates) > 1:
        # Data-integrity error: multiple submitted Commission Settlements match
        # the same Purchase Invoice. Do not silently skip payout processing.
        frappe.throw(
            _("Multiple submitted Commission Settlements match Purchase Invoice {0}.").format(
                pi_name
            )
        )

    settlement = frappe.get_doc(
        "Commission Settlement", _get_attr(candidates[0], "name", None)
    )
    return settlement



def _get_allocated_amount_in_reference_currency(
    payment_entry, allocated_amount, reference_currency, reference_conversion_rate
):
    """Convert Payment Entry allocation to reference transaction currency.

    Mirrors ERPNext Payment Entry conversion behavior without relying on
    its version-dependent method signature. Works across ERPNext v15, v16
    and develop.
    """
    allocated_amount = flt(allocated_amount)
    if not _is_finite_positive(allocated_amount):
        frappe.throw(_("Allocated amount must be positive and finite."))

    party_currency = _get_attr(payment_entry, "party_account_currency", None)
    if not party_currency or not reference_currency:
        frappe.throw(_("Missing payment or reference currency."))

    # Same currency: no conversion is necessary.
    if party_currency == reference_currency:
        return allocated_amount

    # Normalize the database value before division.
    exchange_rate = flt(reference_conversion_rate)
    if not _is_finite_positive(exchange_rate):
        frappe.throw(
            _("Purchase Invoice has a missing or invalid conversion rate.")
        )

    return flt(allocated_amount / exchange_rate, 6)


def resolve_supplier_payment_currencies(payment_entry, payment_reference):
    """Resolve all currency amounts for a supplier payment reference.

    Returns a dict with source/settlement/commission/company currencies and
    amounts, plus the saved FX snapshots. Fails closed (raises) if any
    required value is missing, inconsistent, non-finite or non-positive.
    """
    settlement = get_supplier_settlement_for_reference(payment_entry, payment_reference)
    if settlement is None:
        frappe.throw(
            _("No matching Commission Settlement for this payment reference.")
        )

    pi_name = _get_attr(payment_reference, "reference_name", None)

    # Source currency / amount from the Payment Entry party account.
    source_currency = (
        _get_attr(payment_entry, "paid_to_account_currency", None)
        or _get_attr(payment_entry, "party_account_currency", None)
    )
    if not source_currency:
        frappe.throw(_("Missing source (party account) currency."))
    paid_from_account_currency = _get_attr(payment_entry, "paid_from_account_currency", None)
    source_exchange_rate = _get_attr(payment_entry, "source_exchange_rate", None)
    source_amount = flt(_get_attr(payment_reference, "allocated_amount", 0))
    if source_amount <= 0:
        frappe.throw(_("Allocated amount must be positive."))

    # Settlement currency and conversion rate from the linked Purchase Invoice.
    pi_details = frappe.db.get_value(
        "Purchase Invoice", pi_name, ["currency", "conversion_rate"], as_dict=True
    )
    if not pi_details or not pi_details.currency:
        frappe.throw(_("Missing settlement (invoice) currency."))
    settlement_currency = pi_details.currency

    # Settlement amount via app-owned conversion (works across ERPNext v15/v16/develop).
    settlement_amount = _get_allocated_amount_in_reference_currency(
        payment_entry=payment_entry,
        allocated_amount=source_amount,
        reference_currency=pi_details.currency,
        reference_conversion_rate=pi_details.conversion_rate,
    )
    if settlement_amount <= 0:
        frappe.throw(_("Settlement amount must be positive."))

    # Commission currency / saved FX snapshot.
    commission_currency = _get_attr(settlement, "commission_currency", None)
    if not commission_currency:
        frappe.throw(_("Missing commission currency on settlement."))
    company = _get_attr(payment_entry, "company", None) or _get_attr(
        settlement, "company", None
    )
    company_currency = _company_currency(company)
    if not company_currency:
        frappe.throw(_("Missing company currency."))

    # --- Settlement FX (single, project-wide convention) --------------------
    # Every stored FX rate is "to-units per 1 from-unit":
    #   settlement_fx_rate:          company units per 1 settlement unit
    #                                (from = settlement_currency,
    #                                 to = company_currency)
    #   commission_to_company_rate:  company units per 1 commission unit
    # The settled Purchase Invoice is issued in ``settlement_currency`` and its
    # base/ledger amount is in company currency, so the settlement snapshot must
    # describe settlement -> company. It must NOT describe settlement ->
    # commission: those are different pairs whenever commission != company.
    sett_name = _get_attr(settlement, "name", None)

    # Propagate DB/permission errors instead of masking them as "missing".
    pi_posting_date = frappe.db.get_value("Purchase Invoice", pi_name, "posting_date")
    fx_date = (
        pi_posting_date
        or _get_attr(payment_entry, "posting_date", None)
        or frappe.utils.nowdate()
    )

    settlement_fx_rate = _get_attr(settlement, "settlement_fx_rate", None)
    snapshot_from = _get_attr(settlement, "settlement_fx_from_currency", None)
    snapshot_to = _get_attr(settlement, "settlement_fx_to_currency", None)
    snapshot_currency_ok = True
    if settlement_currency == company_currency:
        # A same-currency pair can only ever have a rate of exactly 1.
        snapshot_currency_ok = flt(settlement_fx_rate) == 1.0

    snapshot_usable = (
        _is_finite_positive(settlement_fx_rate)
        and snapshot_from == settlement_currency
        and snapshot_to == company_currency
        and snapshot_currency_ok
    )

    # Resolve the linked Purchase Invoice's saved conversion_rate first: it is
    # the authoritative rate for that document and must never be silently
    # replaced by a fresh lookup or a stale snapshot.
    pi_conversion_rate = pi_details.conversion_rate

    fx_source_label = None
    settlement_fx_rate = None

    # 1. Authoritative: the linked Purchase Invoice's saved conversion_rate.
    if _is_finite_positive(pi_conversion_rate):
        settlement_fx_rate = flt(pi_conversion_rate)
        fx_source_label = "Purchase Invoice conversion_rate"
    # 2. Same currency needs no conversion.
    elif settlement_currency == company_currency:
        settlement_fx_rate = 1.0
        fx_source_label = "Same-currency settlement"
    # 3. Reuse a pre-existing, valid snapshot (no PI rate available).
    elif snapshot_usable:
        settlement_fx_rate = flt(_get_attr(settlement, "settlement_fx_rate", None))
        # fx_source_label stays None -> pre-existing snapshot is not rewritten.
    # 4. ERPNext Currency Exchange (to-units per from-unit).
    if settlement_fx_rate is None:
        try:
            from erpnext.setup.utils import get_exchange_rate

            rate = get_exchange_rate(settlement_currency, company_currency, fx_date)
        except Exception:
            rate = None
        if _is_finite_positive(rate):
            settlement_fx_rate = flt(rate)
            fx_source_label = "ERPNext get_exchange_rate"
    # Fail closed: never guess or silently reuse a rate for another pair.
    if settlement_fx_rate is None:
        frappe.throw(
            _("Invalid or missing settlement FX rate for settlement {0}: "
              "cannot resolve {1} -> {2} (company currency). Payment entry "
              "{3} (paid from {4}, paid to {5}).").format(
                sett_name,
                settlement_currency,
                company_currency,
                _get_attr(payment_entry, "name", None),
                _get_attr(payment_entry, "paid_from_account_currency", None),
                _get_attr(payment_entry, "paid_to_account_currency", None),
            )
        )

    # Persist a resolved rate so later payouts use the snapshot. A persistence
    # failure here must abort the payment: otherwise a later payout reads a NULL
    # rate and fails with "Invalid or missing settlement FX rate".
    if fx_source_label:
        try:
            frappe.db.set_value(
                "Commission Settlement",
                sett_name,
                {
                    "settlement_currency": settlement_currency,
                    "settlement_fx_rate": settlement_fx_rate,
                    "settlement_fx_date": fx_date,
                    "settlement_fx_from_currency": settlement_currency,
                    "settlement_fx_to_currency": company_currency,
                    "settlement_fx_source": fx_source_label,
                },
                update_modified=False,
            )
            frappe.clear_cache(doctype="Commission Settlement")
        except Exception as exc:
            frappe.log_error(
                frappe.get_traceback(),
                "Commission Settlement: could not persist supplier FX snapshot",
            )
            frappe.throw(
                _("Could not persist resolved settlement FX snapshot: {0}").format(exc)
            )

    # Advisory commission amount (company pivot). The authoritative commission
    # split is derived per allocation by ``process_supplier_payment_entry`` from
    # each settlement item's own commission-to-company rate; this aggregate uses
    # the same weighted ratio and is only a fallback for external callers.
    company_equivalent = flt(
        settlement_amount * settlement_fx_rate, _cp(company_currency)
    )
    entry_company = 0.0
    entry_commission = 0.0
    for row in (getattr(settlement, "entries", None) or []):
        entry_company += flt(getattr(row, "base_currency_amount", 0) or 0)
        entry_commission += flt(getattr(row, "amount_included", 0) or 0)
    if entry_company > 0 and entry_commission > 0:
        commission_amount = flt(
            company_equivalent * (entry_commission / entry_company),
            _cp(commission_currency),
        )
    else:
        if commission_currency != company_currency:
            frappe.throw(
                _("Missing commission-to-company conversion for settlement {0}: "
                  "cannot resolve {1} -> {2}.").format(
                    sett_name, company_currency, commission_currency
                )
            )
        commission_amount = flt(company_equivalent, _cp(commission_currency))

    # Payment-entry target exchange rate (source account -> company currency).
    target_exchange_rate = _get_attr(payment_entry, "target_exchange_rate", None)
    if not _is_finite_positive(target_exchange_rate):
        frappe.throw(_("Invalid or missing target exchange rate."))
    target_exchange_rate = flt(target_exchange_rate)

    company_amount = flt(
        source_amount * target_exchange_rate, _cp(company_currency)
    )

    return {
        "payment_entry": _get_attr(payment_entry, "name", None),
        "payment_reference": _get_attr(payment_reference, "name", None),
        "settlement": _get_attr(settlement, "name", None),
        "purchase_invoice": pi_name,
        "source_currency": source_currency,
        "source_amount": flt(source_amount, _cp(source_currency)),
        "settlement_currency": settlement_currency,
        "settlement_amount": flt(settlement_amount, _cp(settlement_currency)),
        "commission_currency": commission_currency,
        "commission_amount": commission_amount,
        "company_currency": company_currency,
        "company_amount": company_amount,
        "settlement_fx_rate": settlement_fx_rate,
        "target_exchange_rate": target_exchange_rate,
        "paid_from_account_currency": paid_from_account_currency,
        "source_exchange_rate": source_exchange_rate,
    }


def _allocate_core(
    payment_allocation,
    source_allocation,
    target_exchange_rate,
    settlement_fx_rate,
    items,
):
    """Deterministically allocate a payment reference across settlement items.

    ``payment_allocation`` is denominated in settlement (Purchase Invoice)
    currency. ``source_allocation`` is the same payment in source (party
    account) currency.

    Every FX rate here follows the single project-wide convention of
    *to-units per 1 from-unit*:

    * ``settlement_fx_rate`` is company units per 1 settlement unit.
    * ``commission_to_company_rate`` (per item) is company units per 1
      commission unit.

    Each item is therefore pivoted through the company currency:

    * ``settlement_balance = company_amount / settlement_fx_rate``
    * ``commission_balance = company_amount / commission_to_company_rate``

    When an item only carries the legacy single amount (``amount_included`` /
    ``settlement_amount``, which is denominated in commission currency), that
    amount is used as the commission balance and converted to settlement
    currency through the same pivot, which is exact when the commission and
    company currencies are identical.

    Returns a list of dicts with per-item amounts in all four currencies.
    Only items receiving a positive settlement allocation are included.

    Raises ``ValueError`` on invalid inputs, over-allocation, or
    non-reconciling results.
    """
    prec = _cp()

    # --- Validate scalar financial inputs. ---
    if not _is_finite(payment_allocation):
        raise ValueError("Payment allocation must be finite.")
    payment_allocation = flt(payment_allocation)
    if payment_allocation <= 0:
        raise ValueError("Payment allocation must be positive.")

    if not _is_finite(source_allocation):
        raise ValueError("Source allocation must be finite.")
    source_allocation = flt(source_allocation)
    if source_allocation <= 0:
        raise ValueError("Source allocation must be positive.")

    tr = flt(target_exchange_rate)
    if not _is_finite_positive(tr):
        raise ValueError("Target exchange rate must be finite and positive.")

    fx = flt(settlement_fx_rate)
    if not _is_finite_positive(fx):
        raise ValueError("Settlement FX rate must be finite and positive.")

    if not items:
        raise ValueError("At least one settlement item is required.")

    # --- Prepare items with remaining balances (settlement currency). ---
    prepared = []
    seen_ids = set()
    for it in items:
        if isinstance(it, dict):
            item_id = (
                it.get("item")
                or it.get("name")
                or it.get("id")
                or it.get("settlement_item")
            )
            settlement_amount = it.get("settlement_amount")
            if settlement_amount is None:
                settlement_amount = it.get("included_amount")
            if settlement_amount is None:
                settlement_amount = it.get("amount_included")
            if settlement_amount is None:
                settlement_amount = it.get("original_amount")
            if settlement_amount is None:
                settlement_amount = it.get("item_settlement_amount")
            if settlement_amount is None:
                settlement_amount = it.get("settlement")
            previously_paid = it.get("previously_paid")
            if previously_paid is None:
                previously_paid = it.get("net_previously_paid")
            if previously_paid is None:
                previously_paid = it.get("paid_amount")
            if previously_paid is None:
                previously_paid = it.get("already_paid")
            if previously_paid is None:
                previously_paid = 0
        else:
            item_id = (
                getattr(it, "item", None)
                or getattr(it, "name", None)
                or getattr(it, "id", None)
                or getattr(it, "settlement_item", None)
            )
            settlement_amount = getattr(it, "settlement_amount", None)
            if settlement_amount is None:
                settlement_amount = getattr(it, "included_amount", None)
            if settlement_amount is None:
                settlement_amount = getattr(it, "amount_included", None)
            if settlement_amount is None:
                settlement_amount = getattr(it, "original_amount", None)
            if settlement_amount is None:
                settlement_amount = 0
            previously_paid = getattr(it, "previously_paid", None)
            if previously_paid is None:
                previously_paid = getattr(it, "net_previously_paid", None)
            if previously_paid is None:
                previously_paid = getattr(it, "paid_amount", None)
            if previously_paid is None:
                previously_paid = getattr(it, "already_paid", None)
            if previously_paid is None:
                previously_paid = 0

        if not item_id:
            raise ValueError("Settlement item is missing an identifier.")
        if item_id in seen_ids:
            raise ValueError("Duplicate settlement item identifier: {0}.".format(item_id))
        seen_ids.add(item_id)

        if not _is_finite(settlement_amount):
            raise ValueError(
                "Settlement amount must be finite for item {0}.".format(item_id)
            )
        settlement_amount = flt(settlement_amount)
        if settlement_amount < 0:
            raise ValueError(
                "Settlement amount cannot be negative for item {0}.".format(item_id)
            )

        if not _is_finite(previously_paid):
            raise ValueError(
                "Previously paid amount must be finite for item {0}.".format(item_id)
            )
        previously_paid = flt(previously_paid)
        if previously_paid < 0:
            raise ValueError(
                "Previously paid amount cannot be negative for item {0}.".format(item_id)
            )

        # Preserve the three historical currency balances separately.
        item_company_amount = it.get("company_amount") if isinstance(it, dict) else getattr(it, "company_amount", None)
        if item_company_amount is None:
            item_company_amount = it.get("base_currency_amount") if isinstance(it, dict) else getattr(it, "base_currency_amount", None)
        c2c_rate = it.get("commission_to_company_rate") if isinstance(it, dict) else getattr(it, "commission_to_company_rate", None)
        c2c_rate = flt(c2c_rate) if c2c_rate is not None else 0.0

        if item_company_amount is not None and flt(item_company_amount) > 0:
            company_balance = flt(item_company_amount, prec)
            settlement_balance = flt(company_balance / fx, prec)
            if c2c_rate > 0:
                commission_balance = flt(company_balance / c2c_rate, prec)
            else:
                commission_balance = flt(settlement_amount, prec)
        else:
            # Legacy rows without a company-currency snapshot keep the
            # historical single-rate interpretation.
            commission_balance = flt(settlement_amount, prec)
            settlement_balance = flt(flt(settlement_amount) / fx, prec)
            company_balance = flt(settlement_balance * fx, prec)

        remaining = flt(settlement_balance - previously_paid, prec)
        if remaining < 0:
            raise ValueError(
                "Item {0} is overpaid (remaining {1}).".format(item_id, remaining)
            )
        remaining_ratio = (
            min(1.0, max(0.0, remaining / settlement_balance))
            if settlement_balance > 0
            else 0.0
        )
        remaining_company = flt(company_balance * remaining_ratio, prec)
        remaining_commission = flt(commission_balance * remaining_ratio, prec)

        prepared.append(
            {
                "item": item_id,
                "commission_balance": commission_balance,
                "settlement_balance": settlement_balance,
                "company_balance": company_balance,
                "commission_to_company_rate": c2c_rate,
                "previously_paid": previously_paid,
                "remaining": remaining,
                "remaining_company": remaining_company,
                "remaining_commission": remaining_commission,
            }
        )

    allocatable = [p for p in prepared if p["remaining"] > 0]
    if not allocatable:
        raise NoRemainingItemBalancesError("No remaining item balances to allocate against.")

    total_remaining = flt(sum(p["remaining"] for p in allocatable), prec)
    if total_remaining <= 0:
        raise ValueError("Total remaining item balance must be positive.")

    # Match ERPNext: accept the full PI allocation, including currency rounding
    # or overpayment, but attribute only the commission-entitled portion to the
    # payout ledger. Keep the residual in explicit non-commission fields.
    settlement_to_allocate = min(payment_allocation, total_remaining)
    payment_minor = _to_minor(settlement_to_allocate, prec)
    if payment_minor <= 0:
        raise ValueError("Payment allocation is too small to allocate.")

    sett_dist = _largest_remainder_distribution(
        payment_minor, [p["remaining"] for p in allocatable], prec
    )
    eligible_indices = [i for i, amount in enumerate(sett_dist) if amount > 0]
    if not eligible_indices:
        raise ValueError("No positive settlement allocations produced.")

    candidates = []
    for i in eligible_indices:
        p = allocatable[i]
        candidate_settlement = _from_minor(sett_dist[i], prec)
        ratio = candidate_settlement / p["remaining"] if p["remaining"] > 0 else 0.0
        candidate_commission = flt(p["remaining_commission"] * ratio, prec)
        c2c_rate = flt(p.get("commission_to_company_rate", 0) or 0)
        required_company = (
            flt(candidate_commission * c2c_rate, prec)
            if c2c_rate > 0
            else flt(p["remaining_company"] * ratio, prec)
        )
        candidates.append(
            {
                "index": i,
                "settlement": candidate_settlement,
                "commission": candidate_commission,
                "required_company": required_company,
            }
        )

    required_company_total = flt(sum(c["required_company"] for c in candidates), prec)
    payment_company_total = flt(source_allocation * tr, prec)
    company_to_attribute = flt(
        min(payment_company_total, required_company_total), prec
    )
    if company_to_attribute <= 0:
        raise ValueError("Payment has no company-currency value to allocate.")

    company_weights = [c["required_company"] for c in candidates]
    if sum(company_weights) <= 0:
        raise ValueError("Company-currency allocation weights must be positive.")
    company_dist = _largest_remainder_distribution(
        _to_minor(company_to_attribute, prec), company_weights, prec
    )

    result = []
    for k, candidate in enumerate(candidates):
        p = allocatable[candidate["index"]]
        company_available = _from_minor(company_dist[k], prec)
        c2c_rate = flt(p.get("commission_to_company_rate", 0) or 0)
        candidate_commission = candidate["commission"]

        if candidate_commission <= 0 or candidate["settlement"] <= 0:
            raise ValueError(
                "Commission allocation for item {0} cannot be represented "
                "at the configured precision.".format(p["item"])
            )

        if c2c_rate > 0:
            commission_amount = min(
                candidate_commission,
                flt(company_available / c2c_rate, prec),
                p["remaining_commission"],
            )
            company_amount = min(
                company_available,
                flt(commission_amount * c2c_rate, prec),
                p["remaining_company"],
            )
        else:
            ratio = (
                min(1.0, max(0.0, company_available / candidate["required_company"]))
                if candidate["required_company"] > 0
                else 0.0
            )
            commission_amount = flt(candidate_commission * ratio, prec)
            company_amount = min(company_available, p["remaining_company"])

        if commission_amount <= 0 or company_amount <= 0:
            raise ValueError(
                "Commission allocation for item {0} must be positive.".format(p["item"])
            )

        applied_ratio = min(1.0, max(0.0, commission_amount / candidate_commission))
        settlement_amount = flt(candidate["settlement"] * applied_ratio, prec)
        source_amount = flt(company_amount / tr, prec)
        if settlement_amount <= 0 or source_amount <= 0:
            raise ValueError(
                "Payout allocation for item {0} is below currency precision.".format(p["item"])
            )

        result.append(
            {
                "item": p["item"],
                "remaining": p["remaining"],
                "allocation": settlement_amount,
                "settlement_amount": settlement_amount,
                "source_amount": source_amount,
                "commission_amount": commission_amount,
                "company_amount": company_amount,
                "settlement_allocation": settlement_amount,
                "source_allocation": source_amount,
                "commission_allocation": commission_amount,
                "company_allocation": company_amount,
                "allocated_amount": settlement_amount,
                "allocated_source_amount": source_amount,
                "allocated_commission_amount": commission_amount,
                "allocated_company_amount": company_amount,
                "excess_source_amount": 0.0,
                "excess_settlement_amount": 0.0,
                "excess_company_amount": 0.0,
                "excess_reason": "",
            }
        )

    if not result:
        raise ValueError("No positive allocations produced.")

    total_sett = flt(sum(r["settlement_amount"] for r in result), prec)
    total_src = flt(sum(r["source_amount"] for r in result), prec)
    total_comm = flt(sum(r["commission_amount"] for r in result), prec)
    total_comp = flt(sum(r["company_amount"] for r in result), prec)
    excess_settlement = flt(payment_allocation - total_sett, prec)
    excess_source = flt(source_allocation - total_src, prec)
    excess_company = flt(payment_company_total - total_comp, prec)

    unit = _minor_unit(prec)
    for label, value in (
        ("source", excess_source),
        ("settlement", excess_settlement),
        ("company", excess_company),
    ):
        if value < -unit:
            raise ValueError(
                "Commission allocation exceeds the Payment Entry {0} amount.".format(label)
            )

    # Put the residual on one event only, so the complete PE reference
    # reconciles once without treating the residual as commission.
    result[0]["excess_source_amount"] = max(0.0, excess_source)
    result[0]["excess_settlement_amount"] = max(0.0, excess_settlement)
    result[0]["excess_company_amount"] = max(0.0, excess_company)
    if any(
        result[0][field] > 0
        for field in (
            "excess_source_amount",
            "excess_settlement_amount",
            "excess_company_amount",
        )
    ):
        result[0]["excess_reason"] = (
            "Non-commission difference: rounding, FX variance, or overpayment."
        )

    # Full PE reconciliation includes residuals; earned commission never does.
    if flt(total_sett + result[0]["excess_settlement_amount"], prec) != flt(payment_allocation, prec):
        raise ValueError("Settlement payout plus excess does not reconcile to the Payment Entry.")
    if flt(total_src + result[0]["excess_source_amount"], prec) != flt(source_allocation, prec):
        raise ValueError("Source payout plus excess does not reconcile to the Payment Entry.")
    if flt(total_comp + result[0]["excess_company_amount"], prec) != flt(payment_company_total, prec):
        raise ValueError("Company payout plus excess does not reconcile to the Payment Entry.")
    if total_comm <= 0:
        raise ValueError("Commission allocation must be positive.")

    return result


def _normalize_items(items):
    """Normalize settlement items for the allocator.

    Supports both dictionary inputs and Frappe Document/child-row objects.
    Preserves per-item FX snapshots (``company_amount`` and
    ``commission_to_company_rate``) so that items with different historical
    conversion rates are not collapsed onto a single aggregate rate.
    """
    normalized = []
    for it in items or []:
        if isinstance(it, dict):
            item_id = (
                it.get("item")
                or it.get("name")
                or it.get("id")
                or it.get("settlement_item")
            )
            settlement_amount = it.get("settlement_amount")
            if settlement_amount is None:
                settlement_amount = it.get("included_amount")
            if settlement_amount is None:
                settlement_amount = it.get("amount_included")
            if settlement_amount is None:
                settlement_amount = it.get("original_amount")
            if settlement_amount is None:
                settlement_amount = it.get("item_settlement_amount")
            if settlement_amount is None:
                settlement_amount = it.get("settlement")
            previously_paid = it.get("previously_paid")
            if previously_paid is None:
                previously_paid = it.get("net_previously_paid")
            if previously_paid is None:
                previously_paid = it.get("paid_amount")
            if previously_paid is None:
                previously_paid = it.get("already_paid")
            if previously_paid is None:
                previously_paid = 0
            company_amount = it.get("company_amount")
            if company_amount is None:
                company_amount = it.get("base_currency_amount")
            commission_to_company_rate = it.get("commission_to_company_rate")
            if commission_to_company_rate is None:
                commission_to_company_rate = it.get("commission_to_company_fx_rate")
        else:
            item_id = (
                getattr(it, "item", None)
                or getattr(it, "name", None)
                or getattr(it, "id", None)
                or getattr(it, "settlement_item", None)
            )
            settlement_amount = getattr(it, "settlement_amount", None)
            if settlement_amount is None:
                settlement_amount = getattr(it, "included_amount", None)
            if settlement_amount is None:
                settlement_amount = getattr(it, "amount_included", None)
            if settlement_amount is None:
                settlement_amount = getattr(it, "original_amount", None)
            if settlement_amount is None:
                settlement_amount = 0
            previously_paid = getattr(it, "previously_paid", None)
            if previously_paid is None:
                previously_paid = getattr(it, "net_previously_paid", None)
            if previously_paid is None:
                previously_paid = getattr(it, "paid_amount", None)
            if previously_paid is None:
                previously_paid = getattr(it, "already_paid", None)
            if previously_paid is None:
                previously_paid = 0
            company_amount = getattr(it, "company_amount", None)
            if company_amount is None:
                company_amount = getattr(it, "base_currency_amount", None)
            commission_to_company_rate = getattr(it, "commission_to_company_rate", None)
            if commission_to_company_rate is None:
                commission_to_company_rate = getattr(it, "commission_to_company_fx_rate", None)

        if not item_id:
            raise ValueError("Settlement item is missing an identifier.")

        # Validate financial fields.
        if settlement_amount is None:
            settlement_amount = 0
        if not _is_finite(settlement_amount):
            raise ValueError(
                "Settlement amount must be finite for item {0}.".format(item_id)
            )
        settlement_amount = flt(settlement_amount)
        if settlement_amount < 0:
            raise ValueError(
                "Settlement amount cannot be negative for item {0}.".format(item_id)
            )

        if not _is_finite(previously_paid):
            raise ValueError(
                "Previously paid amount must be finite for item {0}.".format(item_id)
            )
        previously_paid = flt(previously_paid)
        if previously_paid < 0:
            raise ValueError(
                "Previously paid amount cannot be negative for item {0}.".format(item_id)
            )

        # Preserve per-item FX snapshot. A payable item (positive company
        # amount) must carry a finite, positive commission-to-company rate.
        if company_amount is not None:
            if not _is_finite(company_amount):
                raise ValueError(
                    "Company amount must be finite for item {0}.".format(item_id)
                )
            company_amount = flt(company_amount)
            if company_amount < 0:
                raise ValueError(
                    "Company amount cannot be negative for item {0}.".format(item_id)
                )
            if company_amount > 0:
                if commission_to_company_rate is None:
                    # No silent default: a missing rate is only valid when the
                    # commission and company currencies are identical, and that
                    # decision belongs to the caller (which knows the currencies).
                    # Here we require an explicit finite positive rate.
                    commission_to_company_rate = 0.0
                if not _is_finite(commission_to_company_rate):
                    raise ValueError(
                        "Commission-to-company rate must be finite for item {0}.".format(
                            item_id
                        )
                    )
                commission_to_company_rate = flt(commission_to_company_rate)
                if commission_to_company_rate <= 0:
                    raise ValueError(
                        "Commission-to-company rate must be positive for item {0}.".format(
                            item_id
                        )
                    )

        normalized.append(
            {
                "item": item_id,
                "settlement_amount": settlement_amount,
                "previously_paid": previously_paid,
                "company_amount": company_amount if company_amount is not None else 0,
                "commission_to_company_rate": (
                    flt(commission_to_company_rate) if commission_to_company_rate is not None else 0.0
                ),
            }
        )
    return normalized


def allocate_supplier_payment_across_items(*args, **kwargs):
    """Normalizing public wrapper around :func:`_allocate_core`.

    Accepts a variety of keyword names used by callers/tests.
    """
    # Positional handling.
    if len(args) >= 5:
        payment_allocation = args[0]
        source_allocation = args[1]
        target_exchange_rate = args[2]
        settlement_fx_rate = args[3]
        items = args[4]
    else:
        payment_allocation = kwargs.get("payment_allocation")
        if payment_allocation is None:
            payment_allocation = kwargs.get("payment_allocation_settlement")
        if payment_allocation is None:
            payment_allocation = kwargs.get("settlement_payment_allocation")
        if payment_allocation is None:
            payment_allocation = kwargs.get("allocation")
        if payment_allocation is None:
            payment_allocation = kwargs.get("amount")
        if payment_allocation is None:
            payment_allocation = kwargs.get("payment_amount")

        source_allocation = kwargs.get("source_allocation")
        if source_allocation is None:
            source_allocation = kwargs.get("source_amount")
        if source_allocation is None:
            source_allocation = kwargs.get("source_allocation_amount")

        target_exchange_rate = kwargs.get("target_exchange_rate")
        if target_exchange_rate is None:
            target_exchange_rate = kwargs.get("target_rate")
        if target_exchange_rate is None:
            target_exchange_rate = kwargs.get("exchange_rate")
        if target_exchange_rate is None:
            target_exchange_rate = kwargs.get("payment_entry_target_exchange_rate")

        settlement_fx_rate = kwargs.get("settlement_fx_rate")
        if settlement_fx_rate is None:
            settlement_fx_rate = kwargs.get("settlement_fx")
        if settlement_fx_rate is None:
            settlement_fx_rate = kwargs.get("fx_rate")
        if settlement_fx_rate is None:
            settlement_fx_rate = kwargs.get("settlement_fx_snapshot")

        items = kwargs.get("items")
        if items is None:
            items = kwargs.get("settlement_items")
        if items is None:
            items = kwargs.get("item_list")
        if items is None:
            items = kwargs.get("settlement_items_list")

    # Do not silently substitute missing financial inputs. Missing source
    # allocation or exchange rates are rejected downstream.
    if source_allocation is None:
        raise ValueError("Source allocation is required.")
    if target_exchange_rate is None:
        raise ValueError("Target exchange rate is required.")
    if settlement_fx_rate is None:
        raise ValueError("Settlement FX rate is required.")

    items = _normalize_items(items)
    return _allocate_core(
        payment_allocation,
        source_allocation,
        target_exchange_rate,
        settlement_fx_rate,
        items,
    )


# ---------------------------------------------------------------------------
# P3.2.2 — Supplier Payment Entry handler
# ---------------------------------------------------------------------------


def _previously_paid_for_item(
    settlement_item_name,
    exclude_source_doctype=None,
    exclude_source_name=None,
):
    """Derive the net previously paid amount (in settlement currency) for a
    settlement item from submitted Payout events, including reversals.

    Commission Entry.settled_amount and Commission Settlement Item.
    already_settled_amount are denominated in commission currency and must NOT
    be passed directly into the allocator's ``previously_paid`` (which is
    settlement currency). Instead, derive from the net submitted payout-event
    settlement_amount values.
    """
    if not settlement_item_name:
        return 0.0
    # Propagate database errors; only return 0.0 when the query succeeds and
    # no payout events exist. Use a locking (FOR UPDATE) read so that, once
    # the caller holds the settlement lock, this query observes the latest
    # committed payout events rather than a stale REPEATABLE READ snapshot.
    sql = (
        "SELECT event_type, settlement_amount "
        "FROM `tabCommission Payout Event` "
        "WHERE settlement_item = %s "
        "  AND docstatus = %s "
        "  AND event_type IN ('Payout', 'Payout Reversal') "
    )
    params = [settlement_item_name, 1]
    if exclude_source_doctype and exclude_source_name:
        sql += (
            "  AND NOT ("
            "    COALESCE(source_doctype, '') = %s "
            "    AND COALESCE(source_name, '') = %s"
            "  ) "
        )
        params.extend([exclude_source_doctype, exclude_source_name])
    sql += "FOR UPDATE"
    _raw = frappe.db.sql(sql, tuple(params), as_dict=True)
    rows = []
    for _r in (_raw or []):
        if isinstance(_r, dict):
            rows.append(_r)
        else:
            rows.append(
                {
                    "event_type": _r[0] if len(_r) > 0 else None,
                    "settlement_amount": _r[1] if len(_r) > 1 else 0,
                }
            )
    paid = 0.0
    for r in rows or []:
        et = _get_attr(r, "event_type", None)
        amt = flt(_get_attr(r, "settlement_amount", 0))
        if et == "Payout":
            paid += amt
        elif et == "Payout Reversal":
            paid -= amt
    # A negative net payout balance indicates a reversal inconsistency or
    # ledger problem. Reject it beyond the configured currency precision
    # instead of silently clamping to zero.
    from sales_commission_management.sales_commission_management.utils import (
        currency_precision as _cp_prev,
    )

    _prec = _cp_prev()
    _minor = _minor_unit(_prec)
    if paid < 0 and abs(paid) > _minor:
        frappe.throw(
            _("Negative net payout balance for settlement item {0}: {1}.").format(
                settlement_item_name, paid
            )
        )
    if paid < 0:
        paid = 0.0
    return flt(paid, _prec)


def _get_settlement_items(settlement):
    """Return Commission Settlement Item rows for a settlement."""
    sett_name = _get_attr(settlement, "name", None)
    if not sett_name:
        return []
    # Propagate database errors instead of silently returning an empty list.
    return frappe.get_all(
        "Commission Settlement Item",
        filters={"parent": sett_name},
        fields=[
            "name",
            "commission_ledger_entry",
            "amount_included",
            "already_settled_amount",
            "base_currency_amount",
            "commission_to_company_rate",
        ],
    ) or []


def lock_commission_settlement(settlement_name):
    """Acquire a FOR UPDATE lock on a single Commission Settlement.

    Returns the locked row. Raises (via frappe.throw) when the settlement
    does not exist. Database errors propagate so callers can roll back.

    This is the shared settlement-level serialization primitive used by every
    operation that changes the net payout balance (initial payout, cancellation
    reversal, recovery). All such operations MUST acquire this lock before
    reading payout events or calculating outstanding balances.
    """
    if not settlement_name:
        frappe.throw(_("Commission Settlement name is required for locking."))
    rows = frappe.db.sql(
        "SELECT name, docstatus FROM `tabCommission Settlement` WHERE name = %s FOR UPDATE",
        (settlement_name,),
    )
    if not rows:
        frappe.throw(
            _("Commission Settlement {0} not found.").format(settlement_name)
        )
    row = rows[0]
    docstatus = row[1] if isinstance(row, (tuple, list)) else _get_attr(row, "docstatus", None)
    if docstatus != 1:
        frappe.throw(
            _("Commission Settlement {0} is not submitted.").format(settlement_name)
        )
    return rows


def lock_commission_settlements(settlement_names):
    """Acquire FOR UPDATE locks on multiple Commission Settlements in a
    deterministic (sorted) order to reduce deadlock risk.

    Returns the list of locked settlement names.
    """
    names = sorted({n for n in (settlement_names or []) if n})
    locked = []
    for name in names:
        lock_commission_settlement(name)
        locked.append(name)
    return locked


def process_supplier_payment_entry(payment_entry, method=None):
    """Process a submitted Pay / Supplier Payment Entry and generate one
    Commission Payout Event per eligible settlement item.

    Steps:
      1. Validate the Payment Entry is a submitted supplier Pay.
      2. For each reference, match to a single submitted Commission Settlement.
      3. Lock the Payment Entry Reference row (concurrency protection).
      4. Acquire a shared FOR UPDATE lock on the matching Commission Settlement.
      5. Resolve currencies.
      6. Skip references already fully allocated (idempotency).
      7. Derive per-item previous payments from submitted events.
      8. Allocate across settlement items.
      9. Create + submit one payout event per allocation.
      10. Reconcile aggregate totals against the reference allocation.

    All work happens in the surrounding Payment Entry transaction; any
    failure propagates so the transaction cannot leave a partial record.

    Returns a list of created/submitted event names.
    """
    if isinstance(payment_entry, str):
        pe = frappe.get_doc("Payment Entry", payment_entry)
    else:
        pe = payment_entry

    if pe is None:
        return []

    # Only genuine supplier Pay entries are processed. Customer receipts are
    # handled by the separate collection hooks.
    if _get_attr(pe, "docstatus", 0) != 1:
        return []
    if _get_attr(pe, "payment_type", None) not in (None, "Pay"):
        return []
    if _get_attr(pe, "party_type", None) not in (None, "Supplier"):
        return []

    references = _pe_references(pe)
    if not references:
        return []

    # Deterministic ordering of references (by doctype / reference name) so
    # that Payment Entries involving multiple settlements acquire settlement
    # locks in a consistent order, reducing deadlock risk.
    references = sorted(
        references,
        key=lambda r: (
            _get_attr(r, "reference_doctype", "") or "",
            _get_attr(r, "reference_name", "") or "",
            _get_attr(r, "name", "") or "",
        ),
    )

    if generate_event_key is None or create_and_submit_payout_event is None:
        frappe.throw(_("Payout event factory is unavailable."))

    created_events = []

    # --- Phase 1: Acquire all Payment Entry Reference locks in deterministic
    # (reference) order, before resolving settlements or reading payout
    # history. This is the canonical first step of the locking protocol.
    for pr in references:
        ref_name = _get_attr(pr, "name", None)
        if not ref_name:
            frappe.throw(_("Payment Entry Reference row name is required."))
        lock_rows = frappe.db.sql(
            "SELECT parent FROM `tabPayment Entry Reference` WHERE name = %s FOR UPDATE",
            (ref_name,),
        )
        if not lock_rows:
            frappe.throw(
                _("Payment Entry Reference {0} not found.").format(ref_name)
            )
        locked_parent = lock_rows[0][0] if isinstance(lock_rows[0], (tuple, list)) else lock_rows[0]
        if locked_parent != _get_attr(pe, "name", None):
            frappe.throw(
                _("Payment Entry Reference {0} does not belong to this Payment Entry.").format(
                    ref_name
                )
            )

    # --- Phase 2: Resolve applicable settlements for references with a
    # positive allocation.
    ref_settlements = {}
    for pr in references:
        ref_name = _get_attr(pr, "name", None)
        allocated_amount = flt(_get_attr(pr, "allocated_amount", 0))
        if allocated_amount <= 0:
            continue
        settlement = get_supplier_settlement_for_reference(pe, pr)
        if settlement is None:
            continue
        ref_settlements[ref_name] = settlement

    # --- Phase 3: Acquire all distinct settlement locks in sorted
    # settlement-name order (canonical order, shared with every other
    # operation that changes payout balances).
    sett_names = sorted(
        {
            _get_attr(s, "name", None)
            for s in ref_settlements.values()
            if _get_attr(s, "name", None)
        }
    )
    lock_commission_settlements(sett_names)

    # --- Phase 4: Read payout history and process events.
    for pr in references:
        ref_name = _get_attr(pr, "name", None)

        allocated_amount = flt(_get_attr(pr, "allocated_amount", 0))
        if allocated_amount <= 0:
            continue

        settlement = ref_settlements.get(ref_name)
        if settlement is None:
            continue

        resolved = resolve_supplier_payment_currencies(pe, pr)

        # Build settlement items (with derived previous payments) and the
        # per-item allocation before the idempotency check: the authoritative
        # commission total is a weighted ratio derived from those allocations,
        # not a single independently computed aggregate FX figure.
        sett_items = _get_settlement_items(settlement)
        if not sett_items:
            frappe.throw(
                _("Commission Settlement {0} has no items.").format(
                    _get_attr(settlement, "name", None)
                )
            )
        items = []
        item_to_entry = {}
        for si in sett_items:
            si_name = _get_attr(si, "name", None)
            ce_name = _get_attr(si, "commission_ledger_entry", None)
            if not si_name or not ce_name:
                continue
            comm_balance = flt(_get_attr(si, "amount_included", 0))
            company_balance = flt(_get_attr(si, "base_currency_amount", 0))
            c2c_rate = flt(_get_attr(si, "commission_to_company_rate", 0))
            if c2c_rate <= 0 and resolved.get("commission_currency") == resolved.get("company_currency"):
                c2c_rate = 1.0
            prev_paid = _previously_paid_for_item(
                si_name,
                exclude_source_doctype="Payment Entry",
                exclude_source_name=_get_attr(pe, "name", None),
            )
            items.append(
                {
                    "item": si_name,
                    "settlement_amount": comm_balance,
                    "company_amount": company_balance,
                    "commission_to_company_rate": c2c_rate,
                    "previously_paid": prev_paid,
                }
            )
            item_to_entry[si_name] = ce_name

        if not items:
            frappe.throw(
                _("Commission Settlement {0} has no eligible items.").format(
                    _get_attr(settlement, "name", None)
                )
            )

        try:
            allocations = allocate_supplier_payment_across_items(
                payment_allocation=resolved["settlement_amount"],
                source_allocation=resolved["source_amount"],
                target_exchange_rate=resolved["target_exchange_rate"],
                settlement_fx_rate=resolved["settlement_fx_rate"],
                items=items,
            )
        except NoRemainingItemBalancesError:
            # A valid ERPNext payment may settle only a PI residual after the
            # commission entitlement is already consumed. No payout event is
            # appropriate when there is no commission left to pay.
            continue

        from sales_commission_management.sales_commission_management.utils import (
            currency_precision as _cp_id,
        )

        psrc = _cp_id(resolved["source_currency"])
        psett = _cp_id(resolved["settlement_currency"])
        pcomm = _cp_id(resolved["commission_currency"])
        pcomp = _cp_id(resolved["company_currency"])

        expected_src = flt(
            sum(
                flt(a.get("source_amount", 0)) + flt(a.get("excess_source_amount", 0))
                for a in allocations
            ),
            psrc,
        )
        expected_sett = flt(
            sum(
                flt(a.get("settlement_amount", 0)) + flt(a.get("excess_settlement_amount", 0))
                for a in allocations
            ),
            psett,
        )
        expected_comm = flt(
            sum(flt(a.get("commission_amount", 0)) for a in allocations), pcomm
        )
        expected_comp = flt(
            sum(
                flt(a.get("company_amount", 0)) + flt(a.get("excess_company_amount", 0))
                for a in allocations
            ),
            pcomp,
        )

        # --- Idempotency: validate existing events before skipping. ---
        # Narrow filters to the full source identity and event type.
        try:
            _raw_existing = frappe.db.sql(
                "SELECT event_type, source_amount, settlement_amount, "
                "commission_amount, company_amount, excess_source_amount, "
                "excess_settlement_amount, excess_company_amount "
                "FROM `tabCommission Payout Event` "
                "WHERE source_doctype = %s "
                "  AND source_name = %s "
                "  AND source_row = %s "
                "  AND docstatus = %s "
                "  AND event_type IN ('Payout', 'Payout Reversal') "
                "FOR UPDATE",
                (
                    "Payment Entry",
                    _get_attr(pe, "name", None),
                    ref_name,
                    1,
                ),
                as_dict=True,
            )
            existing_rows = []
            for _r in (_raw_existing or []):
                if isinstance(_r, dict):
                    existing_rows.append(_r)
                else:
                    existing_rows.append(
                        {
                            "event_type": _r[0] if len(_r) > 0 else None,
                            "source_amount": _r[1] if len(_r) > 1 else 0,
                            "settlement_amount": _r[2] if len(_r) > 2 else 0,
                            "commission_amount": _r[3] if len(_r) > 3 else 0,
                            "company_amount": _r[4] if len(_r) > 4 else 0,
                            "excess_source_amount": _r[5] if len(_r) > 5 else 0,
                            "excess_settlement_amount": _r[6] if len(_r) > 6 else 0,
                            "excess_company_amount": _r[7] if len(_r) > 7 else 0,
                        }
                    )
        except Exception as exc:
            frappe.throw(
                _("Failed to look up existing payout events: {0}").format(str(exc))
            )
        # Net totals in all four currencies, accounting for reversals.
        net_src = 0.0
        net_sett = 0.0
        net_comm = 0.0
        net_comp = 0.0
        has_existing = bool(existing_rows)
        for r in existing_rows or []:
            et = _get_attr(r, "event_type", None)
            sign = 1.0 if et == "Payout" else (-1.0 if et == "Payout Reversal" else 0.0)
            net_src += sign * (flt(_get_attr(r, "source_amount", 0)) + flt(_get_attr(r, "excess_source_amount", 0)))
            net_sett += sign * (flt(_get_attr(r, "settlement_amount", 0)) + flt(_get_attr(r, "excess_settlement_amount", 0)))
            net_comm += sign * flt(_get_attr(r, "commission_amount", 0))
            net_comp += sign * (flt(_get_attr(r, "company_amount", 0)) + flt(_get_attr(r, "excess_company_amount", 0)))

        if has_existing:
            fully_reconciles = (
                flt(net_src, psrc) == expected_src
                and flt(net_sett, psett) == expected_sett
                and flt(net_comm, pcomm) == expected_comm
                and flt(net_comp, pcomp) == expected_comp
            )
            if fully_reconciles:
                # Idempotent: already fully processed.
                continue
            # Cross-currency consistency guard: a mixed state where some
            # currency dimensions are already fully reconciled while others
            # remain short is inconsistent history, not a valid incremental
            # payment. Reject before entering delta mode.
            dimensions = [
                (net_src, expected_src, psrc),
                (net_sett, expected_sett, psett),
                (net_comm, expected_comm, pcomm),
                (net_comp, expected_comp, pcomp),
            ]
            active_dimensions = [
                (net, expected, precision)
                for net, expected, precision in dimensions
                if flt(expected, precision) > 0
            ]
            fully_matched = [
                flt(net, precision) == flt(expected, precision)
                for net, expected, precision in active_dimensions
            ]
            if active_dimensions and any(fully_matched) and not all(fully_matched):
                frappe.throw(
                    _("Existing payout events for reference {0} do not fully "
                      "reconcile across currencies; refusing to process partially.").format(ref_name)
                )
            # Over-allocated (existing net exceeds the current reference): fail
            # closed. Decreases are handled by the unreconciliation flow.
            if (
                flt(net_src, psrc) > expected_src + 0.000001
                or flt(net_sett, psett) > expected_sett + 0.000001
                or flt(net_comm, pcomm) > expected_comm + 0.000001
                or flt(net_comp, pcomp) > expected_comp + 0.000001
            ):
                frappe.throw(
                    _("Existing payout events for reference {0} do not fully reconcile; "
                      "refusing to process partially.").format(ref_name)
                )
            # Partial (existing net < expected): incremental delta processing.
            delta_mode = True
        else:
            delta_mode = False

        # Preserve full (current) expected totals for the aggregate check.
        full_expected_src = expected_src
        full_expected_sett = expected_sett
        full_expected_comm = expected_comm
        full_expected_comp = expected_comp

        # Revision counter for unique event keys on incremental deltas.
        revision = 0
        if delta_mode:
            revision = sum(1 for r in (existing_rows or []) if _get_attr(r, "event_type", None) == "Payout")
            # Rebuild items with previously_paid INCLUDING current source prior
            # net, so the delta allocates against truly remaining balances.
            items = []
            item_to_entry = {k: v for k, v in item_to_entry.items()}
            # Rebuild item_to_entry cleanly.
            item_to_entry = {}
            for si in sett_items:
                si_name = _get_attr(si, "name", None)
                ce_name = _get_attr(si, "commission_ledger_entry", None)
                if not si_name or not ce_name:
                    continue
                comm_balance = flt(_get_attr(si, "amount_included", 0))
                company_balance = flt(_get_attr(si, "base_currency_amount", 0))
                c2c_rate = flt(_get_attr(si, "commission_to_company_rate", 0))
                if c2c_rate <= 0 and resolved.get("commission_currency") == resolved.get("company_currency"):
                    c2c_rate = 1.0
                prev_paid = _previously_paid_for_item(si_name)
                items.append(
                    {
                        "item": si_name,
                        "settlement_amount": comm_balance,
                        "company_amount": company_balance,
                        "commission_to_company_rate": c2c_rate,
                        "previously_paid": prev_paid,
                    }
                )
                item_to_entry[si_name] = ce_name

            delta_src = flt(full_expected_src - net_src, psrc)
            delta_sett = flt(full_expected_sett - net_sett, psett)
            if delta_sett <= 0.000001 or delta_src <= 0.000001:
                continue

            try:
                allocations = allocate_supplier_payment_across_items(
                    payment_allocation=delta_sett,
                    source_allocation=delta_src,
                    target_exchange_rate=resolved["target_exchange_rate"],
                    settlement_fx_rate=resolved["settlement_fx_rate"],
                    items=items,
                )
            except NoRemainingItemBalancesError:
                continue

            # Recompute expected (delta) totals for the new events.
            expected_src = flt(
                sum(flt(a.get("source_amount", 0)) + flt(a.get("excess_source_amount", 0)) for a in allocations),
                psrc,
            )
            expected_sett = flt(
                sum(flt(a.get("settlement_amount", 0)) + flt(a.get("excess_settlement_amount", 0)) for a in allocations),
                psett,
            )
            expected_comm = flt(
                sum(flt(a.get("commission_amount", 0)) for a in allocations), pcomm
            )
            expected_comp = flt(
                sum(flt(a.get("company_amount", 0)) + flt(a.get("excess_company_amount", 0)) for a in allocations),
                pcomp,
            )

        # Create + submit one event per allocation.
        ref_event_names = []
        for alloc in allocations:
            item_name = alloc["item"]
            ce_name = item_to_entry.get(item_name)
            if not ce_name:
                continue
            event_key = generate_event_key(
                "Payment Entry",
                _get_attr(pe, "name", None),
                ref_name,
                _get_attr(settlement, "name", None),
                item_name,
                ce_name,
                "Payout",
                revision=revision if revision else None,
            )
            sett_doc = _get_attr(settlement, "settlement_document", None)
            payload = {
                "event_key": event_key,
                "event_type": "Payout",
                "posting_date": _get_attr(pe, "posting_date", None) or frappe.utils.nowdate(),
                "evidence_level": "ERP Payment Voucher",
                "settlement": _get_attr(settlement, "name", None),
                "settlement_item": item_name,
                "commission_entry": ce_name,
                "company": resolved["company_currency"] and (_get_attr(pe, "company", None) or _get_attr(settlement, "company", None)),
                "beneficiary_type": _get_attr(settlement, "beneficiary_type", None),
                "beneficiary": _get_attr(settlement, "sales_person", None) or _get_attr(settlement, "sales_partner", None),
                "source_doctype": "Payment Entry",
                "source_name": _get_attr(pe, "name", None),
                "source_row": ref_name,
                "source_currency": resolved["source_currency"],
                "source_amount": alloc["source_amount"],
                "settlement_currency": resolved["settlement_currency"],
                "settlement_amount": alloc["settlement_amount"],
                "commission_currency": resolved["commission_currency"],
                "commission_amount": alloc["commission_amount"],
                "company_currency": resolved["company_currency"],
                "company_amount": alloc["company_amount"],
                "excess_source_amount": alloc.get("excess_source_amount", 0),
                "excess_settlement_amount": alloc.get("excess_settlement_amount", 0),
                "excess_company_amount": alloc.get("excess_company_amount", 0),
                "excess_reason": alloc.get("excess_reason", ""),
                "fx_from_currency": resolved["commission_currency"],
                "fx_to_currency": resolved["settlement_currency"],
                "fx_rate": (
                    flt(alloc["settlement_amount"] / alloc["commission_amount"], 6)
                    if alloc.get("commission_amount")
                    else resolved["settlement_fx_rate"]
                ),
                "fx_date": _get_attr(settlement, "settlement_fx_date", None)
                or _get_attr(pe, "posting_date", None)
                or frappe.utils.nowdate(),
                "fx_source": "Commission Settlement",
                "payment_fx_from_currency": resolved.get("paid_from_account_currency") or resolved["source_currency"],
                "payment_fx_to_currency": resolved["company_currency"],
                "payment_fx_rate": resolved.get("source_exchange_rate") or resolved["target_exchange_rate"],
                "payment_fx_date": _get_attr(pe, "posting_date", None)
                or frappe.utils.nowdate(),
                "payment_fx_source": "Payment Entry target_exchange_rate",
            }
            # Remove None-valued optional? keep; factory validates required.
            name = create_and_submit_payout_event(payload)
            ref_event_names.append(name)
            created_events.append(name)

        # --- Aggregate reconciliation for this reference. ---
        # Verify submitted event totals match the resolved reference values.
        try:
            # Reconciliation must be reversal-aware: include both Payout and
            # Payout Reversal events and compute signed net amounts, otherwise
            # a decrease (original payout + reversal + new incremental payout)
            # is double-counted and the aggregate check throws.
            _raw_ev = frappe.db.sql(
                "SELECT event_type, source_amount, settlement_amount, commission_amount, "
                "company_amount, excess_source_amount, excess_settlement_amount, "
                "excess_company_amount "
                "FROM `tabCommission Payout Event` "
                "WHERE source_doctype = %s "
                "  AND source_name = %s "
                "  AND source_row = %s "
                "  AND docstatus = %s "
                "  AND event_type IN ('Payout', 'Payout Reversal') "
                "FOR UPDATE",
                (
                    "Payment Entry",
                    _get_attr(pe, "name", None),
                    ref_name,
                    1,
                ),
                as_dict=True,
            )
            ev_rows = []
            for _r in (_raw_ev or []):
                if isinstance(_r, dict):
                    ev_rows.append(_r)
                else:
                    ev_rows.append(
                        {
                            "event_type": _r[0] if len(_r) > 0 else None,
                            "source_amount": _r[1] if len(_r) > 1 else 0,
                            "settlement_amount": _r[2] if len(_r) > 2 else 0,
                            "commission_amount": _r[3] if len(_r) > 3 else 0,
                            "company_amount": _r[4] if len(_r) > 4 else 0,
                            "excess_source_amount": _r[5] if len(_r) > 5 else 0,
                            "excess_settlement_amount": _r[6] if len(_r) > 6 else 0,
                            "excess_company_amount": _r[7] if len(_r) > 7 else 0,
                        }
                    )
            # Signed net totals across Payout (+) and Payout Reversal (-).
            total_src = 0.0
            total_sett = 0.0
            total_comm = 0.0
            total_comp = 0.0
            for r in (ev_rows or []):
                et = _get_attr(r, "event_type", None)
                sign = 1.0 if et == "Payout" else (-1.0 if et == "Payout Reversal" else 0.0)
                total_src += sign * (flt(_get_attr(r, "source_amount", 0)) + flt(_get_attr(r, "excess_source_amount", 0)))
                total_sett += sign * (flt(_get_attr(r, "settlement_amount", 0)) + flt(_get_attr(r, "excess_settlement_amount", 0)))
                total_comm += sign * flt(_get_attr(r, "commission_amount", 0))
                total_comp += sign * (flt(_get_attr(r, "company_amount", 0)) + flt(_get_attr(r, "excess_company_amount", 0)))
            total_src = flt(total_src, psrc)
            total_sett = flt(total_sett, psett)
            total_comm = flt(total_comm, pcomm)
            total_comp = flt(total_comp, pcomp)
            # The submitted events must reproduce the allocation totals exactly:
            # the commission total is a weighted ratio of the per-item balances,
            # so it is compared against the allocation sum, not a single
            # independently derived aggregate rate.
            if total_src != full_expected_src:
                frappe.throw(
                    _("Aggregate source total {0} does not match allocations {1}.").format(
                        total_src, full_expected_src
                    )
                )
            if total_sett != full_expected_sett:
                frappe.throw(
                    _("Aggregate settlement total {0} does not match allocations {1}.").format(
                        total_sett, full_expected_sett
                    )
                )
            if total_comm != full_expected_comm:
                frappe.throw(
                    _("Aggregate commission total {0} does not match allocations {1}.").format(
                        total_comm, full_expected_comm
                    )
                )
            if total_comp != full_expected_comp:
                frappe.throw(
                    _("Aggregate company total {0} does not match allocations {1}.").format(
                        total_comp, full_expected_comp
                    )
                )
        except frappe.ValidationError:
            raise
        except Exception as exc:
            frappe.throw(_("Reconciliation failed: {0}").format(str(exc)))

    return created_events


# Backwards/alias names for supplier payment processing.
process_supplier_payment = process_supplier_payment_entry
handle_supplier_payment_entry = process_supplier_payment_entry
process_payment_entry_supplier = process_supplier_payment_entry


# Backwards/alias names for compatibility with varied test expectations.
allocate_payment_across_settlement_items = allocate_supplier_payment_across_items
allocate_supplier_payment = allocate_supplier_payment_across_items
allocate_settlement_items = allocate_supplier_payment_across_items
calculate_item_allocations = allocate_supplier_payment_across_items
calculate_supplier_payment_allocation = allocate_supplier_payment_across_items
normalize_supplier_payment_allocation = allocate_supplier_payment_across_items
allocate_payment_across_items = allocate_supplier_payment_across_items

get_settlement_for_reference = get_supplier_settlement_for_reference
resolve_currencies = resolve_supplier_payment_currencies
resolve_supplier_payment_currency = resolve_supplier_payment_currencies

# Locking helpers (shared settlement-level serialization protocol).
lock_settlement = lock_commission_settlement
lock_settlements = lock_commission_settlements

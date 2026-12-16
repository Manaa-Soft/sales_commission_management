import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate

# FX snapshot fields are defined in event_factory and imported below.
from sales_commission_management.sales_commission_management.payout import status as _status
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    update_commission_payment_status,
    _get_allocated_amount_in_transaction_currency_safe,
)
from sales_commission_management.sales_commission_management.payout.event_factory import (
    FX_SNAPSHOT_FIELDS,
    generate_event_key,
    get_or_create_payout_event,
)
from sales_commission_management.sales_commission_management.payout.lifecycle import (
    submit_payout_event,
)


def _get_attr(obj, name, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def snapshot_unreconcile_allocations(doc, method=None):
    """before_submit handler for Unreconcile Payment.

    Capture the still-live Payment Entry Reference rows for each affected
    invoice, because ERPNext zeroes/removes them during on_submit. The
    snapshot is stashed on doc.flags and consumed by handle_unreconcile_payment.
    """
    if doc is None:
        return
    if _get_attr(doc, "voucher_type", None) != "Payment Entry":
        return
    pe_name = _get_attr(doc, "voucher_no", None)
    if not pe_name:
        return

    snapshot = {}
    for alloc in (_get_attr(doc, "allocations", None) or []):
        rdt = _get_attr(alloc, "reference_doctype", None)
        rname = _get_attr(alloc, "reference_name", None)
        if not rdt or not rname:
            continue
        rows = frappe.get_all(
            "Payment Entry Reference",
            filters={"parent": pe_name, "reference_doctype": rdt, "reference_name": rname},
            fields=["name", "allocated_amount"],
            order_by="name asc",
        )
        snapshot[(rdt, rname)] = [
            {"name": (r.get("name") if isinstance(r, dict) else getattr(r, "name", None)),
             "allocated_amount": flt(r.get("allocated_amount") if isinstance(r, dict) else getattr(r, "allocated_amount", 0))}
            for r in (rows or [])
        ]
    doc.flags.unreconcile_reference_snapshot = snapshot


def _customer_removed_invoices(unrecon_doc):
    removed = []
    seen = set()
    for alloc in (_get_attr(unrecon_doc, "allocations", None) or []):
        rdt = _get_attr(alloc, "reference_doctype", None)
        rname = _get_attr(alloc, "reference_name", None)
        if rdt not in ("Sales Invoice", "POS Invoice") or not rname:
            continue
        key = (rdt, rname)
        if key in seen:
            continue
        seen.add(key)
        removed.append(key)
    return removed


def _is_payment_entry_source_enabled():
    """Return whether Payment Entry is an active commission source.

    Mirrors update_commission_payment_status() source gating so allocation
    adjustment handlers do not write standalone facts when the source is off.
    """
    if not frappe.db.exists("DocType", "Commission Settings"):
        return True
    enabled = frappe.db.get_single_value("Commission Settings", "enabled")
    if enabled is None:
        enabled = 1
    if not cint(enabled):
        return False
    enable_payment_entry = frappe.db.get_single_value("Commission Settings", "enable_payment_entry")
    if enable_payment_entry is None:
        enable_payment_entry = 1
    return bool(cint(enable_payment_entry))


def _raw_removed_for(unrecon_doc, rdt, rname):
    total = 0.0
    for alloc in (_get_attr(unrecon_doc, "allocations", None) or []):
        if _get_attr(alloc, "reference_doctype", None) == rdt and _get_attr(alloc, "reference_name", None) == rname:
            total += flt(_get_attr(alloc, "allocated_amount", 0))
    return total


def _handle_customer_unreconciliation(pe, unrecon_doc):
    removed = _customer_removed_invoices(unrecon_doc)
    if not removed:
        return
    if not _is_payment_entry_source_enabled():
        return

    snapshot = getattr(unrecon_doc, "flags", None)
    snapshot = getattr(snapshot, "unreconcile_reference_snapshot", None) if snapshot is not None else None
    if not isinstance(snapshot, dict):
        snapshot = {}

    try:
        diagnostics = update_commission_payment_status(
            pe, extra_invoices=removed, emit_collection_events=False
        )
    except Exception:
        frappe.log_error(frappe.get_traceback(), "handle_customer_payment_unreconciliation")
        raise

    if not isinstance(diagnostics, dict):
        diagnostics = {}

    unrecon_name = _get_attr(unrecon_doc, "name", None)
    source_rate = None

    for (rdt, rname) in removed:
        diag = diagnostics.get((rdt, rname)) or {}
        # diagnostics keys may be tuples; ensure lookup
        if not diag:
            for k, v in diagnostics.items():
                if isinstance(k, tuple) and k == (rdt, rname):
                    diag = v
                    break
        cumulative_ratio = flt((diag or {}).get("cumulative_ratio", 0))
        entries = (diag or {}).get("entries") or {}

        snap_rows = snapshot.get((rdt, rname)) if isinstance(snapshot, dict) else None
        if not snap_rows:
            snap_rows = []

        removed_raw_total = _raw_removed_for(unrecon_doc, rdt, rname)

        if not snap_rows:
            # No ref rows to key against; recalculation only.
            continue

        if source_rate is None:
            source_rate = flt(_get_attr(pe, "source_exchange_rate", 0))
            if source_rate <= 0:
                frappe.throw(
                    _("Invalid source exchange rate for Payment Entry {0}.").format(pe.name)
                )

        total_raw = sum(flt(r.get("allocated_amount", 0)) for r in snap_rows) or 0.0
        if total_raw <= 0:
            total_raw = 1.0

        # Build current (post-change) per-row amounts by PE reference row name.
        # This avoids spreading an invoice-level net decrease across untouched rows
        # when only one of several same-invoice references changed.
        current_rows = {}
        try:
            for ref in (_get_attr(pe, "references", None) or []):
                if (
                    _get_attr(ref, "reference_doctype", None) == rdt
                    and _get_attr(ref, "reference_name", None) == rname
                ):
                    ref_name = _get_attr(ref, "name", None)
                    if ref_name:
                        current_rows[ref_name] = flt(_get_attr(ref, "allocated_amount", 0), 6)
        except Exception:
            current_rows = {}

        remaining_removed = flt(removed_raw_total, 6)
        changed_rows = []
        total_changed_weight = 0.0
        for idx, srow in enumerate(snap_rows):
            srow_name = srow.get("name")
            srow_amt = flt(srow.get("allocated_amount", 0))
            previous_allocated = flt(srow_amt, 6)

            if srow_name and srow_name in current_rows:
                # Exact row-level after amount is known.
                new_allocated = min(max(flt(current_rows.get(srow_name), 6), 0.0), previous_allocated)
            elif srow_name and current_rows:
                # Row name known but missing from current refs => removed.
                new_allocated = 0.0
            else:
                # Fallback (legacy/unidentifiable rows): proportional split.
                share = (srow_amt / total_raw) if total_raw else (1.0 / len(snap_rows))
                if idx == len(snap_rows) - 1:
                    removed_share = flt(remaining_removed, 6)
                else:
                    removed_share = flt(removed_raw_total * share, 6)
                    remaining_removed = flt(remaining_removed - removed_share, 6)
                removed_share = min(max(flt(removed_share, 6), 0.0), flt(srow_amt, 6))
                new_allocated = flt(max(previous_allocated - removed_share, 0.0), 6)

            allocation_delta = flt(new_allocated - previous_allocated, 6)
            if abs(allocation_delta) <= 0.000001:
                continue
            weight = abs(allocation_delta)
            changed_rows.append(
                {
                    "srow_name": srow_name,
                    "previous_allocated": previous_allocated,
                    "new_allocated": new_allocated,
                    "allocation_delta": allocation_delta,
                    "weight": weight,
                }
            )
            total_changed_weight += weight

        # 2.4a: emit one standalone allocation reversal per snapshot row / operation.
        # This is independent of Commission Entry existence and uses the snapshot
        # captured before ERPNext removed the reference rows.
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            build_allocation_operation_id,
            build_collection_event_key,
            get_or_create_collection_event,
            _record_standalone_collection_allocation_event,
        )

        operation_token = (
            _get_attr(unrecon_doc, "operation_token", None)
            or unrecon_name
            or "PE-UPDATE-{}".format(pe.name)
        )
        invoice_currency = frappe.get_value(rdt, rname, "currency")
        invoice_company = frappe.get_value(rdt, rname, "company") or _get_attr(pe, "company", None)
        company_currency_invoice = (
            frappe.get_cached_value("Company", invoice_company, "default_currency") if invoice_company else None
        )
        # Prefer posted rounded receivable total when rounding applies.
        rounded_total = flt(frappe.db.get_value(rdt, rname, "base_rounded_total"))
        grand_total = flt(frappe.db.get_value(rdt, rname, "base_grand_total"))
        invoice_total_snapshot = abs(rounded_total if abs(rounded_total) > 0.000001 else grand_total)
        for changed in changed_rows:
            srow_name = changed["srow_name"]
            previous_allocated = changed["previous_allocated"]
            new_allocated = changed["new_allocated"]
            allocation_delta = changed["allocation_delta"]
            company_currency_allocation_delta = flt(allocation_delta * source_rate, 6)
            allocation_operation_id = build_allocation_operation_id(
                pe.name,
                srow_name,
                previous_allocated,
                new_allocated,
                "Unreconcile",
                operation_token,
            )
            prev_allocated_tx = flt(
                _get_allocated_amount_in_transaction_currency_safe(pe, previous_allocated, rdt, rname), 6
            )
            new_allocated_tx = flt(
                _get_allocated_amount_in_transaction_currency_safe(pe, new_allocated, rdt, rname), 6
            )
            _record_standalone_collection_allocation_event(
                allocation_operation_id=allocation_operation_id,
                operation_type="Unreconcile",
                posting_date=_get_attr(pe, "posting_date", None) or nowdate(),
                company=invoice_company,
                reference_doctype=rdt,
                reference_name=rname,
                invoice_currency=invoice_currency,
                company_currency=company_currency_invoice,
                invoice_total_snapshot=flt(invoice_total_snapshot, 6),
                payment_entry=pe.name,
                payment_reference=srow_name,
                party_account_currency=_get_attr(pe, "party_account_currency", None),
                previous_allocated_amount=previous_allocated,
                new_allocated_amount=new_allocated,
                allocation_delta=allocation_delta,
                invoice_currency_allocation_delta=flt(new_allocated_tx - prev_allocated_tx, 6),
                company_currency_allocation_delta=company_currency_allocation_delta,
                source_exchange_rate=source_rate,
                cumulative_ratio=cumulative_ratio,
                is_reversal=1,
            )

        for ce_name, info in (entries or {}).items():
            delta = flt((info or {}).get("delta", 0))
            if abs(delta) <= 0.000001:
                continue

            remaining_eligibility_delta = flt(delta, 6)
            for idx, changed in enumerate(changed_rows):
                srow_name = changed["srow_name"]
                previous_allocated = changed["previous_allocated"]
                new_allocated = changed["new_allocated"]
                allocation_delta = changed["allocation_delta"]
                if idx == len(changed_rows) - 1:
                    row_delta = flt(remaining_eligibility_delta, 6)
                else:
                    share = (
                        changed["weight"] / total_changed_weight
                        if total_changed_weight
                        else (1.0 / len(changed_rows))
                    )
                    row_delta = flt(delta * share, 6)
                    remaining_eligibility_delta = flt(remaining_eligibility_delta - row_delta, 6)

                collection_source_key = "|".join([
                    pe.name or "",
                    srow_name or "",
                    rdt or "",
                    rname or "",
                    "Reversal",
                ])
                party_currency = _get_attr(pe, "party_account_currency", None)
                commission_currency = frappe.db.get_value("Commission Entry", ce_name, "commission_currency")
                company_currency = frappe.db.get_value("Commission Entry", ce_name, "company_currency")

                company_currency_allocation_delta = flt(allocation_delta * source_rate, 6)
                allocation_operation_id = build_allocation_operation_id(
                    pe.name,
                    srow_name,
                    previous_allocated,
                    new_allocated,
                    "Decrease",
                    operation_token,
                )
                legacy_event_key = "|".join([ce_name or "", pe.name or "", srow_name or "", "Reversal"])
                event_key = build_collection_event_key(
                    ce_name,
                    allocation_operation_id,
                    "Reversal",
                    legacy_event_key=legacy_event_key,
                )
                new_allocated_tx = _get_allocated_amount_in_transaction_currency_safe(
                    pe, flt(new_allocated, 6), rdt, rname
                )
                get_or_create_collection_event({
                    "event_key": event_key,
                    "legacy_event_key": legacy_event_key,
                    "allocation_operation_id": allocation_operation_id,
                    "operation_type": "Decrease",
                    "collection_source_key": collection_source_key,
                    "parent": ce_name,
                    "parentfield": "collection_events",
                    "parenttype": "Commission Entry",
                    "payment_entry": pe.name,
                    "payment_reference": srow_name,
                    "posting_date": _get_attr(pe, "posting_date", None) or nowdate(),
                    "party_account_currency": party_currency,
                    "invoice_currency": invoice_currency,
                    "commission_currency": commission_currency,
                    "company_currency": company_currency,
                    "allocated_amount": flt(new_allocated, 6),
                    "invoice_currency_allocated": flt(new_allocated_tx, 6),
                    "company_currency_allocated": flt(new_allocated * source_rate, 6),
                    "previous_allocated_amount": previous_allocated,
                    "new_allocated_amount": new_allocated,
                    "allocation_delta": allocation_delta,
                    "company_currency_allocation_delta": company_currency_allocation_delta,
                    "source_exchange_rate": source_rate,
                    "collection_ratio": flt(cumulative_ratio * 100.0, 6),
                    "eligibility_delta": flt(row_delta, 6),
                    "is_reversal": 1,
                })


def _handle_supplier_unreconciliation(pe, unrecon_doc):
    # Collect affected invoices + snapshot rows.
    affected_invoices = set()
    affected_source_rows = set()
    snapshot = getattr(getattr(unrecon_doc, "flags", None), "unreconcile_reference_snapshot", None)
    if not isinstance(snapshot, dict):
        snapshot = {}

    for alloc in (_get_attr(unrecon_doc, "allocations", None) or []):
        rdt = _get_attr(alloc, "reference_doctype", None)
        rname = _get_attr(alloc, "reference_name", None)
        if rdt != "Purchase Invoice" or not rname:
            continue
        affected_invoices.add(rname)
        for s in (snapshot.get((rdt, rname)) or []):
            if s.get("name"):
                affected_source_rows.add(s.get("name"))

    if not affected_invoices:
        return

    # Gather submitted payout events for this Payment Entry.
    events = frappe.get_all(
        "Commission Payout Event",
        filters={
            "source_doctype": "Payment Entry",
            "source_name": pe.name,
            "event_type": "Payout",
            "docstatus": 1,
        },
        fields=["name", "source_row", "settlement", "settlement_item", "commission_entry"],
    )

    matched = []  # list of (event_row, settlement_name, settlement_doc)
    for ev in events or []:
        ev_name = ev.get("name") if isinstance(ev, dict) else getattr(ev, "name", None)
        sr = ev.get("source_row") if isinstance(ev, dict) else getattr(ev, "source_row", None)
        sett_name = ev.get("settlement") if isinstance(ev, dict) else getattr(ev, "settlement", None)
        sett_doc = None
        if sett_name and frappe.db.exists("Commission Settlement", sett_name):
            sett_doc = frappe.get_doc("Commission Settlement", sett_name)
        sett_invoice = _get_attr(sett_doc, "settlement_document", None)

        is_match = False
        if affected_source_rows and sr in affected_source_rows:
            is_match = True
        elif not affected_source_rows and sett_invoice in affected_invoices:
            is_match = True
        elif sett_invoice in affected_invoices and (not affected_source_rows or sr not in _live_pe_ref_rows(pe.name, "Purchase Invoice", sett_invoice)):
            # fallback: source_row not a live PE reference row anymore
            is_match = True

        if is_match:
            matched.append((ev, sett_name, sett_doc))

    if not matched:
        return

    settlement_names = {sn for (_, sn, _) in matched if sn}
    linked_settlement = _get_attr(pe, "commission_settlement", None)
    if linked_settlement:
        settlement_names.add(linked_settlement)

    # Lock settlements sorted (canonical protocol).
    for settlement_name in sorted(n for n in settlement_names if n):
        locked = frappe.db.sql(
            "SELECT name FROM `tabCommission Settlement` WHERE name = %s FOR UPDATE",
            (settlement_name,),
        )
        if not locked:
            frappe.throw(
                _("Commission Settlement {0} linked to a payout event was not found.").format(settlement_name)
            )

    _prev_ignore = getattr(frappe.flags, "ignore_permissions", False)
    frappe.flags.ignore_permissions = True
    try:
        for ev, sett_name, sett_doc in matched:
            ev_name = ev.get("name") if isinstance(ev, dict) else getattr(ev, "name", None)
            if not ev_name:
                continue
            orig = frappe.get_doc("Commission Payout Event", ev_name)

            existing_reversals = frappe.get_all(
                "Commission Payout Event",
                filters={"reversal_of": ev_name, "docstatus": 1},
                fields=["name"],
                limit=1,
            )
            if existing_reversals:
                continue

            source_row = _get_attr(orig, "source_row", None)
            event_key = generate_event_key(
                "Payment Entry",
                pe.name,
                source_row,
                _get_attr(orig, "settlement", None),
                _get_attr(orig, "settlement_item", None),
                _get_attr(orig, "commission_entry", None),
                "Payout Reversal",
                reversal_of=orig.name,
            )
            existing = frappe.db.get_value("Commission Payout Event", {"event_key": event_key}, "name")
            if existing:
                continue

            payload = {
                "event_key": event_key,
                "event_type": "Payout Reversal",
                "posting_date": frappe.utils.nowdate(),
                "evidence_level": _get_attr(orig, "evidence_level", None) or "ERP Payment Voucher",
                "settlement": _get_attr(orig, "settlement", None),
                "settlement_item": _get_attr(orig, "settlement_item", None),
                "commission_entry": _get_attr(orig, "commission_entry", None),
                "company": _get_attr(orig, "company", None),
                "beneficiary_type": _get_attr(orig, "beneficiary_type", None),
                "beneficiary": _get_attr(orig, "beneficiary", None),
                "source_doctype": "Payment Entry",
                "source_name": pe.name,
                "source_row": source_row,
                "source_currency": _get_attr(orig, "source_currency", None),
                "source_amount": flt(_get_attr(orig, "source_amount", 0)),
                "settlement_currency": _get_attr(orig, "settlement_currency", None),
                "settlement_amount": flt(_get_attr(orig, "settlement_amount", 0)),
                "commission_currency": _get_attr(orig, "commission_currency", None),
                "commission_amount": flt(_get_attr(orig, "commission_amount", 0)),
                "company_currency": _get_attr(orig, "company_currency", None),
                "company_amount": flt(_get_attr(orig, "company_amount", 0)),
                "excess_source_amount": flt(_get_attr(orig, "excess_source_amount", 0)),
                "excess_settlement_amount": flt(_get_attr(orig, "excess_settlement_amount", 0)),
                "excess_company_amount": flt(_get_attr(orig, "excess_company_amount", 0)),
                "excess_reason": _get_attr(orig, "excess_reason", None),
                "reversal_of": orig.name,
            }
            # Preserve the original event's FX snapshot on the reversal so the
            # cancellation keeps its historical conversion evidence instead of
            # losing it (or recalculating it with a later exchange rate).
            for field in FX_SNAPSHOT_FIELDS:
                payload[field] = _get_attr(orig, field, None)
            get_or_create_payout_event(payload)
            rev_name = frappe.db.get_value("Commission Payout Event", {"event_key": event_key}, "name")
            if rev_name:
                submit_payout_event(rev_name)
    finally:
        frappe.flags.ignore_permissions = _prev_ignore

    # Refresh settlements + commission entries. Fail closed: a stale status
    # after a committed reversal is a financial correctness defect, so any
    # refresh failure must propagate and roll back the transaction.
    for settlement_name in sorted(n for n in settlement_names if n):
        _status.refresh_settlement_payout_status(settlement_name)

    ce_names = set()
    for ev, _, _ in matched:
        ev_name = ev.get("name") if isinstance(ev, dict) else getattr(ev, "name", None)
        if not ev_name:
            continue
        orig = frappe.get_doc("Commission Payout Event", ev_name)
        ce = _get_attr(orig, "commission_entry", None)
        if ce:
            ce_names.add(ce)
    for ce_name in ce_names:
        _status.refresh_commission_entry_payout_projection(ce_name, for_update=True)


def _live_pe_ref_rows(pe_name, ref_doctype, ref_name):
    rows = frappe.get_all(
        "Payment Entry Reference",
        filters={"parent": pe_name, "reference_doctype": ref_doctype, "reference_name": ref_name},
        fields=["name"],
    )
    return { (r.get("name") if isinstance(r, dict) else getattr(r, "name", None)) for r in (rows or []) }


def handle_unreconcile_payment(doc, method=None):
    """Entry point registered in hooks.py for Unreconcile Payment.on_submit."""
    if doc is None:
        return
    if _get_attr(doc, "docstatus", 0) != 1:
        return
    if _get_attr(doc, "voucher_type", None) != "Payment Entry":
        return

    pe_name = _get_attr(doc, "voucher_no", None)
    if not pe_name or not frappe.db.exists("Payment Entry", pe_name):
        return

    pe = frappe.get_doc("Payment Entry", pe_name)

    try:
        if pe.payment_type == "Receive" and pe.party_type == "Customer":
            _handle_customer_unreconciliation(pe, doc)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "handle_customer_payment_unreconciliation")
        raise

    try:
        if pe.payment_type == "Pay" and pe.party_type == "Supplier":
            _handle_supplier_unreconciliation(pe, doc)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "handle_supplier_payment_unreconciliation")
        raise


def _build_ref_map(d):
    m = {}
    for r in (_get_attr(d, "references", None) or []):
        key = (_get_attr(r, "reference_doctype", None), _get_attr(r, "reference_name", None))
        if not key[0] or not key[1]:
            continue
        m[key] = m.get(key, 0.0) + flt(_get_attr(r, "allocated_amount", 0))
    return m


def _before_rows_for(d, rdt, rname):
    out = []
    for r in (_get_attr(d, "references", None) or []):
        if _get_attr(r, "reference_doctype", None) == rdt and _get_attr(r, "reference_name", None) == rname:
            out.append({"name": _get_attr(r, "name", None), "allocated_amount": flt(_get_attr(r, "allocated_amount", 0))})
    return out


def _handle_customer_allocation_increases(pe, before_doc, increased_invoices, before_map, after_map):
    """Create immutable allocation-delta collection events for customer increases.

    Eligibility is recalculated from all submitted PEs; events record the
    signed allocation delta for this operation only.
    """
    from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
        build_allocation_operation_id,
        build_collection_event_key,
        get_or_create_collection_event,
        update_commission_payment_status,
    )

    if not _is_payment_entry_source_enabled():
        return

    # Refresh eligibility without emitting default submit events.
    diagnostics = update_commission_payment_status(
        pe, extra_invoices=increased_invoices, emit_collection_events=False
    )
    if not isinstance(diagnostics, dict):
        diagnostics = {}

    pe_name = _get_attr(pe, "name", None)
    source_rate = flt(_get_attr(pe, "source_exchange_rate", 0))
    if source_rate <= 0:
        frappe.throw(_("Invalid source exchange rate for Payment Entry {0}.").format(pe_name))

    operation_token = (
        _get_attr(pe, "modified", None)
        or _get_attr(pe, "posting_date", None)
        or pe_name
    )

    for (rdt, rname) in increased_invoices:
        before_amt = flt(before_map.get((rdt, rname), 0.0))
        after_amt = flt(after_map.get((rdt, rname), 0.0))
        if after_amt <= before_amt + 0.000001:
            continue

        diag = diagnostics.get((rdt, rname)) or {}
        if not diag:
            for k, v in diagnostics.items():
                if isinstance(k, tuple) and k == (rdt, rname):
                    diag = v
                    break
        cumulative_ratio = flt((diag or {}).get("cumulative_ratio", 0))
        entries = (diag or {}).get("entries") or {}

        # Build per-ref before/after maps.
        before_refs = {
            _get_attr(r, "name", None): flt(_get_attr(r, "allocated_amount", 0))
            for r in (_get_attr(before_doc, "references", None) or [])
            if _get_attr(r, "reference_doctype", None) == rdt
            and _get_attr(r, "reference_name", None) == rname
            and _get_attr(r, "name", None)
        }
        after_refs = [
            r
            for r in (_get_attr(pe, "references", None) or [])
            if _get_attr(r, "reference_doctype", None) == rdt
            and _get_attr(r, "reference_name", None) == rname
        ]
        if not after_refs:
            continue

        # Distribute eligibility delta only across refs whose allocations actually changed.
        changed_refs = []
        total_changed_weight = 0.0
        for ref in after_refs:
            ref_name = _get_attr(ref, "name", None)
            if not ref_name:
                continue
            new_allocated = flt(_get_attr(ref, "allocated_amount", 0), 6)
            previous_allocated = flt(before_refs.get(ref_name, 0.0), 6)
            allocation_delta = flt(new_allocated - previous_allocated, 6)
            if abs(allocation_delta) <= 0.000001:
                continue
            weight = abs(allocation_delta)
            changed_refs.append(
                {
                    "ref": ref,
                    "ref_name": ref_name,
                    "new_allocated": new_allocated,
                    "previous_allocated": previous_allocated,
                    "allocation_delta": allocation_delta,
                    "weight": weight,
                }
            )
            total_changed_weight += weight

        # 2.4a: record standalone invoice-level allocation fact once per changed
        # reference row, independently of Commission Entry existence.
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _record_standalone_collection_allocation_event,
        )

        invoice_currency = frappe.get_value(rdt, rname, "currency")
        invoice_company = frappe.get_value(rdt, rname, "company") or _get_attr(pe, "company", None)
        company_currency_invoice = (
            frappe.get_cached_value("Company", invoice_company, "default_currency") if invoice_company else None
        )
        # Prefer posted rounded receivable total when rounding applies.
        rounded_total = flt(frappe.db.get_value(rdt, rname, "base_rounded_total"))
        grand_total = flt(frappe.db.get_value(rdt, rname, "base_grand_total"))
        invoice_total_snapshot = abs(rounded_total if abs(rounded_total) > 0.000001 else grand_total)

        for changed in changed_refs:
            ref_name = changed["ref_name"]
            new_allocated = changed["new_allocated"]
            previous_allocated = changed["previous_allocated"]
            allocation_delta = changed["allocation_delta"]
            company_currency_allocation_delta = flt(allocation_delta * source_rate, 6)
            allocation_operation_id = build_allocation_operation_id(
                pe_name,
                ref_name,
                previous_allocated,
                new_allocated,
                "Reconcile",
                operation_token,
            )
            prev_allocated_tx = flt(
                _get_allocated_amount_in_transaction_currency_safe(pe, previous_allocated, rdt, rname), 6
            )
            new_allocated_tx = flt(
                _get_allocated_amount_in_transaction_currency_safe(pe, new_allocated, rdt, rname), 6
            )
            _record_standalone_collection_allocation_event(
                allocation_operation_id=allocation_operation_id,
                operation_type="Reconcile",
                posting_date=_get_attr(pe, "posting_date", None) or nowdate(),
                company=invoice_company,
                reference_doctype=rdt,
                reference_name=rname,
                invoice_currency=invoice_currency,
                company_currency=company_currency_invoice,
                invoice_total_snapshot=flt(invoice_total_snapshot, 6),
                payment_entry=pe_name,
                payment_reference=ref_name,
                party_account_currency=_get_attr(pe, "party_account_currency", None),
                previous_allocated_amount=previous_allocated,
                new_allocated_amount=new_allocated,
                allocation_delta=allocation_delta,
                invoice_currency_allocation_delta=flt(new_allocated_tx - prev_allocated_tx, 6),
                company_currency_allocation_delta=company_currency_allocation_delta,
                source_exchange_rate=source_rate,
                cumulative_ratio=cumulative_ratio,
                is_reversal=0,
            )

        if not entries:
            continue

        for ce_name, info in (entries or {}).items():
            total_eligibility_delta = flt((info or {}).get("delta", 0))
            remaining_eligibility_delta = flt(total_eligibility_delta, 6)
            for idx, changed in enumerate(changed_refs):
                ref = changed["ref"]
                ref_name = changed["ref_name"]
                new_allocated = changed["new_allocated"]
                previous_allocated = changed["previous_allocated"]
                allocation_delta = changed["allocation_delta"]
                if idx == len(changed_refs) - 1:
                    ref_eligibility_delta = flt(remaining_eligibility_delta, 6)
                else:
                    share = (
                        changed["weight"] / total_changed_weight
                        if total_changed_weight
                        else (1.0 / len(changed_refs))
                    )
                    ref_eligibility_delta = flt(total_eligibility_delta * share, 6)
                    remaining_eligibility_delta = flt(
                        remaining_eligibility_delta - ref_eligibility_delta, 6
                    )

                company_currency_allocation_delta = flt(allocation_delta * source_rate, 6)
                allocation_operation_id = build_allocation_operation_id(
                    pe_name,
                    ref_name,
                    previous_allocated,
                    new_allocated,
                    "Increase",
                    operation_token,
                )
                event_key = build_collection_event_key(ce_name, allocation_operation_id, "Collection")
                legacy_event_key = "|".join([ce_name or "", pe_name or "", ref_name or "", "Collection"])
                collection_source_key = "|".join([pe_name or "", ref_name or "", rdt or "", rname or "", "Collection"])

                invoice_currency = frappe.get_value(rdt, rname, "currency")
                commission_currency = frappe.db.get_value("Commission Entry", ce_name, "commission_currency")
                company_currency = frappe.db.get_value("Commission Entry", ce_name, "company_currency")
                ref_allocated_tx = _get_allocated_amount_in_transaction_currency_safe(
                    pe, flt(_get_attr(ref, "allocated_amount", 0)), rdt, rname
                )

                get_or_create_collection_event({
                    "event_key": event_key,
                    "legacy_event_key": legacy_event_key,
                    "allocation_operation_id": allocation_operation_id,
                    "operation_type": "Increase",
                    "collection_source_key": collection_source_key,
                    "parent": ce_name,
                    "parentfield": "collection_events",
                    "parenttype": "Commission Entry",
                    "payment_entry": pe_name,
                    "payment_reference": ref_name,
                    "posting_date": _get_attr(pe, "posting_date", None) or nowdate(),
                    "party_account_currency": _get_attr(pe, "party_account_currency", None),
                    "invoice_currency": invoice_currency,
                    "commission_currency": commission_currency,
                    "company_currency": company_currency,
                    "allocated_amount": flt(new_allocated, 6),
                    "invoice_currency_allocated": flt(ref_allocated_tx, 6),
                    "company_currency_allocated": flt(new_allocated * source_rate, 6),
                    "previous_allocated_amount": previous_allocated,
                    "new_allocated_amount": new_allocated,
                    "allocation_delta": allocation_delta,
                    "company_currency_allocation_delta": company_currency_allocation_delta,
                    "source_exchange_rate": source_rate,
                    "collection_ratio": flt(cumulative_ratio * 100.0, 6),
                    "eligibility_delta": flt(ref_eligibility_delta, 6),
                    "is_reversal": 0,
                })


def handle_payment_entry_update_after_submit(doc, method=None):
    """Handle allocation changes made via Payment Reconciliation (in-place PE save)."""
    if doc is None:
        return
    if _get_attr(doc, "doctype", None) != "Payment Entry":
        return

    try:
        before = doc.get_doc_before_save()
    except Exception:
        frappe.log_error(frappe.get_traceback(), "handle_payment_entry_update_after_submit")
        raise
    # A missing previous version is a distinct case from "no allocation change":
    # it means this Payment Entry has never been persisted before, so there is
    # no prior allocation state to reconcile against. Handle it explicitly
    # instead of silently treating it as an unchanged allocation.
    if before is None:
        return

    before_map = _build_ref_map(before)
    after_map = _build_ref_map(doc)

    removed_customer = []
    removed_supplier = []  # invoice names (decreased allocations)
    increased_supplier = []  # invoice names (new or increased allocations)
    before_rows_by_invoice = {}
    # All supplier Purchase Invoice keys present before or after.
    supplier_keys = set()
    for key in list(before_map.keys()) + list(after_map.keys()):
        if isinstance(key, tuple) and len(key) == 2 and key[0] == "Purchase Invoice":
            supplier_keys.add(key)
    for key in supplier_keys:
        before_amt = before_map.get(key, 0.0)
        after_amt = after_map.get(key, 0.0)
        rdt, rname = key
        if after_amt < before_amt - 0.000001:
            if rname not in removed_supplier:
                removed_supplier.append(rname)
            before_rows_by_invoice[(rdt, rname)] = _before_rows_for(before, rdt, rname)
        elif after_amt > before_amt + 0.000001:
            if rname not in increased_supplier:
                increased_supplier.append(rname)
                if (rdt, rname) not in before_rows_by_invoice:
                    before_rows_by_invoice[(rdt, rname)] = _before_rows_for(before, rdt, rname)

    # Customer-side decreases (existing behaviour).
    increased_customer = []  # (rdt, rname)
    for key, before_amt in before_map.items():
        after_amt = after_map.get(key, 0.0)
        rdt, rname = key
        if rdt not in ("Sales Invoice", "POS Invoice"):
            continue
        if after_amt < before_amt - 0.000001:
            if (rdt, rname) not in removed_customer:
                removed_customer.append((rdt, rname))
        elif after_amt > before_amt + 0.000001:
            if (rdt, rname) not in increased_customer:
                increased_customer.append((rdt, rname))
    # New references (not present before) are also increases.
    for key, after_amt in after_map.items():
        rdt, rname = key
        if rdt not in ("Sales Invoice", "POS Invoice"):
            continue
        before_amt = before_map.get(key, 0.0)
        if after_amt > before_amt + 0.000001 and (rdt, rname) not in increased_customer:
            increased_customer.append((rdt, rname))

    if not removed_customer and not increased_customer and not removed_supplier and not increased_supplier:
        return

    pe = doc
    pe_name = _get_attr(pe, "name", None)

    # Customer side: recalc + reversal events (reuse handler with a pseudo-doc).
    if removed_customer and _get_attr(pe, "payment_type", None) == "Receive" and _get_attr(pe, "party_type", None) == "Customer":
        # Build pseudo unreconcile doc.
        class _Pseudo:
            pass
        pseudo = _Pseudo()
        pseudo.voucher_no = pe_name
        pseudo.allocations = []
        for (rdt, rname) in removed_customer:
            delta_amt = before_map.get((rdt, rname), 0.0) - after_map.get((rdt, rname), 0.0)
            pseudo.allocations.append(type("A", (), {"reference_doctype": rdt, "reference_name": rname, "allocated_amount": delta_amt})())
        pseudo.flags = type("F", (), {})()
        pseudo.flags.unreconcile_reference_snapshot = {}
        for (rdt, rname) in removed_customer:
            pseudo.flags.unreconcile_reference_snapshot[(rdt, rname)] = before_rows_by_invoice.get((rdt, rname)) or _before_rows_for(before, rdt, rname)
        pseudo.name = "PE-UPDATE-{}".format(pe_name)
        pseudo.operation_token = _get_attr(pe, "modified", None) or pe_name
        try:
            _handle_customer_unreconciliation(pe, pseudo)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "handle_customer_payment_update_after_submit")
            raise

    # Customer side: allocation increases.
    if increased_customer and _get_attr(pe, "payment_type", None) == "Receive" and _get_attr(pe, "party_type", None) == "Customer":
        try:
            _handle_customer_allocation_increases(pe, before, increased_customer, before_map, after_map)
        except Exception:
            frappe.log_error(frappe.get_traceback(), "handle_customer_payment_update_after_submit")
            raise

    # Supplier side.
    if (removed_supplier or increased_supplier) and _get_attr(pe, "payment_type", None) == "Pay" and _get_attr(pe, "party_type", None) == "Supplier":
        # Reverse fully-unallocated/reduced references (existing behaviour).
        if removed_supplier:
            class _Pseudo:
                pass
            pseudo = _Pseudo()
            pseudo.voucher_no = pe_name
            pseudo.allocations = []
            for rname in removed_supplier:
                before_amt = flt(before_map.get(("Purchase Invoice", rname), 0.0))
                pseudo.allocations.append(type("A", (), {"reference_doctype": "Purchase Invoice", "reference_name": rname, "allocated_amount": before_amt})())
            pseudo.flags = type("F", (), {})()
            pseudo.flags.unreconcile_reference_snapshot = {}
            for rname in removed_supplier:
                pseudo.flags.unreconcile_reference_snapshot[("Purchase Invoice", rname)] = before_rows_by_invoice.get(("Purchase Invoice", rname), [])
            pseudo.name = "PE-UPDATE-{}".format(pe_name)
            try:
                _handle_supplier_unreconciliation(pe, pseudo)
            except Exception:
                frappe.log_error(frappe.get_traceback(), "handle_supplier_payment_update_after_submit")
                raise

        # Process current positive allocations (new or increased). Idempotency
        # and partial/delta handling live inside process_supplier_payment_entry.
        has_positive = any(
            flt(after_map.get(("Purchase Invoice", rname), 0.0)) > 0.000001
            for rname in (removed_supplier + increased_supplier)
        ) or any(
            flt(amt) > 0.000001
            for (rdt, _), amt in after_map.items()
            if rdt == "Purchase Invoice"
        )
        if has_positive:
            try:
                from sales_commission_management.sales_commission_management.payout.supplier_payment import (
                    process_supplier_payment_entry,
                )

                process_supplier_payment_entry(pe)
            except Exception:
                frappe.log_error(frappe.get_traceback(), "handle_supplier_payment_update_after_submit")
                raise

            # Refresh affected settlement payout statuses (fail closed).
            try:
                from sales_commission_management.sales_commission_management.payout import status as _status_mod

                affected = []
                for rname in (removed_supplier + increased_supplier):
                    if rname not in affected:
                        affected.append(rname)
                # Include all current positive PI references.
                for (rdt, rname), amt in after_map.items():
                    if rdt == "Purchase Invoice" and flt(amt) > 0.000001 and rname not in affected:
                        affected.append(rname)

                for rname in affected:
                    ref_row = frappe.db.get_value(
                        "Payment Entry Reference",
                        {"parent": pe_name, "reference_doctype": "Purchase Invoice", "reference_name": rname},
                        "name",
                    )
                    if not ref_row:
                        continue
                    pr_doc = frappe.get_doc("Payment Entry Reference", ref_row)
                    from sales_commission_management.sales_commission_management.payout.supplier_payment import (
                        get_supplier_settlement_for_reference,
                    )

                    sett = get_supplier_settlement_for_reference(pe, pr_doc)
                    if sett is not None:
                        _status_mod.refresh_settlement_payout_status(
                            _get_attr(sett, "name", None)
                        )
            except Exception:
                frappe.log_error(frappe.get_traceback(), "handle_supplier_payment_update_after_submit")
                raise

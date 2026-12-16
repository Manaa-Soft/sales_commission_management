import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate, now_datetime

from sales_commission_management.sales_commission_management.attribution import (
    STATUS_ITEM_LEVEL,
    STATUS_LEGACY_NO_SNAPSHOT,
    STATUS_VALID,
    is_blocking,
    resolve_frozen_attribution,
)
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    get_applicable_commission_plans,
)
from sales_commission_management.sales_commission_management.plan_versioning import (
    get_snapshot_required_from,
)


def _resolve_period_earning_event(source_doctype, source_name, company, eligibility_doc=None):
    """Resolve earning-event eligibility for period close (P0 Step 6).

    VALID frozen snapshots decide. LEGACY documents use their snapshot
    earning event when present, otherwise live plan eligibility (existing
    behavior). Blocking resolver statuses fail closed immediately.
    Returns ``(None, None)`` only for LEGACY documents with no plan.
    """
    res = resolve_frozen_attribution(source_doctype, source_name)
    status = res.get("status")
    if status == STATUS_ITEM_LEVEL:
        # Item-level agreement: earning events live per component and are
        # reconciled by _v7_missing_components().
        return "ITEM_LEVEL", None
    if is_blocking(status):
        frappe.throw(
            _(
                "Cannot close period: frozen commission attribution for "
                "{0} {1} is {2} ({3})."
            ).format(source_doctype, source_name, status, res.get("message") or "")
        )
    snapshot = res.get("snapshot") if isinstance(res.get("snapshot"), dict) else {}
    if status == STATUS_VALID:
        if cint(snapshot.get("schema_version")) >= 7:
            # Item-level agreement: earning events live per component and are
            # reconciled by _v7_missing_components().
            return "ITEM_LEVEL", None
        return (
            snapshot.get("earning_event") or "On Invoice Submit",
            res.get("plan") or snapshot.get("plan"),
        )

    # LEGACY_NO_SNAPSHOT (explicit cutover policy): snapshot earning event
    # when the snapshot carries one; ambiguous contributor configuration
    # still blocks, preserving the prior DN-section behavior.
    if snapshot:
        if snapshot.get("contributor_source") not in (
            "Plan Contributors",
            "Sales Invoice Sales Team",
            "No Internal Contributors",
        ):
            frappe.throw(
                _(
                    "Ambiguous historical commission attribution for "
                    "{0} {1}."
                ).format(source_doctype, source_name)
            )
        if snapshot.get("plan") and snapshot.get("earning_event"):
            return snapshot.get("earning_event"), snapshot.get("plan")

    if eligibility_doc is None:
        return snapshot.get("earning_event"), snapshot.get("plan")

    plans = get_applicable_commission_plans(
        getattr(eligibility_doc, "customer", None),
        getattr(eligibility_doc, "customer_group", None),
        getattr(eligibility_doc, "territory", None),
        company,
        getattr(eligibility_doc, "posting_date", None),
    )
    if not plans:
        return None, None
    winning_plan = plans[0]
    plan_doc = (
        winning_plan
        if hasattr(winning_plan, "earning_event")
        else frappe.get_doc("Commission Plan", winning_plan.name)
    )
    return (
        getattr(plan_doc, "earning_event", None) or "On Invoice Submit",
        getattr(plan_doc, "name", None),
    )


def _v7_missing_components(invoice, source_doctype=None, on_payment_due=None):
    """Return frozen component attribution ids that should have entries but do not.

    Each v7 component is reconciled independently: On Invoice Submit always
    has an entry at submission; On Payment has one once payment is due
    (invoice paid), or always for POS (settled at submission); On Delivery is
    reconciled by the Delivery Note section.
    """
    source_doctype = source_doctype or getattr(invoice, "doctype", None)
    from sales_commission_management.sales_commission_management.item_attribution import (
        load_item_attribution_snapshot,
    )

    # Callers may pass get_all rows (dicts without a doctype attribute). The
    # snapshot validator requires the full document (exact item row set), so
    # load it instead of validating against a stub.
    snapshot_doc = invoice
    if not getattr(invoice, "doctype", None):
        if not source_doctype or not getattr(invoice, "name", None):
            frappe.throw(_("Cannot resolve item attribution without a source doctype."))
        snapshot_doc = frappe.get_doc(source_doctype, invoice.name)
    snapshot = load_item_attribution_snapshot(snapshot_doc)
    if not snapshot:
        return []
    rows = frappe.get_all(
        "Commission Entry",
        filters={
            "source_doctype": source_doctype,
            "source_name": getattr(invoice, "name", None),
            "docstatus": 1,
        },
        fields=["source_row", "attribution_id"],
    )
    have = {
        (r.get("source_row"), r.get("attribution_id")) for r in (rows or [])
    }
    if on_payment_due is None:
        try:
            on_payment_due = flt(getattr(invoice, "outstanding_amount", 0)) < flt(
                getattr(invoice, "grand_total", 0)
            )
        except Exception:
            on_payment_due = False
    missing = []
    for row_name, row in (snapshot.get("items") or {}).items():
        if row.get("resolution_status") != "Resolved":
            continue
        for component in row.get("components") or []:
            earning_event = component.get("earning_event")
            due = earning_event == "On Invoice Submit" or (
                earning_event == "On Payment" and on_payment_due
            )
            if due and (row_name, component.get("attribution_id")) not in have:
                missing.append(component.get("attribution_id"))
    return missing


def _dn_components_reconciled(dn_doc, si_doc, ce_rows):
    """Component-level Delivery Note reconciliation for v7 originating invoices.

    Returns True/False when the originating invoice has a v7 snapshot, or None
    for legacy invoices (callers keep their row-level logic). Every frozen
    On Delivery component of the delivered invoice rows must have its own
    submitted DN Commission Entry, identified by
    (Delivery Note item row, attribution id): one entry per item is not enough
    when an item carries several stack groups.
    """
    from sales_commission_management.sales_commission_management.item_attribution import (
        load_item_attribution_snapshot,
    )

    snapshot = load_item_attribution_snapshot(si_doc)
    if not snapshot:
        return None
    expected = set()
    for item in (getattr(dn_doc, "items", None) or []):
        if getattr(item, "against_sales_invoice", None) != getattr(si_doc, "name", None):
            continue
        row = (snapshot.get("items") or {}).get(getattr(item, "si_detail", None)) or {}
        if row.get("resolution_status") != "Resolved":
            continue
        for component in row.get("components") or []:
            if component.get("earning_event") == "On Delivery":
                expected.add((getattr(item, "name", None), component.get("attribution_id")))
    actual = {
        (r.get("source_row"), r.get("attribution_id")) for r in (ce_rows or [])
    }
    return expected.issubset(actual)


def _ensure_dn_items_linked(dn_doc):
    """Block period close for post-cutover DNs with unlinked items.

    Such DNs cannot be resolved to a frozen invoice agreement (Step 5
    generation fails closed on them). Pre-cutover DNs and return DNs are
    exempt; an unset cutover fails closed.
    """
    if cint(getattr(dn_doc, "is_return", 0)):
        return
    unlinked = [
        getattr(item, "name", None)
        for item in (getattr(dn_doc, "items", None) or [])
        if not getattr(item, "against_sales_invoice", None)
        or not getattr(item, "si_detail", None)
    ]
    if not unlinked:
        return
    cutover = get_snapshot_required_from()
    dn_date = getattr(dn_doc, "posting_date", None)
    is_post_cutover = (
        cutover is None or dn_date is None or getdate(dn_date) >= getdate(cutover)
    )
    if is_post_cutover:
        frappe.throw(
            _(
                "Cannot close period: Delivery Note {0} has item(s) {1} not "
                "linked to a Sales Invoice row; commission eligibility "
                "cannot be resolved from frozen attribution."
            ).format(
                getattr(dn_doc, "name", None),
                ", ".join(str(u) for u in unlinked),
            )
        )


PERIOD_REOPEN_ROLES = ("System Manager", "Commission Manager", "Accounts Manager")


@frappe.whitelist(methods=["POST"])
def reopen_commission_period(docname, reason=None):
    """Reopen a closed period through the audited operation only."""
    if frappe.session.user == "Guest":
        frappe.throw(_("Authentication required."), frappe.PermissionError)
    if not (set(PERIOD_REOPEN_ROLES) & set(frappe.get_roles())):
        frappe.throw(
            _("Not permitted to reopen Commission Periods."), frappe.PermissionError
        )
    if not (reason or "").strip():
        frappe.throw(_("A reason is required to reopen a closed period."))
    doc = frappe.get_doc("Commission Period", docname)
    doc.reopen_period(reason=(reason or "").strip())
    return doc.name


class CommissionPeriod(Document):
    _IDENTITY_FIELDS = ("company", "period_type", "period_from", "period_to", "fiscal_year")

    def validate(self):
        self._validate_dates()
        self._validate_closed_immutability()
        if self.status == "Closed":
            self._check_reconciliation()

    def _validate_closed_immutability(self):
        """A closed period's identity is immutable until it is reopened.

        Editing the company or boundaries of a closed period would silently
        change what was reconciled and closed; the explicit reopen procedure
        (reason, user, timestamp) must run first.
        """
        before = self.get_doc_before_save()
        if not before or before.get("status") != "Closed":
            return
        changed = [
            field
            for field in self._IDENTITY_FIELDS
            if (self.get(field) or None) != (before.get(field) or None)
        ]
        if self.status != "Closed":
            if not getattr(self.flags, "in_period_reopen", False):
                changed.append("status")
            elif not (
                (self.get("reopen_reason") or "").strip()
                and self.get("reopened_by")
                and self.get("reopened_on")
            ):
                frappe.throw(
                    _("Reopening requires a reason and the recorded user and timestamp.")
                )
        if changed:
            frappe.throw(
                _(
                    "Commission Period is closed; reopen it with a reason before "
                    "changing {0}."
                ).format(", ".join(changed))
            )

    def before_submit(self):
        pass

    def _validate_dates(self):
        if self.period_from and self.period_to:
            if frappe.utils.getdate(self.period_from) > frappe.utils.getdate(
                self.period_to
            ):
                frappe.throw(_("Period From must be before Period To."))

    def _check_reconciliation(self):
        """Verify that ledger events and payment allocations are reconciled before closing.

        Fail-closed: every check must pass before the period can be closed.
        """
        company = self.company
        period_from = self.period_from
        period_to = self.period_to

        if not company or not period_from or not period_to:
            frappe.throw(
                _("Company, Period From and Period To are required to close a period.")
            )

        # 1. All Sales Invoices and POS Invoices in the period must be processed
        #    (i.e. have corresponding Commission Entries if applicable).
        #    Use the shared plan-eligibility resolver to determine applicability.
        unprocessed = []
        invoices = frappe.get_all(
            "Sales Invoice",
            filters={
                "company": company,
                "docstatus": 1,
                "posting_date": ["between", [period_from, period_to]],
            },
            # NOTE: "delivery_status" removed upstream (erpnext-develop);
            # selecting it made section 1 fail with OperationalError.
            fields=["name", "customer", "customer_group", "territory", "posting_date", "outstanding_amount", "grand_total"],
        )
        for inv in invoices:
            # P0 Step 6: frozen attribution decides eligibility; live plan
            # eligibility is only the pre-cutover LEGACY fallback.
            earning_event, _hist_plan_name = _resolve_period_earning_event(
                "Sales Invoice", inv.name, company, eligibility_doc=inv
            )
            if not earning_event:
                continue  # No applicable plan; skip

            if earning_event == "ITEM_LEVEL":
                if _v7_missing_components(inv, source_doctype="Sales Invoice"):
                    unprocessed.append(inv.name)
                continue

            if earning_event == "On Invoice Submit":
                # Require Commission Entry from Sales Invoice
                entries = frappe.get_all(
                    "Commission Entry",
                    filters={
                        "source_doctype": "Sales Invoice",
                        "source_name": inv.name,
                        "docstatus": 1,
                    },
                    fields=["name"],
                )
                if not entries:
                    unprocessed.append(inv.name)
                continue

            if earning_event == "On Payment":
                # Commission generates on positive payment allocation.
                # Check if any payment has been received (Payment Entry with
                # positive allocated amount for this invoice).
                payment_entries = frappe.get_all(
                    "Payment Entry Reference",
                    filters={
                        "reference_doctype": "Sales Invoice",
                        "reference_name": inv.name,
                    },
                    fields=["parent"],
                )
                has_payment = False
                for per in payment_entries:
                    pe = frappe.get_doc("Payment Entry", per.parent)
                    # Only consider payments posted within the closing period.
                    if period_from <= str(pe.posting_date) <= period_to:
                        if pe.docstatus == 1 and pe.payment_type == "Receive":
                            for ref in (pe.references or []):
                                if ref.reference_name == inv.name and flt(ref.allocated_amount) > 0:
                                    has_payment = True
                                    break
                            if has_payment:
                                break
                    if has_payment:
                        break

                if has_payment:
                    # Payment received; require Commission Entry
                    entries = frappe.get_all(
                        "Commission Entry",
                        filters={
                            "source_doctype": "Sales Invoice",
                            "source_name": inv.name,
                            "docstatus": 1,
                        },
                        fields=["name"],
                    )
                    if not entries:
                        unprocessed.append(inv.name)
                continue

            if earning_event == "On Delivery":
                # Commission generates on Delivery Note submit.
                # Check every qualifying Delivery Note item linked to this
                # invoice that was posted in the closing period.
                linked_dni = frappe.get_all(
                    "Delivery Note Item",
                    filters={
                        "against_sales_invoice": inv.name,
                    },
                    fields=["parent", "name"],
                )
                dn_item_map = {}
                for dni in (linked_dni or []):
                    dn_item_map.setdefault(dni.parent, set()).add(dni.name)
                dn_names = list(dn_item_map.keys())

                # Filter to DNs in the closing period
                period_dns = []
                for dn_name in dn_names:
                    dn = frappe.get_doc("Delivery Note", dn_name)
                    if dn.docstatus == 1 and period_from <= str(dn.posting_date) <= period_to:
                        period_dns.append(dn_name)

                if period_dns:
                    # Check for CE from each qualifying DN item (item-level)
                    for dn_name in period_dns:
                        item_names_for_invoice = dn_item_map.get(dn_name, set())
                        ce_list = frappe.get_all(
                            "Commission Entry",
                            filters={
                                "source_doctype": "Delivery Note",
                                "source_name": dn_name,
                                "docstatus": 1,
                            },
                            fields=["name", "source_row"],
                        )
                        if item_names_for_invoice:
                            matched_rows = set(getattr(ce, "source_row", None) for ce in ce_list if getattr(ce, "source_row", None) in item_names_for_invoice)
                            # One-to-one: every qualifying DN item must have a CE.
                            if not item_names_for_invoice.issubset(matched_rows):
                                unprocessed.append(inv.name)
                                break
                        elif not ce_list:
                            unprocessed.append(inv.name)
                            break
                continue

            # Unknown earning event: conservative, require Commission Entry
            entries = frappe.get_all(
                "Commission Entry",
                filters={
                    "source_doctype": "Sales Invoice",
                    "source_name": inv.name,
                    "docstatus": 1,
                },
                fields=["name"],
            )
            if not entries:
                unprocessed.append(inv.name)

        if unprocessed:
            frappe.throw(
                _(
                    "Cannot close period: {0} Sales Invoice(s) in this period have not been "
                    "processed for commission. Process them before closing."
                ).format(len(unprocessed))
            )

        # P0-3: Prior-period invoice / current-period delivery.
        # Delivery Notes posted during the closing period must be reconciled
        # independently of the Sales Invoices they originate from, so that
        # invoices posted in an earlier period but delivered in this period are
        # not missed.
        period_delivery_notes = frappe.get_all(
            "Delivery Note",
            filters={
                "company": company,
                "docstatus": 1,
                "posting_date": ["between", [period_from, period_to]],
            },
            fields=["name", "posting_date"],
        )
        unprocessed_dns = []
        for dn_row in (period_delivery_notes or []):
            dn_name = dn_row.get("name") if isinstance(dn_row, dict) else getattr(dn_row, "name", None)
            if not dn_name:
                continue
            try:
                dn_doc = frappe.get_doc("Delivery Note", dn_name)
            except Exception:
                frappe.throw(
                    _("Could not load Delivery Note {0} for period reconciliation.").format(dn_name)
                )
            # Post-cutover DNs whose items bypassed invoice linkage block
            # the close instead of being silently skipped (P0 Step 6).
            _ensure_dn_items_linked(dn_doc)
            # Distinct linked invoices for this DN.
            linked_invoices = set()
            for _it in (getattr(dn_doc, "items", None) or []):
                _si = getattr(_it, "against_sales_invoice", None)
                if _si:
                    linked_invoices.add(_si)
            if not linked_invoices:
                # No linked invoice; cannot resolve plan eligibility; skip.
                continue
            for _si_name in linked_invoices:
                try:
                    _si_doc = frappe.get_doc("Sales Invoice", _si_name)
                except Exception:
                    frappe.throw(
                        _("Could not load Sales Invoice {0} for period reconciliation.").format(_si_name)
                    )
                # Shared frozen resolver decides historical eligibility;
                # blocking statuses fail closed naming the invoice.
                earning_event, _hist_plan_name = _resolve_period_earning_event(
                    "Sales Invoice", _si_name, company, eligibility_doc=_si_doc
                )
                if not earning_event:
                    # Genuinely non-commissionable invoice: skip, do not block.
                    continue
                # ITEM_LEVEL v7 invoices are reconciled per Delivery Note row
                # below, exactly like On Delivery agreements.
                if earning_event not in ("On Delivery", "ITEM_LEVEL"):
                    continue
                # Require Commission Entry from this DN (item-level).
                item_names_for_invoice = set()
                for _it in (getattr(dn_doc, "items", None) or []):
                    if getattr(_it, "against_sales_invoice", None) == _si_name:
                        item_names_for_invoice.add(getattr(_it, "name", None))
                ce_list = frappe.get_all(
                    "Commission Entry",
                    filters={
                        "source_doctype": "Delivery Note",
                        "source_name": dn_name,
                        "docstatus": 1,
                    },
                    fields=["name", "source_row", "attribution_id"],
                )
                # v7 invoices reconcile every expected component, not just one
                # entry per DN item; legacy keeps the row-level check.
                _components_ok = _dn_components_reconciled(dn_doc, _si_doc, ce_list)
                if _components_ok is not None:
                    if not _components_ok:
                        unprocessed_dns.append(dn_name)
                elif item_names_for_invoice:
                    matched_rows = set(
                        getattr(ce, "source_row", None) for ce in ce_list
                        if getattr(ce, "source_row", None) in item_names_for_invoice
                    )
                    if not item_names_for_invoice.issubset(matched_rows):
                        unprocessed_dns.append(dn_name)
                elif not ce_list:
                    unprocessed_dns.append(dn_name)

        if unprocessed_dns:
            frappe.throw(
                _(
                    "Cannot close period: {0} Delivery Note(s) posted in this period have not been "
                    "processed for commission. Process them before closing."
                ).format(len(set(unprocessed_dns)))
            )

        # Check POS Invoices (identified via source_doctype/source_name)
        pos_invoices = frappe.get_all(
            "POS Invoice",
            filters={
                "company": company,
                "docstatus": 1,
                "posting_date": ["between", [period_from, period_to]],
            },
            fields=["name", "customer", "customer_group", "territory", "posting_date"],
        )
        unprocessed_pos = []
        for inv in pos_invoices:
            _pos_earning_event, _pos_plan_name = _resolve_period_earning_event(
                "POS Invoice", inv.name, company, eligibility_doc=inv
            )
            if not _pos_earning_event:
                continue
            if _pos_earning_event == "ITEM_LEVEL":
                # POS settles at submission: both earning events are due.
                if _v7_missing_components(
                    inv, source_doctype="POS Invoice", on_payment_due=True
                ):
                    unprocessed_pos.append(inv.name)
                continue
            entries = frappe.get_all(
                "Commission Entry",
                filters={
                    "source_doctype": "POS Invoice",
                    "source_name": inv.name,
                    "docstatus": 1,
                },
                fields=["name"],
            )
            if not entries:
                unprocessed_pos.append(inv.name)

        if unprocessed_pos:
            frappe.throw(
                _(
                    "Cannot close period: {0} POS Invoice(s) in this period have not been "
                    "processed for commission. Process them before closing."
                ).format(len(unprocessed_pos))
            )

        # 2. All customer payment allocations must be processed.
        # Reconcile each Payment Entry's allocations individually by checking
        # that every commission-relevant invoice allocation has a matching
        # collection event.
        payment_entries = frappe.get_all(
            "Payment Entry",
            filters={
                "company": company,
                "docstatus": 1,
                "posting_date": ["between", [period_from, period_to]],
                "payment_type": "Receive",
            },
            fields=["name"],
        )
        unprocessed_collections = []
        for pe in payment_entries:
            pe_doc = frappe.get_doc("Payment Entry", pe.name)
            # Preserve reference-row identity for each allocation.
            invoice_refs = []
            for ref in (pe_doc.references or []):
                if ref.reference_doctype in ("Sales Invoice", "POS Invoice"):
                    if flt(ref.allocated_amount) > 0:
                        invoice_refs.append(
                            (ref.name, ref.reference_doctype, ref.reference_name)
                        )

            if not invoice_refs:
                continue

            # Per-reference check: evaluate each positive allocation
            # independently instead of using a Payment Entry-wide flag.

            # Check that each commission entry has a collection event for this
            # exact Payment Entry + Payment Entry Reference row.
            for payment_reference, rdt, rname in invoice_refs:
                # P0-4: Resolve plan eligibility first. Skip invoices without an
                # applicable plan, and On Delivery plans whose delivery has not
                # yet occurred, so period closure is not incorrectly blocked.
                try:
                    if rdt == "POS Invoice":
                        _inv_doc = frappe.get_doc("POS Invoice", rname)
                    else:
                        _inv_doc = frappe.get_doc("Sales Invoice", rname)
                except Exception:
                    unprocessed_collections.append(pe.name)
                    break
                if _inv_doc is not None:
                    # Frozen attribution decides eligibility for this exact
                    # reference row; live plans are LEGACY fallback only.
                    _earning_event, _hist_plan_name = _resolve_period_earning_event(
                        rdt, rname, company, eligibility_doc=_inv_doc
                    )
                    if not _earning_event:
                        # No applicable plan: skip this allocation.
                        continue
                    if _earning_event == "ITEM_LEVEL":
                        if _v7_missing_components(_inv_doc, source_doctype=rdt):
                            unprocessed_collections.append(pe.name)
                            break
                    if _earning_event == "On Delivery":
                        # Delivery must have occurred in this period with CEs.
                        _linked_dni = frappe.get_all(
                            "Delivery Note Item",
                            filters={"against_sales_invoice": rname},
                            fields=["parent", "name"],
                        )
                        _period_dn_with_ce = False
                        _dn_load_failed = False
                        for _dni in (_linked_dni or []):
                            try:
                                _dn = frappe.get_doc("Delivery Note", _dni.parent)
                            except Exception:
                                _dn_load_failed = True
                                break
                            if _dn.docstatus != 1:
                                continue
                            # Delivery may have occurred in any period.
                            _period_dn_with_ce = True
                            break
                        if _dn_load_failed:
                            unprocessed_collections.append(pe.name)
                            break
                        if not _period_dn_with_ce:
                            # No qualifying delivery yet; skip.
                            continue

                ce_list = frappe.get_all(
                    "Commission Entry",
                    filters={
                        "source_doctype": rdt,
                        "source_name": rname,
                        "docstatus": 1,
                    },
                    fields=["name"],
                )
                # Also include Delivery Note commission entries (item-level)
                linked_dni = frappe.get_all(
                    "Delivery Note Item",
                    filters={"against_sales_invoice": rname},
                    fields=["parent", "name"],
                )
                dn_item_map_local = {}
                for dni in (linked_dni or []):
                    dn_item_map_local.setdefault(dni.parent, set()).add(dni.name)
                for dn_name, item_names in dn_item_map_local.items():
                    try:
                        _dn = frappe.get_doc("Delivery Note", dn_name)
                    except Exception:
                        unprocessed_collections.append(pe.name)
                        break
                    if getattr(_dn, "docstatus", 0) != 1:
                        continue
                    dn_ce = frappe.get_all(
                        "Commission Entry",
                        filters={
                            "source_doctype": "Delivery Note",
                            "source_name": dn_name,
                            "docstatus": 1,
                        },
                        fields=["name", "source_row", "attribution_id"],
                    )
                    # v7: every expected On Delivery component must exist.
                    _components_ok = _dn_components_reconciled(_dn, _inv_doc, dn_ce)
                    if _components_ok is not None and not _components_ok:
                        unprocessed_collections.append(pe.name)
                        break
                    matched = set(
                        getattr(ce, "source_row", None) for ce in dn_ce
                        if getattr(ce, "source_row", None) in item_names
                    )
                    for ce in dn_ce:
                        if getattr(ce, "source_row", None) in item_names:
                            ce_list.append(ce)
                    # Every qualifying delivered item must have its CE.
                    if _components_ok is None and not item_names.issubset(matched):
                        unprocessed_collections.append(pe.name)
                        break

                if pe.name in unprocessed_collections:
                    break

                if not ce_list:
                    if _earning_event == "ITEM_LEVEL":
                        # Only delivery-earned components remain; they are
                        # reconciled by the Delivery Note section.
                        continue
                    unprocessed_collections.append(pe.name)
                    break

                for ce in ce_list:
                    events = frappe.get_all(
                        "Commission Collection Event",
                        filters={
                            "parent": ce.name,
                            "parenttype": "Commission Entry",
                            "parentfield": "collection_events",
                            "payment_entry": pe.name,
                            "payment_reference": payment_reference,
                        },
                        fields=["name", "allocation_operation_id"],
                        limit_page_length=1,
                    )
                    if not events:
                        unprocessed_collections.append(pe.name)
                        break
                if pe.name in unprocessed_collections:
                    break

        if unprocessed_collections:
            frappe.throw(
                _(
                    "Cannot close period: {0} Payment Entry/Entries have unprocessed "
                    "collection allocations. Process them before closing."
                ).format(len(set(unprocessed_collections)))
            )

        # 3. No unresolved FX exceptions (Commission Entries with missing
        #    commission_to_company_rate where currencies differ).
        fx_exceptions = frappe.get_all(
            "Commission Entry",
            filters={
                "company": company,
                "docstatus": 1,
                "posting_date": ["between", [period_from, period_to]],
                "commission_currency": ["!=", "company_currency"],
            },
            fields=["name", "commission_currency", "company_currency", "commission_to_company_rate"],
        )
        fx_issues = [
            e for e in fx_exceptions
            if e.commission_currency != e.company_currency
            and (not e.commission_to_company_rate or e.commission_to_company_rate <= 0)
        ]
        if fx_issues:
            frappe.throw(
                _(
                    "Cannot close period: {0} Commission Entry/Entries have unresolved "
                    "FX rates. Resolve them before closing."
                ).format(len(fx_issues))
            )

        # 4. Returns and reversals must be reconciled (no orphaned reversal events).
        orphaned_reversals = frappe.get_all(
            "Commission Entry",
            filters={
                "company": company,
                "docstatus": 1,
                "posting_date": ["between", [period_from, period_to]],
                "event_type": ["in", ["Return Adjustment", "Cancellation Reversal"]],
            },
            fields=["name", "original_entry"],
        )
        orphaned = [e for e in orphaned_reversals if not e.original_entry]
        if orphaned:
            frappe.throw(
                _(
                    "Cannot close period: {0} reversal/return entries have no linked "
                    "original entry. Reconcile them before closing."
                ).format(len(orphaned))
            )

        # 5. Settlements and accrual batches must be accounted (no draft settlements).
        draft_settlements = frappe.db.count(
            "Commission Settlement",
            filters={
                "company": company,
                "docstatus": 0,
                "period_from": ["<=", period_to],
                "period_to": [">=", period_from],
            },
        )
        if draft_settlements:
            frappe.throw(
                _(
                    "Cannot close period: {0} draft Commission Settlement(s) exist. "
                    "Submit or cancel them before closing."
                ).format(draft_settlements)
            )

        draft_accruals = 0
        if frappe.db.exists("DocType", "Commission Accrual Batch"):
            draft_accruals = frappe.db.count(
                "Commission Accrual Batch",
                filters={
                    "company": company,
                    "docstatus": 0,
                    "accrual_date": ["between", [period_from, period_to]],
                },
            )
        if draft_accruals:
            frappe.throw(
                _(
                    "Cannot close period: {0} draft Commission Accrual Batch(es) exist. "
                    "Submit or cancel them before closing."
                ).format(draft_accruals)
            )

        # 6. Commission subledger balances must reconcile to GL accounts.
        from sales_commission_management.sales_commission_management.report.commission_gl_reconciliation.commission_gl_reconciliation import (
            _resolve_accounts,
            _accounting_mode,
            _batch_accrued_subledger,
            _payable_subledger,
            _gl_balance,
            _settings,
        )

        settings = _settings()
        accrued_account, payable_account = _resolve_accounts(settings, company)
        mode = _accounting_mode(settings)

        accrued_by_acct = _batch_accrued_subledger(company, period_to, mode)
        payable_by_acct = _payable_subledger(company, period_to, mode)

        accrued_accounts = set()
        payable_accounts = set()
        if accrued_account:
            accrued_accounts.add(accrued_account)
        if payable_account:
            payable_accounts.add(payable_account)
        accrued_accounts |= set(accrued_by_acct.keys())
        payable_accounts |= set((payable_by_acct or {}).keys())

        if not accrued_accounts and not payable_accounts:
            frappe.throw(
                _(
                    "Cannot close period: No commission GL accounts are configured in "
                    "Commission Settings. Configure them before closing."
                )
            )

        for acct in sorted(accrued_accounts):
            gl = _gl_balance(acct, company, period_to)
            sub = flt(accrued_by_acct.get(acct, 0.0))
            if abs(sub - gl) > 0.01:
                frappe.throw(
                    _(
                        "Cannot close period: Accrued commission liability account {0} "
                        "subledger ({1}) does not reconcile with GL balance ({2}). "
                        "Investigate the difference before closing."
                    ).format(acct, sub, gl)
                )

        for acct in sorted(payable_accounts):
            gl = _gl_balance(acct, company, period_to)
            sub = flt((payable_by_acct or {}).get(acct, 0.0))
            if abs(sub - gl) > 0.01:
                frappe.throw(
                    _(
                        "Cannot close period: Commission payable account {0} "
                        "subledger ({1}) does not reconcile with GL balance ({2}). "
                        "Investigate the difference before closing."
                    ).format(acct, sub, gl)
                )

        # 7. No unresolved payout or recovery exceptions.
        open_payouts = frappe.db.count(
            "Commission Payout Event",
            filters={
                "company": company,
                "docstatus": 0,
                "posting_date": ["between", [period_from, period_to]],
            },
        )
        if open_payouts:
            frappe.throw(
                _(
                    "Cannot close period: {0} open Commission Payout Event(s) exist. "
                    "Resolve them before closing."
                ).format(open_payouts)
            )

        # Recovery: check Recovery events require recovery_of, and
        # Recovery Reversal events require reversal_of.
        unreconciled_recovery = frappe.db.sql(
            """
            SELECT name FROM `tabCommission Payout Event`
            WHERE company = %s
              AND docstatus = 1
              AND posting_date BETWEEN %s AND %s
              AND (
                  (event_type = 'Recovery' AND (recovery_of IS NULL OR recovery_of = ''))
                  OR
                  (event_type = 'Recovery Reversal' AND (reversal_of IS NULL OR reversal_of = ''))
              )
            """,
            (company, period_from, period_to),
        )
        if unreconciled_recovery:
            frappe.throw(
                _(
                    "Cannot close period: {0} recovery event(s) have missing references. "
                    "Reconcile them before closing."
                ).format(len(unreconciled_recovery))
            )

    def close_period(self, reason=None):
        if self.status == "Closed":
            frappe.throw(_("Period is already closed."))
        self.status = "Closed"
        self.closed_by = frappe.session.user
        self.closed_on = now_datetime()
        self.save(ignore_permissions=True)

    def reopen_period(self, reason=None):
        reason = (reason or "").strip()
        if not reason:
            frappe.throw(_("A reason is required to reopen a closed period."))
        if self.status != "Closed":
            frappe.throw(_("Only closed periods can be reopened."))
        self.status = "Reopened"
        self.reopened_by = frappe.session.user
        self.reopened_on = now_datetime()
        self.reopen_reason = reason
        # The flag is the only way validate() accepts leaving Closed; it is
        # set here and nowhere else, so a direct status edit is rejected.
        self.flags.in_period_reopen = True
        try:
            self.save(ignore_permissions=True)
        finally:
            self.flags.pop("in_period_reopen", None)

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, now_datetime

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    get_applicable_commission_plans,
    _load_invoice_attribution,
)


class CommissionPeriod(Document):
    def validate(self):
        self._validate_dates()
        if self.status == "Closed":
            self._check_reconciliation()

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
            fields=["name", "customer", "customer_group", "territory", "posting_date", "outstanding_amount", "grand_total", "delivery_status"],
        )
        for inv in invoices:
            plans = get_applicable_commission_plans(
                inv.customer, inv.customer_group, inv.territory, company, inv.posting_date
            )
            if not plans:
                continue  # No applicable plan; skip

            # Use the winning plan (first after precedence sort), not all plans.
            winning_plan = plans[0]
            plan_doc = winning_plan if hasattr(winning_plan, "earning_event") else frappe.get_doc("Commission Plan", winning_plan.name)
            earning_event = getattr(plan_doc, "earning_event", None) or "On Invoice Submit"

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
                # Prefer the frozen invoice attribution snapshot for historical
                # earning-event resolution; a plan may have changed since posting.
                _si_snap = _load_invoice_attribution(_si_doc, required=False)
                _hist_earning_event = None
                if isinstance(_si_snap, dict):
                    if _si_snap.get("_ambiguous_legacy"):
                        frappe.throw(
                            _("Ambiguous historical commission attribution for "
                              "Sales Invoice {0}.").format(_si_name)
                        )
                    if _si_snap.get("plan"):
                        _hist_earning_event = _si_snap.get("earning_event")
                if _hist_earning_event is not None:
                    earning_event = _hist_earning_event or "On Invoice Submit"
                else:
                    # Fall back to current plan eligibility for legacy invoices
                    # without a frozen snapshot.
                    plans = get_applicable_commission_plans(
                        getattr(_si_doc, "customer", None),
                        getattr(_si_doc, "customer_group", None),
                        getattr(_si_doc, "territory", None),
                        company,
                        getattr(_si_doc, "posting_date", None),
                    )
                    if not plans:
                        # Genuinely non-commissionable invoice: skip, do not block.
                        continue
                    winning_plan = plans[0]
                    plan_doc = winning_plan if hasattr(winning_plan, "earning_event") else frappe.get_doc("Commission Plan", winning_plan.name)
                    earning_event = getattr(plan_doc, "earning_event", None) or "On Invoice Submit"
                if earning_event != "On Delivery":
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
                    fields=["name", "source_row"],
                )
                if item_names_for_invoice:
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
            plans = get_applicable_commission_plans(
                inv.customer, inv.customer_group, inv.territory, company, inv.posting_date
            )
            if not plans:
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
                    _plans = get_applicable_commission_plans(
                        getattr(_inv_doc, "customer", None),
                        getattr(_inv_doc, "customer_group", None),
                        getattr(_inv_doc, "territory", None),
                        company,
                        getattr(_inv_doc, "posting_date", None),
                    )
                    if not _plans:
                        # No applicable plan: skip this allocation.
                        continue
                    _winning = _plans[0]
                    _plan_doc = _winning if hasattr(_winning, "earning_event") else frappe.get_doc("Commission Plan", _winning.name)
                    _earning_event = getattr(_plan_doc, "earning_event", None) or "On Invoice Submit"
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
                        fields=["name", "source_row"],
                    )
                    matched = set(
                        getattr(ce, "source_row", None) for ce in dn_ce
                        if getattr(ce, "source_row", None) in item_names
                    )
                    for ce in dn_ce:
                        if getattr(ce, "source_row", None) in item_names:
                            ce_list.append(ce)
                    # Every qualifying delivered item must have its CE.
                    if not item_names.issubset(matched):
                        unprocessed_collections.append(pe.name)
                        break

                if pe.name in unprocessed_collections:
                    break

                if not ce_list:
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
        if not reason:
            frappe.throw(_("A reason is required to reopen a closed period."))
        if self.status != "Closed":
            frappe.throw(_("Only closed periods can be reopened."))
        self.status = "Reopened"
        self.reopened_by = frappe.session.user
        self.reopened_on = now_datetime()
        self.reopen_reason = reason
        self.save(ignore_permissions=True)

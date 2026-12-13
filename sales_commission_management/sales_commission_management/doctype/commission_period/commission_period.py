import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, now_datetime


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

        # 1. All Sales Invoices in the period must be processed
        #    (i.e. have corresponding Commission Entries if applicable).
        unprocessed_invoices = frappe.db.sql(
            """
            SELECT si.name
            FROM `tabSales Invoice` si
            WHERE si.company = %s
              AND si.docstatus = 1
              AND si.posting_date BETWEEN %s AND %s
              AND NOT EXISTS (
                  SELECT 1 FROM `tabCommission Entry` ce
                  WHERE ce.source_doctype = 'Sales Invoice'
                    AND ce.source_name = si.name
                    AND ce.docstatus != 2
              )
              AND EXISTS (
                  SELECT 1 FROM `tabCommission Plan` cp
                  WHERE cp.company = si.company AND cp.enabled = 1
              )
            """,
            (company, period_from, period_to),
        )
        if unprocessed_invoices:
            frappe.throw(
                _(
                    "Cannot close period: {0} Sales Invoice(s) in this period have not been "
                    "processed for commission. Process them before closing."
                ).format(len(unprocessed_invoices))
            )

        # Check POS Invoices separately (identified via source_doctype/source_name)
        unprocessed_pos = frappe.db.sql(
            """
            SELECT pi.name
            FROM `tabPOS Invoice` pi
            WHERE pi.company = %s
              AND pi.docstatus = 1
              AND pi.posting_date BETWEEN %s AND %s
              AND NOT EXISTS (
                  SELECT 1 FROM `tabCommission Entry` ce
                  WHERE ce.source_doctype = 'POS Invoice'
                    AND ce.source_name = pi.name
                    AND ce.docstatus != 2
              )
              AND EXISTS (
                  SELECT 1 FROM `tabCommission Plan` cp
                  WHERE cp.company = pi.company AND cp.enabled = 1
              )
            """,
            (company, period_from, period_to),
        )
        if unprocessed_pos:
            frappe.throw(
                _(
                    "Cannot close period: {0} POS Invoice(s) in this period have not been "
                    "processed for commission. Process them before closing."
                ).format(len(unprocessed_pos))
            )

        # 2. All customer payment allocations must be processed.
        # Reconcile each Payment Entry's allocations using collection events.
        # A Payment Entry is unprocessed if it has commission-relevant invoices
        # but no corresponding collection events for those allocations.
        unprocessed_collections = frappe.db.sql(
            """
            SELECT pe.name
            FROM `tabPayment Entry` pe
            WHERE pe.company = %s
              AND pe.docstatus = 1
              AND pe.posting_date BETWEEN %s AND %s
              AND pe.payment_type = 'Receive'
              AND EXISTS (
                  SELECT 1 FROM `tabCommission Entry` ce
                  WHERE ce.source_doctype IN ('Sales Invoice', 'POS Invoice')
                    AND ce.source_name IN (
                        SELECT reference_name FROM `tabPayment Entry Reference`
                        WHERE parent = pe.name
                    )
                    AND ce.docstatus != 2
              )
              AND (
                  SELECT COUNT(*) FROM `tabCommission Collection Event` cce
                  WHERE cce.payment_entry = pe.name
              ) = 0
            """,
            (company, period_from, period_to),
        )
        if unprocessed_collections:
            frappe.throw(
                _(
                    "Cannot close period: {0} Payment Entry/Entries have unprocessed "
                    "collection allocations. Process them before closing."
                ).format(len(unprocessed_collections))
            )

        # 3. No unresolved FX exceptions (Commission Entries with missing
        #    commission_to_company_rate where currencies differ).
        fx_exceptions = frappe.db.sql(
            """
            SELECT name FROM `tabCommission Entry`
            WHERE company = %s
              AND docstatus = 1
              AND posting_date BETWEEN %s AND %s
              AND commission_currency != company_currency
              AND (commission_to_company_rate IS NULL OR commission_to_company_rate <= 0)
            """,
            (company, period_from, period_to),
        )
        if fx_exceptions:
            frappe.throw(
                _(
                    "Cannot close period: {0} Commission Entry/Entries have unresolved "
                    "FX rates. Resolve them before closing."
                ).format(len(fx_exceptions))
            )

        # 4. Returns and reversals must be reconciled (no orphaned reversal events).
        orphaned_reversals = frappe.db.sql(
            """
            SELECT name FROM `tabCommission Entry`
            WHERE company = %s
              AND docstatus = 1
              AND posting_date BETWEEN %s AND %s
              AND event_type IN ('Return Adjustment', 'Cancellation Reversal')
              AND (original_entry IS NULL OR original_entry = '')
            """,
            (company, period_from, period_to),
        )
        if orphaned_reversals:
            frappe.throw(
                _(
                    "Cannot close period: {0} reversal/return entries have no linked "
                    "original entry. Reconcile them before closing."
                ).format(len(orphaned_reversals))
            )

        # 5. Settlements and accrual batches must be accounted (no draft settlements).
        # Commission Settlement uses period_from/period_to, not posting_date.
        # Check for overlapping periods, not just contained ones.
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

        # Commission Accrual Batch uses accrual_date, not posting_date.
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
        # Use the GL Reconciliation report's approach: reconcile accrued and
        # payable liability accounts individually, not a combined net total.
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

        # Build set of accounts to reconcile
        accrued_accounts = set()
        payable_accounts = set()
        if accrued_account:
            accrued_accounts.add(accrued_account)
        if payable_account:
            payable_accounts.add(payable_account)
        accrued_accounts |= set(accrued_by_acct.keys())
        payable_accounts |= set((payable_by_acct or {}).keys())

        # Fail if no commission accounts are configured
        if not accrued_accounts and not payable_accounts:
            frappe.throw(
                _(
                    "Cannot close period: No commission GL accounts are configured in "
                    "Commission Settings. Configure them before closing."
                )
            )

        # Reconcile each accrued liability account individually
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

        # Reconcile each payable liability account individually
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

        # Recovery reconciliation: check Commission Payout Events with recovery types
        recovery_events = frappe.db.count(
            "Commission Payout Event",
            filters={
                "company": company,
                "docstatus": 1,
                "event_type": ["in", ["Recovery", "Recovery Reversal"]],
                "posting_date": ["between", [period_from, period_to]],
            },
        )
        # Recovery events are expected to be fully processed (not open).
        # Since there's no status field, check for any recovery events that
        # might need attention by verifying they have proper source references.
        unreconciled_recoveries = frappe.db.sql(
            """
            SELECT name FROM `tabCommission Payout Event`
            WHERE company = %s
              AND docstatus = 1
              AND event_type IN ('Recovery', 'Recovery Reversal')
              AND posting_date BETWEEN %s AND %s
              AND (recovery_of IS NULL OR recovery_of = '')
            """,
            (company, period_from, period_to),
        )
        if unreconciled_recoveries:
            frappe.throw(
                _(
                    "Cannot close period: {0} recovery event(s) have no linked "
                    "recovery reference. Reconcile them before closing."
                ).format(len(unreconciled_recoveries))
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

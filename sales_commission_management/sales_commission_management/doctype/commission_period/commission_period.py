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
        # Reconcile each Payment Entry's allocations using collection events
        # identified by payment_entry + allocation_operation_id.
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
                  WHERE ce.sales_invoice IN (
                      SELECT reference_name FROM `tabPayment Entry Reference`
                      WHERE parent = pe.name
                  )
                  AND ce.docstatus != 2
              )
              AND NOT EXISTS (
                  SELECT 1 FROM `tabCommission Collection Event` cce
                  WHERE cce.payment_entry = pe.name
              )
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
        draft_settlements = frappe.db.count(
            "Commission Settlement",
            filters={
                "company": company,
                "docstatus": 0,
                "period_from": [">=", period_from],
                "period_to": ["<=", period_to],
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
        # Only check configured commission GL accounts, not all expense accounts.
        total_commission_company = frappe.db.sql(
            """
            SELECT COALESCE(SUM(earned_commission * commission_to_company_rate), 0)
            FROM `tabCommission Entry`
            WHERE company = %s
              AND docstatus = 1
              AND posting_date BETWEEN %s AND %s
            """,
            (company, period_from, period_to),
        )
        total_commission = flt(total_commission_company[0][0]) if total_commission_company else 0.0

        # Get commission-specific GL accounts from Commission Settings
        settings = frappe.get_single("Commission Settings") if frappe.db.exists("DocType", "Commission Settings") else None
        commission_accounts = []
        if settings:
            for field in ("default_commission_payable_account", "default_accrued_liability_account",
                          "default_commission_expense_account", "default_commission_settlement_clearing_account"):
                acct = getattr(settings, field, None)
                if acct:
                    commission_accounts.append(acct)
            # Also check company-specific account mappings
            if hasattr(settings, "account_mappings") and settings.account_mappings:
                for mapping in settings.account_mappings:
                    for field in ("accrued_commission_payable_account", "commission_payable_account",
                                  "commission_settlement_clearing_account", "commission_expense_account",
                                  "payroll_commission_expense_account"):
                        acct = getattr(mapping, field, None)
                        if acct and acct not in commission_accounts:
                            commission_accounts.append(acct)

        if not commission_accounts:
            frappe.throw(
                _(
                    "Cannot close period: No commission GL accounts are configured in "
                    "Commission Settings. Configure them before closing."
                )
            )

        gl_balance = frappe.db.sql(
            """
            SELECT COALESCE(SUM(debit - credit), 0)
            FROM `tabGL Entry`
            WHERE company = %s
              AND posting_date BETWEEN %s AND %s
              AND is_cancelled = 0
              AND account IN ({})
            """.format(", ".join(["%s"] * len(commission_accounts))),
            (company, period_from, period_to) + tuple(commission_accounts),
        )
        gl_total = flt(gl_balance[0][0]) if gl_balance else 0.0

        # Fail when subledger and GL differ (including zero GL balance).
        if abs(total_commission - gl_total) > 0.01:
            frappe.throw(
                _(
                    "Cannot close period: Commission subledger ({0}) does not reconcile "
                    "with GL balance ({1}). Investigate the difference before closing."
                ).format(total_commission, gl_total)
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

        open_recoveries = 0
        if frappe.db.exists("DocType", "Commission Recovery"):
            open_recoveries = frappe.db.count(
                "Commission Recovery",
                filters={
                    "company": company,
                    "docstatus": ["!=", 2],
                    "posting_date": ["between", [period_from, period_to]],
                },
            )
        if open_recoveries:
            frappe.throw(
                _(
                    "Cannot close period: {0} open Commission Recovery/Recoveries exist. "
                    "Resolve them before closing."
                ).format(open_recoveries)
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

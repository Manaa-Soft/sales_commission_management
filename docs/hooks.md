# Hooks and Events

All hooks are declared in `sales_commission_management/hooks.py`. Hook functions receive `(doc, method)` from Frappe.

## Doc events

```python
doc_events = {
    "Sales Invoice": {
        "before_submit": "...commission_entry.neutralize_native_commission",
        "on_submit": [
            "...commission_entry.generate_commission_entries",
            "...target_progress.create_invoice_target_progress_events",
            "...credit_ledger.create_sales_credit_events",
        ],
        "before_cancel": [
            "...commission_entry.reverse_commission_entries",
        ],
        "on_cancel": [
            "...commission_entry.reconcile_return_cancellation",
            "...target_progress.reverse_invoice_target_progress_events",
            "...credit_ledger.reverse_sales_credit_events",
        ],
        "before_update_after_submit": "...commission_entry.neutralize_native_commission_on_update",
    },
    "POS Invoice": {
        "on_submit": [
            "...commission_entry.generate_commission_entries",
            "...target_progress.create_invoice_target_progress_events",
        ],
        "before_cancel": "...commission_entry.reverse_commission_entries",
        "on_cancel": "...target_progress.reverse_invoice_target_progress_events",
    },
    "Delivery Note": {
        "on_submit": [
            "...commission_entry.generate_commission_entries",
            "...commission_entry.replay_payment_allocations_for_delivery_note",
        ],
        "before_cancel": "...commission_entry.reverse_commission_entries",
    },
    "Payment Entry": {
        "before_submit": "...commission_entry.lock_referenced_invoices",
        "on_submit": [
            "...commission_entry.generate_commission_on_payment",
            "...commission_entry.update_commission_payment_status",
            "...payout.manual_payment.process_payment_entry_for_commission",
            "...payout.supplier_payment.process_supplier_payment_entry",
        ],
        "on_cancel": "...commission_entry.update_commission_payment_status",
        "before_cancel": [
            "...commission_entry.lock_referenced_invoices",
            "...payout.manual_payment.reverse_payment_entry_payouts",
        ],
        "on_update_after_submit": "...payout.unreconciliation.handle_payment_entry_update_after_submit",
    },
    "Unreconcile Payment": {
        "before_submit": "...payout.unreconciliation.snapshot_unreconcile_allocations",
        "on_submit": "...payout.unreconciliation.handle_unreconcile_payment",
    },
    "Salary Slip": {
        "before_submit": "...payout.payroll_payment.reserve_salary_slip_commission_allocations",
        "before_cancel": "...payout.payroll_payment.release_salary_slip_commission_allocations",
    },
    "Journal Entry": {
        "before_cancel": "...payout.payroll_payment.reverse_payroll_bank_entry_for_commission",
        "on_submit": [
            "...commission_entry.generate_commission_on_payment",
            "...commission_entry.update_commission_payment_status",
            "...payout.payroll_payment.process_payroll_bank_entry_for_commission",
        ],
        "on_cancel": "...commission_entry.update_commission_payment_status",
    },
}
```

The elided prefix is `sales_commission_management.sales_commission_management`.

### Notes

- **Sales Invoice before_submit and before_update_after_submit** - neutralize native ERPNext commission fields when the native-overlap guard is enabled.
- **Sales and POS Invoice on_submit** - generate Commission Entries, create immutable Commission Target Progress Events (`Invoice Credit`) for submitted non-return invoices, and (Sales Invoice only) create durable Sales Credit Events from the frozen attribution snapshot when the credit ledger is enabled and the invoice is on or after its cutover date. Collected Net Sales target progress is not created from invoice submit, because allocation events are authoritative.
- **Sales and POS Invoice on_cancel** - reverse Commission Entries (in before_cancel) and create append-only progress-event reversals (`Cancellation Reversal`). Sales Invoice also runs `reconcile_return_cancellation` and posts linked credit reversals. A Sales Credit Event is never cancelled.
- **Delivery Note on_submit** - generates commission entries for On Delivery plans and replays earlier payment allocations.
- **Delivery Note before_cancel** - reverses Commission Entries.
- **Payment Entry before_submit and before_cancel** - acquire sorted invoice locks to prevent deadlocks.
- **Payment Entry on_submit** - on-payment commission generation, payment status and allocation updates (including standalone collection allocation events), and payout processing.
- **Payment Entry on_update_after_submit** - handles reference-allocation deltas after submit (unreconcile and update flows) and records allocation or progress events as applicable.
- **Unreconcile Payment** - snapshots before submit and applies unreconcile adjustments on submit (idempotent, fail-closed).
- **Journal Entry** - supports on-payment commission and payment status updates. A payroll Bank or Cash JE creates verified Payout Events. Cancellation creates immutable Payout Reversals.
- **Salary Slip before_submit** - reserves commission allocations for payroll. Actual payout is recorded at Bank or Cash Journal Entry submission.

## Scheduler events

```python
scheduler_events = {
    "daily": [
        "...commission_entry.recompute_period_slabs",
        "...target_performance.enqueue_scheduled_target_achievement_refresh",
    ]
}
```

The daily job aggregates Commission Entry earned amounts per beneficiary within each open Commission Period and updates matching Commission Target attainment. Entries are never mutated.

## Patches (migrate and install)

Registered in `hooks.py` as `after_migrate` and `after_install`:

- settings legacy data migration
- settlement link fields
- attribution snapshot custom field
- collection event deduplication
- snapshot cutover default

`before_tests` bootstraps ERPNext masters that a fresh CI site lacks.

## Notes

- Keep hook functions idempotent where possible.
- Queue heavy work with `frappe.enqueue` so it does not block the request.
- Payment and allocation handling fails closed when exchange-rate or attribution evidence is missing.
- The Stage 2 target progress ledger is work in progress. See `docs/stage2-target-progress-ledger-status.md`.
- Payroll payout lifecycle: a Salary Slip records accrual only. Payout Events are created when a Bank or Cash Journal Entry is submitted with verified disbursement evidence.

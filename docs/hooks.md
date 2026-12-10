# Hooks & Events

All hooks are declared in `sales_commission_management/hooks.py`.

## Doc events

```python
doc_events = {
    "Sales Invoice": {
        "before_submit": "...neutralize_native_commission",
        "on_submit": [
            "...commission_entry.generate_commission_entries",
            "...target_progress.create_invoice_target_progress_events",
        ],
        "on_cancel": [
            "...commission_entry.reverse_commission_entries",
            "...commission_entry.reconcile_return_cancellation",
            "...target_progress.reverse_invoice_target_progress_events",
        ],
        "before_update_after_submit": "...neutralize_native_commission_on_update",
    },
    "POS Invoice": {
        "on_submit": [
            "...commission_entry.generate_commission_entries",
            "...target_progress.create_invoice_target_progress_events",
        ],
        "on_cancel": [
            "...commission_entry.reverse_commission_entries",
            "...target_progress.reverse_invoice_target_progress_events",
        ],
    },
    "Payment Entry": {
        "before_submit": "...commission_entry.lock_referenced_invoices",
        "on_submit": [
            "...commission_entry.generate_commission_on_payment",
            "...commission_entry.update_commission_payment_status",
            "...payout.manual_payment.process_payment_entry_for_commission",
            "...payout.supplier_payment.process_supplier_payment_entry",
        ],
        "on_cancel": ["...commission_entry.update_commission_payment_status"],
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
    "Journal Entry": {
        "before_cancel": ["...payout.manual_payment.reverse_journal_entry_payouts"],
        "on_submit": [
            "...commission_entry.generate_commission_on_payment",
            "...commission_entry.update_commission_payment_status",
        ],
        "on_cancel": "...commission_entry.update_commission_payment_status",
    },
}
```

### Notes
- **Sales Invoice before_submit / before_update_after_submit** - neutralizes native ERPNext commission fields when native-overlap guard is enabled.
- **Sales/POS Invoice on_submit** - generates Commission Entries and (Stage 2 WIP) creates immutable Commission Target Progress Events (`Invoice Credit`) for non-return submitted invoices. Collected Net Sales target progress is not created from invoice submit (allocation events are authoritative).
- **Sales/POS Invoice on_cancel** - reverses Commission Entries and creates append-only progress-event reversals (`Cancellation Reversal`). Sales Invoice also runs `reconcile_return_cancellation`.
- **Payment Entry before_submit/before_cancel** - acquires sorted invoice locks to prevent deadlocks.
- **Payment Entry on_submit** - on-payment commission generation, commission payment-status/allocation updates (including standalone collection allocation events), and payout processing.
- **Payment Entry on_update_after_submit** - handles reference-allocation deltas after submit (unreconcile/update flows) and records allocation/progress events as applicable.
- **Unreconcile Payment** - snapshots before submit and applies unreconcile adjustments on submit (idempotent, fail-closed).
- **Journal Entry** - supports on-payment commission and payment-status updates; reversals handled via payment-status/cancel hooks.

## Scheduler events

```python
scheduler_events = {
    "daily": [
        "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.recompute_period_slabs",
        "sales_commission_management.sales_commission_management.target_performance.enqueue_scheduled_target_achievement_refresh",
    ]
}
```

Daily job: aggregates Commission Entry earned amounts per beneficiary within each open Commission Period and updates matching Commission Target attainment percentages. Entries are never mutated.

## Patches (migrate/install)

Registered in `hooks.py` as `after_migrate` / `after_install` for settings migration, settlement link fields, attribution snapshot field, and collection-event dedup.

## Notes

- Hooks receive `(doc, method)` arguments from Frappe.
- Keep hook functions idempotent where possible.
- Heavy work should be queued via `frappe.enqueue` to avoid blocking the request.
- Payment/allocation handling is fail-closed on missing exchange-rate/attribution evidence where required.
- Stage 2 target progress ledger is WIP: see `docs/stage2-target-progress-ledger-status.md`.

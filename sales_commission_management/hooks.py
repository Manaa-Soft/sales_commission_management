app_name = "sales_commission_management"
app_title = "Sales Commission Management for ERPNext"
app_publisher = "Manaa-Soft"
app_description = "Advanced multi-tier commission engine for ERPNext v15/v16"
app_icon = "fa fa-percent"
app_color = "#2980b9"
app_email = "manaamnaa2018@gmail.com"
app_license = "gpl-3.0"

required_apps = ["frappe/erpnext"]

add_to_apps_screen = [
    {
        "name": app_name,
        "logo": "/assets/sales_commission_management/images/icon.svg",
        "title": app_title,
        "route": "/app/sales-commission-management",
        "sequence_id": 100,
    }
]

doc_events = {
    "Sales Invoice": {
        "before_submit": "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.neutralize_native_commission",
        "on_submit": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.generate_commission_entries",
            "sales_commission_management.sales_commission_management.target_progress.create_invoice_target_progress_events",
            "sales_commission_management.sales_commission_management.credit_ledger.create_sales_credit_events",
            "sales_commission_management.sales_performance.collection_event_reversal.create_collection_return_reversals",
            "sales_commission_management.sales_performance.performance_refresh.enqueue_invoice_refresh",
        ],
        "before_cancel": [
            # Runs before docstatus becomes cancelled: reversal Commission
            # Entries carry a Dynamic Link (source_name) to this document and
            # cannot link a cancelled document. Same transaction, so a failed
            # cancel rolls the reversal back.
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.reverse_commission_entries",
            # Return-cancellation guard: a return with posted credit reversals
            # cannot be cancelled. Must run before docstatus changes.
            "sales_commission_management.sales_commission_management.credit_ledger._ensure_return_cancel_allowed",
            # Collection-event return-cancellation guard (ADR-0011).
            "sales_commission_management.sales_performance.collection_event_reversal._ensure_collection_return_cancel_allowed",
        ],
        "on_cancel": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.reconcile_return_cancellation",
            "sales_commission_management.sales_commission_management.target_progress.reverse_invoice_target_progress_events",
            "sales_commission_management.sales_commission_management.credit_ledger.reverse_sales_credit_events",
            "sales_commission_management.sales_performance.performance_refresh.enqueue_invoice_refresh",
        ],
        "before_update_after_submit": "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.neutralize_native_commission_on_update",
    },
    "POS Invoice": {
        "on_submit": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.generate_commission_entries",
            "sales_commission_management.sales_commission_management.target_progress.create_invoice_target_progress_events",
            "sales_commission_management.sales_commission_management.credit_ledger.create_sales_credit_events",
            "sales_commission_management.sales_performance.performance_refresh.enqueue_pos_invoice_refresh",
        ],
        "before_cancel": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.reverse_commission_entries",
        ],
        "on_cancel": [
            "sales_commission_management.sales_commission_management.target_progress.reverse_invoice_target_progress_events",
            "sales_commission_management.sales_commission_management.credit_ledger.reverse_sales_credit_events",
            "sales_commission_management.sales_performance.performance_refresh.enqueue_pos_invoice_refresh",
        ],
    },
    "Delivery Note": {
        "on_submit": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.generate_commission_entries",
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.replay_payment_allocations_for_delivery_note",
            "sales_commission_management.sales_performance.performance_refresh.enqueue_delivery_note_refresh",
        ],
        "before_cancel": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.reverse_commission_entries",
        ],
        "on_cancel": [
            "sales_commission_management.sales_performance.performance_refresh.enqueue_delivery_note_refresh",
        ],
    },
    "Payment Entry": {
        "before_submit": "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.lock_referenced_invoices",
        "on_submit": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.generate_commission_on_payment",
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.update_commission_payment_status",
            "sales_commission_management.sales_commission_management.payout.manual_payment.process_payment_entry_for_commission",
            "sales_commission_management.sales_commission_management.payout.supplier_payment.process_supplier_payment_entry",
        ],
        "on_cancel": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.update_commission_payment_status",
        ],
        "before_cancel": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.lock_referenced_invoices",
            "sales_commission_management.sales_commission_management.payout.manual_payment.reverse_payment_entry_payouts",
        ],
        "on_update_after_submit": "sales_commission_management.sales_commission_management.payout.unreconciliation.handle_payment_entry_update_after_submit",
    },
    "Unreconcile Payment": {
        "before_submit": "sales_commission_management.sales_commission_management.payout.unreconciliation.snapshot_unreconcile_allocations",
        "on_submit": "sales_commission_management.sales_commission_management.payout.unreconciliation.handle_unreconcile_payment",
    },
    "Salary Slip": {
        "before_submit": [
            "sales_commission_management.sales_commission_management.payout.payroll_payment.reserve_salary_slip_commission_allocations",
        ],
        "before_cancel": [
            "sales_commission_management.sales_commission_management.payout.payroll_payment.release_salary_slip_commission_allocations",
        ],
    },
    "Journal Entry": {
        "before_cancel": [
            "sales_commission_management.sales_commission_management.payout.payroll_payment.reverse_payroll_bank_entry_for_commission",
        ],
        "on_submit": [
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.generate_commission_on_payment",
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.update_commission_payment_status",
            "sales_commission_management.sales_commission_management.payout.payroll_payment.process_payroll_bank_entry_for_commission",
        ],
        "on_cancel": "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.update_commission_payment_status",
    },
}

scheduler_events = {
    "all": [
        "sales_commission_management.sales_performance.performance_refresh.recover_stalled_measurement_runs",
    ],
    "daily": [
        "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.recompute_period_slabs",
        "sales_commission_management.sales_commission_management.target_performance.enqueue_scheduled_target_achievement_refresh",
        "sales_commission_management.sales_performance.performance_refresh.refresh_open_gross_profit_targets",
    ]
}

# Record-level access rules. DocType permissions stay the first gate; these
# narrow them for users who hold only seller roles.
has_permission = {
    "Commission Entry": "sales_commission_management.sales_commission_management.permissions.commission_entry_has_permission",
    "Performance Target": "sales_commission_management.sales_performance.performance_authorization.performance_target_has_permission",
    "Performance Achievement": "sales_commission_management.sales_performance.performance_authorization.performance_achievement_has_permission",
    "Performance Achievement Snapshot": "sales_commission_management.sales_performance.performance_authorization.performance_snapshot_has_permission",
    "Performance Target Progress Event": "sales_commission_management.sales_performance.performance_authorization.performance_progress_event_has_permission",
    "Performance Plan": "sales_commission_management.sales_performance.performance_authorization.performance_plan_has_permission",
    "Performance Plan Version": "sales_commission_management.sales_performance.performance_authorization.performance_plan_version_has_permission",
    "Quota Distribution": "sales_commission_management.sales_performance.performance_authorization.quota_distribution_has_permission",
    "Performance Measurement Run": "sales_commission_management.sales_performance.performance_authorization.performance_measurement_run_has_permission",
}

permission_query_conditions = {
    "Commission Entry": "sales_commission_management.sales_commission_management.permissions.commission_entry_query_conditions",
    "Performance Target": "sales_commission_management.sales_performance.performance_authorization.performance_target_query_conditions",
    "Performance Achievement": "sales_commission_management.sales_performance.performance_authorization.performance_achievement_query_conditions",
    "Performance Achievement Snapshot": "sales_commission_management.sales_performance.performance_authorization.performance_snapshot_query_conditions",
    "Performance Target Progress Event": "sales_commission_management.sales_performance.performance_authorization.performance_progress_event_query_conditions",
    "Performance Plan": "sales_commission_management.sales_performance.performance_authorization.performance_plan_query_conditions",
    "Performance Plan Version": "sales_commission_management.sales_performance.performance_authorization.performance_plan_version_query_conditions",
    "Quota Distribution": "sales_commission_management.sales_performance.performance_authorization.quota_distribution_query_conditions",
    "Performance Measurement Run": "sales_commission_management.sales_performance.performance_authorization.performance_measurement_run_query_conditions",
}

doctype_list_js = {
    "Commission Entry": "public/js/commission_entry_list.js",
    "Commission Settlement": "public/js/commission_settlement_list.js",
    "Commission Target Achievement": "public/js/commission_target_achievement_list.js",
}

# Roles shipped with the app (Phase 3). The filter keeps bench
# export-fixtures from writing every role of a site into the app.
fixtures = [
    {
        "dt": "Role",
        "filters": [
            [
                "name",
                "in",
                [
                    "Sales Performance User",
                    "Sales Performance Manager",
                    "Sales Organization Manager",
                ],
            ]
        ],
    }
]

after_migrate = [
    "sales_commission_management.patches.migrate_commission_settings_legacy_data.ensure",
    "sales_commission_management.patches.ensure_commission_settlement_link_fields.execute",
    "sales_commission_management.patches.ensure_commission_attribution_snapshot_field.execute",
    "sales_commission_management.patches.ensure_commission_target_plan_versions_field.execute",
    "sales_commission_management.patches.dedup_commission_collection_events.execute",
    "sales_commission_management.patches.set_commission_snapshot_required_from.execute",
]

after_install = [
    "sales_commission_management.patches.migrate_commission_settings_legacy_data.ensure",
    "sales_commission_management.patches.ensure_commission_settlement_link_fields.execute",
    "sales_commission_management.patches.ensure_commission_attribution_snapshot_field.execute",
    "sales_commission_management.patches.ensure_commission_target_plan_versions_field.execute",
    "sales_commission_management.patches.dedup_commission_collection_events.execute",
    "sales_commission_management.patches.set_commission_snapshot_required_from.execute",
]

# Fresh CI sites lack ERPNext masters that Company creation links (Warehouse
# Type "Transit"). Ensure them once per test run instead of per test module.
before_tests = "sales_commission_management.tests.bootstrap.before_tests"

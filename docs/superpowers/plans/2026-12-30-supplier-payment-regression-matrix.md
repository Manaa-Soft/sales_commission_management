# Supplier-Payment Regression Matrix (WP-B)

**Date:** 2026-12-31
**Status:** Draft
**Source:** `sales_commission_management/sales_commission_management/payout/test_supplier_payment.py`

## Coverage areas

| # | Coverage area | Test method(s) | Notes |
|---|---|---|---|
| 1 | Allocation | `test_proportional_allocation`, `test_deterministic_rounding`, `test_three_equal_items_minor_distribution`, `test_three_currency_allocation_reconciles` | Proportional + rounding |
| 2 | Payment lifecycle | `test_zero_share_settlement_no_lost_allocations`, `test_zero_commission_allocation_rejected`, `test_multiple_settlements_same_pi_raises`, `test_idempotent_skip_fully_reconciled` | Lifecycle + idempotency |
| 3 | Reference integrity | `test_reference_list_empty_rejected`, `test_matching_child_name_altered_fields_rejected`, `test_reference_from_another_payment_entry_rejected`, `test_db_failure_during_settlement_matching_fails` | Reference validation |
| 4 | Currency / FX | `test_multi_currency_minor_unit_reconciles`, `test_amount_included_converted_through_fx_snapshot`, `test_same_currency_settlement_uses_rate_one`, `test_pi_conversion_rate_used_without_erpnext_helper`, `test_string_typed_pi_rate_is_coerced`, `test_unresolvable_foreign_pair_fails_closed`, `test_multi_currency_minor_unit_reconciles`, `test_disable_rounded_total_pi_conversion_difference` | FX handling |
| 5 | Rounding / excess | `test_over_allocation_is_retained_as_non_commission_excess`, `test_explicit_target_rate_zero_rejected`, `test_explicit_settlement_fx_zero_rejected`, `test_missing_exchange_rates_rejected`, `test_string_typed_amounts_and_rates_are_coerced`, `test_nan_and_inf_rates_rejected`, `test_negative_and_non_numeric_rates_rejected`, `test_same_currency_rate_one_does_not_divide`, `test_zero_commission_allocation_rejected`, `test_negative_nan_infinite_rejected`, `test_erpnext_purchase_invoice_whole_unit_rounding`, `test_genuine_supplier_overpayment_is_not_commission`, `test_exact_commission_payment_has_no_excess` | Rounding + excess |
| 6 | Concurrency | `test_concurrent_supplier_payments_no_overpayment_mariadb` | MariaDB concurrency |
| 7 | Historical payout state | `test_previous_partial_payment_allocates_outstanding`, `test_partial_existing_payout_history_fails`, `test_non_payout_event_excluded_from_aggregate`, `test_inverse_snapshot_is_not_reused` | Historical state |
| 8 | Input validation | `test_string_typed_amounts_and_rates_are_coerced`, `test_missing_exchange_rates_rejected` | Type coercion |

## Coverage gaps identified

- No explicit test for currency precision fallback (non-power-of-ten fraction units) in supplier payment context (covered in credit ledger tests).
- No test for POS Invoice supplier payment (POS uses different flow).
- No test for multi-company supplier payment isolation.

## CI status

- Module `sales_commission_management.sales_commission_management.payout.test_supplier_payment` is already in `.github/workflows/ci.yml`.
- Frappe 15 CI: passes (part of run #159+).
- Frappe 16 CI: passes (part of run #159+).

## v16 Customer Group fixture

The `TestCommissionPlan.setUpClass` failure (`Customer Group Test Customer Group must be a group node`) is a pre-existing Frappe/ERPNext v16 bootstrap incompatibility. It occurs before test code runs. Tracked as P1-CI-B. The `before_tests` bootstrap fix (ensuring Test Customer Group is a group node) is present but may not run early enough. Further investigation needed.
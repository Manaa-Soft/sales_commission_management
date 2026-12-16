# Monetary precision policy

Status: decided (2026-12-16).

## Decision

The app follows **one site-wide accounting precision**, the same precision
ERPNext uses for the General Ledger. It does not round each currency with its
own ISO minor units.

`utils.currency_precision(currency=None)` resolves that precision:

1. `System Settings.currency_precision`, when configured;
2. the decimal places of the site number format;
3. otherwise 2.

The `currency` argument is contextual only. It documents which currency a
value belongs to at the call site but does not change the result, because
posting a commission in a different precision than the GL would create
reconciliation differences between the commission ledger and the accounting
ledger.

## Field rules

| Field group | Currency | Resolver argument |
|---|---|---|
| earned, payable, accrued, outstanding, collection-eligible | commission currency | `commission_currency` |
| basis amounts (`*_basis_amount`) | company currency | `company_currency` |
| transaction amounts | transaction currency | `transaction_currency` |

All three currently resolve to the same value by design. If per-currency
precision is ever adopted, only the resolver changes - every call site already
carries the correct currency.

## Regression tests

- `test_commission_entry.py::TestMonetaryRoundingPolicy` asserts the resolver
  returns the same precision for USD, JPY and KWD at site precisions 0, 2 and 3,
  and that no fixed two-decimal rounding remains on monetary reversal fields.
- Return and cancellation suites (`test_target_independent_snapshots`,
  `test_commission_settlement`) exercise the reversal paths end to end.

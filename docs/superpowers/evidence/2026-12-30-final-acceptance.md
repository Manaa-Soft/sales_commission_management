# Final v15/v16 Acceptance Evidence

**Date:** 2026-12-31
**Branch:** `feature/enterprise-spm-modular-monolith`
**Baseline commit:** `c70d4c813dc946803fbc68390fe9636a835d0564`
**Governance commit:** `3334c63bfff32038d9540fc48f42224d485b79d9`

## Environment

- Frappe v15 / Python 3.11 — CI passed (run #156, #159)
- Frappe v16 / Python 3.14 — CI passed (run #156, #159)
- VMS test site: `manaa-soft` (Frappe v16, Python 3.14)

## CI matrix (run #159)

| Job | Status |
|---|---|
| Frappe 15 — Python 3.11 | ✅ Passed |
| Frappe 16 — Python 3.14 | ✅ Passed |

## Test modules executed

| Module | v16 Result |
|---|---|
| test_credit_ledger | 28/28 |
| test_credit_ledger_pos | 5/5 |
| test_return_race | 1/1 |
| test_performance_ledger_unit | 12/12 |
| test_quota_distribution | 13/13 |
| test_performance_row_security | 10/10 |
| test_performance_contract_unit | 25/25 |
| test_credit_to_achievement_e2e | 3/3 |
| test_credit_to_achievement_integration | 8/8 |
| test_cleanup_commission_settings_cutover_fields | 3/3 |
| test_phase0_diagnostics_unit | 16/16 |
| test_dashboard_methods | 37/37 |

## Migration evidence

- Fresh install: not yet recorded (requires bench).
- Upgrade: not yet recorded.
- Cleanup patch: executed on VMS test site; idempotent (second run skipped via Patch Log).

## Security evidence

- Semgrep scan: 124 findings (24 ERROR, 100 WARNING). Report in `docs/semgrep-scan-report.md`.
- RLS hooks registered for 9 Performance DocTypes.
- `unchecked-frappe-permission-call` classified as false positive.

## ADR/doc consistency

- ADR-0009: accepted (cutover removal).
- ADR-0010: proposed (credit-basis eventization).
- ADR-0011: proposed (collected-return/refund policy).
- ADR index updated.

## Remaining

- Fresh-install and upgrade migration logs (requires bench on both versions).
- Product/Finance approval for ADR-0010 and allocation policy.
- Stacked-credit allocation (blocked pending policy approval).
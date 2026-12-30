# End-to-End Credit-to-Achievement Test Matrix

**Date:** 2026-12-30
**Status:** Draft — pending ADR-0010 acceptance
**Owner:** P1 work package
**Target test file:** `sales_commission_management/sales_commission_management/tests/test_credit_to_achievement_e2e.py`

## Lifecycle under test

```
Stacked invoice attribution
  -> Sales Credit Event (credit_ledger)
  -> credit-basis Performance measurement (performance_measurement)
  -> Performance Target Progress Event (performance_ledger.record_target_measurement)
  -> return reversal (linked Reversal event)
  -> Performance Achievement rebuild (performance_achievement_service)
  -> verify final balances + audit trail
```

## Acceptance assertions

| # | Assertion | Verification |
|---|-----------|--------------|
| 1 | Correct item-level and beneficiary attribution | Compare measurement output to invoice items and attribution snapshot |
| 2 | No duplicate credit across stack groups | Sum of primary credit events <= source row value |
| 3 | Correct credit-basis measurement | `measurement.amount` matches expected credit total |
| 4 | Deterministic Progress Event identity | Re-run produces identical event keys (idempotent) |
| 5 | Correct partial-return reversal | Reversal event links to original; cumulative <= original |
| 6 | Correct cumulative (multiple returns) | Second return reverses only remaining outstanding |
| 7 | Idempotent retries | Re-submitting the same invoice does not duplicate events |
| 8 | Achievement rebuild agrees with immutable event evidence | Rebuild from events matches expected attainment |
| 9 | No Commission Entry dependency | Credit path does not read or write Commission Entry |
| 10 | Event-write failure propagates | Simulated write failure fails the run / marks incomplete |

## Architecture approval gate (ADR-0010)

Before implementation, confirm:
- Which Progress Event model the credit lifecycle uses (new Performance Target Progress Event, NOT legacy).
- No integration with the legacy progress writer (consistent with ADR-0008 row 10 deferral).
- ADR-0010 status changed to `accepted` by Product and Finance.

## Test matrix (scenarios)

| Scenario | Input | Expected |
|----------|-------|----------|
| Single component, single row | Invoice with 1 attribution component | 1 credit event, 1 progress event, achievement = credit total |
| Stacked attribution (2 components) | Invoice row with BASE + SPECIALIST components | 2 credit events (distinct streams), total credit <= row value, no inflation |
| Partial return | Return invoice for 40% of original quantity | Reversal event for 40%; remaining 60% active |
| Full return | Return invoice for 100% | Reversal for full amount; achievement = 0 |
| Multiple partial returns | Two returns totaling 100% | Cumulative reversal = original; no over-reversal |
| Replay idempotency | Re-submit same invoice twice | No duplicate events; second run is no-op |
| Event write failure | Simulated DB failure during progress-event write | Run fails or marked incomplete; no stale Achievement published |
| No commission plan | Invoice with no qualifying attribution snapshot | No credit events; no progress events; measurement = 0/empty |
PYEOF
echo created
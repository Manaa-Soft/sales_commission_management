# ADR-0010: Credit-basis measurement eventization and Progress Event model

**Date:** 2026-12-30
**Status:** Proposed — technical direction selected 2027-01-01; pending formal approval by named Product and Finance approvers
**Depends on:** ADR-0003, ADR-0008, ADR-0009

## Context

The credit-basis measurement path in `performance_measurement._measure_performance_target()` currently computes a
diagnostic `measurement` value but does not populate `measurement_rows`. Consequently,
`performance_ledger.record_target_measurement()` writes no `Performance Target Progress Event` rows, and the
authoritative `Performance Achievement` projection is rebuilt from an empty (or stale) event ledger.

The approval register row 10 defers Stage 6 integration of `Performance Target` with the *legacy*
`Commission Target Progress Event` writer. That deferral exists to prevent duplicate measurement between a
legacy Commission Target and an adapted Performance Target covering the same owner/metric/period.

## Decision

1. **Credit-basis measurements use the NEW Performance Target Progress Event ledger exclusively.** They never
   write to the legacy `Commission Target Progress Event` ledger. This is consistent with the row-10 deferral,
   which concerns the legacy writer only.
2. **No integration with the legacy progress writer is introduced by this ADR.** The credit lifecycle is a
   Performance-domain measurement path. It does not reuse, duplicate, or supersede legacy Commission Target
   progress events.
3. **Progress Event identity** is deterministic and derived from the source Sales Credit Event identity plus
   target identity, so retries are idempotent and reversals are linked.
4. **Return/reversal handling** appends linked `Reversal` events; it never mutates or deletes prior events.
5. **Event-write failure** must fail the measurement run or mark it explicitly incomplete; no new successful
   Achievement may be published from stale evidence.
6. **Supported measurement registry** — only source/basis combinations with a wired adapter may be approved
   for a target. Unsupported combinations are rejected at approval time, not at runtime.

## Alternatives considered

- Reusing the legacy `Commission Target Progress Event` writer: rejected, because it would connect
  Performance Target measurement to the legacy writer and risk duplicate measurement (row 10).
- Keeping credit measurement diagnostic-only: rejected, because the authoritative Achievement projection
  must reflect credit-based contributions.

## Consequences

- `performance_measurement._measure_performance_target()` credit branch must populate `measurement_rows`.
- `performance_refresh` must propagate event-write failures.
- `performance_contract` must validate source/basis support at approval.
- `credit_ledger` needs an explicit allocation policy so one source row is not counted multiple times across
  attribution streams.
- A single end-to-end test pack must prove the full chain before any of these changes are accepted.

## Acceptance criteria

- [ ] ADR-0010 status changed to `accepted` by Product and Finance.
- [ ] End-to-end test pack passes on both Frappe v15 and v16.
- [ ] No duplicate credit across stack groups.
- [ ] Idempotent retries produce no duplicate progress events.
- [ ] Achievement rebuild agrees with immutable event evidence.
- [ ] No Commission Entry dependency in the credit path.

## Technical direction selected (2027-01-01 — NOT formal approval)

1. **New-ledger-only architecture:** Credit-basis measurement uses the Performance Target Progress Event ledger exclusively; no integration with the legacy Commission Target Progress Event writer.
2. **Independent credit source policy: YES** — credit attribution should have its own approved source policy, independent of Commission Plan participation.

**Governance safeguard:** The options above are technical input only. They are **not** formal business approval from authorized Product and Finance approvers. Status remains `proposed` until named authorized approvers record their approval in `approval-register.md`. ChatGPT recommendations must never be recorded as business approval.

**Boundary:** Even after formal approval, ADR-0010 does not by itself activate credit-basis sources in production; production enablement requires the approved allocation policy in ADR-0012 and a dedicated implementation/acceptance gate.
# ADR-0011: Collected-return and refund reversal policy

**Date:** 2026-12-31
**Status:** Proposed — technical direction selected 2027-01-01; pending formal approval by named Finance approver
**Depends on:** ADR-0003, ADR-0009, ADR-0010

## Context

The collected-target measurement path (`Collected Net Sales` metric, `Collected Sales` basis) is not yet
implemented. The Sales Credit ledger and the legacy Commission Target Progress Event ledger handle
returns and reversals differently:

- **Sales Credit Events:** a return (credit note) creates a linked Reversal event with proportional
  amount/quantity, cumulative reversal tracking, and idempotent replay. Cancellation of a return with
  posted reversals is blocked.
- **Legacy Commission Target Progress Events:** collection allocations are reversed via
  `reverse_invoice_target_progress_events` on invoice cancellation; return-specific handling is
  documented but not fully implemented.

The enterprise review identified that collection-event reversal and Sales Credit reversal are distinct
business behaviors that must not be conflated.

## Decision

1. **Trigger:** A collected-return reversal is triggered by a submitted Sales Invoice return (credit note)
   against an original invoice that had collection allocations (Collected Net Sales metric).

2. **Partial handling:** Proportional reversal based on the return ratio, applied to every original
   collection allocation event independently. Cumulative reversals are capped at the original contribution.

3. **Cumulative caps:** The sum of all reversal amounts/quantities against one original collection
   allocation may not exceed the original contribution (enforced with row-level locking).

4. **Cancellation behavior:** A return with posted collection reversals cannot be cancelled (fail-closed).
   The existing `_ensure_return_cancel_allowed` guard applies.

5. **Currency/rounding:** Reversals use the original event's currency and precision. No implicit
   conversion. Fail closed on currency mismatch.

6. **Idempotency:** Replaying the same return does not create duplicate reversals (discriminated by
   return document identity in the calculation snapshot).

7. **No automatic backfill:** Historical documents are not automatically backfilled. Collection reversal
   is forward-only from the point of implementation.

8. **Distinct from Sales Credit reversal:** Collection-event reversal corrects KPI measurement
   (Collected Net Sales), not attribution (Sales Credit). They use separate ledgers and separate
   reversal logic. They must not be merged.

## Alternatives considered

- Reusing the Sales Credit reversal machinery for collection events: rejected, because the two have
  different semantics (attribution vs. measurement) and different source documents.
- Automatic backfill of historical returns: rejected (ADR-0009, no automatic backfill).

## Consequences

- A new collection-event reversal path is needed in `target_progress.py` (or a dedicated service).
- The `Collected Net Sales` measurement basis requires a Payment Entry allocation adapter (not yet
  implemented — tracked as unsupported in the measurement registry).
- Tests must cover: partial return, partial refund, multiple payments, cumulative cap, cancellation,
  currency mismatch, idempotency.

## Acceptance criteria

- [ ] ADR-0011 status changed to `accepted` by Product and Finance.
- [ ] Collection-event reversal implemented and tested.
- [ ] No conflation with Sales Credit reversal.
- [ ] Fail-closed on ambiguity, currency mismatch, or missing source.
- [ ] Cross-version CI passes.

## Technical direction selected (2027-01-01 — NOT formal approval)

1. **Trigger and proportional partial-handling rules as drafted** (all 8 rules in the Decision section).
2. **Collection reversals do NOT update Commission Entry.** KPI measurement stays separate from commission payable; no commission-policy change is introduced.

**Governance safeguard:** The options above are technical input only, **not** formal business approval from an authorized Finance approver. Status remains `proposed` until a named authorized Finance approver records approval in `approval-register.md`. ChatGPT recommendations must never be recorded as business approval.

**Boundary:** Formal approval authorizes the WP-E implementation work package (collection-event reversal service + cross-version tests). No implementation code is written until that work package is explicitly started; no automatic historical backfill.
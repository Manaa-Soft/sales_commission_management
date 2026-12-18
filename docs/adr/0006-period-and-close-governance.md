# ADR-0006: Period and close governance

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent. Requires Finance approval.
**Depends on**: ADR-0002, ADR-0005

## Context

`Commission Period` already governs the financial commission lifecycle (open, close, audited reopen with a mandatory reason). The performance domain may need its own period for review and achievement, and the governance module produces period-close evidence for the credit ledger. The plan warns against reusing a financial period for non-financial performance unless the semantics are identical.

## Decision

1. **`Commission Period` stays the financial period.** It governs Commission Entry, settlement and payout.
2. **Add `Performance Period` only if the business needs a lifecycle with independent dates, owners or approval.** The test is concrete: if performance review can open, close or reopen on dates that differ from the commission period, or is approved by a different role, it needs its own record. Otherwise reuse the date window without a new DocType.
3. **Close is fail-closed with explicit prerequisites.** A period close requires: supported source documents reconciled; credit ledger reconciled against regenerated expected events; target progress events reconciled; reversals and returns fully linked; payment allocation and unreconciliation reconciled; performance achievements rebuilt to the cutoff; no unresolved incomplete measurement unless the approved close policy allows it; incentive and commission entries reconciled where applicable; currency, UOM and FX evidence complete.
4. **Close evidence is persisted and immutable.** Each close writes an immutable evidence record with a close-cycle id, event counts, control totals, discrepancy lists, input hashes, code and policy versions, user and timestamp. Evidence is never overwritten or deleted. Immutability must be enforceable (write permissions, hash verification), not a documentation convention. The hash proves integrity of the payload, not source authenticity, and the documentation says so.
5. **Reopen is explicit and audited.** It needs an authorized role, a reason, user and timestamp evidence, and it starts a **new close cycle** that references the previous evidence. A closed period is never silently modified.
6. **Replay and rebuild are controlled server operations.** Dry-run first, explicit approval for writes, bounded batches, checkpoints and deterministic ordering.

## Alternatives Considered

### Alternative 1: One period for everything
- **Pros**: one concept, one close.
- **Cons**: a financial close would also freeze performance reviews, and an audit-driven commission reopen would reopen performance. Different owners and reasons.
- **Why not**: the plan requires keeping the financial lifecycle separate unless semantics are genuinely identical.

### Alternative 2: Separate performance period from day one
- **Pros**: clean semantics.
- **Cons**: a second period DocType and workflow before a demonstrated need.
- **Status**: open. This ADR defines the decision test, not the answer.

### Alternative 3: Close without evidence, trusting reports
- **Pros**: less work.
- **Cons**: no proof of what was reconciled at close.
- **Why not**: the baseline shows a settlement aggregate with a 1,000.00 difference that only document-level reconciliation can classify.

## Consequences

### Positive
- A closed period has reproducible evidence and an audit trail.
- Late-arriving events and reopen policy are explicit rather than implicit.

### Negative
- More close steps and a longer close. The evidence must be stored and reviewed.
- Reopen becomes a deliberate, logged operation.

### Risks
- Unresolved incomplete measurements could block close indefinitely. Mitigation: an approved close policy that states which incompletes may remain, with their reasons in the evidence.

## Dependencies

- ADR-0004 defines credit reconciliation inputs.
- ADR-0005 defines commission reconciliation inputs.
- ADR-0007 defines which code and policy versions are recorded.

## Migration implications

- Existing `Commission Period` records keep their lifecycle and fields.
- Any new period DocType is additive. No existing period is renumbered or closed by the migration.

## Acceptance criteria

- Close refuses unresolved discrepancies under the fail-closed rules.
- Replaying identical inputs and policies yields an identical evidence hash.
- Reopen is explicit, authorized and audited, and requires a new close cycle.
- Batches can resume without duplicate events.
- The documentation states that the hash is an integrity proof, not authenticity.

## Open questions

- Whether a separate `Performance Period` is needed now (the decision test above).
- Which incomplete measurements the approved close policy may tolerate.
- Who signs off a close (performance, commission, accounting) and in which order.
- Retention period and export format for auditor evidence.
- Where immutable close evidence is stored (a DocType with no write permission after submit, or an append-only file with a recorded hash).

## Revision note

Revision 2026-12-18: close evidence is explicitly immutable and tied to a close cycle; a reopen starts a new cycle. Target-ledger ownership is decided in ADR-0002.

# ADR-0004: Sales credit policy

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent. Roll-up and partner values need owner approval.
**Depends on**: ADR-0001, ADR-0002

## Context

`sales_credit.py` already implements the credit event contract: deterministic identity, exclusive primary allocation, explicit partner policy, controlled roll-up and an append-only reversal lifecycle. What is not yet approved is the business policy around it: how much of a team's sales a manager is credited with, how the commercial region is determined, and when partner overlay credit materializes. Region ambiguity, roll-up factors and partner presence have all produced review findings.

## Decision

Adopt the implemented contract as the technical baseline and keep the open business values as configuration:

1. **Primary seller credit is exclusive.** Within one allocation stream (source row, rule version, stream, pool, metric) the splits total 100%. Credit types are Direct, Split, Team Roll-up, Management Roll-up and Partner Overlay. Pools are PRIMARY_SELLER (exclusive), TEAM_ROLLUP and PARTNER_OVERLAY (independent).
2. **One source row is one company sale.** Several credit recipients, managers or objectives never add company sales.
3. **Partner participation is explicit policy.** `ADDITIVE_OVERLAY` grants independent overlay credit without consuming the seller total. `SHARED_PRIMARY` includes the partner in the exclusive allocation. Presence alone never creates credit, and the Sales Partner commission rate is never an allocation.
4. **Roll-ups are controlled.** Only `Commission Roll-up` relationships grant manager credit, never `Reporting`. Every roll-up carries a frozen policy version and a factor, derives from a named source event, and never becomes primary credit. Roll-up of roll-up is blocked unless the policy allows it.
5. **Region is frozen per line.** The commercial region is the most specific effective Sales Territory Alignment of the line's seller seats or units, company-scoped, matching the customer territory and the item/customer group/channel scope. With no match the customer territory is used and the source says so. Equal-specificity alignments that name different regions fail closed.
6. **Reversals are append-only.** Each reversal references one original and is its signed inverse. Successive partials carry a cumulative discriminator. A source cancellation is corrected whatever the current flag or cutover says.

**Attribution is not compensation.** A Sales Partner's credit attribution (a Sales Credit Event) is evidence of who originated the sale. It is not money owed to the partner. Partner compensation stays a `Commission Entry` in the partner pool under the existing commission lifecycle. A partner overlay credit is materialized only when an approved partner target or compensation policy needs it, and its allocation is a share of the eligible partner pool, never the partner's commission rate.

The durable ledger's current `SHARED_PRIMARY` handling of plan contributor rows is current technical behavior, not a universal business approval. The approved partner policy may change it.

**Region decision (provisional).** Until the business approves plan decision C, the default is: the commercial region is the Territory tree plus the effective Sales Territory Alignment, company-scoped. The most specific match wins. Equal-specificity ties that name different regions fail closed. The customer Territory is the explicit fallback and the source is recorded. A dedicated region dimension is only added if the business rejects Territory as the region identity.

## Alternatives Considered

### Alternative A: Manager credit is 100% of eligible subordinate sales
- **Pros**: simple, matches a pure quota roll-up.
- **Cons**: overstates manager credit when multiple managers share a hierarchy, and double counts across levels unless roll-up of roll-up is blocked.
- **Status**: open (plan decision A). The engine supports both a factor of 100 and less.

### Alternative B: Manager credit is a configured factor of subordinate credit
- **Pros**: explicit, auditable, matches the plan's example (50% basis, 1% override).
- **Cons**: needs an approved policy owner and a versioned rule.
- **Status**: open (plan decision A). The engine supports it.

### Alternative C: Region is always the customer Territory
- **Pros**: no organization dependency.
- **Cons**: the customer's location is not where the item was commercially sold. The plan rejects conflating them.
- **Why not**: region must reflect commercial coverage, with the customer territory as the explicit fallback.

### Alternative D: Region is a custom dimension with no tree
- **Pros**: no Territory tree coupling.
- **Cons**: duplicates a tree ERPNext already has.
- **Why not**: Territory is the existing tree and alignment can point at it.

### Alternative E: Partner overlay is materialized whenever a partner is present
- **Pros**: simple.
- **Cons**: creates credit without a target or compensation reason, and double counts the partner.
- **Why not**: plan section 6 requires a genuine attribution or compensation reason.

## Consequences

### Positive
- Attribution is explainable from frozen evidence and reproducible.
- Company actual sales stay single-counted.
- Changing an alignment or a policy creates new evidence instead of rewriting history.

### Negative
- An ambiguous alignment blocks invoice submission until an operator resolves it.
- Enabling the ledger requires valid contributor splits (for example, a 90% plan contributor split blocks a primary credit stream).

### Risks
- Existing plans with non-100% contributor shares cannot generate credit until the policy converts them or rejects them at activation. Mitigation: validate at activation, not at submission.

## Dependencies

- ADR-0003 consumes credit events as measurement evidence.
- ADR-0007 defines policy versions and cutovers.

## Migration implications

- The durable ledger has no production data yet (0 rows at baseline), so no historical credit needs migration.
- The participant-to-position mapping is not frozen in the snapshot yet, so position-based roll-ups cannot be derived from persisted events. A later snapshot schema version must add it without fabricating old values.

## Acceptance criteria

- Every credit event has a frozen rule version, and every roll-up a frozen policy version.
- Primary streams total 100% and roll-ups are never primary.
- A same-region tie resolves, a different-region tie fails closed, and a seat or unit of another company never influences the region.
- A cancellation posts reversals after the flag is disabled.
- Partner credit exists only under an approved policy.

## Open questions

- Plan decision A: is manager roll-up 100% of subordinate sales or a factor, and who owns that policy?
- The default partner policy for plan contributor rows (`SHARED_PRIMARY` is used by the durable ledger today).
- When a partner overlay is materialized for a partner target or compensation.
- Whether the provisional region default is approved as final (plan decision C).

## Revision note

Revision 2026-12-18: attribution is explicitly separated from partner compensation, and the region decision is recorded as a provisional default pending business approval.

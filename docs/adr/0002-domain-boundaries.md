# ADR-0002: Domain boundaries and ownership

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent
**Depends on**: ADR-0001

## Context

The application now holds several kinds of record that look similar in a spreadsheet but must never substitute for each other: an ERPNext transaction, a frozen classification, a sales credit, a target measurement, a commission obligation, a settlement, and an actual disbursement. Mixing them has already produced real review findings (partner presence used as allocation, roll-ups added to company sales, target replay rediscovering current plans).

## Decision

Adopt the plan's domain ownership table as the boundary contract:

| Domain | Authoritative record | Must never become |
|---|---|---|
| Commercial fact | ERPNext source document and its submitted rows | Sales Credit Event or Commission Entry |
| Transaction classification | Frozen item attribution / dimension snapshot | Live territory or position lookup |
| Sales attribution | Sales Credit Event | A payable commission ledger |
| Target progress | Existing target progress event ledger (extended only after a compatibility audit) | A second progress ledger without a migration reason |
| Performance definition | First-class Performance Plan / Version / Target | A Commission Plan child row |
| Performance result | Rebuildable, versioned Performance Achievement | A manually editable substitute for source events |
| Commission obligation | Commission Entry | Sales Credit Event or Performance Achievement |
| Settlement and disbursement | Settlement and payout records plus ERPNext accounting or payroll documents | Target achievement |
| Organization history | Effective-dated organization records plus the frozen transaction snapshot | Today's organization configuration |

**Target progress ledger ownership (resolved).** The ledger is measurement evidence, so the Performance domain owns its schema, its event contract and its semantics. Source adapters (invoice submit/cancel, payment allocation, unreconciliation) write to it through the target-progress service, and the Commission module keeps the ERPNext hooks that invoke those adapters. The legacy `Commission Target` reads the same ledger through an adapter until it is migrated. There is exactly one progress ledger: a second one is only allowed by an ADR that proves the existing schema cannot represent the new domain, and never for the same progress movement.

Dependency direction is one-way: Organization feeds classification and attribution. Attribution and classification feed measurement. Measurement feeds the incentive calculation. The incentive calculation may create Commission Entry records through one controlled adapter (ADR-0005). Settlement and payout consume Commission Entry. No domain reads another's live tables when that domain exposes a service.

The target-progress service owns the transaction boundary and the idempotency contract (deterministic event key with database uniqueness). Source hooks only call it. They never write progress rows directly.

## Alternatives Considered

### Alternative 1: One shared service module
- **Pros**: fewer imports.
- **Cons**: every domain can reach every table, and the historical-frozen rules erode.
- **Why not**: the review findings show the erosion already happens when boundaries are soft.

### Alternative 2: Event-driven decoupling
- **Pros**: clean producer/consumer separation.
- **Cons**: a Frappe invoice submit needs its financial writes in one transaction. Deferred consumers would hide ordering and failure.
- **Why not**: financial evidence must commit or roll back with its source.

### Alternative 3: Keep the current single-domain structure and document intent only
- **Pros**: no work.
- **Cons**: intent without ownership is what already failed review.
- **Why not**: ownership must be named and tested.

## Consequences

### Positive
- Every record type answers one question, and double counting becomes an architectural violation, not a report bug.
- A source row may qualify for several objectives while company actual sales count it once.

### Negative
- More explicit interfaces and more frozen snapshots.
- Some duplication of read models between domains.

### Risks
- Over-coupling through direct imports. Mitigation: review the import graph per phase and keep the ledger contract explicit.

## Dependencies

- ADR-0003 defines the performance domain's records.
- ADR-0004 defines the credit domain's policy.
- ADR-0005 defines the one crossing from incentive calculation to Commission Entry.
- ADR-0006 defines period ownership.

## Migration implications

- Existing records keep their meaning. No domain is renamed or deleted in the first migration.
- The `Commission Target` child table remains readable while the adapter in ADR-0003 exists.

## Acceptance criteria

- Each domain has a documented owner and a service entry point.
- Tests prove the "must never become" column: no roll-up in company sales, no credit event used as a payable, no target achievement substituted for a commission entry.
- A review can trace any financial number to exactly one authoritative record.

## Open questions

- Whether the organization model is reference data for all modules (current assumption) or owned by a business unit with its own company scoping rules.
- Whether the legacy `Commission Target` adapter is retired once every target is a Performance Target, or stays for historical reporting.

## Revision note

Revision 2026-12-18: target progress ledger ownership is decided (Performance owns the ledger; Commission keeps the source hooks and reads it through an adapter).

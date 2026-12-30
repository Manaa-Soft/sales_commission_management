# ADR-0003: Performance target model

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent. Business fields need owner approval.
**Depends on**: ADR-0001, ADR-0002

## Context

`Commission Target` is today a child table under `Commission Plan`. Its beneficiary, metric, period and scope are coupled to a commission plan, and plan edits create version ambiguity for historical targets. The performance engine already implements measurement bases, attainment and quota distribution as services, but there is no first-class target record to own them.

## Decision

Introduce first-class performance records, versioned and immutable after approval:

- `Performance Plan` - company, enabled, validity, scope, purpose, approval state, current approved version pointer.
- `Performance Plan Version` - hashed frozen configuration: metrics and basis, scope schema, allowed owner types, target rules, credit factor policy, currency/UOM normalization, effective dates, source adapter versions, quota policy and approval identity.
- `Performance Target` - owner type and owner (independent of credit recipients), metric, target value/currency/UOM, period, scope (region, item group, item code, customer group, channel, company), measurement basis, credit factor and allocation policy, status/approval and version references, plus a legacy source reference when adapted from `Commission Target`.
- `Quota Distribution` and `Quota Distribution Item` - parent target, child target or owner/scope, method (manual/even/historical/weighted), percentage and resulting value, compatibility evidence, prepared/approved by, version and effective period, residual assignment.
- `Performance Achievement` - a deterministic, rebuildable result projection (target version, owner/scope, period, target and achieved values, rounded display attainment plus the unrounded source, status, evidence hash, as-of cutoff, currency/UOM, rebuild id, approval state).

Rules:

- Seven percentage meanings stay seven fields: quota distribution, credit split, target credit factor, commission rate, manager override, roll-up factor, attainment.
- Owner, credit recipient and transaction dimension are three different concepts.
- 100% distribution is enforced only for groups explicitly marked complete-allocation. Roll-up targets are never distribution children and never add into a parent.
- A source row can qualify for several objectives while company actual sales count it once.

`Commission Target` stays readable through an adapter. It is not renamed or deleted in the first migration.

**Attainment ownership.** Attainment is a calculated result, never configuration: no plan, target or contributor field stores it. The `Performance Achievement` projection stores the rounded display value and the unrounded source ratio, and status or accelerator decisions use the unrounded value. Configuration stores only the inputs (target value, credit factor, allocation policy).

**Legacy measurement compatibility.** A legacy `Commission Target` and a new `Performance Target` never measure the same target twice:

| Target | Measurement |
|---|---|
| Legacy Commission Target (not migrated) | `target_performance` aggregation: target progress events when the target progress cutover applies, otherwise Commission Entry aggregation. One authoritative path at a time, chosen by `target_progress_cutover_date` |
| Legacy Commission Target (migrated) | Read-only history through the adapter. It generates no new progress events |
| Performance Target | Frozen fact or credit adapters only |

A target being migrated has exactly one active measurement path at a time, recorded by a migration id. A target with both legacy and new progress events fails reconciliation and blocks the migration.

## Alternatives Considered

### Alternative 1: Extend `Commission Target` in place
- **Pros**: one model, no adapter.
- **Cons**: keeps targets conceptually tied to commission plans, and a plan edit still ripples into performance history.
- **Why not**: the plan explicitly requires removing that dependency while preserving history.

### Alternative 2: Adapter only, no new DocTypes
- **Pros**: smallest change.
- **Cons**: no independent target owner, no versioning, no quota distribution.
- **Why not**: the performance domain needs its own lifecycle.

### Alternative 3: Big-bang migration of all targets
- **Pros**: one model afterwards.
- **Cons**: historical owners and dimensions cannot be inferred safely, and it risks double measurement.
- **Why not**: backfill must be controlled, idempotent and reconciled.

## Consequences

### Positive
- Targets can exist without a Commission Plan.
- A historical result is reproducible from the version, frozen facts and recorded organization evidence.

### Negative
- Two target models coexist during the transition.
- More DocTypes and permissions to review.

### Risks
- Double measurement if both legacy and new progress events are generated for one source target. Mitigation: explicit adapter rules and a reconciliation report.

## Dependencies

- ADR-0004 supplies credit evidence for credit-based measurement bases.
- ADR-0006 decides whether a separate performance period exists.
- ADR-0007 governs version freezing and cutover.

## Migration implications

- Adapter first. No rename or delete of the child DocType.
- Migrated rows carry explicit source type/id and legacy schema information.
- Backfill only with an idempotent patch and a reconciliation report. Never infer missing historical owners or dimensions.

## Acceptance criteria

- New targets can be created without a Commission Plan.
- Commission Plan targets remain supported for history and compatibility.
- Target definitions are immutable after approval.
- Owner is independent from credit recipients and transaction dimensions.
- Adapter tests prove no duplicate target measurement.

## Open questions

- Which owner types are enabled first (plan decision E: recommended Sales Person, then Position, then Unit, then Territory).
- Whether legacy targets are adapted or copied once (prefer adapter until correctness and volume are known).
- Whether `Performance Period` is distinct from `Commission Period` (ADR-0006).
- The exact quota distribution completion policy (plan decision D) and its approval workflow.
- The migration id format and who approves a target's migration.

## Revision note

Revision 2026-12-18: attainment ownership is stated explicitly, and the legacy/new measurement compatibility matrix is added.

Revision 2026-12-30: the `target_progress_cutover_date` selection is removed by ADR-0009. Legacy measurement compatibility is now: Legacy Commission Target (not migrated) uses Commission Entry aggregation by default; explicit Event aggregation remains available for diagnostics and controlled evaluation.

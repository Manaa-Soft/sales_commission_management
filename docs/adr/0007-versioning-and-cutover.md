# ADR-0007: Versioning and cutover

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent
**Depends on**: ADR-0001

## Context

The app already freezes Commission Plan Versions, v7 attribution snapshots, target plan versions and roll-up policy versions, and it has three cutover dates (snapshot, target progress, sales credit ledger). Reviews have repeatedly found the same class of defect: a historical path reading current configuration, an identity that changes after a database reload, or a rollback that removes the only code able to correct the ledger. Every frozen reference also needs an owner.

## Decision

1. **Historical processing reads frozen configuration only.** Replay, repair, returns, cancellation and reporting reuse the versions recorded on the original evidence. They never rediscover today's applicable plans, positions, alignments or policies.
2. **Every frozen reference has an owner.** `Commission Plan Version`, `Performance Plan Version`, `Sales Credit Rule Version`, an approved `Quota Distribution` version, the effective `Sales Territory Alignment`, and a versioned `Management Override Rule` / roll-up policy. A historical credit or incentive is reproducible without reading today's live settings.
3. **Policy that shapes an event is part of its identity.** A changed roll-up policy, rule version or plan version produces a new event identity. It never rewrites the amount behind an existing key.
4. **Cutovers are explicit, default-off and never backfilled automatically.** Each has a documented prerequisite, a boundary test (inclusive start date), and a fail-closed behavior when enabled without its prerequisite. The three existing cutovers are snapshot, target progress and sales credit ledger.
- Activation prerequisites: the Sales Invoice source must be enabled; the snapshot cutover must be configured; the credit cutover must be on or after the snapshot cutover; a covered transaction must actually produce the expected v7 snapshot.
5. **Cancellation and reversal are independent of the current generation settings.** Persisted ledger facts are corrected whatever the flag or cutover says.
6. **Rollback is a governed operation.** Disabling generation keeps the reversal handler. Rolling the application back while keeping the database removes it, so the rollback procedure must either prohibit rollback while the ledger holds active events, or reconcile cancellations that happen while the old version runs before the ledger is trusted again.
7. **Identity is canonical across storage.** Values are normalized before hashing, and a value that a database round-trip changes (for example `null` to `0.0` on a Float column) keeps the same identity while a genuinely different value does not.
8. **Versions are immutable after use.** A correction is a new version, superseding the old one by reference.

## Rollback procedure (concrete)

1. **Preferred rollback**: disable generation in Commission Settings. The reversal handler stays active, so cancellations keep correcting the ledger.
2. **Code rollback while the ledger holds events is prohibited by default.** When it is unavoidable:
   1. Export the ledger and the list of cancelled source documents with active credit. Record the export hash in the change ticket and keep the export with the release record.
   2. After re-upgrading, run the reconciliation: every cancelled source with net credit must be reversed, and every event must reconcile against regenerated expected events.
   3. Only then re-enable generation.
3. Cancellations that happened while the old version ran are reconciled by the same procedure before the ledger is trusted again.
4. The role that approved the rollout approves the rollback.

## Frozen organization evidence

Organization facts are frozen in the transaction snapshot: the commercial region, the seller seats, and - from the snapshot schema version defined in Phase 4 - the participant-to-position-assignment mapping with its resolver/policy version. Historical processing never re-resolves assignments, alignments or relationships from today's organization. Missing historical evidence stays explicitly unknown rather than inferred.

## Alternatives Considered

### Alternative 1: Live configuration for all processing
- **Pros**: no snapshots, no version tables.
- **Cons**: a plan edit silently restates history.
- **Why not**: history must be reproducible.

### Alternative 2: Implicit cutover (always latest)
- **Pros**: no configuration.
- **Cons**: no controlled activation, and no way to describe what a historical invoice used.
- **Why not**: financial evidence needs an explicit boundary.

### Alternative 3: Automatic backfill after a cutover
- **Pros**: uniform data afterwards.
- **Cons**: missing historical owners, dimensions or positions would be inferred.
- **Why not**: never infer missing historical evidence.

### Alternative 4: Version stored only in a snapshot, not in event identity
- **Pros**: fewer fields.
- **Cons**: a policy change would produce a conflicting payload under one key, as happened with the roll-up factor.
- **Why not**: the identity must change when the policy changes.

## Consequences

### Positive
- Any historical number can be reproduced from its recorded inputs.
- A cutover can be enabled, moved or rolled back with a defined effect.

### Negative
- More stored fields and larger snapshots.
- Configuration mistakes (for example, clearing the snapshot cutover) block submission rather than degrade silently.

### Risks
- Operator error while a cutover is active. Mitigation: fail-closed reads, explicit prerequisites, and installation guidance that says which cutovers must stay configured (clearing the snapshot cutover blocks submission, and `bench migrate` resets a cleared value to the migration date).
- A rollback gap for cancellation. Mitigation: the procedure in clause 6.

## Dependencies

- Every other ADR depends on this one for the frozen-reference and cutover rules.

## Migration implications

- Existing versions and snapshots keep their meaning. No backfill.
- New policy fields are additive and nullable. Readers treat an absent value as the documented legacy path, never as a default business decision.
- Old snapshots stay readable without fabricated values.

## Acceptance criteria

- Replaying identical inputs and policies yields identical event identities and amounts.
- A database reload of an event keeps its identity.
- A cutover boundary is tested at day-before, exact day and day-after.
- Enabled without its prerequisite, a cutover fails closed.
- Disabling a generation flag still allows cancellation reversals.
- The rollback procedure is documented and, where possible, tested.

## Open questions

- The version scope: per plan, per company or global for roll-up and override policies.
- Whether a `Sales Credit Rule Version` becomes its own DocType or stays as fields on the frozen plan version.
- The exact role that authorizes a rollback (the rollout approver is the default).

## Revision note

Revision 2026-12-18: the rollback procedure is concrete, and frozen organization evidence is defined (including the Phase 4 position mapping).

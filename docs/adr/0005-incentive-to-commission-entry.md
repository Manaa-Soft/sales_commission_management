# ADR-0005: Incentive calculation to Commission Entry

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent. Requires Finance and Product approval.
**Depends on**: ADR-0002, ADR-0003, ADR-0004

## Context

The existing commission engine already calculates commission and creates `Commission Entry` records from Commission Plan rules, slabs and contributors. The incentive engine (`incentive_engine.py`) can separately calculate direct commission with accelerators and manager overrides. Two calculators that can both pay the same entitlement would be a double-payment risk, and a second payable ledger would break settlement, payout and GL.

## Decision

1. **Exactly one execution owner per commission entitlement.** Every frozen plan/rule version is configured as either `Legacy Commission Engine` or `Incentive Engine`. The ownership is frozen with the version and is never both. The default for all existing versions is `Legacy Commission Engine`.
2. **One financial ledger.** The incentive adapter ultimately creates the existing `Commission Entry` record. It never creates a second payable ledger, settlement path or payout path.
3. **The new path is off by default.** It is enabled per policy/version, cutover-dated, and piloted on one plan and company after reconciliation and sign-off.
4. **Independence is preserved.** Commission eligibility never depends on target eligibility, and direct commission does not require a Sales Credit Event unless an approved policy explicitly says so. The basis source (frozen commission component basis or sales credit measurement) is an explicit policy field, not an implicit dependency.
5. **Manager override follows roll-up evidence.** It uses the manager's approved eligible subordinate set and frozen `Commission Roll-up` relationship evidence. A `Reporting` relationship alone is insufficient. `management_override_pct` stays separate from `credit_split_pct` and `rollup_credit_factor_pct`.
6. **Share mode is cost-neutral.** It may not increase total commission cost. Additive mode is an explicitly approved additional cost.
7. **Returns, cancellations and recoveries map back** to the original Commission Entry and policy version. Existing submitted entries are never edited to migrate calculation methods.

## Compensation semantics (proposed, needs business approval)

| Question | Proposed rule |
|---|---|
| Who earns an incentive? | The beneficiary frozen on the Commission Entry payload: a Sales Person, a Sales Partner, or a Position for a manager override. Resolved from frozen evidence, never from live assignment. |
| What event makes it earned? | The frozen earning event of the owning version: On Invoice Submit, On Payment or On Delivery. The Commission Entry records earned commission when that event posts. |
| How is it calculated? | `incentive_engine`: direct = credited basis x commission_rate_pct x accelerator factor. Override = basis x management_override_pct (Additive or Share). |
| When does it become payable? | Unchanged Commission Entry lifecycle: collection eligibility, accrual, settlement. The incentive adapter sets earned amounts only. |
| How do adjustments and reversals affect it? | Returns, cancellations and recoveries append linked reversal entries that reference the original entry and the frozen policy version. Signed inverses, never edits. |
| Who owns the entitlement? | Exactly one engine per frozen version, by the mechanism below. |

**Unique entitlement ownership (mechanism).** The frozen Commission Plan Version (or a successor Incentive Plan Version) carries `incentive_execution_owner` with exactly one value: `Legacy Commission Engine` or `Incentive Engine`. Validation rejects a missing or duplicate owner, generation asserts that the owner matches the executing code path, and changing the owner of a version that already produced Commission Entries is rejected. Every existing version defaults to `Legacy Commission Engine`.

### Manager override basis (plan decision B) - explicit blockers

| Question | Status | Options |
|---|---|---|
| Override basis | OPEN - must be approved | Net Sales / Gross Profit / Subordinate Commission |
| Own sales included | OPEN | Yes / No |
| Partner-originated sales included | OPEN (Net Sales basis only) | Yes / No |
| Reduce on returns | OPEN | Yes / No (sales bases only) |
| Reduce on collection failure | OPEN | Yes / No (sales bases only) |
| Mode | OPEN | Additive / Share |

No default is assumed. Until these are approved, manager override generation stays disabled and creates no Commission Entry.

The calculation sequence is fixed independently of the open values:

1. `basis_amount` = the credited basis of the selected basis (frozen).
2. Add the own figure if included (own sales for the sales bases, own commission for Subordinate Commission).
3. Add partner sales if included (Net Sales only).
4. Subtract the returns amount if configured, never below zero.
5. Subtract the uncollected amount if configured, never below zero.
6. `override = max(basis, 0) x management_override_pct / 100`.
7. Additive: the override is payable in full and is an additional cost.
8. Share: `payable = min(override, subordinate_commission)`, and the subordinate commission is reduced by that amount (cost-neutral). The rest stays with subordinates.

### Share mode mechanics

- **When it is applied**: Share is applied before the initial Commission Entry is created. The adapter computes the manager's share and reduces the subordinate allocation in the same calculation payload. Submitted entries are never edited.
- **Accounting invariant**: manager share created = subordinate commission reduction. The share never exceeds the actual reduction, and amounts already paid are never taken back silently. When the outstanding balance is insufficient the share is capped, unless a separately approved recovery policy exists.
- **Already accrued or partially paid subordinates**: the share becomes a linked adjustment entry, never an edit. It references the original entry and is capped at the outstanding (not yet paid) balance.
- **Multiple subordinate beneficiaries**: the reduction is allocated proportionally to each beneficiary's eligible commission for the basis. Each share is rounded at accounting precision, and the residual goes to the largest share, with the beneficiary name as the deterministic tie-break.
- **Required tests**: a clean initial calculation, an already accrued subordinate, a partially paid subordinate, several subordinates in one override, and a rounding residual.

### Entitlement identity contract

Every independently payable entitlement has one identity, persisted with a database-level unique constraint:

| Dimension | Source |
|---|---|
| Source DocType and document | Original commercial transaction |
| Source item-row identity | Invoice line |
| Frozen Plan Version | Governing plan |
| Management Override Rule version | When the override or accelerator policy is versioned independently of the Commission Plan Version |
| Component / stack-group identity | Independently earning component |
| Earning event type | Invoice, payment or delivery |
| Earning event DocType and document | The actual event instance (for example `Payment Entry PE-2026-0001`) |
| Earning event row / allocation identity | The child row or allocation that earned (several partial payments are distinct instances) |
| Organizational beneficiary | Who the performance belongs to (a person or a position) |
| Accounting payee | Who the financial obligation is payable to (an Employee or Supplier resolved from frozen evidence) |
| Entitlement stream | Independently payable compensation stream |

The identity is a deterministic hash stored on the Commission Entry (the existing `event_key` pattern), and the database enforces uniqueness. A retry resolves the existing row after verifying its payload. Two entitlements that differ in any dimension are distinct.

The organizational beneficiary and the accounting payee are separate fields: a Position beneficiary resolves to a payee (see below), and the identity records both.

This is separate from `incentive_execution_owner`: the owner decides *which engine* may create the entitlement, the identity decides *which entitlement* it is.

### Payee resolution from a Position

A Position is an organizational seat, not a payee. Before an override entry is created, the seat resolves to an actual payee from frozen evidence:

- the `position_assignment` frozen on the event, not today's holder;
- the participant type and id (Sales Person or Sales Partner) and its Employee or Supplier mapping at the frozen date;
- a vacancy (no assignment at the event date) produces an Incomplete result, never a payment to the position name;
- several incumbents produce an explicit error unless the frozen policy names exactly one holder.

## Alternatives Considered

### Alternative 1: Replace the existing commission engine with the incentive engine
- **Pros**: one calculator eventually.
- **Cons**: a rewrite of live financial code with settlement, payout and recovery dependencies.
- **Why not**: the plan's primary rule forbids rewriting the commission engine.

### Alternative 2: Run both and write both results
- **Pros**: visible comparison.
- **Cons**: two payable records for one entitlement, or reconciliation by hand.
- **Why not**: it violates the one-owner rule and risks double payment.

### Alternative 3: Keep the incentive engine advisory (reports only)
- **Pros**: zero financial risk.
- **Cons**: no incentive ever pays, so accelerators and overrides stay theoretical.
- **Why not**: the product goal includes paying them, but only under the controlled cutover this ADR defines.

### Alternative 4: Dual-run comparison mode
- **Pros**: measurable variance before cutover.
- **Cons**: must stay read-only.
- **Why not rejected**: allowed only as a read-only comparison that cannot create financial records.

## Consequences

### Positive
- Existing commission behavior is unchanged while the new path is off.
- The financial stack (accrual, settlement, payout, GL, recovery) is reused without duplication.

### Negative
- The adapter must translate incentive results into a complete Commission Entry payload (beneficiary, company, currency, amount, policy version, unique identity).
- Two code paths exist until the legacy path is retired.

### Risks
- Misconfigured ownership. Mitigation: ownership is frozen per version and validated, and a test asserts exactly one owner.
- Accelerators or overrides producing amounts that settlement cannot express. Mitigation: adapter validation of currency, precision and identity before insert.

## Dependencies

- ADR-0003 defines attainment inputs.
- ADR-0006 defines period and close behavior.
- ADR-0007 defines the cutover and rollback policy.

## Migration implications

- No existing Commission Entry is modified.
- New policy DocTypes or version fields are additive and default to the legacy owner.
- A pilot cutover is per plan/company, not global.

## Acceptance criteria

- Exactly one engine owns a given entitlement, proven by a test.
- With the new path off, existing commission scenarios are unchanged.
- New-path tests prove amount, currency, beneficiary, reversals, idempotency, accrual and settlement compatibility, using normal Commission Entry records.
- Dual-run comparisons reconcile within approved monetary precision and create no financial records.

## Open questions

- Plan decision F: which engine owns which stream first, and who approves ownership changes.
- Direct commission basis: the frozen commission component basis or the Sales Credit measurement.
- Whether manager overrides are an additional cost (Additive) or a redistribution (Share) for the first pilot.
- Caps and approval authority for overrides.
- The dual-run acceptance threshold and who signs off.
- Whether a manager override's eligible subordinate set is approved per manager or derived from the frozen organization evidence.

## Revision note

Revision 2026-12-18: the compensation semantics table and the `incentive_execution_owner` mechanism are added.

Revision 2026-12-18 (second): the manager override decisions are recorded as explicit blockers with a fixed calculation sequence, the entitlement identity contract is defined with database uniqueness, and Position-to-payee resolution is specified for vacancy and multiple incumbents.

Revision 2026-12-18 (third): the identity includes the earning-event instance (DocType, document, row/allocation) and separates the organizational beneficiary from the accounting payee. Share mode mechanics are specified (pre-creation, linked adjustment for accrued or partially paid, proportional allocation with deterministic residual, required tests).

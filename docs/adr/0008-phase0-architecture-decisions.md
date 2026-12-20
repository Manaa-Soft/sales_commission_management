# ADR-0008: Phase 0 architecture decisions

**Date**: 2026-12-20
**Status**: accepted (product-owner direction recorded; business values approved only where stated)
**Deciders**: Product owner, with architecture review and the implementation agent
**Depends on**: ADR-0001, ADR-0002, ADR-0003, ADR-0004, ADR-0005, ADR-0006, ADR-0007
**Supersedes**: nothing. It restates and freezes decisions already implied by the earlier ADRs.

## Context

The enterprise SPM direction was reviewed and approved with five architectural decisions
recorded before implementation. Two of them answer rows in the
[approval register](approval-register.md) (rows 5 and 10); the other three fix ownership and
visibility boundaries that were previously ambiguous.

The approved implementation slice is **Phase 0**: diagnostics, organization-assignment
hardening and navigation cleanup. It does not connect new measurement paths, migrate targets,
move DocTypes or change the commission engine.

This ADR records the decisions. It does not invent business values that were not approved:
row 10 remains a deferred business decision, and the other open rows keep their status.

## Decision

### Decision 1 - Measurement integration stays separate (register row 10)

Do not connect `Performance Target` to the legacy target-progress writer yet. The row-10
business decision stays open and deferred.

The future architecture must support these measurement bases:

- Actual Transaction
- Direct Sales Credit
- Team and Management Roll-up
- Partner Credit
- Collected Sales and Gross Profit

The integration rule is **one authoritative measurement path per target**. A target must never
produce duplicate `Commission Target Progress Event` rows or duplicate attainment
calculations. `Performance Target` measures through frozen fact or credit adapters;
`Commission Target` keeps `target_performance` aggregation (progress events when the cutover
applies, Commission Entry aggregation otherwise) until row 10 is approved.

The existing `Performance Achievement` projection is a rebuildable result, not a second
progress ledger.

### Decision 2 - Initial owner types and quota policy (register row 5)

Approved initial owner types:

```json
["Sales Person"]
```

Approved initial quota policy:

```json
{"method": "manual"}
```

Allocation rules:

- An incomplete allocation group remains a **draft**. It is never approved.
- A complete allocation group must total exactly 100% within the configured precision.
- A distribution cannot be approved while it is incomplete.
- A roll-up target is never a quota-distribution child.

Owner types expand to Position, Organization Unit or Territory only after the first owner
implementation passes its acceptance tests.

### Decision 3 - Sales Credit Governance identity

The internal module name stays `Sales Credit Governance`. Only the user-facing workspace and
sidebar labels change, to **Sales Credit Reports & Reconciliation**.

Ownership is explicit:

| Surface | Owns |
|---|---|
| `Sales Credit Event` | Credit data and the attribution ledger |
| Credit generation and reversal | The sales credit service (`sales_credit.py`, `credit_ledger.py`) |
| Sales Credit Governance workspace | Reports, audit evidence and reconciliation only |

No DocType is relocated or migrated for this decision.

### Decision 4 - Main workspace visibility

The `Sales Commission Management` workspace is role-restricted, not public. Initially allowed:

- System Manager
- Commission Manager
- Accounts Manager
- Sales Manager

`Sales Performance Manager` receives access through the Sales Performance workspace, not
automatically through the whole Commission Management workspace.

Role Profiles bundle practical job responsibilities, but a Role Profile never replaces
individual DocType permissions or report authorization.

### Decision 5 - Target model ownership

The transition is explicit and traceable:

```text
Performance Target          authoritative authoring model for new independent targets
        |
        | explicit adapter, one-way, traceable reference
        v
Commission Target           legacy model, retained for historical and current
                            commission-engine compatibility
        |
        v
Legacy Commission Target    authoritative measurement path for legacy targets
Progress Event              until register row 10 is approved
```

- `Performance Target` owns new independent performance targets.
- `Commission Target` remains the legacy commission-engine model.
- Adapting a legacy record into `Performance Target` keeps its legacy source identity
  (`legacy_source_type`, `legacy_source_id`). Definitions are never duplicated automatically.

## Phase 0 scope

Phase 0 is approved as three work packages.

| Work package | Deliverables | Acceptance criteria |
|---|---|---|
| 0A. Diagnostics | Target Map, Assignment Coverage, Target Reconciliation | Conflicting and missing mappings are visible, never silently resolved |
| 0B. Organization hardening | Assignment validation, effective-date checks, list views, permission tests | One unambiguous assignment resolution for each applicable date |
| 0C. Navigation cleanup | Sidebar reduction, grouped workspace shortcuts, onboarding, role-based visibility | Ordinary users see only the workflows relevant to their responsibilities |

The diagnostics are read-only. They report missing, expired, overlapping or conflicting
evidence; they never correct organizational records.

### Target Map

Shows `Sales Person -> Position Assignment -> Sales Position -> Organization Unit -> Territory
Alignment` and exposes missing assignments, expired assignments, overlapping assignments and
conflicting organizational evidence.

### Assignment Coverage

Shows which salespeople have valid assignments for a selected period, including unassigned
participants and overlapping effective periods. It does not fix them.

### Target Reconciliation

Compares legacy and new target definitions, owners, periods, scope, values and measurement
paths. It explicitly identifies legacy-only targets, performance-only targets, matched targets,
conflicting definitions, duplicate-measurement risks and targets without a clearly identifiable
authoritative measurement path.

## Prohibited in Phase 0

1. Replacing or migrating ERPNext `Sales Person`.
2. Rewriting the commission engine.
3. Moving `Sales Credit Event` between modules.
4. Connecting `Performance Achievement` to payroll or `Commission Entry`.
5. Automatically migrating old `Commission Target` rows.
6. Expanding target ownership to Position, Unit or Territory.
7. Silently fixing assignment conflicts through fallback logic.

Each of these needs its own decision and evidence.

## Implementation sequence

1. Record the architectural decisions (this ADR and the approval register).
2. Build the diagnostics.
3. Harden organization assignments.
4. Clean up navigation.
5. Run migration and regression gates.

## Alternatives Considered

### Alternative 1: Connect Performance Target measurement now

- **Pros**: one target model sooner.
- **Cons**: resolves an unapproved business decision in code and risks double measurement.
- **Why not**: row 10 stays with its accountable owner.

### Alternative 2: Enable every owner type at once

- **Pros**: no staged rollout.
- **Cons**: Position, Unit and Territory ownership have different evidence and permission
  requirements; a defect in one would contaminate the first owner implementation.
- **Why not**: the first owner type must pass its acceptance tests before expansion.

### Alternative 3: Rename and relocate the Sales Credit Governance module

- **Pros**: matches the user-facing label.
- **Cons**: module and DocType renames are migrations with no business value yet.
- **Why not**: labels are a presentation concern; ownership is already documented.

### Alternative 4: Leave the main workspace public

- **Pros**: no configuration.
- **Cons**: exposes financial workflows to users who have no responsibility for them.
- **Why not**: role restriction is the approved default.

### Alternative 5: Copy legacy targets into Performance Target

- **Pros**: one authoring model.
- **Cons**: loses legacy identity and creates two definitions of one target.
- **Why not**: the adapter is one-way and traceable; automatic duplication is prohibited.

## Consequences

### Positive

- Each target has exactly one authoritative measurement path.
- The first owner type is small enough to prove before expansion.
- Governance has a documented reporting-only identity.
- Ordinary users see fewer, more relevant workflows.
- Legacy and new target definitions can be compared without being merged.

### Negative

- Two target models coexist during the transition.
- Row 10 remains blocked, so Performance Target measurement is limited to adapters.
- More report and permission surfaces to maintain.

### Risks

- Duplicate measurement if both legacy and new progress events are generated for one target.
  Mitigation: the Target Reconciliation report and the one-path rule.
- Overlapping assignments silently resolving to an arbitrary holder. Mitigation: the doctype
  rejects overlaps and the diagnostics report the remaining conflicts.
- Navigation cleanup hiding a report a user genuinely needs. Mitigation: the workspace keeps
  the full report catalogue; the sidebar keeps only the common workflows.

## Migration implications

- No data migration in Phase 0.
- No DocType relocation or rename.
- Diagnostics are Script Reports; they require `bench migrate` only to sync report records.
- The workspace role restriction and label change require `bench migrate`.

## Acceptance criteria

- Row 5 of the approval register has an approved value and row 10 records the restated deferral.
- The Target Reconciliation report names both measurement paths and flags duplicates.
- An incomplete quota distribution cannot be approved.
- The main workspace is visible only to the four approved roles.
- The Sales Credit Governance workspace and sidebar display "Sales Credit Reports & Reconciliation"
  while the module name stays unchanged.
- No Phase 0 change touches the commission engine, payroll, `Commission Entry` or
  `Sales Credit Event` module placement.

## Open questions

- Row 10: when is the single target-progress writer extended to `Performance Target`, and who
  approves it?
- Which Position, Unit and Territory owner types follow, and in what order, after the first
  owner implementation passes?
- Whether the final commercial-region identity is Territory plus alignment (row 4).
- Whether a separate Performance Period exists (row 6).
- The exact approval workflow for a complete quota distribution.

## Revision note

Initial version, 2026-12-20: records the five Phase 0 decisions approved by the product owner.

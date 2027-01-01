# Architecture Decision Records

Phase 1 of the enterprise SPM implementation plan. Each ADR states a decision, its context, the alternatives, the consequences, dependencies, migration implications, acceptance criteria and explicitly unresolved questions.

| ADR | Title | Status | Date |
|-----|-------|--------|------|
| [0001](0001-modular-monolith.md) | Modular monolith inside one Frappe app | proposed | 2026-12-18 |
| [0002](0002-domain-boundaries.md) | Domain boundaries and ownership | proposed | 2026-12-18 |
| [0003](0003-performance-target-model.md) | Performance target model | proposed | 2026-12-18 |
| [0004](0004-sales-credit-policy.md) | Sales credit policy | proposed | 2026-12-18 |
| [0005](0005-incentive-to-commission-entry.md) | Incentive calculation to Commission Entry | proposed | 2026-12-18 |
| [0006](0006-period-and-close-governance.md) | Period and close governance | proposed | 2026-12-18 |
| [0007](0007-versioning-and-cutover.md) | Versioning and cutover | proposed | 2026-12-18 |
| [0008](0008-phase0-architecture-decisions.md) | Phase 0 architecture decisions | accepted | 2026-12-20 |
| [0009](0009-remove-cutover-date-settings.md) | Remove cutover-date settings from Commission Settings | accepted | 2026-12-30 |
| [0010](0010-credit-basis-eventization.md) | Credit-basis measurement eventization | proposed (technical direction 2027-01-01; formal approval pending) | 2026-12-30 |
| [0011](0011-collected-return-refund-policy.md) | Collected-return and refund reversal policy | proposed (technical direction 2027-01-01; formal approval pending) | 2026-12-31 |
| [0012](0012-stacked-credit-allocation-policy.md) | Stacked-credit allocation policy | proposed (technical direction 2027-01-01; formal approval pending) | 2026-12-31 |

Status lifecycle: proposed, accepted, deprecated, or superseded by a later ADR. An ADR is accepted only after the listed deciders approve it. The open questions in each ADR are business decisions that code must not invent.

The [approval register](approval-register.md) tracks each open business decision, its required approver, what it blocks and its approved value.

Baseline reference: [Enterprise SPM Baseline (Phase 0)](../enterprise-spm-baseline.md).

# ADR-0012: Stacked-credit allocation policy

**Date:** 2026-12-31
**Status:** Proposed — technical direction selected 2027-01-01; pending formal approval by named Product and Finance approvers
**Depends on:** ADR-0003, ADR-0009, ADR-0010

## Context

The Sales Credit Event builder (`credit_ledger.build_credit_events_for_invoice`) creates one
primary credit event per attribution component of an invoice row. Each component receives the
full row measurement (`credited_amount`, `credited_quantity`). Direct Sales Credit measurement
then sums all primary credit events.

This means a single invoice row with multiple attribution components (for example, BASE and
SPECIALIST) can contribute more than its commercial value to the total credit-based
Performance measurement:

| Component | Invoice row value | Primary credit |
|-----------|-------------------|----------------|
| BASE | 1,000 | 1,000 |
| SPECIALIST | 1,000 | 1,000 |
| **Total** | **1,000** | **2,000** |

The event identity correctly distinguishes the two streams (distinct `credit_stream_key`),
but the Direct Sales Credit measurement does not deduplicate the source row across streams.

Commission attribution and sales credit are separate concepts. The solution is not to merge
commission shares, but to define an explicit credit allocation policy that is independent of
the commission stack and ensures company sales are counted once.

## Decisions required

The following decisions must be made by Product and Finance before implementation. This ADR
presents options and consequences; it does not select a policy.

### 1. BASE versus SPECIALIST precedence and eligibility

**Question:** When multiple attribution components apply to one invoice row, which components
are eligible to generate Sales Credit, and in what precedence order?

| Option | Description | Consequence |
|--------|-------------|-------------|
| A. All eligible components | Every component with a valid contributor generates a primary credit stream. | Total credit can exceed source-row value unless an allocation policy caps it. |
| B. Primary component only | Only the BASE (or first) component generates primary credit; specialists generate overlay credits. | Total credit equals source-row value, but specialist contributions are not independently measured. |
| C. Configurable eligibility | Plan-level setting determines which component types generate primary vs. overlay credit. | Most flexible; requires plan-version configuration and validation. |

### 2. Split-credit percentages and allocation method

**Question:** How is the source-row credit amount divided among eligible components?

| Option | Description | Consequence |
|--------|-------------|-------------|
| A. Full value per component | Each component receives 100% of the row value (current behavior). | Inflates total credit; requires downstream deduplication. |
| B. Proportional split | Row value is divided by the number of eligible components (e.g., 50/50). | Total credit equals row value; may not reflect business intent. |
| C. Explicit allocation percentages | Each component declares an allocation percentage; must sum to 100%. | Most precise; requires plan configuration and validation. |
| D. Primary + overlay | BASE receives 100%; specialists receive 0% primary but their own overlay stream. | Preserves both total and individual measurement. |

### 3. Rounding and residual allocation

**Question:** When allocation percentages do not divide evenly, how is the residual handled?

| Option | Description | Consequence |
|--------|-------------|-------------|
| A. Largest remainder | Residual assigned to the component with the largest fractional share. | Deterministic; standard approach. |
| B. Truncate | Residual is discarded (amounts rounded down). | Total may be less than source value. |
| C. Configurable | Plan-level setting (largest remainder, truncate, or round-up). | Flexible but adds complexity. |

### 4. Partner overlays and roll-up behavior

**Question:** How do partner (external) credit overlays interact with primary credit?

| Option | Description | Consequence |
|--------|-------------|-------------|
| A. Additive | Partner overlay credit is added to primary credit (total can exceed 100%). | Simple; may inflate. |
| B. Exclusive | Partner overlay replaces primary credit for that row. | Total equals row value; may lose primary attribution. |
| C. Separate stream | Partner credit is a separate stream with its own target; not summed into company sales. | Cleanest separation; requires separate target configuration. |

### 5. Return and reversal treatment

**Question:** When an invoice is returned, how does the reversal apply to stacked credits?

| Option | Description | Consequence |
|--------|-------------|-------------|
| A. Proportional | Each component's reversal is proportional to its original allocation. | Consistent with allocation policy. |
| B. Full reversal per component | Each component's primary credit is fully reversed. | Simple; may over-reverse if allocation was proportional. |
| C. Follow original allocation | Reversal follows the same allocation percentages as the original credit. | Most auditable; requires storing allocation in the event. |

### 6. Audit evidence and historical correction rules

**Question:** What evidence must be preserved for financial audit?

| Required evidence | Current state |
|---|---|
| Source Sales Credit Event identity | Stored in `attribution_reference`. |
| Allocation percentage applied | Not currently stored. |
| Residual handling method | Not currently stored. |
| Calculation snapshot | Stored in `calculation_snapshot` (JSON). |
| Reversal linkage | Stored in `reverses_event`. |

**Required addition:** Store the allocation percentage and method in each Sales Credit Event so reversals and audits can reconstruct the original allocation.

### 7. Which attribution streams may be enabled after approval

**Question:** Which (metric, basis) combinations may use stacked-credit measurement?

| Combination | Current status |
|---|---|
| (Net Sales, Direct Sales Credit) | Implemented |
| (Net Sales, Team Roll-up) | Implemented |
| (Net Sales, Management Roll-up) | Implemented |
| (Net Sales, Partner Credit) | Implemented |
| (Quantity, Direct Sales Credit) | Implemented |

All credit-basis combinations use the same allocation logic. Enabling stacked-credit affects all of them.

## Consequences

- **No code changes** until this ADR is accepted and the allocation policy is approved.
- The current interim behavior (full value per component) remains in effect.
- The supported-measurement registry already lists these combinations as implemented; they will remain usable with the interim behavior.
- Once approved, a new allocation policy will be implemented in `credit_ledger.build_credit_events_for_invoice` and `performance_engine.measure_credit_basis`, with regression tests for every scenario in the matrix above.

## Acceptance criteria

- [ ] ADR-0012 status changed to `accepted` by Product and Finance.
- [ ] Allocation policy decisions recorded (options selected above).
- [ ] Implementation plan created for the approved policy.
- [ ] Regression tests for stacked attribution, returns, and audit evidence.
- [ ] Cross-version CI passes.

## Technical direction selected (2027-01-01 — Conservative package; NOT formal approval)

| # | Decision area | Selected option | Effect |
|---|---|---|---|
| 1 | BASE vs SPECIALIST eligibility | **B — Primary component only** | BASE generates primary credit; specialists generate overlay credits |
| 2 | Split-credit method | **D — Primary + overlay** | BASE receives 100%; specialists receive 0% primary, independent overlay stream |
| 3 | Rounding / residual | **A — Largest remainder** | Deterministic; splits sum exactly to source value |
| 4 | Partner overlays | **C — Separate stream** | Partner credit measured against its own target, never summed into company sales |
| 5 | Return / reversal treatment | **C — Follow original allocation** | Reversal mirrors the recorded original allocation |
| 6 | Audit evidence | **Yes — required** | Store allocation percentage and method in each Sales Credit Event |
| 7 | Stream enablement | **After implementation + CI** | No production enablement before implementation and cross-version validation |

**Historical correction:** forward-only; no automatic re-measurement of historical documents (consistent with ADR-0009).

**Governance safeguard:** The selected options above are technical input only, **not** formal business approval from authorized Product and Finance approvers. Status remains `proposed` until named authorized approvers record their approval in `approval-register.md`. ChatGPT recommendations must never be recorded as business approval.

## Important boundary

**Even after formal acceptance, this ADR does not itself enable stacked-credit production processing.** Implementation requires a dedicated work package (`credit_ledger.build_credit_events_for_invoice`, `performance_engine.measure_credit_basis`, audit fields, regression tests for stacked attribution/returns) with its own acceptance gate and green v15/v16 CI. Production activation stays disabled until that gate passes. The current interim behavior (full value per component) remains until that work package is completed and accepted.
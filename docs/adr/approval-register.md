# ADR Approval Register

Every decision below is **open** until its accountable owner records an approved value, a rationale, example scenarios, an effective date and the ADR revision that contains it. The implementation agent does not decide these.

The **accountable owner** is the person responsible for obtaining the decision. The **approver** is the person or role authorized to grant it. They can be different people.

| # | Decision | ADR | Accountable owner | Approver | Target decision date | Status | Blocks | Approved value | Effective date | ADR revision |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Manager roll-up factor (100% of subordinate sales vs a configured factor) | 0004 | - | Sales leadership | - | Open | Manager roll-up credit, position-based compensation | - | - | - |
| 2 | Manager override basis and mode (basis, own sales, partner sales, reductions, Additive or Share) | 0005 | - | Finance and Sales leadership | - | Open | Any override Commission Entry | - | - | - |
| 3 | Partner policy (`SHARED_PRIMARY` or `ADDITIVE_OVERLAY`, overlay materialization) | 0004 | - | Commercial and Finance | - | Open | Partner credit, partner targets | - | - | - |
| 4 | Commercial region identity (Territory plus alignment, or a custom dimension) | 0004 | - | Sales organization | - | Open | Frozen region semantics | - | - | - |
| 5 | Initial target owner types and quota distribution policy | 0003 | Sales leadership | Sales leadership | 2026-12-20 | Approved | Performance Target rollout | Owner types: `["Sales Person"]`. Quota policy: `{"method": "manual"}`. Incomplete allocation groups stay drafts; a complete group must total exactly 100% within precision; roll-up targets are never distribution children | 2026-12-20 | 0008 |
| 6 | Separate Performance Period | 0006 | - | Performance and Finance | - | Open | Period model | - | - | - |
| 7 | Commission execution ownership and pilot approval | 0005 | - | Product and Finance | - | Open | Incentive engine activation | - | - | - |
| 8 | Close sign-off and evidence retention | 0006 | - | Finance / audit governance | - | Open | Period close automation | - | - | - |
| 9 | Policy version scope and rollback authorization | 0007 | - | Architecture and accountable operations | - | Open | Version models, rollback procedure | - | - | - |
| 10 | Stage 6 measurement integration (normalized facts into the single target-progress writer) | 0003, 0005 | Product owner | Product and Finance | - | Deferred by owner decision | Any further target measurement wiring | Integration deferred. Stage 6 accepted as adapter boundary plus single-ledger decision. Phase 0 does not connect `Performance Target` to the legacy progress writer; one authoritative measurement path per target remains the rule | 2026-12-19 | 0008 |
| 11 | Credit-basis eventization architecture and independent source policy | 0010 | Product owner | Product and Finance | 2027-01-01 | Approved | Credit-basis architecture sign-off (production activation still gated on 0012 implementation) | New Performance Target Progress Event ledger only; independent approved credit source policy (no Commission Plan dependency) | 2027-01-01 | 0010 |
| 12 | Collected-return / refund reversal policy | 0011 | Finance | Finance | 2027-01-01 | Approved (implementation pending) | WP-E collection-event reversal implementation | 8 rules as drafted (proportional partial reversal, cumulative caps, fail-closed cancellation, currency/rounding, idempotency, forward-only, separate ledger); collection reversals do NOT update Commission Entry | 2027-01-01 | 0011 |
| 13 | Stacked-credit allocation policy (Conservative package) | 0012 | Product owner | Product and Finance | 2027-01-01 | Approved (implementation pending) | Stacked-credit implementation and production enablement | #1B BASE primary only, #2D BASE 100% + specialist overlay, #3A largest remainder, #4C partner separate stream, #5C follow original allocation, #6 store allocation % and method, #7 enable after implementation + CI; forward-only | 2027-01-01 | 0012 |

Each deferred decision must record an owner, a deadline and an explicit statement of what it blocks before Phase 2 can depend on it. Some decisions block only one capability. Manager override generation, for example, can stay disabled while independently approved functionality proceeds. A decision gate is not a global feature switch.

## Recording an approval

Fill the row and add a short entry below:

```
### <decision number> - <approved value>
- Accountable owner:
- Approver:
- Date:
- Rationale:
- Example scenarios:
- ADR revision containing it:
- Effective date:
```

Until then the decision stays visibly open.

### 5 - Sales Person owner types with manual quota distribution
- Accountable owner: Sales leadership
- Approver: Sales leadership (product-owner direction)
- Date: 2026-12-20
- Rationale: the first owner type must be small enough to prove before Position, Unit or Territory ownership expands. Manual distribution keeps an approver in control of every allocation.
- Example scenarios: a Sales Person target is distributed to two child targets as 60% / 40%; a third child row is left unallocated, so the group stays a draft and cannot be approved; a roll-up target is rejected as a distribution child.
- ADR revision containing it: 0008
- Effective date: 2026-12-20

### 10 - Measurement integration remains deferred (restated)
- Accountable owner: Product owner
- Approver: Product and Finance
- Date: 2026-12-20 (restatement of the 2026-12-19 deferral)
- Rationale: connecting `Performance Target` to the legacy progress writer would resolve an unapproved business decision in code and risks duplicate measurement.
- Example scenarios: a legacy Commission Target and an adapted Performance Target covering the same owner, metric and period must not both generate progress events; Target Reconciliation flags the pair instead of choosing a path.
- ADR revision containing it: 0008
- Effective date: 2026-12-19

### 11 - Credit-basis eventization with independent source policy
- Accountable owner: Product owner
- Approver: Product and Finance
- Date: 2027-01-01
- Rationale: new Performance ledger avoids duplicate measurement with the legacy writer; credit attribution should not depend on Commission Plan participation.
- Example scenarios: a Sales Credit Event produces deterministic, idempotent Performance Target Progress Events; a return appends a linked Reversal; a failed event write fails the measurement run; an unsupported (metric, basis) combination is rejected at approval.
- ADR revision containing it: 0010
- Effective date: 2027-01-01

### 12 - Collected-return reversal policy (no Commission Entry update)
- Accountable owner: Finance
- Approver: Finance
- Date: 2027-01-01
- Rationale: proportional reversal with cumulative caps and fail-closed rules mirrors existing Sales Credit reversal semantics; keeping Commission Entry unchanged preserves the boundary between KPI measurement and commission payable.
- Example scenarios: a 20% return against a fully collected invoice reverses 20% of each original collection allocation; the sum of reversals cannot exceed the original; cancellation is blocked after reversals exist.
- ADR revision containing it: 0011
- Effective date: 2027-01-01

### 13 - Stacked-credit allocation (Conservative package)
- Accountable owner: Product owner
- Approver: Product and Finance
- Date: 2027-01-01
- Rationale: guarantees company sales are counted once while keeping specialist and partner contributions visible as separate overlays/streams; requires audit evidence of allocation and forward-only application.
- Example scenarios: a 1,000 invoice row with BASE and SPECIALIST components produces 1,000 primary BASE credit and a separate specialist overlay; largest-remainder rounding ensures splits sum exactly to source value; a return reverses following the recorded original allocation.
- ADR revision containing it: 0012
- Effective date: 2027-01-01 (policy approval; production enablement pending implementation and cross-version CI)

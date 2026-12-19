# ADR Approval Register

Every decision below is **open** until its accountable owner records an approved value, a rationale, example scenarios, an effective date and the ADR revision that contains it. The implementation agent does not decide these.

The **accountable owner** is the person responsible for obtaining the decision. The **approver** is the person or role authorized to grant it. They can be different people.

| # | Decision | ADR | Accountable owner | Approver | Target decision date | Status | Blocks | Approved value | Effective date | ADR revision |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Manager roll-up factor (100% of subordinate sales vs a configured factor) | 0004 | - | Sales leadership | - | Open | Manager roll-up credit, position-based compensation | - | - | - |
| 2 | Manager override basis and mode (basis, own sales, partner sales, reductions, Additive or Share) | 0005 | - | Finance and Sales leadership | - | Open | Any override Commission Entry | - | - | - |
| 3 | Partner policy (`SHARED_PRIMARY` or `ADDITIVE_OVERLAY`, overlay materialization) | 0004 | - | Commercial and Finance | - | Open | Partner credit, partner targets | - | - | - |
| 4 | Commercial region identity (Territory plus alignment, or a custom dimension) | 0004 | - | Sales organization | - | Open | Frozen region semantics | - | - | - |
| 5 | Initial target owner types and quota distribution policy | 0003 | - | Sales leadership | - | Open | Performance Target rollout | - | - | - |
| 6 | Separate Performance Period | 0006 | - | Performance and Finance | - | Open | Period model | - | - | - |
| 7 | Commission execution ownership and pilot approval | 0005 | - | Product and Finance | - | Open | Incentive engine activation | - | - | - |
| 8 | Close sign-off and evidence retention | 0006 | - | Finance / audit governance | - | Open | Period close automation | - | - | - |
| 9 | Policy version scope and rollback authorization | 0007 | - | Architecture and accountable operations | - | Open | Version models, rollback procedure | - | - | - |
| 10 | Stage 6 measurement integration (normalized facts into the single target-progress writer) | 0003, 0005 | Product owner | Product and Finance | - | Deferred by owner decision | Any further target measurement wiring | Integration deferred. Stage 6 accepted as adapter boundary plus single-ledger decision | 2026-12-19 | - |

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

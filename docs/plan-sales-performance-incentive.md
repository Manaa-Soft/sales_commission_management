# Sales Performance & Incentive Architecture Plan

Status: proposed (2026-12-16). Branch: `docs/spm-incentive-architecture-plan`.
Scope: evolve `sales_commission_management` from a commission-with-targets app into a
multi-dimensional sales performance and incentive platform, without rewriting the
commission engine.

## 1. Current foundation

Already in the codebase and reused by this plan:

- **Frozen Plan Versions** (`Commission Plan Version`): immutable, hashed, effective-dated
  configuration. Every engine reads them instead of today's live plan.
- **Item-level attribution (v7)**: per invoice row, per stack group, with contributor
  identity, allocation and partner info frozen in `Commission Attribution Snapshot`.
- **Commission Entry**: the financial ledger (earned, accrued, eligible, payable,
  outstanding), with reversals as compensating entries.
- **Target Progress Event**: append-only KPI evidence with a deterministic event key.
- **Commission Settlement / Payout Event / collection allocation**: the payment lifecycle.
- **Commission Period**: period governance (close, audited reopen).
- Sales Person is already a nested set; Territory is already a tree; the invoice Sales Team
  child table already carries transaction-level splits.

## 2. Design principle

A sale is a fact. Sales credit is an attribution. Target achievement is a measurement.
Commission is a financial obligation. They are four different things and stay four
different records:

```
ERPNext source documents (Sales Invoice, Payment Entry)
  -> transaction classification (frozen dimensions + organization snapshot)
  -> sales credit engine (attribution)
  -> performance engine (targets, measurement, quota distribution)
  -> incentive engine (commission, overrides, accelerators)
  -> financial commission subledger (Commission Entry, settlement, payout)
```

Commission eligibility and target eligibility are **independent decisions**. They may read
the same invoice and the same frozen plan version, but neither depends on the other
producing a record. An item can qualify for a target without earning commission, and earn
commission without qualifying for a particular target.

## 3. Organization and coverage

Four distinct concepts - never collapsed into Sales Person / Sales Partner:

| Concept | Example | Implementation |
|---|---|---|
| Participant | Salesperson A | existing `Sales Person` / `Sales Partner` |
| Position | Western Region Sales Manager | new `Sales Position` |
| Team | Western Sales Team | new organizational `Sales Team` (not the invoice child table) |
| Territory | Western Region | existing `Territory` tree |

New doctypes:

- `Sales Position` - organizational seat.
- `Sales Position Assignment` - participant assigned to a seat, effective-dated.
- `Sales Team` + `Sales Team Membership` - persistent organizational group.
- `Sales Position Relationship` - relationship type: `Reporting`, `Quota Roll-up`,
  `Commission Roll-up`. HR reporting never implies commission eligibility.
- `Sales Territory Alignment` - position/team aligned to region, product family, item
  group, customer group, channel - effective-dated.

A salesperson moving regions in July must not reassign January sales.

**Region source decision:** the customer `Territory` and the commercial region in which an
item is sold are not necessarily the same. The resolved region is frozen on each
transaction line.

## 4. Three-way distinction (architecture invariant)

| Concept | Question | Example | Stored on |
|---|---|---|---|
| Quota owner | Who is accountable for the target? | Western Region Manager | `Performance Target.owner_type/owner` |
| Credit recipient | Who receives credit for this sale? | Salesperson A, 60% | `Sales Credit Event.recipient` |
| Transaction dimension | What does the sale belong to? | Western Region, Tomato F1 | frozen fields on the transaction/credit |

Invariants:

1. An owner is not necessarily a credit recipient.
2. A dimension is never a recipient (region is measured, not paid).
3. One recipient can be measured by several owners' targets.
4. One source row may appear in many objectives, but company actual sales counts it once.

## 5. Sales Credit Event contract

Immutable evidence record:

```
Source:      source_doctype, source_document, source_row
Policy:      credit_rule, credit_rule_version (frozen), credit_type, credit_pool
Recipient:   recipient_type (Participant|Position|Team), recipient_id,
             position, position_assignment
Dimensions:  company, region, item_code, item_group, customer
Measurement: metric, credit_split_pct, credited_quantity, credited_amount,
             currency, uom
Audit:       event_key, event_type, reverses_event, derived_from_credit_event,
             calculation_snapshot
```

Identity hash input:

```
{ source_doctype, source_document, source_row,
  credit_rule_version, recipient_assignment,
  credit_pool, credit_type, metric,
  credit_stream_key, event_type }
```

- `credit_stream_key` distinguishes genuinely different credit streams; it is never the
  old Commission Component ID.
- `position_assignment` (not just position) is stored: history must know who held the seat.
- `credit_rule_version` is frozen: a changed rule never rewrites history.
- `derived_from_credit_event` makes roll-ups traceable and blocks roll-up of roll-up unless
  the rule explicitly allows it.

Credit types: `Direct`, `Split`, `Team Roll-up`, `Management Roll-up`, `Partner Overlay`.
Credit pools: `PRIMARY_SELLER` (exclusive, must total 100%), `TEAM_ROLLUP`,
`PARTNER_OVERLAY` (independent, no shared 100%).

## 6. Materialization policy

Do not create a credit event for every dimension. Materialize only when there is a
genuine attribution or compensation reason:

| Need | Materialize? | Why |
|---|---|---|
| Direct / split seller credit | Yes | Attribution, settlement and target measurement |
| Partner overlay | Only if a partner target or compensation exists | Otherwise a report dimension |
| Team / manager roll-up | Only if a manager commission needs an auditable rolled basis | Team targets can aggregate primary credits |
| Region / territory | No | Measure qualifying facts by frozen dimension |
| Collected sales | No | Measure from payment allocations |

Reporting must never add roll-up credits to company actual sales.

## 7. Performance targets

`Performance Target` becomes first-class (eventually outside the Commission Plan child
table):

| Field | Example |
|---|---|
| Owner type / owner | Position / Western Region Manager |
| Metric | Quantity, Net Sales, Gross Profit, Collected Net Sales |
| Period | Q1 2027 |
| Value / UOM / currency | 10,000 / Package / YER |
| Scope | region, product family, item group, item code |
| Measurement basis | see below |
| Credit policy version | frozen reference |

Measurement bases: `Actual Transaction`, `Direct Sales Credit`, `Team Roll-up`,
`Management Roll-up`, `Partner Credit`, `Collected Sales`, `Gross Profit`. The basis decides
whether a manager target measures regional sales or the eligible credit of direct reports.

Owner and scope are separate: a manager can own a target scoped to tomato seeds in their
region.

## 8. Quota distribution

`Quota Distribution` stores parent, child, distribution %, resulting value, method
(manual / even / historical / weighted), approver, approved on, version, effective period.

- 100% validation applies only to complete-allocation groups with compatible metric, UOM,
  period and scope.
- A roll-up target is not a distributed child and never adds into the parent.

## 9. Manager overrides

`Management Override Rule`: eligible positions, basis (`Net Sales`, `Gross Profit`,
`Subordinate Commission`), include own sales, include partner sales, reduce on returns or
collection failures, additive vs share. `management_override_pct` is never a sales-credit
allocation.

## 10. Percentage semantics

Six distinct percentages, six distinct fields: `quota_distribution_pct`,
`credit_split_pct`, `target_credit_factor_pct`, `commission_rate_pct`,
`management_override_pct`, `attainment_pct`. Never reuse one field for another.

## 11. Roadmap

| Stage | Deliverable | Scope |
|---|---|---|
| 1 | Independent target resolution | Existing doctypes only (see §12) |
| 2 | Organization model | Position, Assignment, Team, Relationships |
| 3 | Effective-dated transaction dimensions | Frozen region, item and attribution |
| 4 | Sales Credit Engine | Direct, split, partner, controlled manager roll-up |
| 5 | Independent Performance Engine | Targets, measurements, quota distribution |
| 6 | Commission integration | Direct commission, manager override, accelerators |
| 7 | Enterprise governance | Reconciliation, reversal, period close, replay, performance |

No stage introduces all the doctypes at once. Contracts and event identities come first.

## 12. Stage 1 (approved): independent target resolution

New service `target_resolution.py` so `target_progress.py` (2,355 lines) does not grow:

- `resolve_applicable_plan_versions(doc)` - header-scope applicability from the effective
  frozen Plan Version (reuses `item_attribution._discover_frozen_candidates`), never from
  commission components.
- `load_frozen_targets(plan, version_name)` - target rows from the Plan Version config.
- `qualify_targets_for_item(plan, targets, item)` - `Target Scope (KPI)` needs scope only;
  `Matched Commission Component` needs a qualifying rule from the same plan.
- `kpi_beneficiary_fallback(doc, plan)` - beneficiary eligibility without a component:
  frozen plan contributors, nobody, or invoice sales team, per the frozen contributor
  source.

`_iter_invoice_target_events` uses these; `_resolve_active_plans_for_doc` stops deriving
plans from components.

Acceptance tests:

| Scenario | Expected |
|---|---|
| Plan A KPI target, no rule; Plan B matched | A target event; B target event and commission |
| Plan A Matched, no rule | No A event |
| KPI target on a plan with no component | Credit via invoice sales team |
| Plan Contributors KPI | Credits frozen contributors |
| Two components of one plan, one item | One event per target |
| Replay | Same event key, no duplicate |
| Live target changed | Historical run uses the frozen row |
| Expired / disabled plan | No event |

Stage 1 is also a prerequisite for the credit engine: it establishes the frozen-plan,
basis-aware target resolution that later stages feed from credit events.

## 13. Open decisions (business, before Stage 2)

1. Is partner overlay additional to the seller pool or shared with it?
2. Does the manager roll-up equal full team sales or a percentage?
3. Is management override applied to team Net Sales or to subordinate commissions?
4. Is the region a Territory, a custom dimension, or both?
5. Which distribution groups must sum to 100%?
6. Which target owner types are enabled first?

## 14. Non-goals and risks

- Not a rewrite: `Commission Entry`, settlement and payout stay the financial ledger.
- No credit event per dimension; double counting is an architecture invariant, not a report
  fix.
- Frozen configuration is mandatory: historical processing never reads live plan config.
- The target-progress cutover stays disabled until Stage 1 and reconciliation controls are
  complete.
- Cross-version validation (Frappe v15/v16) remains a release gate.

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
| Team | Western Sales Team | new `Sales Organization Unit` (never named `Sales Team` - ERPNext already uses that name for the transaction child table) |
| Territory | Western Region | existing `Territory` tree |

New doctypes:

- `Sales Position` - organizational seat.
- `Sales Position Assignment` - participant assigned to a seat, effective-dated.
- `Sales Organization Unit` + `Sales Organization Unit Membership` - persistent
  organizational group, independent of invoice attribution.
- `Sales Position Relationship` - relationship type: `Reporting`, `Quota Roll-up`,
  `Commission Roll-up`. HR reporting never implies commission eligibility.
- `Sales Territory Alignment` - position/unit aligned to region, product family, item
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

**Attribution granularity is explicit**: `attribution_granularity = Invoice | Item`.
Invoice-level Sales Team fallback applies the invoice-wide percentage to every qualifying
item and must be recorded as invoice-level evidence - never reported as proof that a
particular salesperson sold a particular item. Item-level attribution belongs to the
credit engine (Stage 4).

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
  credit_rule_version, recipient_type, recipient_id,
  position_assignment, credit_pool, credit_type, metric,
  credit_stream_key, event_type, derived_from_credit_event }
```

- `credit_stream_key` distinguishes genuinely different credit streams; it is never the
  old Commission Component ID.
- `recipient_type` + `recipient_id` are part of the identity: a participant or partner may
  have no position assignment at all.
- `position_assignment` (not just position) is stored: history must know who held the seat.
- `credit_rule_version` is frozen: a changed rule never rewrites history.
- `derived_from_credit_event` is empty for directly allocated credits and identifies the
  originating event for derived management credits. It makes roll-ups traceable and blocks
  roll-up of roll-up unless the rule explicitly allows it.

Credit types: `Direct`, `Split`, `Team Roll-up`, `Management Roll-up`, `Partner Overlay`.
Credit pools: `PRIMARY_SELLER` (exclusive), `TEAM_ROLLUP`, `PARTNER_OVERLAY` (independent).

Invariants:
- `PRIMARY_SELLER` events sum to the pool total (100%) **within one exclusive allocation
  stream**: `(source row, credit rule version, credit stream, credit pool, metric)`.
  Unrelated streams are never combined.
- `PARTNER_OVERLAY` is a separate pool and does not consume the seller total.
- Reversal events reverse exactly one event, at the same precision.
- A roll-up never becomes a primary credit.

Target events keep the existing Stage 1 event-key contract for compatibility. The
long-term Performance Target event additionally identifies the Performance Plan Version
and beneficiary type.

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
| 2 | Organization model | Position, Assignment, Sales Organization Unit, Relationships |
| 3 | Effective-dated transaction dimensions | Frozen region, item and attribution |
| 4 | Sales Credit Engine | Direct, split, partner, controlled manager roll-up |
| 5 | Independent Performance Engine | Targets, measurements, quota distribution |
| 6 | Commission integration | Direct commission, manager override, accelerators |
| 7 | Enterprise governance | Reconciliation, reversal, period close, replay, performance |

No stage introduces all the doctypes at once. Contracts and event identities come first.

## 12. Stage 1 (approved with corrections): independent target resolution

New service `target_resolution.py` so `target_progress.py` (2,355 lines) does not grow:

| Service | Expected behavior |
|---|---|
| `resolve_applicable_plan_versions(doc)` | Uses `_discover_frozen_candidates()`; returns effective-dated plan configurations - header applicability only, never commission components. |
| `load_frozen_targets(candidate)` | Reads target rows directly from the frozen configuration. |
| `qualify_targets_for_item(...)` | Applies KPI or Matched qualification independently. |
| `resolve_target_beneficiaries(...)` | Frozen contributors, no internal contributors, or invoice Sales Team according to the frozen `contributor_source`; records `attribution_granularity`. |
| `_iter_invoice_target_events()` | Processes each plan/item/target once; KPI targets do not depend on commission components. |

Five enforced rules:

1. A `NO_MATCH` item snapshot row is still eligible for KPI target evaluation.
2. A Matched target requires **same-plan, same-version frozen component evidence** on the
   item. `_resolve_eligible_commission_rule()` re-evaluates the live plan, so it is used
   only on the legacy path where no frozen component evidence exists.
3. Repeated stack-group components never produce duplicate target credits.
4. Conflicting beneficiary allocation information produces an explicit incomplete/error
   outcome - never an arbitrary percentage.
5. Every generated invoice target event stores the selected Plan Version and
   attribution-source evidence.

Acceptance tests:

| Scenario | Required result |
|---|---|
| KPI target and `NO_MATCH` item | Target event created when other eligibility conditions pass |
| Matched target with live rule but no frozen component | No v7 event |
| Matched target with frozen same-plan component | Event created |
| Frozen plan contributor source | Uses frozen contributors |
| Invoice Sales Team source | Invoice-wide attribution explicitly recorded (`attribution_granularity = Invoice`) |
| Multiple components, identical beneficiary splits | One event per target and beneficiary |
| Multiple components, conflicting beneficiary splits | Incomplete/error, no arbitrary allocation |
| Two different recipients with no position assignments | Distinct event identities |
| Historical replay | Original Plan Version retained |
| Collection and return paths | No regression |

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

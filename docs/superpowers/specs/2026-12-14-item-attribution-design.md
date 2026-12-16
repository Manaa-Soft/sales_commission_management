# Item-Level Multi-Plan Attribution — Design (Stage 1)

**Status:** Stage 1 of the multi-plan stacking project (resolver + tests only; no
generation wiring). Extends the existing Commission Plan / Commission Rule /
Commission Plan Version / Commission Entry architecture; no new component
DocType.

## Intent

A Sales Invoice item may belong to several independent incentive components
(e.g. BASE salesperson commission + SPECIALIST product incentive + SPIF).
Today `_resolve_plan()` picks one plan for the whole invoice and `_match_rule()`
one rule, so other plans' items silently earn nothing. Stage 1 introduces the
shared, tested resolver every later stage will consume.

## Stacking semantics (approved configuration model)

| Config | Behavior |
|---|---|
| `stacking_policy = No Stacking` | Plan participates in the exclusive `BASE` group. |
| `stacking_policy = Explicit Stack Groups` | Every matching rule must carry `stack_group`; missing fails closed. |
| Same stack group | Competing candidates; exactly one winner. |
| Different stack groups | Independent components; all earn. |

Within a group, precedence: customer-scope rank (Specific Customer > Customer
Group > Territory > All), plan priority (desc), rule specificity
(Item > deeper Item Group > All Items), rule priority (desc). A full tie
(excluding document names) raises a validation error instead of relying on DB
ordering.

`Split Credit` is not a stacking mode: it divides one component between
beneficiaries (existing contributor split percentages).

## Stage 1 contract

New module `sales_commission_management/item_attribution.py`:

- `resolve_item_components(doc, plans=None, version_resolver=None, cutover_getter=None) -> dict`
  - `doc`: Sales Invoice / POS Invoice (needs company, customer, customer_group,
    territory, posting_date, items).
  - `plans`: optional injected candidate plan docs (tests); default
    `get_applicable_commission_plans(...)` + `frappe.get_doc`.
  - `version_resolver`: default `plan_versioning.resolve_effective_plan_version`.
  - `cutover_getter`: default `plan_versioning.get_snapshot_required_from`.
  - Returns `{"invoice": {...}, "items": {<row name>: {...}}, "component_count": int}`.
  - Each item: `{"item_code", "resolution_status": "Resolved"|"NO_MATCH", "components": [...]}`.
  - Each component: `attribution_id`, `plan`, `plan_version`,
    `plan_version_hash`, `rule`, `stack_group`, `earning_event`,
    `beneficiary_type`, `plan_priority`, `scope_rank`, `rule_match_type`.
- `build_attribution_id(source_doctype, source_name, source_row, plan, plan_version, rule, stack_group) -> str`
  (SHA-256 of canonical JSON; stable across runs and distinct per stack group).
- `resolve_stack_group(plan, rule) -> str`.
- `get_matching_rules(plan, item_code, item_group) -> list` (all enabled rules
  matching the item, ranked most specific first).

### Version policy

Each winning component resolves the Plan Version effective at the invoice
posting date. Post-cutover (or cutover unset) without an effective version
fails closed (`frappe.ValidationError`). Pre-cutover legacy invoices may carry
`plan_version = None`.

### NO_MATCH

An item with no matching plan/rule is recorded explicitly as `NO_MATCH` so a
later plan edit cannot silently create a retroactive entitlement.

## Stage 2 (implemented): v7 snapshot + version freezing

- Invoice attribution schema v7 (`ITEM_ATTRIBUTION_SCHEMA_VERSION`) is a
  separate contract from the Commission Plan Version config schema
  (`PLAN_VERSION_CONFIG_SCHEMA_VERSION`). v6 snapshots keep their legacy
  reader/calculation path and are never backfilled.
- `build_item_attribution_snapshot()` stores per item row: resolution status,
  every component (attribution_id, plan, version, hash, rule, stack group,
  earning event, beneficiary type, frozen contributor/split allocation) and one
  shared frozen cost snapshot per originating row.
- `validate_item_attribution_snapshot()` re-derives every attribution_id,
  rejects malformed/duplicate components and NO_MATCH rows carrying components.
  `load_item_attribution_snapshot()` returns None for legacy v6 so the old path
  is untouched.
- Post-cutover resolution reads the effective Plan Version's frozen config
  (company, enabled, priority, scope, validity) via `plan_namespace_from_config`
  and never the live plan. Historical discovery picks the latest version
  effective at the invoice date per plan and skips expired versions.
  Pre-cutover documents without versions keep the legacy live-plan path.
- A live plan that would earn but has no effective frozen version fails closed.
- `freeze_commission_plan_version()` idempotency now requires identical
  config_hash + calc_version + schema_version.
- Plan priority, enabled flag and contributor_source are part of the frozen
  header (hash covers precedence and contributor-source changes).
- The Plan Version config schema is its own contract (v7 as of Stage 2.1).
  New v7 processing rejects older schemas; historical versions are never
  edited, and active plans are re-frozen with
  `refreeze_commission_plan_versions()`. The pre-cutover live fallback is per
  plan: plans with any version history never use live settings.

## Non-goals (later stages)

Schema v7 snapshot, generation execution, target independence, payment/DN/
POS wiring, return/period reconciliation, CE identity changes, reports and the
v15/v16 matrix. Historical v6 invoices keep the old single-plan resolver; v7 is
a separate cutover and is never backfilled.

## Current status (2026-12-15)

- v7 is the default for new Sales/POS Invoices: the `enable_item_attribution` setting was removed; only the posting-date snapshot cutover controls legacy routing.
- Implemented stages: resolver + stacking (1), v7 snapshot and frozen versions (2), generation for On Invoice Submit / On Payment / On Delivery / POS (3), target progress and per-item collection identity (4a-4c), external partner pool and allocation (3d/4d), DN component reconciliation and v7 period close (7), mixed-plan acceptance.
- The historical v6 reader/executor is intentionally retained for old snapshots; it is not reachable for new documents on/after the cutover.
- Release gates still open: remote v15/v16 CI, branch protection, report acceptance.

## Decisions recorded

- Item attribution is the foundation; all downstream processes will consume the
  same immutable component list.
- Commission Entry identity will add plan version, rule, stack group and
  `attribution_id` (Stage 6 of the plan), not just source row/beneficiary.
- `freeze_commission_plan_version()` idempotency must consider
  `PLAN_CALC_VERSION` before a calc-engine bump reuses old versions.

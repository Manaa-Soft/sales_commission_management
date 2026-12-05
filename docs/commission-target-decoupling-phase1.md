# Commission Target / Commission Calculation Decoupling — Phase 1

## Environment note

The `deep-app-audit` skill could not be executed in this environment: there is no
Frappe bench (`bench` requires Linux/`pwd`), no agent CLI (claude/codex/opencode), and
no WSL. The setup/inventory/semgrep artefacts from the previous run
(`sales_commission_management-deep-audit-0acf95b`) remain available for reference.

## What was changed (Phase 1 — data model + validation)

### A. Removed the metric coupling in plan validation

`sales_commission_management/.../doctype/commission_entry/commission_entry.py`
`_validate_plan_target_consistency()`:

- Removed the rejection of mixed target metrics across a plan's target rows.
- Removed the requirement that a target row's `target_metric` match the plan-level
  `target_metric`.
- Kept plan-wide period-type consistency (the current engine still aggregates on a
  single period dimension) and the single-UOM check for all-Quantity plans.

Targets are now independent performance objectives: a Gross Profit commission rule
can coexist with a Quantity target (e.g. 500 seeds) and a Net Sales target.

### B. Added independent scoping/credit fields to Commission Target

`.../doctype/commission_target/commission_target.json`:

- `item_code` (Link → Item, optional): exact item scope, so a target for Tialas F1
  is distinguishable from a target for the whole Products group.
- `target_credit_method` (Select: "Full Value" / "Allocated Share", default Full Value):
  explicit policy for whether attainment credits the full transaction value or only
  the beneficiary's allocated share (50/50 split handling).

### C. Test update

`.../doctype/commission_plan/test_commission_plan.py`:

- Replaced `test_validate_target_consistency_mixed_metric_raises` with
  `test_validate_target_consistency_independent_metrics_allowed`, which proves a plan
  may contain targets with different metrics (Quantity + Net Sales) under a Gross
  Profit plan-level metric without raising.

## What remains (documented, not yet implemented)

### Finding B — basis coupling in attainment aggregation

`_recompute_one_period()` and `_plan_cumulative_metric()` still map the target
metric to a commission basis (`_METRIC_TO_BASIS`) and only credit entries whose
`commission_basis` matches. For a Net Sales target under a Gross Profit rule, Net
Sales achievement is currently excluded. Removing this filter alone would credit the
wrong amount (gross profit stored as `company_basis_amount`), so it is intentionally
left in place. Correct fix requires Phase 2: a dedicated Commission Target
Achievement ledger deriving actual performance from the underlying invoice/transaction
rather than from commission entries.

### Finding C — currency/UOM normalization

`target_currency` and `target_uom` exist but attainment uses `company_basis_amount`
and raw `commission_qty`/`source_qty` without conversion. Per-target conversion is
tracked as a follow-up.

### Finding E — beneficiary allocation

`target_credit_method` is added but the attainment engine does not yet apply it.

### Accounting caveat

`Gross Profit` and `Net Profit` are both computed as sales less COGS in the current
code; true Net Profit (with direct expenses/overhead) is not implemented. The app
must not present that as fully-allocated Net Profit until Phase B accounting exists.

## Recommended next commits

1. Implement Commission Target Achievement ledger (Phase 2) with source transaction,
   source row, metric, credited amount/qty, currency/UOM, event date, reversal ref.
2. Rewrite `_recompute_one_period` / `_plan_cumulative_metric` to aggregate from the
   ledger by target metric, independent of commission basis.
3. Apply `target_credit_method` (full vs allocated share) in attainment.
4. Implement per-target UOM conversion and currency conversion.
5. Add `item_code` filtering to attainment aggregation.
6. Add integration tests per the agreed scenario matrix (Gross Profit rule + Quantity
   target, multi-metric plan, UOM conversion, currency conversion, item scope, split
   credit, partial return reversal, slabs via explicit target).


## Stage 2 status (WIP)

Stage 2 implementation has started on eat/commission-target-progress-ledger (WIP, not merge/cutover ready). It adds immutable Commission Target Progress Event and Commission Collection Allocation Event ledgers, SI/POS submit/cancel progress hooks, standalone collection-allocation-driven Collected Net Sales progress, and cutover-partitioned target-performance aggregation. See docs/stage2-target-progress-ledger-status.md for implemented slices, guards, and required validation/sign-offs.

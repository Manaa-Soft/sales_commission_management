# Quantity Target Normalization (Phase A.1.2)

## Measurement model

Commission Plan Quantity targets are measured in the target UOM declared on
each `Commission Target` row (`target_uom`). Sales Invoice / POS Invoice item
quantities are stored in the item's own UOM (`item.uom`). When a plan uses a
Quantity target, the engine converts each item quantity into the plan's target
UOM before it is used for:

- current-invoice attainment (`_current_delta`, `_running_current_metric`);
- historical (cross-invoice) attainment (`_plan_cumulative_metric`, which
  aggregates `commission_qty` / `source_qty` from submitted Commission
  Entries);
- the persisted Commission Entry snapshot (`source_qty`, `source_uom`,
  `commission_qty`, `commission_uom`).

The conversion uses the item's UOM Conversion Detail rows (ERPNext) first and
falls back to the global UOM Conversion Factor table. When no conversion can
be resolved the factor defaults to 1.0 (best-effort, logged).

## Plan-wide policy

A Commission Plan is treated as having a single Quantity configuration:

- all `Commission Target` rows must share the same `target_metric`;
- all must share the same `period_type`;
- when the metric is `Quantity`, all must share the same `target_uom`.

Consistency is enforced at plan save time (`CommissionPlan.validate` ->
`_validate_plan_target_consistency`) and re-checked at generation time. A plan
that mixes metrics, periods, or UOMs is rejected.

Slabs (`Commission Slab`) are plan-wide and use the attainment percentage
derived from the normalised quantity. Beneficiary-specific targets must
therefore agree on metric/UOM/period for the plan-wide slab to be meaningful.

## Zero-commission progress

An eligible item that advances attainment but earns zero commission (for
example the first payable slab starts at 80% attainment and the item takes
attainment from 0% to 50%) still advances the running metric in-memory and a
zero-value Commission Entry (`earned_commission = 0`) is persisted with its
`source_qty`. This keeps subsequent invoices and the historical aggregation
consistent. Progress is never silently dropped.

## Historical data and backfill

Commission Entries created before this normalization stored `source_qty` /
`commission_qty` in the item's native UOM. Those rows are not comparable with
newly normalised quantities when item UOM differs from the target UOM.

Handling policy:

- New entries always store normalised quantities and the target UOM.
- Historical entries are read as-is by `_plan_cumulative_metric`; their
  quantities are assumed to already be in the target UOM only when the item
  UOM matched the target UOM at the time. There is no automatic backfill.
- For plans where item UOM and target UOM differ, finance must either:
  (a) re-run commission generation after a documented re-submission, or
  (b) accept that attainment before the normalization cutover is approximate.
- A future migration may backfill `source_qty` / `commission_qty` for legacy
  rows using the same conversion factor; until then the cutover point acts as
  the defined starting point for accurate attainment.

No silent comparison between normalised and legacy quantities is performed.


## Stage 2 note
Stage 2 target-progress cutover uses Commission Settings.target_progress_cutover_date (separate from quantity-normalization decisions). Do not conflate the two cutovers.

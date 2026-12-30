# ADR-0004: Remove cutover-date settings; legacy default for target progress

**Date**: 2026-12-30
**Status**: accepted
**Supersedes in part**: ADR-0003 (legacy measurement compatibility matrix)
**Depends on**: ADR-0003, ADR-0007

## Context

Commission Settings carried three cutover-date fields:

- `section_target_progress_ledger` / `target_progress_cutover_date`
- `sales_credit_cutover_date`

These fields partitioned behavior by date and, for the sales credit ledger, made an
enabled ledger silently inactive unless a cutover date was also configured
(`should_generate_for()` threw when the date was missing). That contradicted the
intended enable-flag semantics and left an enabled ledger that never generated
events.

## Decision

Remove all three date-related settings fields:

- `section_target_progress_ledger`
- `target_progress_cutover_date`
- `sales_credit_cutover_date`

Keep:

- `section_sales_credit_ledger`
- `enable_sales_credit_ledger`
- all account-mapping fields

Behavior after removal:

1. **Commission Target Progress defaults to legacy aggregation.** `target_performance`
   uses Commission Entry aggregation by default. Explicit Event aggregation
   (`aggregation_mode="event"`) and Commission Target Progress Event history remain
   available for diagnostics and controlled evaluation. This is a deliberate
   calculation-path change, not a cosmetic settings cleanup.
2. **Sales Credit Ledger: the enable flag is sufficient.** When
   `enable_sales_credit_ledger = 1`, newly submitted supported source documents
   generate events. When disabled, no new events are generated. Historical
   submitted documents are never backfilled automatically. Returns and
   cancellations continue to reverse existing events regardless of the flag.
3. **Progress Event machinery is retained** (Commission Target Progress Event,
   controller, invoice/POS writers, cancellation and return reversal, aggregation
   and diagnostic comparison).

Configuration cleanup: an idempotent migration patch removes obsolete `tabSingles`
entries for the two date fields, records their previous values for audit, and
clears the document cache. No historical events or Commission Entry records are
altered, and no historical backfill occurs.

## Consequences

- Legacy aggregation is the default measurement path. Explicit Event aggregation
  and progress-event history remain available for diagnostics and controlled
  evaluation.
- ADR-0003's claim that the measurement path is "chosen by
  `target_progress_cutover_date`" no longer holds; this ADR supersedes that part.
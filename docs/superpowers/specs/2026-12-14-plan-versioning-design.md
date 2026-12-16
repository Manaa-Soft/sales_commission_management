# Commission Plan Versioning + Resolver Hardening — Design (P0 Step 4)

**Branch:** feature/improvment_commission
**Plan:** docs/P0_REMAINING_FIX_PLAN.md Step 4

## Intent

Historical commission must be reproducible from the agreement frozen at invoice
time, not from today's editable Commission Plan. Today `_freeze_invoice_attribution`
writes schema-v5 snapshots containing only `plan` + `earning_event`; plan rules/slabs
can be edited after invoices were issued, silently rewriting history. The shared
resolver (`attribution.resolve_frozen_attribution`) has no callers, detects legacy
snapshots via `meta.has_field`, and never validates any plan version reference.

## Goals

1. Immutable, submittable `Commission Plan Version` DocType freezing the
   commission-calculation config (header calc fields + rules + slabs + contributors)
   with a SHA-256 config hash, version number, effective-from date, approver/time,
   calc version and snapshot schema version.
2. Auto-freeze on Commission Plan save when the config hash changes
   (idempotent; explicit whitelisted freeze method exposed too). Approved by user
   2026-12-14 over explicit-freeze-only.
3. Snapshot writer emits schema v6 with `plan_version` + `plan_version_hash`,
   resolved effective at the invoice posting date; post-cutover invoices fail
   closed when no effective version exists.
4. Resolver hardening: legacy classification by explicit cutover
   (`Commission Settings.snapshot_required_from`, set by migration patch to the
   migrate date only if empty — never backfill versions), not metadata presence.
   Post-cutover the resolver validates version existence, plan ownership,
   submitted/approved state, hash equality, and effectiveness at doc date.
   `_load_invoice_attribution(required=True)` applies the same validation.

## Non-goals

- Wiring DN per-item generation (Step 5) or period reconciliation (Step 6) onto
  the resolver.
- Backfilling versions/snapshots for historical invoices.
- Making Commission Plan itself submittable.
- Freezing `targets` rows (goals, not calc agreement; already guarded by
  progress-event history checks).

## Key decisions (builder calls, stated for review)

- `effective_from` = freeze date for every version (never plan.valid_from), so a
  version never claims agreement for a period before it existed.
- Resolution: latest submitted version with `effective_from <= doc_date`
  (tie-break higher version_no). Same-day edits shadow earlier same-day versions.
- Cutover unset ⇒ legacy disabled: missing snapshots are MISSING_REQUIRED
  (fail closed) until the patch sets the date.
- Plan-row `FOR UPDATE` lock serializes concurrent freezes; version_no = max+1.

## Failure semantics

| Condition | Status / behavior |
|---|---|
| Doc date < cutover, no snapshot / no plan_version | LEGACY_NO_SNAPSHOT (non-blocking) |
| Doc date >= cutover (or cutover unset), snapshot missing | MISSING_REQUIRED |
| Snapshot unparseable / not object / no `plan` key | CORRUPT |
| Snapshot plan_version missing post-cutover | CORRUPT |
| Version not found / not submitted / wrong plan / hash mismatch / not effective | CORRUPT |
| Version or snapshot unreadable (DB/meta errors) | UNREADABLE |
| Snapshot plan empty | AMBIGUOUS |

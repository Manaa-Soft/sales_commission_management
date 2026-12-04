# Stage 2 - Commission Target Progress Ledger (WIP Status)

**Branch:** `feat/commission-target-progress-ledger`  
**Baseline:** `fix/target-uniqueness-scope` (e9749765dc964277ea9b674ac1c2bc0f5d23bb2d)  
**Spec:** `STAGE_2_COMMISSION_TARGET_PROGRESS_LEDGER.md` (design source; keep the reviewed copy in a reviewer-accessible shared location or repository path)

## Status
WIP code slices implemented and pushed. **Not release-ready. Do not enable cutover / do not merge as production-complete.** Stage 3 (slab/financial isolation) remains Finance/Product-gated.

## Implemented (code)
- **2.1 (partial):** New immutable DocTypes: Commission Target Progress Event, Commission Collection Allocation Event (controllers/validation/indexes/basic tests). Idempotent inserts + conflict checks in service layer.
- **2.2 (partial):** Shared plan resolution uses commission eligibility resolver (get_applicable_commission_plans) and winning-plan selection (plans[:1]) to avoid plan-stacking drift. Attribution prefers frozen snapshot; falls back to plan contributors / sales team. Missing genuine allocation % preserved as None (Allocated Share fail-closed).
- **2.3 (partial):** SI/POS submit hooks create KPI progress events (invoice credit). Return/cancel create append-only reversals. Collected Net Sales is excluded from invoice/return progress generation (allocation events are authoritative).
- **2.4a (partial):** Standalone collection allocation event plumbing in commission entry/unreconcile/reconcile paths (idempotent, shared key shape).
- **2.4b (partial):** Collection Credit/Reversal target progress events generated from standalone allocation events (signed ratio delta, capped to [0,1] cumulative bounds, idempotent deterministic keys).
- **2.5 (partial):** Global `target_progress_cutover_date` setting (blank = legacy). `target_performance` partitions bucket windows (legacy pre-cutover / event on/after cutover). Event aggregation uses Commission Target Progress Event; config-hash mismatch/missing credited values mark bucket incomplete. Dry-run reconciliation compares legacy vs event and reports missing/unverifiable source diagnostics (read-only, bounded).
- **Safety guards:** target credit-affecting field changes blocked after progress events exist; target-row removal blocked when events exist; plan deletion blocked when progress events exist; malformed existing attribution snapshot fails closed; cutover read errors fail closed (missing schema field treated as pre-migration).

## Known gaps / pending
- 2.0 characterization and v15/v16 field-diff evidence not completed.
- DB integration tests/migrations not run in this environment (no bench). Need v15/v16 migrate + runtime evidence.
- Dry-run missing-source diagnostic is best-effort; collection check is per target-row (not per source item row) and may miss some per-item gaps.
- Collected-return/refund reversal policy for collected targets needs Finance/Product definition (no automatic invoice-return collection reversal created).
- Cutover is global (not per-company).
- No automatic backfill/history reconciliation write path.
- Semgrep rules-loaded scan not completed in this environment.

## Required before merge/cutover
- v15/v16 bench migrate + targeted Frappe tests (submit/cancel/retry/multi-ref/zero-CE/unreconcile, return mapping, cutover boundaries, hash mismatch, target/plan deletion guards, dry-run no writes).
- Finance/Product sign-off on Stage 2 semantics/cutover and collected-return/refund policy.
- Stage 3 remains gated (no payout/accrual/settlement/slab behavior changes).

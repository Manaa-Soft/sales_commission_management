# Credit-Basis Production Governance Approval Package

**Date:** 2026-12-31
**Status:** Pending Product/Finance approval
**Baseline commit:** `c70d4c813dc946803fbc68390fe9636a835d0564`
**CI evidence:** GitHub Actions run #156 — both Frappe 15/16 passed

## Decision 1: ADR-0010 — Credit-basis measurement eventization

**ADR:** `docs/adr/0010-credit-basis-eventization.md` (status: proposed)

**What it approves:**
- Performance Progress Event architecture for credit-basis measurement.
- Deterministic event identity (logical key + event type + evidence hash).
- Idempotency and append-only reversal semantics.
- Fail-closed event persistence (no stale Achievement from failed writes).
- Supported-measurement registry (only implemented source/basis combinations approvable).

**Engineering implementation and validation — completed; allocation-dependent acceptance criteria — pending Product/Finance policy approval.**

Engineering implementation completed:
- [x] Credit-basis measurement produces Progress Events with correct amounts.
- [x] Two distinct credit events are not collapsed (two-event identity/idempotency).
- [x] Reversal events reference the original Performance Credit (not Sales Credit).
- [x] Multiple partial reversals allowed with cumulative cap.
- [x] Event-write failure propagates (no stale Achievement from failed writes).
- [x] Cross-version CI passes (run #156, both Frappe 15/16).

Allocation-dependent acceptance criteria (pending Product/Finance policy approval):
- [ ] No duplicate credit across stack groups (requires approved allocation policy).
- [ ] Credit allocation policy approved (BASE/SPECIALIST precedence, split percentages, rounding, partner overlays, returns, cumulative reversal limits, audit treatment).
- [ ] Product/Finance approval (pending).

## Decision 2: Credit allocation policy (separate decision, different owner)

**Status:** Blocked — awaiting explicit policy definition.

**Required resolutions (Product/Finance must decide):**
1. **BASE/SPECIALIST precedence:** How credit is divided among attribution components (BASE, SPECIALIST, etc.).
2. **Split percentages:** Whether percentages apply to the full credit basis or to separately defined components.
3. **Rounding:** How rounding differences and residual amounts are allocated.
4. **Partner overlays:** Whether partner credits are additive or replace primary credit.
5. **Returns:** How returns reverse the original allocation (proportional, FIFO, etc.).
6. **Cumulative reversal limits:** Already enforced at 100% of original credit.
7. **Audit treatment:** What evidence is preserved for financial audit.

**Current behavior (interim):**
- Each attribution component receives the full source-row measurement.
- Direct Sales Credit sums all primary credit events.
- This can inflate credit beyond the source row value when multiple components exist.

**Production enablement rule:**
- ADR-0010 approval alone does NOT enable credit-basis sources in production.
- Production enablement requires an approved allocation policy for the applicable attribution stream.
- Unsupported (metric, basis) combinations remain rejected by the supported-measurement registry.

## Approval record

| Decision | Approver | Date | Notes |
|---|---|---|---|
| ADR-0010 | Product Owner + Finance | _pending_ | |
| Credit allocation policy | Product + Finance | _pending_ | |
| Production enablement | Product + Finance | _pending_ | Requires both above |

## References
- ADR-0010: `docs/adr/0010-credit-basis-eventization.md`
- ADR-0009: `docs/adr/0009-remove-cutover-date-settings.md` (legacy aggregation default)
- ADR-0008: `docs/adr/0008-phase0-architecture-decisions.md` (row 10 deferral)
- Enterprise review: `docs/` (pasted review)
- CI run #156: https://github.com/Manaa-Soft/sales_commission_management/actions/runs/52946424040
- Baseline commit: `c70d4c813dc946803fbc68390fe9636a835d0564`
EOF
echo created
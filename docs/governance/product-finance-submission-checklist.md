# Product/Finance Submission Checklist

> **Technical direction selected 2027-01-01 (Conservative package) — NOT formal approval:** ADR-0010 (new ledger only + independent credit source policy); ADR-0011 (8 rules as drafted, no Commission Entry update); ADR-0012 (#1B / #2D / #3A / #4C / #5C / #6 yes / #7 after implementation + CI, forward-only). All three ADRs remain `proposed` pending formal sign-off by named authorized Product and Finance approvers (`docs/adr/approval-register.md` rows 11–13). ChatGPT recommendations are technical input only.

**Date:** 2026-12-31
**Baseline commit:** `c70d4c813dc946803fbc68390fe9636a835d0564`
**CI evidence:** GitHub Actions run #159 — both Frappe 15 and 16 passed.

## Package contents

Three ADRs and one approval package, each requiring a separate decision:

| # | Document | Status | Decision needed |
|---|----------|--------|-----------------|
| 1 | `docs/adr/0010-credit-basis-eventization.md` | Proposed | Approve Performance Progress Event architecture, identity, idempotency, reversal and failure semantics. |
| 2 | `docs/adr/0011-collected-return-refund-policy.md` | Proposed | Approve collected-return/refund trigger, partial handling, cumulative caps, cancellation, currency/rounding. |
| 3 | `docs/adr/0012-stacked-credit-allocation-policy.md` | Proposed | Approve BASE/SPECIALIST precedence, split percentages, rounding, partner overlays, returns, audit treatment, and which streams may be enabled. |
| 4 | `docs/governance/credit-basis-approval-package.md` | Ready | Consolidated package with all three decisions and production enablement rules. |

## Submission checklist

### For Product Owner
- [ ] Review ADR-0010 (credit-basis eventization architecture).
- [ ] Review ADR-0011 (collected-return/refund policy).
- [ ] Review ADR-0012 (stacked-credit allocation policy) — select options for each of the 7 decisions.
- [ ] Approve or reject each ADR separately (different owners per decision).
- [ ] Record approval date and approver in each ADR's status field.
- [ ] Confirm whether credit attribution needs a source policy independent of Commission Plan participation.

### For Finance
- [ ] Review credit allocation policy options (ADR-0012 §2-7).
- [ ] Approve BASE/SPECIALIST precedence and split percentages.
- [ ] Approve rounding and residual allocation method.
- [ ] Approve partner overlay behavior.
- [ ] Approve return/reversal treatment.
- [ ] Confirm audit evidence requirements.
- [ ] Confirm which attribution streams may be enabled.
- [ ] Confirm no automatic historical backfill (forward-only).

### For Repository Owner / Legal
- [ ] Confirm GPL-3.0-only license (already aligned across hooks.py, pyproject.toml, license.txt).
- [ ] Review branch protection (already enabled on main and feature branch).

### Production enablement rule (engineering constraint)
- ADR-0010 approval alone does NOT enable credit-basis sources in production.
- Production enablement requires an approved allocation policy for the applicable attribution stream.
- Unsupported (metric, basis) combinations remain rejected by the supported-measurement registry.
- ADR-0010, ADR-0011, and ADR-0012 are separate decisions with different owners.

### What is NOT included in this package
- Stacked-credit implementation (blocked pending policy approval).
- commission_entry.py decomposition (P2, deferred).
- Seller commission statements (product roadmap).
- Dispute resolution (product roadmap).

### References
- Enterprise review: `docs/` (pasted review document)
- ADR-0008: `docs/adr/0008-phase0-architecture-decisions.md` (row 10 deferral)
- ADR-0009: `docs/adr/0009-remove-cutover-date-settings.md` (legacy aggregation default)
- CI run #159: https://github.com/Manaa-Soft/sales_commission_management/actions/runs/52952002353
- Baseline commit: `c70d4c813dc946803fbc68390fe9636a835d0564`
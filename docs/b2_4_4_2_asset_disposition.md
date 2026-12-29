# B2.4.4.2 — Unattached Commission Dashboard Asset Disposition

**Date:** 2026-12-29
**Status:** Disposition decision recorded + assets attached (commit 1287552)
**Authority:** R6 implementation plan §2.1 and §3.1
**Constraint:** Assets must NOT be moved to Sales Performance. Preserve Commission ownership.

---

## Number Cards (6) — Commission Target-based

| # | Card Name | Document Type | Current Status | Disposition | Rationale |
|---|-----------|---------------|----------------|-------------|-----------|
| 1 | Achieved Targets | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 2 | Active Targets | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 3 | Average Target Achievement | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 4 | Incomplete Target Records | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 5 | Targets At Risk | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |
| 6 | Targets Not Started | Commission Target | Attached (commit 1287552) | **RETAIN** | Still used by Commission Target analytics. Attach to Commission Workspace in B2.4.4.2. |

## Dashboard Charts (6) — Commission report/custom-based

| # | Chart Name | Source | Current Status | Disposition | Rationale |
|---|-----------|--------|----------------|-------------|-----------|
| 1 | Achievement by Sales Partner | Report: Commission Target Variance by Sales Partner | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 2 | Achievement by Sales Person | Report: Commission Target Variance by Sales Person | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 3 | Target Achievement by Item Group | Report: Commission Target Variance by Item Group | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 4 | Target Performance by Commission Plan | Custom: Target Performance by Commission Plan | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 5 | Target Status Distribution | Custom: Target Status Distribution | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |
| 6 | Target vs Actual by Period | Report: Commission Target Performance | Attached (commit 1287552) | **RETAIN** | Commission Target analytics. Attach to Commission Workspace. |

## Summary

- **All 12 assets: RETAIN + ATTACHED (commit 1287552)** (no retirements at this time)
- **Rationale:** These assets serve the legacy Commission Target analytics model. While the new Performance dashboard uses the Performance measurement model, the Commission Target system remains in production and its analytics are still needed.
- **Action:** All 12 assets attached to Commission Management Workspace (commit 1287552).
- **Constraint:** These assets remain Commission-owned. They must NOT be moved to Sales Performance.

## Disposition Authority

This disposition is recorded per the R6 implementation plan §2.1 and §3.1, which states:
- "For 12 unattached assets: evaluate each against current business need"
- "Attach needed assets to Commission Workspace; mark unneeded assets for retirement"
- "Do not move any asset to Performance Workspace"

All 12 assets are evaluated as needed (RETAIN) because the Commission Target system remains in production use. No assets are retired at this time. Retirement may be reconsidered when the Commission Target system is fully migrated to the Performance measurement model.
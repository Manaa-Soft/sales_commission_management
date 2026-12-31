# Baseline Audit — 2026-12-30

## Branch

- Branch: `feature/enterprise-spm-modular-monolith`
- HEAD: `3334c63bfff32038d9540fc48f42224d485b79d9`
- Parent (merge base): `main` (1 commit behind)

## CI status

- Run #159: both Frappe 15 (py3.11) and Frappe 16 (py3.14) **passed**.
- Run #156: both passed (first cross-version green).
- Branch protection: enabled on `main` and `feature/enterprise-spm-modular-monolith` with required status checks.

## Pre-existing CI failures (documented, not caused by our changes)

1. **Frappe 16 `TestCommissionPlan.setUpClass`** — "Customer Group Test Customer Group must be a group node". Frappe/ERPNext v16 test bootstrap incompatibility. Tracked as P1-CI-B. Compatibility code added in `before_tests` bootstrap.
2. **POS Invoice "no original Sales Credit Events"** (v15) — architectural dependency on Commission generation for snapshot creation. Addressed by P1-CI-A (`ensure_item_attribution_snapshot`). POS test passes on VMS (5/5) with Commission disabled when a valid plan exists.

## Test modules passing on VMS (Frappe v16)

| Module | Count |
|---|---|
| test_credit_to_achievement_integration | 8 |
| test_credit_to_achievement_e2e | 3 |
| test_credit_ledger | 28 |
| test_credit_ledger_pos | 5 |
| test_performance_ledger_unit | 12 |
| test_quota_distribution | 13 |
| test_performance_row_security | 10 |
| test_performance_contract_unit | 25 |
| test_cleanup_commission_settings_cutover_fields | 3 |
| test_phase0_diagnostics_unit | 16 |
| test_dashboard_methods | 37 |

## Known gaps / pending (from architecture.md)

- Stage 2 characterization and v15/v16 field-diff evidence not completed.
- DB integration tests/migrations not run in this environment (no bench) — resolved on VMS.
- Dry-run missing-source diagnostic is best-effort (per target-row, not per source item).
- Collected-return/refund reversal policy needs Finance/Product definition.
- Cutover resolved as superseded by ADR-0009.
- No automatic backfill/history reconciliation write path.
- Semgrep rules-loaded scan not completed.

## Repository state

- 427 commits ahead of main, 1 commit behind.
- 300 changed files.
- No open PR.
- Branch protection: enabled (required status checks).
- License: GPL-3.0-only (aligned across hooks.py, pyproject.toml, license.txt).
# Installation and Setup

## Prerequisites

- Frappe Framework v15 or v16
- ERPNext v15 or v16 (provides Sales Invoice, Customer, Item, Sales Person and Sales Partner)
- HRMS when payroll settlement or native-overlap guarding is used
- Python 3.10 or later

## Install from git

```bash
cd /path/to/frappe-bench
bench get-app https://github.com/Manaa-Soft/sales_commission_management
bench --site <site_name> install-app sales_commission_management
bench --site <site_name> migrate
bench build
```

## Install from a local checkout

```bash
cd /path/to/frappe-bench
bench get-app /path/to/sales_commission_management
bench --site <site_name> install-app sales_commission_management
bench --site <site_name> migrate
```

## Post-install

1. Log in as Administrator.
2. Open **Commission Settings** (single) and set the default company, engine ownership, accounting mode and account mappings.
3. Open **Commission Plan** (module: Sales Commission Management) and create at least one enabled plan with a rule.
4. On a Sales Invoice, fill the **Sales Team** table with a Sales Person and an allocated percentage.
5. Submit the invoice. `Commission Entry` records are created automatically.

## Cutovers

Commission Settings has three cutover controls:

| Field | Effect when set |
|---|---|
| `snapshot_required_from` | Invoices on or after this date use the frozen v7 attribution snapshot. Earlier invoices use the legacy path. |
| `target_progress_cutover_date` | Target performance uses Commission Target Progress Events on or after this date, and legacy aggregation before it. |
| `sales_credit_cutover_date` | With **Enable Sales Credit Ledger**, Sales Invoices on or after this date also write durable Sales Credit Events. Invoices before it never generate credit. |

`snapshot_required_from` must stay configured once invoices exist. Clearing it blocks Sales Invoice submission, because the snapshot producer cannot prove which attribution applies - and the next `bench migrate` resets a cleared value to the migration date. Restore the original cutover before migrating, so invoices between the original and reset dates do not silently use the legacy path. The other two cutovers stay blank until their feature is validated. There is no automatic backfill for any of them.

## Workspace and report sync

`bench migrate` syncs the bundled Workspace ("Sales Commission Management") and all Script Report metadata into the site. Re-run `bench migrate` and restart bench after updates that change reports, workspace shortcuts or DocTypes. `bench build` rebuilds the desk assets.

The organization DocTypes (`Sales Position`, `Sales Position Assignment`, `Sales Organization Unit`, `Sales Organization Unit Membership`, `Sales Position Relationship`, `Sales Territory Alignment`) and `Sales Credit Event` are created by `bench migrate`. Run migrate after every pull.

## Uninstall

```bash
bench --site <site_name> uninstall-app sales_commission_management
bench remove-app sales_commission_management
```

## Development setup

```bash
cd frappe-bench
bench get-app /path/to/sales_commission_management --branch docs/spm-incentive-architecture-plan
bench --site dev.localhost install-app sales_commission_management
bench --site dev.localhost set-config developer_mode 1
bench --site dev.localhost set-config allow_tests true
bench start
```

Run the tests as described in `docs/testing.md`.


---

## Migrated from `runbook-legacy-frozen-snapshot-backfill.md`

﻿# Legacy Frozen Snapshot Backfill / Migration Runbook (Commission Cost Snapshots)

## Scope
This runbook covers legacy Commission Attribution snapshots stored on Sales Invoice / POS Invoice (`commission_attribution_snapshot`) that predate schema v5 cost-snapshot freezing.

## Current safety contract (code)
- Loader accepts schema versions 2-5.
- Missing/legacy `cost_snapshots` are normalized to `{}` (not faked as resolved).
- Malformed/invalid frozen cost snapshots fail closed when required.
- New frozen snapshots (schema v5) include `cost_snapshots` per source row.

Code refs:
- `sales_commission_management/sales_commission_management/doctype/commission_entry/commission_entry.py` (`_load_frozen_attribution_snapshot`, `_normalize_cost_snapshot`, `_resolve_cost_for_item`)
- `sales_commission_management/sales_commission_management/target_performance.py` (`resolve_posted_cost_result`)

## What can / cannot be backfilled
### Can be backfilled (safe)
- Structural metadata already covered by existing patches:
  - contributor source/original source fields
  - snapshot field presence
  - collection source keys / target achievement snapshot fields
- Audit markers indicating legacy snapshot has no cost snapshot.

### Cannot be backfilled safely (do NOT fake)
- Per-row historical COGS cost snapshots for legacy submitted invoices when the original posted-cost evidence is no longer deterministically reconstructable with the same inputs.
- Any "resolved" cost amount without row-specific evidence.

Reason: inventing cost snapshots can overstate/understate commission and breaks fail-closed financial safety.

## Pre-migration checklist
1. Take DB backup / snapshot (required).
2. Confirm app version deployed includes schema v5 snapshot writer and fail-closed loader.
3. Confirm patches.txt includes existing snapshot patches (already present).
4. Run in staging first.
5. Inventory legacy rows:
   - count SI/POS SI rows where `commission_attribution_snapshot` is not null/empty
   - count rows where JSON has no `cost_snapshots` or schema_version < 5
   - count rows with On Payment commission plans / pending On Payment generation.

Example SQL (adapt to site DB):
```sql
SELECT
  SUM(CASE WHEN commission_attribution_snapshot IS NULL OR commission_attribution_snapshot = '' THEN 0 ELSE 1 END) AS snapshots,
  SUM(CASE WHEN commission_attribution_snapshot LIKE '%"cost_snapshots"%' THEN 1 ELSE 0 END) AS has_cost_snapshots
FROM `tabSales Invoice`;
```

## Migration procedure
1. Deploy code.
2. Run `bench --site <site> migrate`.
3. Verify existing patches completed (patch log / error log).
4. Run post-migration inventory query again; record counts.
5. For invoices requiring On Payment generation that have legacy frozen snapshots without cost snapshots:
   - system will fail closed where frozen cost is required/missing.
   - operator must review case-by-case:
     - if original cost evidence is still reconstructable (posted SLE/DN/PI/valuation) and business approves recomputation, regenerate via controlled workflow on a test/staging copy first.
     - otherwise keep unresolved and handle manually per finance policy.

## Controlled recomputation (only when explicitly approved)
This is NOT automatic. Only for selected invoices after finance/product approval.
1. Export affected invoice names and current snapshot JSON.
2. Prove cost resolution using current resolver on a bench with same data state (or reconstructed state).
3. If resolved, generate a new schema-v5 snapshot in a controlled script/runbook step and store audit note.
4. Re-run commission generation/payment flow in staging; verify deltas.
5. Apply to production only with approval and audit trail.

## Operational guardrails
- Do not mark missing legacy cost snapshots as Resolved.
- Do not default missing non-stock/drop-ship costs to zero.
- Any manual fix must record: invoice, row, old snapshot hash, new snapshot hash, reason, approver, timestamp.

## Post-migration verification
- New invoice submissions produce schema_version 5 snapshots with `cost_snapshots`.
- Existing legacy snapshots remain readable.
- On Payment/frozen-cost-required paths fail closed with clear reason (`missing_frozen_cost_snapshot` / `invalid_frozen_cost_snapshot`).
- No patch errors in Error Log.

## Rollback
- Restore DB backup. No safe forward rollback for fabricated cost data (which is why fabrication is forbidden).

## Status
Runbook finalized for safety/process. Historical cost-snapshot backfill remains intentionally manual and approval-gated; no automatic fake backfill is implemented.

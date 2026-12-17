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

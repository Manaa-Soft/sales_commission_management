# ADR-0001: Modular monolith inside one Frappe app

**Date**: 2026-12-18
**Status**: proposed
**Deciders**: Architecture review, with the implementation agent
**Depends on**: none. Every other ADR depends on this one.

## Context

`sales_commission_management` is one Frappe app with one database, a mature commission engine, and a growing set of sales-performance modules (organization, transaction dimensions, sales credit, performance, incentive, governance, and the durable credit ledger). The product should feel like several ERPNext business modules to users, but the deployment is a single bench app. ERPNext, HRMS and the source documents (Sales Invoice, POS Invoice, Delivery Note, Payment Entry, Journal Entry) are shared by all of it.

## Decision

Keep one installable Frappe app, one database and one deployment. Separate the product into Frappe **Modules** and Workspaces inside that app:

1. `Sales Commission Management` - the existing commission, collection, accrual, settlement, payout and recovery DocTypes.
2. `Sales Performance` - performance plans, targets, quota distribution, achievement and reviews.
3. `Sales Organization` - positions, assignments, units, relationships and territory alignment.
4. `Sales Credit Governance` - the sales credit ledger, credit policy and governance workflows. The `&` of the plan's working title is omitted: Frappe's `scrub()` keeps it, so a module containing it cannot map to a Python package (`sales_credit_governance`).

Modules are packaging and navigation. They are **not** security boundaries: DocType, record and field permissions enforce access. Services are imported across modules through explicit Python interfaces, never by copying code. No microservice, no second app, no second database, no network API between modules, and no duplicate of an ERPNext transaction.

## Alternatives Considered

### Alternative 1: Several Frappe apps
- **Pros**: hard module boundaries, independent versioning.
- **Cons**: several installs, migrations and dependency graphs. Shared services would become Python imports across apps or network calls. The existing app would have to be split while its ledger is live.
- **Why not**: the plan's primary rule is one app, and a split adds deployment risk without a business boundary to justify it.

### Alternative 2: Microservices
- **Pros**: independent scaling and failure isolation.
- **Cons**: distributed transactions around commission money, duplicated ERPNext documents, network failure modes inside invoice submit. A Frappe document hook must run inside the invoice transaction.
- **Why not**: the durable ledger and Commission Entry must commit or roll back with the invoice. That is a single transaction.

### Alternative 3: One module forever
- **Pros**: no metadata migration at all.
- **Cons**: no role-shaped navigation, no measurable modularization, and one desk workspace for finance, salespeople and managers.
- **Why not**: the product requirement is separate business modules, and DocType-level permissions already exist independently of modules.

## Consequences

### Positive
- One install, one migration, one backup, and one transaction boundary for financial writes.
- Modularization is reversible metadata work (the `module` field), not a data move.

### Negative
- Physical code organization still shares one Python package. Discipline, not the filesystem, keeps boundaries.
- A module move changes DocType metadata and workspace links, so it needs its own tested patch per phase.

### Risks
- Moving existing DocTypes could break links, reports or permissions. Mitigation: existing DocTypes are not moved in the first migration, and module changes are applied only after a fresh-site install and upgrade-site migration both pass.

## Dependencies

- ADR-0002 (domain boundaries) defines what belongs to each module.
- ADR-0007 (versioning and cutover) defines how metadata changes are rolled out.

## Migration implications

- `modules.txt`, per-module `module.txt` and Python package scaffolding follow the installed Frappe version's conventions, verified against a real scaffold, not guessed.
- Existing DocTypes keep their current module until a dedicated phase proves the move.
- Workspaces are synced by `bench migrate`. A rollback restores the previous `module` values with a reverse patch.

## Acceptance criteria

- The same app installs on a fresh site and migrates on an existing site.
- Existing DocTypes remain discoverable under their existing module through the transition.
- New modules appear in Desk with a workspace shell each.
- Existing routes, reports, workspace shortcuts and permissions keep working.
- Module visibility is never the only access control.

## Open questions

- Exact import package names for the new modules (`sales_performance`, `sales_organization`, `sales_credit_governance`) - to be fixed in Phase 2 against the actual Frappe scaffold.
- Whether the durable Sales Credit Event DocType moves to `Sales Credit Governance` or stays under the commission module during the first migration. (The mapping inventory proposes moving it, in its own phase.)

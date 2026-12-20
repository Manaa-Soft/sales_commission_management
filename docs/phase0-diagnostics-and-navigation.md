# Phase 0: Diagnostics, Organization Hardening and Navigation Cleanup

Status: **implemented in source; bench gates pending.**
Date: 2026-12-20.
Decisions: [ADR-0008](adr/0008-phase0-architecture-decisions.md), with approval-register rows
5 (approved) and 10 (deferral restated).

This note records what Phase 0 changed and what was actually verified. It does not claim a
bench run, and the diagnostics have not yet been executed against a live site.

## Work package status

| Package | Deliverable | Status |
|---|---|---|
| Decisions | ADR-0008 and approval-register rows 5 / 10 | Recorded |
| 0A | `Target Map` report | Implemented, unit-smoke-tested |
| 0A | `Assignment Coverage` report | Implemented, unit-smoke-tested |
| 0A | `Target Reconciliation` report | Implemented, unit-smoke-tested |
| 0B | Assignment participant validation and standard filter | Implemented |
| 0B | Effective-date and overlap checks | Already present; contract unit-tested |
| 0C | Main sidebar reduction (51 to 26 items) | Done |
| 0C | Grouped workspace cards and trimmed shortcuts | Done |
| 0C | Module onboarding | Added |
| 0C | Role-restricted main workspace | Done |
| 0C | Sales Credit Governance user-facing label | Done (module name unchanged) |
| Gates | `bench migrate`, report smoke tests, permission matrix, semgrep/ruff | **Not run here** |

## 0A. Diagnostic reports

All three are read-only Script Reports. They never correct a record.

### Target Map (`Sales Organization`)

Walks `Sales Person -> Position Assignment -> Sales Position -> Organization Unit ->
Territory Alignment` as of one date. Filters: As Of Date (required), Company, Sales Person,
Only Issues.

Reported issues: Missing Assignment, Expired Assignment, Future Assignment, Overlapping
Assignment, Missing Position, Disabled Position, No Organization Unit, No Territory Alignment,
Multiple Unit Leaders, Conflicting Territory Alignment. A conflicting alignment is the same
owner and scope naming several territories; it is shown, never resolved by picking one.

### Assignment Coverage (`Sales Organization`)

Shows which seats and salespeople are covered in a period. Filters: From Date, To Date
(required), Company, Sales Person, Only Gaps. Rows carry the covered window clipped to the
period, coverage days, coverage status, unit names and any overlap pair. Unassigned seats and
unassigned participants are separate rows. More than 5,000 Sales Persons produces an explicit
incomplete-result message.

Seat evidence is always read unscoped; the Sales Person filter only narrows the rows shown, so
a filtered report cannot invent a gap.

### Target Reconciliation (`Sales Performance`)

Compares legacy `Commission Target` rows with `Performance Target` rows. Filters: Company,
Owner Type, Owner, Fiscal Year, Only Problems.

Classifications: Legacy-only, Performance-only, Matched (Adapter), Matched (Definition),
Conflicting Definition. Measurement columns split progress events into legacy-only,
performance-only and shared, so a single shared ledger row is not reported as a duplicate.
Flags include Duplicate measurement risk, legacy events before the configured cutover,
duplicate performance definitions, and No authoritative measurement path (row 10 deferred).

The legacy measurement path is the configured target-progress cutover when set, otherwise
Commission Entry aggregation. The performance path is the frozen fact/credit adapter.

## 0B. Organization hardening

- A new Sales Position Assignment cannot be created for a disabled Sales Person. Existing
  historical rows stay editable, so disabling a person does not rewrite history.
- Participant Type is now a standard list filter.
- The effective-dating contract (inclusive windows, open-ended end date) and the overlap query
  (date bounds, self-exclusion) have unit tests.

The overlap rejection on `Sales Position Assignment` and the fail-closed
`get_active_assignment` already existed. Permission-matrix tests still need a bench.

## 0C. Navigation

| Surface | Before | After |
|---|---|---|
| Sales Commission Management sidebar | 51 items | 26 items |
| Sales Commission Management workspace cards | 1 | 6 |
| Sales Commission Management shortcuts | 29 | 8 |
| Sales Organization sidebar | 8 items | 11 items (2 diagnostics) |
| Sales Performance sidebar | 16 items | 17 items (Target Reconciliation) |

- Child tables (Commission Rule, Slab, Contributor) were removed from the sidebar; they remain
  reachable through Commission Plan.
- The full report catalogue stays in the workspace cards; the sidebar keeps the common
  workflows.
- The main workspace is restricted to System Manager, Commission Manager, Accounts Manager and
  Sales Manager. Sales Performance roles keep their own workspace.
- The Sales Credit Governance workspace and sidebar display **Sales Credit Reports &
  Reconciliation**; the module, DocTypes and paths are unchanged.
- `Commission Management Onboarding` (Module Onboarding) has five steps: settings, plan,
  period, ledger review, target reconciliation.

## Verification performed on this host

| Check | Command | Result |
|---|---|---|
| Unit + report smoke tests | `python -m unittest tests.test_phase0_diagnostics_unit` | 16 tests OK |
| Syntax | `python -m py_compile` on every changed Python file | exit 0 |
| JSON fixtures | `ConvertFrom-Json` on 17 changed/added JSON files | all valid |
| Existing cost-resolver unit test | `python -m unittest tests.test_cost_resolver_unit` | 15 tests, 1 pre-existing error: its frappe stub has no `now_datetime` (unrelated to Phase 0) |

## Gates still to run on a bench

1. `bench --site <site> migrate` (new Report records, Module Onboarding, Workspace and Sidebar sync).
2. Open each new report as System Manager and as each allowed role; confirm columns and empty state.
3. Permission matrix: seller cannot open Target Reconciliation; Sales Manager can read the
   organization diagnostics but not approve a quota distribution without the target roles.
4. Create two overlapping Sales Position Assignments in a test site; the second must be rejected.
5. Submit a Quota Distribution with an unallocated child; it must be rejected. A complete
   60/40 group must pass.
6. `ruff check` and the Frappe semgrep rules on the changed files (neither tool is installed on
   this host).

## Rollback

- Reports: delete the report directories and run `bench migrate`.
- Navigation: revert the workspace/sidebar JSON files and run `bench migrate`.
- Onboarding: remove the `module_onboarding` and `onboarding_step` directories.
- Quota approval rule: revert the two-line engine/controller change. The rule only rejects a
  submit that was previously allowed; no data is rewritten.

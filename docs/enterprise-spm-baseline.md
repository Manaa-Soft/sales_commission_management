# Enterprise SPM Baseline (Phase 0)

Status: **collected.** Every Phase 0 gate is recorded below. Phase 0 is accepted when this document is reviewed.

- Collected: 2026-12-18, by the implementation agent, on site `manaa-soft`.
- Repository: `Manaa-Soft/sales_commission_management`.
- Implementation branch: `feature/enterprise-spm-modular-monolith` (local only, not pushed).
- Base commit: `eec44b039d1b6c130bcac480b23bf75f50275c59` (`eec44b0`), tree `2e0dede30840a94b29384e5c715076af21d2ef1a`.
- Final branch HEAD: documentation-only commits on top of `eec44b0` (the exact SHA is reported in the Phase 0 review message - it changes whenever this document is amended, so it is not embedded here). `git diff eec44b0..HEAD` touches only this document (added) and the plan's one-line starting-branch change.
- Phase rule: no application-code changes during Phase 0. This document is the only committed change.

## 1. Source identity and tree-hash proof

Three identities must not be conflated:

| Identity | Commit | Tree |
|---|---|---|
| Baseline (application source of record) | `eec44b0` | `2e0dede30840a94b29384e5c715076af21d2ef1a` |
| Test source used on the VMS host | working tree reconstructed from `eec44b0` | `2e0dede30840a94b29384e5c715076af21d2ef1a` (verified) |
| Final branch HEAD (documentation added) | reported in the review message | differs from the baseline only in `docs/` |

The development host repository cannot reach GitHub (`git fetch` fails: no access rights), so the exact baseline commit does not exist as a git object there. The working tree was reconstructed from a local `git archive` of `eec44b0` for the 15 files that differ from the host checkout's HEAD (`843f2c2`), and verified by hashing, not by counting files:

```
git add -A && git write-tree
2e0dede30840a94b29384e5c715076af21d2ef1a
```

That equals `eec44b0^{tree}`. The 15 entries that `git status` reports on the host are the expected difference against the older host HEAD (13 modified, 2 added), exactly `git diff --name-status 843f2c2 eec44b0`. The duplicate plan document is local-only and does not exist on the host, so `git add -A` there staged exactly that delta.

The local branch is a different repository state, and the difference is documentation only:

```
$ git rev-parse HEAD
41f904ce945f7b1944aeba3ae2cf4f70ca105649
$ git rev-parse HEAD^{tree}
e9e81c30bbb7ad562463ba45a85b1e4c11a6c192
$ git rev-parse eec44b0^{tree}
2e0dede30840a94b29384e5c715076af21d2ef1a
$ git diff --stat eec44b0..HEAD
 docs/enterprise-spm-baseline.md            | 340 +++++++++++++++++++++++++++++++++++++
 docs/enterprise-spm-implementation-plan.md |   2 +-
 2 files changed, 341 insertions(+), 1 deletion(-)
$ git diff --name-status eec44b0..HEAD
A	docs/enterprise-spm-baseline.md
M	docs/enterprise-spm-implementation-plan.md
```

So: the application source under test is exactly `eec44b0`, and the branch adds documentation only. The working-tree equivalence claim applies to the VMS test checkout, not to the local branch HEAD.

Repository state at acceptance:

- Branch `feature/enterprise-spm-modular-monolith` is local only and has not been pushed. It tracks `origin/feature/improvment_commission` and is 2 commits ahead (the docs start commit and this baseline commit).
- The only untracked file is `docs/AI_AGENT_ENTERPRISE_SPM_IMPLEMENTATION_PLAN.md`, an intentionally retained duplicate of the tracked plan (identical except its starting-branch line).
- No application code changed in Phase 0.

## 2. Environment fingerprint

### Development host (tests, static checks, workflow counts)

| Fact | Value |
|---|---|
| Host | VMS, `192.168.1.15`, Ubuntu, Linux `7.0.0-44-generic` x86_64 |
| Bench | `/home/Manaa-soft/frappe-bench` |
| Site | `manaa-soft` (database `_ba1ef4d9eadfa2d1`) |
| Python | 3.14.2 (bench virtualenv) |
| Database | MariaDB 10.11.14 |
| Frappe | `17.0.0-dev` (`83da1db0d4f`) |
| ERPNext | `17.0.0-dev` (`f6354cbcbf`) |
| HRMS | `17.0.0-dev` (`557e5b18`) |
| sales_commission_management | `0.1.1` |
| Redis | running (ports 6385, 6379, 13000) |

`bench version` errors on this bench (bench helper traceback), so app versions were read from the apps' `__version__` sources and git logs.

### Authoring host

Windows 10.0.19045, Python 3.13.4.

## 3. Application inventory

All 29 DocTypes belong to the single Frappe module `Sales Commission Management`:

- 6 submittable: Commission Accrual Batch, Commission Entry, Commission Payout Event, Commission Plan Version, Commission Settlement, Sales Credit Event.
- 9 child tables: Commission Account Mapping, Commission Accrual Batch Item, Commission Collection Event, Commission Contributor, Commission Rule, Commission Settlement Item, Commission Slab, Commission Target, Commission Target Achievement Detail.
- 1 single: Commission Settings.
- 13 standard documents, including the effective-dated organization model (Sales Position, Sales Position Assignment, Sales Organization Unit, Sales Organization Unit Membership, Sales Position Relationship, Sales Territory Alignment) and the target ledgers.

Other assets:

| Asset | Count |
|---|---|
| Script Reports | 31 |
| Dashboard Charts | 11 |
| Dashboard Chart Sources | 2 |
| Number Cards | 13 |
| Print Formats | 24 |
| Dashboards | 2 (Sales Commission Management, Commission Target Performance) |
| Workspaces | 1 |
| Sidebars | 1 |
| Whitelisted functions | 41 |
| Test modules | 55 |
| Patch entries | 15 |
| Scheduler jobs | daily: `recompute_period_slabs`, `enqueue_scheduled_target_achievement_refresh` |

The full per-DocType list (fields, kind, roles) and the whitelisted function names are reproducible with the inventory script recorded in the session log.

## 4. Full test-suite evidence

Command:

```
cd ~/frappe-bench
bench --site manaa-soft run-tests --app sales_commission_management
```

| Item | Value |
|---|---|
| Start | 2026-12-17T20:47:29Z |
| End | 2026-12-17T21:25:20Z (37 min 51 s) |
| Exit code | **0** |
| Total tests | **1096** |
| Failures | 0 |
| Errors | 0 |
| Skipped | 2 |
| Final summary | `OK (skipped=2)`; the last module block reported `Ran 694 tests in 0.582s - OK` |

Tooling: Frappe's built-in test runner from the app's Frappe (`17.0.0-dev`, `83da1db0d4f`) on Python 3.14.2.

Skipped tests (2), both pre-existing and unrelated to this branch:

| Test | Module | Reason |
|---|---|---|
| `test_concurrent_event_creation_mariadb` | `doctype/commission_payout_event/test_payout_lifecycle.py` | `skipTest("Concurrency test cleanup race condition in test environment")` |
| `test_concurrent_reversal_mariadb` | `doctype/commission_payout_event/test_payout_lifecycle.py` | Same |

No failures were recorded, so there was nothing to preserve as a baseline finding. The suite started on the restored baseline tree, and the tree was independently re-verified by hash (section 1) after it ran. The `ERROR CSSStyleDeclaration: Syntax Error in Property: box-shadow...` line that appears in the log is a browser/CSS console message from a test, not a test error - the run exited 0.

## 5. Static analysis

### Ruff

```
uvx ruff check .
```

- Tool: ruff 0.17.8 (via `uvx`).
- Exit status: 1 (findings).
- Result: **1313 findings**, 422 fixable with `--fix`.
- No ruff configuration ships with the app, so ruff defaults apply.
- Classification: pre-existing technical debt. Phase 2 restructuring must not reformat the application to chase these.

### Semgrep

```
cd ~/frappe-bench/apps/sales_commission_management
uvx semgrep scan --config /tmp/frappe-semgrep-rules/rules --json > /tmp/semgrep_repo.json
```

- Tool: semgrep 1.190.0 (via `uvx`).
- Rules: `github.com/frappe/semgrep-rules` (`rules/`), checked out at commit `81a6e3d47a328249e8ddf04c586e493dd5553002`. 39 Python rules.
- Scope: the whole app checkout at the verified baseline tree.
- Scanner execution errors: **0**. Findings: **95**, comprising 25 ERROR-severity findings and 70 WARNING-severity findings.
- Process exit status: **0**. Semgrep exits 0 for findings unless `--error` is passed, so the exit status does not summarize the findings. The JSON report is the artifact.

| Rule | Findings |
|---|---|
| missing-argument-type-hint | 51 |
| frappe-format-string-injection | 12 |
| frappe-modifying-but-not-committing-other-method | 12 |
| frappe-manual-commit | 9 |
| frappe-sql-format-injection | 8 |
| unchecked-frappe-permission-call | 1 |
| overusing-args | 1 |
| frappe-translation-python-splitting | 1 |

By area: `doctype/` 46, `target_performance.py` 19, `target_progress.py` 15, `payout/` 6, `plan_versioning.py` 5, other package modules 4. These are recorded as baseline findings, not repaired.

**Security triage required before Phase 2:** the 12 `frappe-format-string-injection` and 8 `frappe-sql-format-injection` findings are not automatically exploitable, but they are not dismissed either. Each needs a code and data-flow review. Every finding is preserved in Appendix A.

## 6. Workflow snapshots

Site `manaa-soft`, read-only queries (no writes). **Counts are time-dependent**; the source tree hash above is not.

Provenance of every figure in this document:

- Section 6 tables and totals: database snapshot at **2026-12-17T21:27:33Z**.
- Commission Settings values (ledger flag off, no cutovers, `snapshot_required_from = 2026-12-14`): read at **2026-12-17T21:45:28Z**.
- An earlier provisional collection had 318 submitted invoices; it is superseded by the snapshot above. Between the two collections one more Sales Invoice was submitted (318 to 319 rows, +1,000.00), which shows why the timestamp matters.
- Sections 3 and 5 (inventory, ruff, semgrep) are static facts of the source tree, not database figures. Section 4 is the suite run of 2026-12-17T20:47:29Z to 21:25:20Z.

Commission ledger (submitted Commission Entry rows, 98 total):

| Status | Rows | Earned | Payable | Settled | Paid | Outstanding |
|---|---|---|---|---|---|---|
| Payable | 82 | 1,077,956.97 | 1,076,235.72 | 0 | 0 | 1,076,235.72 |
| Paid | 9 | 194,166.41 | 194,166.41 | 194,166.41 | 194,166.41 | 0 |
| Partially Paid | 2 | 41,385.26 | 41,385.26 | 31,046.38 | 31,046.38 | 10,338.88 |
| Earned | 4 | -36,997.19 | -39,970.26 | 0 | 0 | 0 |
| Adjusted | 1 | -641.50 | -641.50 | 0 | 0 | -641.50 |

The commission lifecycle is not payout completion: only 9 rows are Paid and 2 Partially Paid. 82 remain Payable and must not be reported as paid.

Settlement is not payout. 41 submitted settlements split 15 Settled (payable 267,183.05, paid 268,183.05) and 26 Submitted (payable 313,924.05, paid 69,998.21). The payout ledger holds 30 Payout events (375,904.76) and 12 Payout Reversals (37,723.50).

**Baseline observation:** the settled-settlement aggregate reports paid value exceeding payable value by 1,000.00. This requires document-level reconciliation before it is classified as an accounting defect or an aggregation artifact. No accounting data is changed in Phase 0.

Accrual is not demonstrated in production data: 1 accrual batch exists, 0 are submitted. This is a material limitation, not a passing control.

Periods: 1 open Commission Period (`CP-2026-0001`, 2026-01-01 to 2026-12-31).

Transactions (Sales Invoice):

| Docstatus | Return | Rows | Amount |
|---|---|---|---|
| 1 (submitted) | No | 319 | 15,272,428.34 |
| 1 (submitted) | Yes | 3 | -212,600.00 |
| 2 (cancelled) | No | 16 | 15,446.00 |
| 0 (draft) | No | 8 | 6,999.96 |

The 319 records are submitted non-return Sales Invoices. The 3 submitted returns are separate records, and the 16 cancelled invoices are neither.

Target progress versus actual sales: 42 progress events (40 Invoice Credit, 2 Return Reversal) with total credited value 0.0, against 15,272,428.34 of submitted non-return sales. These measure different things. The progress events record per-target credit movements, and the current target configuration on this site credits zero monetary value. Do not infer that actual sales should equal target credit.

Sales Credit Event ledger: 0 rows, and `enable_sales_credit_ledger` is 0 with no cutover date. The new ledger has never been active on this site, so there is no historical production credit to migrate.

## 7. Known limitations and unverified areas

- Sales credit ledger: no production data. Activation, cutover and rollback policy are untested outside test transactions.
- Accrual: no submitted accrual batch on the site.
- Sales credit source coverage: only Sales Invoice submit and cancel are wired and tested, for both event generation and reversal. POS Invoice, Delivery Note and Payment Entry are not. A return invoice (credit note) has no dedicated original-row mapping in the credit ledger.
- Performance Target is not yet a first-class DocType. The newer performance and incentive engines are calculation services, not complete workflows.
- Cross-version (v15/v16) verification is not covered by this baseline. The development site runs Frappe, ERPNext and HRMS `develop` at `17.0.0-dev`, so the baseline itself is v17-develop only. The v15/v16 compatibility matrix remains unverified.
- 1313 pre-existing ruff findings and 95 semgrep findings, listed above.
- Skipped tests (2) stay classified as skipped, not passed. See section 4.

## 8. Phase 0 acceptance status

| Gate | Status |
|---|---|
| Source fingerprint (commit and tree hash) | Passed |
| Environment fingerprint | Passed |
| Complete inventory | Passed |
| Static analysis recorded | Passed (ruff, semgrep) |
| Workflow evidence recorded | Passed |
| Full-suite result recorded | Passed (exit 0, 1096 tests, 2 skipped) |

Phase 0 is complete pending review of this document. No Phase 1 or implementation work starts before that review.

## Appendix A. Semgrep findings (all 95)

Rule, severity and every file location from the scan in section 5. A repeated location means several findings in one function (for example several untyped arguments).
### missing-argument-type-hint (WARNING) - 51 findings

- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_accrual_batch/commission_accrual_batch.py:679`
- `doctype/commission_period/commission_period.py:223`
- `doctype/commission_period/commission_period.py:223`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:1880`
- `doctype/commission_settlement/commission_settlement.py:2053`
- `doctype/commission_settlement/commission_settlement.py:2143`
- `doctype/commission_settlement/commission_settlement.py:2410`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `doctype/commission_settlement/commission_settlement.py:2462`
- `payout/status.py:790`
- `payout/status.py:822`
- `payout/status.py:865`
- `plan_versioning.py:363`
- `target_performance.py:4035`
- `target_performance.py:4071`
- `target_performance.py:4102`
- `target_performance.py:4102`
- `target_performance.py:4350`
- `target_performance.py:4350`
- `target_performance.py:4350`
- `target_performance.py:4777`
- `target_performance.py:5379`
- `target_performance.py:5386`
- `target_performance.py:5398`
- `target_performance.py:5410`
- `target_performance.py:5422`
- `target_performance.py:5436`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`
- `target_progress.py:2166`

### frappe-format-string-injection (ERROR) - 12 findings

- `doctype/commission_settlement/commission_settlement.py:2764`
- `doctype/commission_settlement/commission_settlement.py:2996`
- `payout/supplier_payment.py:478`
- `plan_versioning.py:244`
- `plan_versioning.py:264`
- `plan_versioning.py:535`
- `target_performance.py:1774`
- `target_performance.py:2844`
- `target_progress.py:517`
- `target_progress.py:523`
- `target_progress.py:2257`
- `target_progress.py:2266`

### frappe-modifying-but-not-comitting-other-method (ERROR) - 12 findings

- `doctype/commission_accrual_batch/commission_accrual_batch.py:227`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`
- `doctype/commission_settlement/commission_settlement.py:234`

### frappe-manual-commit (WARNING) - 9 findings

- `doctype/commission_payout_event/test_payout_lifecycle.py:699`
- `doctype/commission_payout_event/test_payout_lifecycle.py:720`
- `doctype/commission_payout_event/test_payout_lifecycle.py:748`
- `doctype/commission_payout_event/test_payout_lifecycle.py:832`
- `doctype/commission_payout_event/test_payout_lifecycle.py:865`
- `doctype/commission_payout_event/test_payout_lifecycle.py:893`
- `payout/test_supplier_payment.py:1241`
- `payout/test_supplier_payment.py:1274`
- `target_performance.py:4737`

### frappe-sql-format-injection (WARNING) - 8 findings

- `patches/backfill_commission_target_achievement_snapshot_fields.py:33`
- `patches/backfill_commission_target_achievement_snapshot_fields.py:52`
- `patches/backfill_commission_target_achievement_snapshot_fields.py:64`
- `patches/backfill_commission_target_achievement_snapshot_fields.py:74`
- `doctype/commission_entry/commission_entry.py:3395`
- `doctype/commission_entry/commission_entry.py:6481`
- `target_progress.py:2251`
- `target_progress.py:2363`

### unchecked-frappe-permission-call (ERROR) - 1 findings

- `target_performance.py:4279`

### overusing-args (WARNING) - 1 findings

- `target_performance.py:430`

### frappe-translation-python-splitting (WARNING) - 1 findings

- `plan_versioning.py:452`


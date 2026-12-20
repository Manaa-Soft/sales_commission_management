# Enterprise SPM Access Matrix

Phase 3 planning reference. It maps each record or function to who may see or act on it, and states how each rule is enforced today or what is still missing. Roles are not security by themselves: DocType permissions, record rules and server-side checks enforce access. Workspace visibility is navigation only.

## Roles

| Role | Purpose | Shipped by the app |
|---|---|---|
| Sales Performance User | Own performance results | Yes (fixture) |
| Sales Performance Manager | Team performance and target proposals | Yes (fixture) |
| Sales Organization Manager | Organization structure and alignment | Yes (fixture) |
| Commission Manager | Commission plans, ledger and settlement preparation | Referenced (existing role on sites) |
| Accounts Manager, Accounts User | Accounting execution and reconciliation | ERPNext roles |
| Sales Manager, Sales Person | Existing commission roles | ERPNext roles |
| System Manager | Administration | Frappe role |

## Matrix

| Record / function | Salesperson | Sales Manager | Commission Manager | Accounts User/Manager | System Manager | Enforced today by |
|---|---|---|---|---|---|---|
| Own performance results | Read | Read | Read if permitted | Normally no | Read | DocType permissions (planned: record rule on owner) |
| Team performance | No | Assigned hierarchy only | Read if permitted | No | Read | Enforced: effective-dated Reporting line, company-scoped. Unit members are visible only to the unit leader |
| Performance target setup | No | Propose | No unless assigned | No | Manage | DocType permissions |
| Commission plans and rules | No | No | Manage | Read as approved | Manage | DocType permissions |
| Commission Entry | Own summary only | Approved visibility | Manage | Read/reconcile | Manage | DocType permissions. **Gap**: a Sales Person can read another's entry by name |
| Settlement and payout | Own status only | No | Prepare | Execute | Manage | DocType permissions |
| Sales Credit Event | No raw ledger | Limited diagnostic | Read/reconcile | Read/report | Manage | DocType permissions (read-only for all listed roles) |
| Organization structure | Own profile | Read relevant scope | Read required scope | No | Manage | DocType permissions. **Gap**: needs company scoping in queries |
| Period close/reopen | No | Sign-off | Close | Approve | Override | Role checks in `commission_period.py` |
| Workspace Sales Commission Management | No | Visible | Visible | Manager only | Visible | Workspace roles (ADR-0008 decision 4) |
| Workspace Sales Performance | Visible | Visible | Visible | No | Visible | Workspace roles (Phase 3) |
| Workspace Sales Organization | No | No | Visible | No | Visible | Workspace roles (Phase 3) |
| Workspace Sales Credit Governance | No | No | Visible | No | Visible | Workspace roles (Phase 3) |

## Enforcement rules

1. Client-side fields are never authorization evidence. Every check runs on the server.
2. Manager visibility follows approved effective-dated relationships, not client filters. It follows the **Reporting** line (oversight), never Commission Roll-up (compensation), is **company-scoped** to the seat that grants it, and unit membership grants peer visibility only to the **unit leader** (least privilege).
3. Cross-company isolation is tested, not assumed. The same Sales Person in another company is not disclosed.
4. Guessing a document name must not grant access.

## Recorded policy notes

- **Unit membership**: ordinary members do not see each other's commission records. Only the unit leader's seat expands to unit members. This is a least-privilege decision and can be revisited only by an approved policy change.
- **Accounts User API**: `api.py` uses `is_commission_privileged()`, which excludes Accounts User, while the Commission Entry DocType grants Accounts User portfolio read. The summary APIs are therefore narrower than document access. This is recorded, tested, and not changed here (the shared helper governs other operations too).

## Required tests (Phase 3)

- Direct read, list query, report, API and export for each role.
- A salesperson cannot read another salesperson's Commission Entry or Sales Credit Event by name.
- Cross-company isolation.
- Manager access follows the intended date-aware hierarchy.

## Open work

- Performance results owner rule (own/team read on the achievement records).
- Organization company scoping in list queries (beyond the frozen attribution path).
- API policy for Accounts User (see Recorded policy notes).
- Every **Gap** row above is a record-level rule that still has to be implemented (`has_permission` or `permission_query_conditions`), together with its permission tests. They change record access, so each needs its own approved slice.

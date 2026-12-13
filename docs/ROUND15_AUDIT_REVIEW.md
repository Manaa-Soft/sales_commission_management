# Round 15 Audit Review

Independent code review of the Round 15 state (`91bd518` / functional `72dcbd0`)
against the five outstanding findings, following the Frappe code-review checklist
(correctness → security → performance → concurrency → readability → API compat →
testing). No ERPNext/MariaDB test execution was available; verification is static
plus `py_compile`.

## Verification summary

| # | Finding | Verified | Action taken |
|---|---------|----------|--------------|
| 1 | Payroll locking fail-closed | Yes | Fixed (fail-closed import + call) |
| 2 | Payroll allocation employee-level attribution | Yes | Documented (architectural; open for Round 16) |
| 3 | Mixed-invoice snapshot all-missing hole | Yes | Fixed (multi-invoice all-missing now throws) |
| 4 | Historical reconciliation fallback to current plan | Yes | Documented (open for Round 16) |
| 5 | Collection reconciliation frozen attribution | Yes | Documented (open for Round 16) |

All touched files compile cleanly (`python -m py_compile`).

---

## Finding 1 — Payroll locking must fail closed (FIXED)

**Location:** `sales_commission_management/.../payout/payroll_payment.py` ~L244-262.

**Before:** the lock helper was imported inside a `try/except Exception`, with
`lock_commission_settlements = None` on any import failure, and the call was
guarded by `if lock_commission_settlements is not None`. An import error (or
any exception during import) therefore silently disabled locking and the
disbursement proceeded unlocked — a check-then-act race on shared settlement
allocation identity.

**After:** direct import + unconditional call. Any import failure now propagates
and aborts the disbursement, matching the "fail closed" contract used elsewhere
in this module (e.g. `total_pe_net <= 0` throws).

**Residual risk:** locking is still acquired per salary-slip iteration after
`fraction_before`/`fraction_after` are already computed from `prior_pe_disbursed`
(L224-226). The fraction inputs are read *before* the lock; a concurrent
disbursement could change `prior_pe_disbursed` between read and lock. Locking
should be acquired earlier (before reading prior disbursed totals) to fully
close the race. Recommended for Round 16.

---

## Finding 2 — Payroll allocation is PE-wide, not employee-level (OPEN)

**Location:** `payroll_payment.py` L157-229 (fraction) and L331 (application).

**Evidence:** `current_pe_disbursed`, `total_pe_net`, `prior_pe_disbursed` are
all summed across the entire Payroll Entry (all salary slips). `fraction_before`
/ `fraction_after` / `incremental_fraction` are single scalars for the whole PE.
Then for every salary slip / settlement item:

```
amount = flt(item_amount) * incremental_fraction
```

So a partial bank disbursement of the PE (e.g. 60% of net pay) is assumed to
have paid 60% of *every* employee's commission, regardless of whether that
employee's salary was actually included in the disbursed bank rows. Employee-level
payment attribution is not established: the JE rows reference the Payroll Entry,
not individual employees/slips.

**Why it matters:** over/under-payout of individual beneficiaries; cumulative
`already_paid` caps limit total damage, but per-beneficiary pacing is wrong and
can defer or accelerate payouts incorrectly.

**Recommended fix (Round 16):** attribute the disbursed JE amount to individual
salary slips/employees. Options:
- Add per-employee disbursement rows (JE reference at slip level) and compute a
  per-slip fraction; or
- Resolve the bank rows to the subset of salary slips actually paid (by employee
  payable account / amount) and only generate payout events for those slips.

This is an accounting-correctness change requiring ERPNext/MariaDB integration
tests; not applied here.

---

## Finding 3 — Mixed-invoice snapshot all-missing hole (FIXED)

**Location:** `commission_entry.py` ~L1910-1957.

**Before:** the mixed-invoice guard was `if _any_snapshot and any(v is None ...)`,
so when *no* linked invoice carried a snapshot (`_any_snapshot == False`) the
check was skipped entirely, allowing a Delivery Note spanning multiple
snapshot-less invoices to proceed without frozen attribution (and, for On
Payment plans, the later `_requires_snapshot` check is the only gate).

**After:** for a Delivery Note with more than one linked invoice, an entirely
snapshot-less set now also throws. Single-invoice legacy DNs (no snapshot) are
preserved (legacy path), and On Payment single-invoice DNs remain gated by the
existing `_requires_snapshot` check.

**Residual risk:** the `_first_snap_si` selection prefers a snapshot-carrying
invoice; when none carry a snapshot it falls back to the last linked invoice,
and `_snapshot = _load_invoice_attribution(..., required=False)` returns None.
For multi-invoice DNs this is now blocked by the new guard. For single-invoice
legacy DNs, None attribution is intentional and downstream code must tolerate it
(it does, via `_effective_plan = plan` fallback at L2004).

---

## Finding 4 — Historical reconciliation fallback to current plan (OPEN)

**Location:** `commission_period.py` L233-262 (Delivery Note reconciliation) and
L308-332 (POS Invoice).

**Evidence:** In the DN loop, when `_si_snap` has no `plan` (no frozen
attribution), the code falls back to `get_applicable_commission_plans(...)` using
the invoice's *current* customer/group/territory/posting_date and uses the
winning plan's `earning_event`. This can misclassify an invoice as On Delivery
(or not) relative to its historical plan, e.g. after a plan change.

POS Invoice reconciliation (L308-332) uses only `get_applicable_commission_plans`
with no snapshot lookup at all.

**Recommended fix (Round 16):** mirror the DN snapshot path: load the frozen
snapshot; if it has a plan, use its `earning_event` (fail closed on
`_ambiguous_legacy`); if no snapshot exists, fail closed (throw) for invoices
that have any applicable plan, rather than silently using current eligibility.
POS Invoice reconciliation needs the same treatment (snapshot lookup; note POS
invoices may not carry the snapshot column — verify schema).

---

## Finding 5 — Collection reconciliation should use frozen attribution (OPEN)

**Location:** `commission_period.py` L368-420.

**Evidence:** For each payment allocation, plan eligibility is resolved via
`get_applicable_commission_plans(...)` on the live invoice (current plan), and
`_earning_event` from that plan drives the On Delivery delivery-required branch.
The DN commission entries are then matched by `source_row`. This is inconsistent
with the delivery-note reconciliation path (which prefers the frozen snapshot)
and can skip/require the wrong set of collection events after a plan change.

**Recommended fix (Round 16):** resolve `_earning_event` from the invoice's
frozen attribution snapshot (fail closed on ambiguous/missing for On Payment
plans), falling back to current plan only for genuine legacy invoices without a
snapshot, and document that fallback. Reuse the same helper as Finding 4 to
avoid divergence.

---

## Additional review notes (skill checklist)

- **Concurrency (§4):** `SELECT ... FOR UPDATE` usage in
  `_previously_paid_for_item` (supplier_payment.py L1148) and
  `lock_commission_settlement` (L1222) are PK-filtered, so no table lock.
  Good. But the payroll fraction read (Finding 1 residual) happens before
  locking — see above.
- **Correctness (§1):** `process_salary_slip_for_commission` is a no-op
  accrual recorder (L99-117); actual payout is at bank entry. This is an
  intentional design but the docstring should state it explicitly to avoid
  confusion. Minor.
- **Readability (§5):** `payroll_payment.py` mixes allocation arithmetic with
  DB reads and payout creation in one 260-line function; splitting the
  "disbursement fraction" computation into a pure helper would aid testing.
  Medium priority.
- **Testing (§7):** No regression test covers the all-missing snapshot case or
  the unlocked-import failure. Recommended additions for Round 16:
  - `test_payroll_locking_fail_closed` (monkeypatch supplier_payment import to
    raise; assert disbursement aborts).
  - `test_mixed_invoice_all_missing_snapshots` (DN over 2 snapshot-less SIs;
    assert throw).

## Conclusion

Findings 1 and 3 are closed with minimal, fail-closed hardening. Findings 2, 4,
and 5 remain open for Round 16 as recommended, with concrete fix directions
above. No accounting semantics were changed in this pass.

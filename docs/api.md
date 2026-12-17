# API Reference

## `get_commission_summary`

Whitelisted GET endpoint returning Commission Entry rows.

**Path:** `sales_commission_management.sales_commission_management.api.get_commission_summary`

**Parameters (all optional):**

| Param | Type | Description |
|---|---|---|
| sales_person | string | Filter by Sales Person name |
| from_date | date | Posting date lower bound |
| to_date | date | Posting date upper bound |
| status | string | Filter by entry status |
| company | string | Filter by company |

**Returns:** list of `Commission Entry` rows with fields:
`name`, `sales_invoice`, `posting_date`, `company`, `beneficiary_type`, `sales_person`, `sales_partner`, `item_code`, `commission_basis`, `commission_basis_amount`, `earned_commission`, `payable_amount`, `paid_amount`, `outstanding_amount`, `status`, `transaction_currency`, `company_currency`, `exchange_rate`.

**Example (client):**

```js
frappe.call({
  method: "sales_commission_management.sales_commission_management.api.get_commission_summary",
  args: { sales_person: "SP-001", from_date: "2026-01-01", to_date: "2026-01-31" },
  callback: (r) => console.log(r.message),
});
```

**Example (server):**

```python
from sales_commission_management.sales_commission_management.api import get_commission_summary
rows = get_commission_summary(sales_person="SP-001", from_date="2026-01-01")
```

## `get_commission_totals`

Whitelisted GET endpoint returning aggregated totals across matching entries.

**Path:** `sales_commission_management.sales_commission_management.api.get_commission_totals`

**Parameters (all optional):**

| Param | Type | Description |
|---|---|---|
| sales_person | string | Filter by Sales Person name |
| from_date | date | Posting date lower bound |
| to_date | date | Posting date upper bound |
| company | string | Filter by company |

**Returns:** object with `earned`, `paid`, `outstanding`, `count`.

**Example (client):**

```js
frappe.call({
  method: "sales_commission_management.sales_commission_management.api.get_commission_totals",
  args: { sales_person: "SP-001", from_date: "2026-01-01", to_date: "2026-01-31" },
  callback: (r) => console.log(r.message),
});
```

## `get_payout_status_for_settlement`

Whitelisted GET endpoint returning payout status for a Commission Settlement.

**Path:** `sales_commission_management.sales_commission_management.payout.status.get_payout_status_for_settlement`

**Parameters:**

| Param | Type | Description |
|---|---|---|
| settlement | string | Commission Settlement name |

**Returns:** payout status details for the settlement.

**Example (client):**

```js
frappe.call({
  method: "sales_commission_management.sales_commission_management.payout.status.get_payout_status_for_settlement",
  args: { settlement: "CS-2026-0001" },
  callback: (r) => console.log(r.message),
});
```

## Extending the API

Add new whitelisted functions in `api.py` with `@frappe.whitelist()`. Use `frappe.get_all` / `frappe.db` for reads; wrap writes in permission checks.

## Incentive engine modules (server-side API)

The performance and incentive engines are Python service modules, not whitelisted endpoints. Call them from server code or a bench console:

```python
from sales_commission_management.sales_commission_management import (
    credit_ledger,
    incentive_engine,
    incentive_governance,
    performance_engine,
    sales_credit,
)

events = sales_credit.build_primary_credit_events(
    source, measurement, contributors,
    credit_rule="R-1", credit_rule_version="CPV-1", credit_stream_key="STREAM-1",
)
sales_credit.validate_credit_ledger(events)

measured = performance_engine.measure_credit_basis(events, "Direct Sales Credit")
result = performance_engine.evaluate_target(target, measured)

pay = incentive_engine.compute_direct_commission(
    measured["amount"], 5.0, attainment_pct=result["attainment_pct"],
)
override = incentive_engine.compute_manager_override(rule, context)

evidence = incentive_governance.build_period_evidence(
    events, period, date_resolver=lambda event: "2026-03-15",
)
incentive_governance.verify_evidence_hash(evidence)

credit_ledger.persist_credit_event(events[0])
```

Key contracts:

- `sales_credit.EVENT_FIELDS` and `sales_credit.build_credit_event_key(event)` define the credit event identity.
- `performance_engine.MEASUREMENT_BASES` lists the supported measurement bases.
- `incentive_engine.compute_manager_override` returns the override amount and, in Share mode, the remaining subordinate commission.
- `incentive_governance.build_period_evidence` returns `ready_to_close` and an `evidence_hash` that binds every event fact.
- `credit_ledger.persist_credit_event` is idempotent by event identity and never commits by itself.


## Stage 2 (WIP)

Target progress ledger (Stage 2) exposes additional whitelisted functions for target performance reporting, achievement rebuild, and repair under `target_performance` and `target_progress` modules (e.g. `get_target_performance_details`, `rebuild_target_achievements`, `repair_invoice_target_progress_events`). These are intended for the desk reports/dashboard and should be invoked with appropriate role permissions. Dry-run reconciliation is available internally as `target_performance.dry_run_target_progress_reconciliation`.

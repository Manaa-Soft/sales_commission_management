# Sales Credit Return Handling - Design

Status: proposed (2026-12-19). Stage 7, plan step 8: "Add Sales Invoice return/credit-note handling with original source-row matching and quantity/amount reversals."

## Problem

A return (credit note) is a Sales Invoice with `is_return = 1` and `return_against = <original invoice>`. Its item rows carry `sales_invoice_item`, which points at the original invoice row.

Today the credit hook treats a return like any invoice: it builds credit events from the return's own snapshot with negative amounts. That creates a second, unrelated attribution instead of correcting the original one, so the original credit stands at full value and the return adds a new negative stream.

## Decisions

1. **A return never creates fresh primary credit.** When `is_return` and `return_against` are set, the hook reverses the original row's persisted credit events instead.
2. **Original source-row matching.** Each return row maps through `sales_invoice_item` to an original row. An unmapped row fails closed (no silent skip), because a return that cannot be attributed is not a correction.
3. **Proportional reversal, capped.** The ratio is the return row's company-currency base amount over the **original row's** base amount (the same basis the credit measures), never the sum of all credit events of the row, so multiple attribution streams cannot multiply the denominator. The ratio is applied to each original event independently, capped so the cumulative reversed amount never exceeds the original. Quantity follows the same ratio at UOM precision.
4. **Reversal is a linked event.** Each reversal references exactly one original (`reverses_event`) and carries the cumulative discriminator, so several partial returns of one original produce distinct, idempotent events. A return is idempotent **per original**: the reversal snapshot records the return document, and a replay of that return verifies the existing reversal instead of computing a new one (its cumulative discriminator would otherwise make the retry look new). The original row is locked (`SELECT ... FOR UPDATE`) and its reversal rows are then read with a locking read, so under REPEATABLE READ the balance is current and concurrent returns are serialized (the index on `reverses_event` gap-locks new reversals).
5. **Independent of the current flag or cutover.** Like cancellation, a return corrects persisted ledger facts whenever they exist. The generation flag and cutover govern new credit only.
6. **Standalone credit notes (no `return_against`) create no credit.** There is no original to correct, and inventing an attribution for them is out of scope.
7. **A return with its own posted credit reversals cannot be cancelled in this slice.** The reversal's immutable calculation snapshot records the return document, so another return against the same original does not block. Undoing a reversal would need a restore lifecycle that the primary-stream invariant does not yet support (a restored credit would double the stream). The cancel fails closed with a clear message, and the case is handled by a future approved design.
8. **Never pass `None` as a reversal amount.** `reverse_credit_event` reads `None` as "reverse the whole remaining balance", so a below-tolerance request is skipped, and a quantity-only original uses the quantity branch at UOM precision.

## Flow

```
Return SI on_submit
  is_return and return_against?
    no  -> standalone: nothing
    yes -> for each return item:
             original_row = item.sales_invoice_item   (missing -> throw)
             ratio        = return base_net_amount / original row base_net_amount
                            (quantity ratio when the row is quantity-only)
             accumulate the ratio per original row, capped at 1
           for each original row:
             for each original credit event of that row:
               lock the original event (FOR UPDATE)
               read its reversals with FOR UPDATE (current balance)
               if this return already reversed it -> skip (idempotent)
               requested = min(original x ratio, original - already_reversed)
               if requested exceeds precision:
                 reversal = reverse_credit_event(original, requested, already, ...)
                 persist_credit_event(reversal)      # linked, cumulative identity
```

## Invariants

- `original credit + sum(reversals) >= 0` for every original, in amount and quantity.
- A reversal matches its original on source, stream, recipient and currency (already enforced by the ledger validator).
- Return processing never edits or deletes an original event.
- Re-running the hook never duplicates a reversal.

## Edge cases

| Case | Behavior |
|---|---|
| Return of a row with no original credit events | Nothing to reverse; no event |
| Return larger than the original | Capped at the remaining balance |
| Several returns of one original | Distinct cumulative reversals, each capped |
| Return row without `sales_invoice_item` | Fails closed |
| Return in a different company | Impossible for the same original; the reversal copies the original's company |
| Original credited while the flag was on, flag now off | Still reversed |
| Return cancelled after reversals | Blocked (decision 7) |

## Tests

- Full return reverses the original to zero (amount and quantity) and keeps the original.
- Partial return reverses proportionally.
- Two partial returns produce distinct, capped reversals.
- Retry produces no duplicates.
- Unmapped return row fails closed.
- Return after the flag is disabled still reverses.
- Cancelling a return with reversals is blocked.
- Standalone credit note creates nothing.

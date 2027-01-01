"""Durable sales credit ledger (Stage 4/6 vertical slice).

Generates immutable Sales Credit Event rows from the frozen item attribution
snapshot of a submitted invoice, inside the invoice transaction:

- only frozen evidence is read - the snapshot's components, contributors and
  Stage 3 dimensions. Live territory, position or organization assignments are
  never resolved during submission;
- persistence is idempotent by event identity: a retry resolves the existing
  row, and a concurrent insert that hits the database uniqueness reloads the
  winner and verifies the immutable payload instead of trusting it;
- cancelling a source invoice never cancels a ledger row. It posts linked
  reversal events from the persisted originals (amount, quantity or both);
- the whole path is behind a feature flag. Disabled (the default) leaves the
  existing commission path exactly as it was. When enabled, only newly
  submitted supported source documents generate events; there is no backfill.

Commission Entry generation is deliberately out of scope: sales credit is an
attribution ledger, not a commission obligation.

Recorded limitation: the snapshot freezes the row's seller seats but not the
participant-to-position-assignment mapping, so persisted events carry no
position evidence and position-based manager roll-ups cannot yet be derived
from them. That mapping belongs to a later snapshot-schema slice.
"""

import json
import math

import frappe
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_commission_management import sales_credit
from sales_commission_management.sales_commission_management.utils import (
    currency_precision,
)

DOCTYPE = "Sales Credit Event"

_SETTINGS_DOCTYPE = "Commission Settings"
_ENABLE_FIELD = "enable_sales_credit_ledger"

_AMOUNT_FIELDS = (
    "credited_amount",
    "credited_quantity",
    "credit_split_pct",
    # Stored Float fields read back as 0.0 where a fresh event carries None.
    "cumulative_reversed_amount",
    "cumulative_reversed_quantity",
)


def _get(obj, fieldname, default=None):
    if obj is None:
        return default
    getter = getattr(obj, "get", None)
    if callable(getter):
        return getter(fieldname, default)
    return getattr(obj, fieldname, default)


def is_credit_ledger_enabled():
    return bool(frappe.db.get_single_value(_SETTINGS_DOCTYPE, _ENABLE_FIELD))


def should_generate_for(doc):
    """Feature flag decision for one source document.

    Disabled by default. When enabled, newly submitted supported source
    documents generate events; there is no historical backfill.
    """
    if not is_credit_ledger_enabled():
        return False
    posting_date = _get(doc, "posting_date")
    if not posting_date:
        frappe.throw(
            _("Sales credit requires the document posting date on {0}.").format(
                _get(doc, "name")
            )
        )
    return True


def build_credit_events_for_invoice(
    doc, snapshot=None, company_currency=None, precision=None
):
    """Credit events for one invoice, from its frozen snapshot only.

    The measurement is the item's net sales in company currency and its stock
    quantity. Components without contributors (for example the external
    partner pool) materialize no credit in this slice: a partner overlay is
    created only when a partner target or compensation exists.
    """
    from sales_commission_management.sales_commission_management.item_attribution import (
        load_item_attribution_snapshot,
    )

    precision = precision if precision is not None else currency_precision()
    snapshot = snapshot if snapshot is not None else load_item_attribution_snapshot(doc)
    if not snapshot:
        # Legacy snapshot (v6 or earlier): no credit is invented for it.
        return []
    if company_currency is None:
        company_currency = frappe.get_cached_value(
            "Company", _get(doc, "company"), "default_currency"
        )
    items = {_get(item, "name"): item for item in (_get(doc, "items") or [])}
    events = []
    for row_name in sorted(snapshot.get("items") or {}):
        row = snapshot["items"][row_name]
        item = items.get(row_name)
        if item is None:
            frappe.throw(
                _("Snapshot row {0} is not an invoice item.").format(row_name)
            )
        dimensions = row.get("dimensions") or {}
        # Seat evidence, not a credit policy. The mapping says which seat a
        # seller occupied; the recipient of each credit is still the frozen
        # contributor, and credit, quota and partner decisions come from their
        # own policies. A seat never makes a Reporting manager a recipient.
        seats = {}
        ambiguous = set()
        for seat in dimensions.get("seller_position_assignments") or []:
            participant = (seat.get("participant") or "").strip()
            if not participant:
                continue
            # Participant type is part of the organizational identity.
            identity = (seat.get("participant_type") or "Sales Person", participant)
            if identity in seats:
                ambiguous.add(identity)
            else:
                seats[identity] = seat

        def frozen_recipient(participant, on_date, _seats=seats, _ambiguous=ambiguous):
            """Seat evidence frozen with this row; never a live lookup."""
            identity = ("Sales Person", participant)
            if identity in _ambiguous:
                # No approved primary-seat policy: never pick one by order.
                frappe.throw(
                    _(
                        "Sales Person {0} holds several frozen seats on one row; "
                        "resolve the assignment before generating credit."
                    ).format(participant)
                )
            seat = _seats.get(identity)
            if not seat:
                return None
            return {
                "position": seat.get("position"),
                "position_assignment": seat.get("position_assignment"),
            }

        measurement = {
            "metric": "Net Sales",
            "amount": flt(_get(item, "base_net_amount")),
            "quantity": flt(_get(item, "stock_qty")),
            "currency": company_currency,
            "uom": _get(item, "stock_uom"),
        }
        from sales_commission_management.sales_commission_management import (
            stacked_credit_allocation as sca,
        )

        if sca.is_enabled():
            events.extend(
                sca.allocate_row_components(
                    {
                        "source_doctype": _get(doc, "doctype"),
                        "source_document": _get(doc, "name"),
                        "source_row": row_name,
                    },
                    measurement,
                    row.get("components") or [],
                    dimensions={
                        "company": _get(doc, "company"),
                        "region": dimensions.get("region"),
                        "item_code": row.get("item_code"),
                        "item_group": row.get("item_group"),
                        "customer": _get(doc, "customer"),
                    },
                    recipient_resolver=frozen_recipient,
                    on_date=_get(doc, "posting_date"),
                    precision=precision,
                )
            )
        else:
            for component in row.get("components") or []:
                contributors = component.get("contributors") or []
                if not contributors:
                    continue
                events.extend(
                    sales_credit.build_primary_credit_events(
                        {
                            "source_doctype": _get(doc, "doctype"),
                            "source_document": _get(doc, "name"),
                            "source_row": row_name,
                        },
                        measurement,
                        contributors,
                        credit_rule=component.get("rule"),
                        credit_rule_version=component.get("plan_version"),
                        credit_stream_key=component.get("attribution_id"),
                        dimensions={
                            "company": _get(doc, "company"),
                            "region": dimensions.get("region"),
                            "item_code": row.get("item_code"),
                            "item_group": row.get("item_group"),
                            "customer": _get(doc, "customer"),
                        },
                        partner_policy=sales_credit.PARTNER_POLICY_SHARED_PRIMARY,
                        # Frozen evidence only: no live position/assignment lookup.
                        recipient_resolver=frozen_recipient,
                        on_date=_get(doc, "posting_date"),
                        precision=precision,
                    )
                )
    return events


def _load_event(event_key, for_update=False):
    if for_update:
        # Locking read: after a duplicate-key race the winning row is
        # committed, but a plain read may not see it under the transaction's
        # snapshot, so read the row for update.
        rows = frappe.db.sql(
            "select * from `tabSales Credit Event` where event_key = %s for update",
            (event_key,),
            as_dict=True,
        )
        return rows[0] if rows else None
    rows = frappe.get_all(
        DOCTYPE,
        filters={"event_key": event_key},
        fields=["name"] + list(sales_credit.EVENT_FIELDS),
        limit_page_length=1,
    )
    return rows[0] if rows else None


def _snapshot_dict(value):
    if value in (None, ""):
        return None
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _verify_identical(existing, event, precision):
    tolerance = 0.5 * 10 ** -int(precision)
    for field in sales_credit.EVENT_FIELDS:
        if field == "event_key":
            continue
        expected = _get(event, field)
        actual = _get(existing, field)
        if field in _AMOUNT_FIELDS:
            if abs(flt(expected) - flt(actual)) <= tolerance:
                continue
        elif field == "calculation_snapshot":
            if _snapshot_dict(expected) == _snapshot_dict(actual):
                continue
        elif expected == actual:
            continue
        frappe.throw(
            _(
                "Credit event {0} already exists with a conflicting payload "
                "({1})."
            ).format(event.get("event_key"), field)
        )


def persist_credit_event(event, precision=None):
    """Idempotently persist one credit event; returns the document name."""
    precision = precision if precision is not None else currency_precision()
    event_key = _get(event, "event_key")
    if not event_key:
        frappe.throw(_("Cannot persist a credit event without an identity."))
    existing = _load_event(event_key)
    if existing:
        _verify_identical(existing, event, precision)
        return existing.get("name")
    safe_key = "".join(ch for ch in (event_key or "") if ch.isalnum())[:12]
    savepoint = "sales_credit_" + (safe_key or "evt")
    frappe.db.savepoint(savepoint)
    try:
        payload = dict(event, doctype=DOCTYPE)
        if isinstance(payload.get("calculation_snapshot"), (dict, list)):
            payload["calculation_snapshot"] = json.dumps(
                payload["calculation_snapshot"], sort_keys=True, default=str
            )
        credit = frappe.get_doc(payload)
        credit.flags.ignore_permissions = True
        credit.insert()
        credit.submit()
        return credit.name
    except frappe.DuplicateEntryError:
        # A concurrent transaction won the unique identity: reload it (current
        # read) and verify its immutable payload instead of trusting it.
        frappe.db.rollback(save_point=savepoint)
        existing = _load_event(event_key, for_update=True)
        if not existing:
            raise
        _verify_identical(existing, event, precision)
        return existing.get("name")


def create_sales_credit_events(doc, method=None):
    """Sales Invoice on_submit: persist credit events in the same transaction."""
    if _is_return(doc):
        # A return corrects the original credit, it never creates new primary
        # credit (docs/design/return-credit-handling.md).
        create_return_credit_events(doc)
        return
    if not should_generate_for(doc):
        return
    # Ensure the V7 attribution snapshot exists independently of the Commission
    # engine, so Sales Credit does not depend on Commission generation.
    from sales_commission_management.sales_commission_management.item_attribution import (
        ensure_item_attribution_snapshot,
    )
    ensure_item_attribution_snapshot(doc)
    for event in build_credit_events_for_invoice(doc):
        persist_credit_event(event)


def _is_return(doc):
    return bool(_get(doc, "is_return") or _get(doc, "return_against"))


def _load_source_events(source_doctype, source_document, source_row):
    return frappe.get_all(
        DOCTYPE,
        filters={
            "source_doctype": source_doctype,
            "source_document": source_document,
            "source_row": source_row,
            "event_type": sales_credit.EVENT_TYPE_CREDIT,
        },
        fields=["name"] + list(sales_credit.EVENT_FIELDS),
        order_by="creation asc",
    )


_REQUIRED_REVERSAL_SNAPSHOT_FIELDS = (
    "reverses_event",
    "reason",
    "original_credited_amount",
    "original_credited_quantity",
    "already_reversed",
    "already_reversed_quantity",
    "reversed_amount",
    "reversed_quantity",
    "remaining_balance",
    "balance_unit",
)


_SNAPSHOT_REQUIRED_NUMBERS = (
    "original_credited_amount",
    "original_credited_quantity",
    "already_reversed",
    "already_reversed_quantity",
    "remaining_balance",
)
_SNAPSHOT_NON_NEGATIVE = (
    "already_reversed",
    "already_reversed_quantity",
    "reversed_amount",
    "reversed_quantity",
)


def _snapshot_number(snapshot, field, optional=False):
    """One snapshot number, strictly typed: no None-as-zero, no booleans."""
    value = snapshot.get(field)
    if value is None:
        if optional:
            return None
        frappe.throw(_("The reversal snapshot field {0} is missing.").format(field))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        frappe.throw(_("The reversal snapshot field {0} is not a number.").format(field))
    number = flt(value)
    if not math.isfinite(number):
        frappe.throw(
            _("The reversal snapshot field {0} is not a finite number.").format(field)
        )
    if field in _SNAPSHOT_NON_NEGATIVE and number < 0:
        frappe.throw(_("The reversal snapshot field {0} is negative.").format(field))
    return number


def _verify_existing_return_reversal(row, original, ratio, tolerance, expected_reason):
    """Verify a replay against the reversal's frozen snapshot.

    The live aggregate balance is irrelevant here: a later return may already
    have changed it. The snapshot records this return's own historical
    calculation and is validated on its own unit (amount or quantity).
    """
    snapshot = _snapshot_dict(_get(row, "calculation_snapshot")) or {}
    missing = [
        field for field in _REQUIRED_REVERSAL_SNAPSHOT_FIELDS if field not in snapshot
    ]
    if missing:
        frappe.throw(
            _("A return reversal snapshot is incomplete (missing {0}).").format(
                ", ".join(missing)
            )
        )
    if snapshot.get("reverses_event") != _get(original, "event_key"):
        frappe.throw(_("The reversal snapshot references a different original event."))
    if snapshot.get("reason") != expected_reason:
        frappe.throw(_("The reversal belongs to a different return."))

    numeric = {
        field: _snapshot_number(snapshot, field) for field in _SNAPSHOT_REQUIRED_NUMBERS
    }
    numeric["reversed_amount"] = _snapshot_number(
        snapshot, "reversed_amount", optional=True
    )
    numeric["reversed_quantity"] = _snapshot_number(
        snapshot, "reversed_quantity", optional=True
    )

    original_amount = abs(flt(_get(original, "credited_amount")))
    original_quantity = abs(flt(_get(original, "credited_quantity")))
    original_pct = flt(_get(original, "credit_split_pct"))
    quantity_tolerance = sales_credit._quantity_tolerance()
    if abs(numeric["original_credited_amount"] - original_amount) > tolerance:
        frappe.throw(_("A return reversal snapshot names another original amount."))
    if (
        abs(numeric["original_credited_quantity"] - original_quantity)
        > quantity_tolerance
    ):
        frappe.throw(_("A return reversal snapshot names another original quantity."))

    if original_amount > tolerance:
        frozen_amount = numeric["reversed_amount"]
        if frozen_amount is None or numeric["reversed_quantity"] is not None:
            frappe.throw(
                _("An amount reversal snapshot must record only a reversed amount.")
            )
        frozen_before = numeric["already_reversed"]
        expected = min(
            original_amount * ratio, max(original_amount - frozen_before, 0.0)
        )
        cumulative = frozen_before + frozen_amount
        expected_split = -original_pct * frozen_amount / original_amount
        quantity = abs(flt(_get(row, "credited_quantity")))
        # The quantity follows the amount proportionally, or - only when this
        # reversal exhausts the remaining amount - clears what is outstanding.
        exhausts_amount = (
            abs(frozen_amount - max(original_amount - frozen_before, 0.0))
            <= tolerance
        )
        quantity_consistent = abs(
            quantity - original_quantity * frozen_amount / original_amount
        ) <= quantity_tolerance or (
            exhausts_amount
            and abs(
                quantity
                - max(original_quantity - numeric["already_reversed_quantity"], 0.0)
            )
            <= quantity_tolerance
        )
        checks = [
            snapshot.get("balance_unit") == "Amount",
            abs(frozen_amount - expected) <= tolerance,
            abs(abs(flt(_get(row, "credited_amount"))) - frozen_amount) <= tolerance,
            flt(_get(row, "credited_amount"))
            * flt(_get(original, "credited_amount"))
            <= 0,
            abs(flt(_get(row, "cumulative_reversed_amount")) - cumulative)
            <= tolerance,
            abs(numeric["remaining_balance"] - (original_amount - cumulative))
            <= tolerance,
            abs(flt(_get(row, "credit_split_pct")) - expected_split) <= tolerance,
            quantity_consistent,
        ]
    else:
        frozen_quantity = numeric["reversed_quantity"]
        if frozen_quantity is None or numeric["reversed_amount"] is not None:
            frappe.throw(
                _("A quantity reversal snapshot must record only a reversed quantity.")
            )
        frozen_before = numeric["already_reversed_quantity"]
        expected = min(
            original_quantity * ratio, max(original_quantity - frozen_before, 0.0)
        )
        cumulative = frozen_before + frozen_quantity
        expected_split = (
            -original_pct * frozen_quantity / original_quantity
            if original_quantity
            else 0.0
        )
        checks = [
            snapshot.get("balance_unit") == "Quantity",
            abs(frozen_quantity - expected) <= quantity_tolerance,
            abs(abs(flt(_get(row, "credited_quantity"))) - frozen_quantity)
            <= quantity_tolerance,
            flt(_get(row, "credited_quantity"))
            * flt(_get(original, "credited_quantity"))
            <= 0,
            abs(flt(_get(row, "cumulative_reversed_quantity")) - cumulative)
            <= quantity_tolerance,
            abs(numeric["remaining_balance"] - (original_quantity - cumulative))
            <= quantity_tolerance,
            abs(flt(_get(row, "credit_split_pct")) - expected_split) <= tolerance,
            abs(flt(_get(row, "credited_amount"))) <= tolerance,
        ]
    if not all(checks):
        frappe.throw(
            _(
                "The existing reversal of {0} contradicts its frozen snapshot "
                "or the return ratio."
            ).format(_get(original, "event_key"))
        )


def _reversed_totals(original_key):
    rows = frappe.get_all(
        DOCTYPE,
        filters={"reverses_event": original_key},
        fields=["credited_amount", "credited_quantity"],
    )
    already_amount = sum(abs(flt(row.get("credited_amount"))) for row in rows)
    already_quantity = sum(abs(flt(row.get("credited_quantity"))) for row in rows)
    return already_amount, already_quantity


def _lock_source_event(original_name):
    """Serialize one original event's cumulative reversed balance.

    Row-level FOR UPDATE lock on the original: every return reversing this
    event waits here, so the balance read afterwards is never stale.
    """
    frappe.db.sql(
        "select name from `tabSales Credit Event` where name=%s for update",
        (original_name,),
    )


def _locked_reversed_totals(original_key):
    """Current locking read of one original's reversals.

    A plain read after acquiring the original's lock could still use the
    transaction's earlier snapshot (REPEATABLE READ), so the balance is read
    with FOR UPDATE, which also gap-locks new reversals until this commits.
    """
    rows = frappe.db.sql(
        "select name, event_key, event_type, reverses_event, credited_amount, "
        "credited_quantity, credit_split_pct, cumulative_reversed_amount, "
        "cumulative_reversed_quantity, calculation_snapshot "
        "from `tabSales Credit Event` where reverses_event = %s for update",
        (original_key,),
        as_dict=True,
    )
    already_amount = sum(abs(flt(row.get("credited_amount"))) for row in rows)
    already_quantity = sum(abs(flt(row.get("credited_quantity"))) for row in rows)
    return already_amount, already_quantity, rows


def _original_invoice_row(item):
    """The original invoice row a return row corrects, across source doctypes."""
    return (
        _get(item, "sales_invoice_item")
        or _get(item, "si_detail")
        or _get(item, "pos_invoice_item")
    )


def _original_row_measure(original_row, source_doctype="Sales Invoice"):
    item_doctype = (
        "POS Invoice Item" if source_doctype == "POS Invoice" else "Sales Invoice Item"
    )
    return frappe.db.get_value(
        item_doctype,
        original_row,
        ["base_net_amount", "stock_qty", "qty"],
        as_dict=True,
    )


def _return_ratio(return_item, original_measure):
    """Return fraction of one original row, on the credit's own basis.

    The credit measures the row in company currency (``base_net_amount``), so
    the return is measured the same way - never the transaction-currency
    ``net_amount`` against a company-currency credit. A quantity-only row uses
    quantities.
    """
    original_amount = abs(flt(_get(original_measure, "base_net_amount")))
    if original_amount > 0:
        return min(
            abs(flt(_get(return_item, "base_net_amount"))) / original_amount, 1.0
        )
    original_qty = abs(flt(_get(original_measure, "stock_qty"))) or abs(
        flt(_get(original_measure, "qty"))
    )
    if original_qty > 0:
        return_qty = abs(flt(_get(return_item, "stock_qty"))) or abs(
            flt(_get(return_item, "qty"))
        )
        return min(return_qty / original_qty, 1.0)
    return 0.0


def create_return_credit_events(doc):
    """Reverse the original row's credit for a return (credit note).

    Not gated by the feature flag or cutover: persisted ledger facts are
    corrected whatever the current generation settings say. An unmapped return
    row fails closed. The ratio comes from the original row's frozen
    measurement, and it is applied to every original credit event of the row
    independently, with the original row locked so concurrent returns cannot
    both read the same reversed balance.
    """
    return_against = _get(doc, "return_against")
    if not return_against:
        # Standalone credit note: no original to correct, no credit invented.
        return
    precision = currency_precision()
    tolerance = 0.5 * 10 ** -int(precision)
    quantity_tolerance = 0.5 * 10 ** -sales_credit.QUANTITY_PRECISION
    ratio_by_row = {}
    for item in _get(doc, "items") or []:
        original_row = _original_invoice_row(item)
        if not original_row:
            frappe.throw(
                _(
                    "Return row {0} is not mapped to an original invoice row; "
                    "credit reversal requires the original row."
                ).format(_get(item, "name") or _get(item, "idx"))
            )
        ratio = _return_ratio(
            item,
            _original_row_measure(original_row, _get(doc, "doctype")),
        )
        if ratio <= 0:
            continue
        ratio_by_row[original_row] = min(ratio_by_row.get(original_row, 0.0) + ratio, 1.0)

    for original_row in sorted(ratio_by_row):
        ratio = ratio_by_row[original_row]
        for original in _load_source_events(
            _get(doc, "doctype"), return_against, original_row
        ):
            # Serialize this original's cumulative reversed balance.
            _lock_source_event(_get(original, "name"))
            (
                already_amount,
                already_quantity,
                reversal_rows,
            ) = _locked_reversed_totals(original["event_key"])
            # A return is idempotent per original: if this return already
            # reversed this event, verify that reversal and never reverse it
            # again (the cumulative discriminator would make the retry a
            # "new" event otherwise).
            own_reason = "Return {0}".format(_get(doc, "name"))
            original_amount = abs(flt(_get(original, "credited_amount")))
            original_quantity = abs(flt(_get(original, "credited_quantity")))
            own_rows = [
                row
                for row in reversal_rows
                if (
                    (_snapshot_dict(_get(row, "calculation_snapshot")) or {}).get(
                        "reason"
                    )
                    or ""
                )
                == own_reason
            ]
            if len(own_rows) > 1:
                frappe.throw(
                    _(
                        "Multiple reversals exist for original {0} by return {1}."
                    ).format(_get(original, "event_key"), _get(doc, "name"))
                )
            if len(own_rows) == 1:
                _verify_existing_return_reversal(
                    own_rows[0], original, ratio, tolerance, own_reason
                )
                continue
            requested_amount = min(
                original_amount * ratio, original_amount - already_amount
            )
            requested_quantity = min(
                original_quantity * ratio, original_quantity - already_quantity
            )
            if requested_amount > tolerance:
                reversal = sales_credit.reverse_credit_event(
                    original,
                    reversed_amount=requested_amount,
                    already_reversed=already_amount,
                    already_reversed_quantity=already_quantity,
                    reason=own_reason,
                    precision=precision,
                    source_doctype=_get(doc, "doctype"),
                    source_document=_get(doc, "name"),
                )
            elif original_amount <= tolerance and requested_quantity > quantity_tolerance:
                reversal = sales_credit.reverse_credit_event(
                    original,
                    reversed_quantity=requested_quantity,
                    already_reversed_quantity=already_quantity,
                    reason=own_reason,
                    precision=precision,
                    source_doctype=_get(doc, "doctype"),
                    source_document=_get(doc, "name"),
                )
            else:
                # Below precision (or nothing left): never reverse a balance by
                # accident, and never pass None - it means "reverse everything".
                continue
            persist_credit_event(reversal, precision=precision)


def _ensure_return_cancel_allowed(doc, method=None):
    """A return with its own posted credit reversals cannot be cancelled.

    Only reversals created by *this* return block it: the reversal's immutable
    calculation snapshot records the return document. Undoing a reversal would
    need a restore lifecycle that the primary-stream invariant does not yet
    support, so this fails closed instead.
    """
    return_against = _get(doc, "return_against")
    if not return_against:
        return
    own_reason = "Return {0}".format(_get(doc, "name"))
    for item in _get(doc, "items") or []:
        original_row = _original_invoice_row(item)
        if not original_row:
            continue
        for original in _load_source_events(
            _get(doc, "doctype"), return_against, original_row
        ):
            rows = frappe.get_all(
                DOCTYPE,
                filters={"reverses_event": original["event_key"]},
                fields=["name", "calculation_snapshot"],
            )
            for row in rows:
                snapshot = _snapshot_dict(_get(row, "calculation_snapshot")) or {}
                if (snapshot.get("reason") or "") == own_reason:
                    frappe.throw(
                        _(
                            "Return {0} has posted credit reversals; cancelling it is "
                            "not supported. Resolve the credit manually."
                        ).format(_get(doc, "name"))
                    )


def reverse_sales_credit_events(doc, method=None):
    """Sales Invoice on_cancel: post linked reversals, never touch originals.

    Deliberately NOT gated by the feature flag or cutover date: those govern
    new event generation. Once credit is persisted it must be corrected when
    its source is cancelled, whatever the current configuration says - a flag
    flip or a moved cutover must never strand credit on a cancelled invoice.
    With no persisted events this is a no-op.
    """
    if _is_return(doc):
        _ensure_return_cancel_allowed(doc)
    precision = currency_precision()
    tolerance = 0.5 * 10 ** -int(precision)
    originals = frappe.get_all(
        DOCTYPE,
        filters={
            "source_doctype": _get(doc, "doctype"),
            "source_document": _get(doc, "name"),
            "event_type": sales_credit.EVENT_TYPE_CREDIT,
        },
        fields=["name"] + list(sales_credit.EVENT_FIELDS),
        order_by="creation asc",
    )
    for original in originals:
        reversals = frappe.get_all(
            DOCTYPE,
            filters={"reverses_event": _get(original, "event_key")},
            fields=["credited_amount", "credited_quantity"],
        )
        already_amount = sum(abs(flt(row.get("credited_amount"))) for row in reversals)
        already_quantity = sum(
            abs(flt(row.get("credited_quantity"))) for row in reversals
        )
        remaining_amount = abs(flt(_get(original, "credited_amount"))) - already_amount
        remaining_quantity = (
            abs(flt(_get(original, "credited_quantity"))) - already_quantity
        )
        if remaining_amount <= tolerance and remaining_quantity <= tolerance:
            continue
        reversal = sales_credit.reverse_credit_event(
            original,
            already_reversed=already_amount,
            already_reversed_quantity=already_quantity,
            reason="Source document cancelled",
            precision=precision,
        )
        persist_credit_event(reversal, precision=precision)

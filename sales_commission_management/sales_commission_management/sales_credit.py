"""Sales Credit Engine (Stage 4 of the incentive architecture plan).

A sale is a fact; sales credit is an attribution. This module turns the frozen
contributor allocation of an invoice item row into immutable credit events -
never the other way around: no credit event changes the invoice, and company
actual sales count a source row once regardless of how many recipients share
credit.

Direct and split seller credit live in the exclusive ``PRIMARY_SELLER`` pool:
per allocation stream the splits total 100%. A Sales Partner participates by
explicit policy: ``ADDITIVE_OVERLAY`` grants an independent ``PARTNER_OVERLAY``
credit (it does not consume the seller total), ``SHARED_PRIMARY`` puts the
partner inside the same exclusive allocation. Manager credit is a derived,
controlled roll-up: it never becomes primary credit, it stays traceable to the
event it derives from, and it only follows ``Commission Roll-up``
relationships - HR reporting never grants credit.

Recipient identity is ``recipient_type`` (Sales Person / Sales Partner /
Position / Team) + ``recipient_id``: the concrete encoding of the plan's
Participant | Position | Team, keeping a Sales Person and a Sales Partner with
the same name distinguishable.

Every event carries a deterministic identity hash over the contract's identity
fields, so reprocessing a source never duplicates an event while a genuinely
different credit (recipient, pool, stream, event type, ...) never collides.
Reversals reference exactly one original event and are its signed inverse at
accounting precision; a partial reversal records its remaining balance and the
cumulative reversed amount, which keeps successive partial corrections distinct
while replaying the same one stays idempotent. Amounts and quantities are frozen
at the site-wide accounting precision (the same precision as the GL).
"""

import hashlib
import json
import math

import frappe
from frappe import _
from frappe.utils import flt

CREDIT_TYPE_DIRECT = "Direct"
CREDIT_TYPE_SPLIT = "Split"
CREDIT_TYPE_TEAM_ROLLUP = "Team Roll-up"
CREDIT_TYPE_MANAGEMENT_ROLLUP = "Management Roll-up"
CREDIT_TYPE_PARTNER_OVERLAY = "Partner Overlay"
CREDIT_TYPE_SPECIALIST_OVERLAY = "Specialist Overlay"

CREDIT_POOL_PRIMARY = "PRIMARY_SELLER"
CREDIT_POOL_TEAM_ROLLUP = "TEAM_ROLLUP"
CREDIT_POOL_PARTNER_OVERLAY = "PARTNER_OVERLAY"
CREDIT_POOL_SPECIALIST_OVERLAY = "SPECIALIST_OVERLAY"

PARTNER_POLICY_ADDITIVE_OVERLAY = "ADDITIVE_OVERLAY"
PARTNER_POLICY_SHARED_PRIMARY = "SHARED_PRIMARY"

EVENT_TYPE_CREDIT = "Credit"
EVENT_TYPE_REVERSAL = "Reversal"

# Fields every persisted credit event carries, in contract order.
EVENT_FIELDS = (
    "source_doctype",
    "source_document",
    "source_row",
    "credit_rule",
    "credit_rule_version",
    "rollup_policy_version",
    "credit_type",
    "credit_pool",
    "recipient_type",
    "recipient_id",
    "position",
    "position_assignment",
    "company",
    "region",
    "item_code",
    "item_group",
    "customer",
    "metric",
    "credit_split_pct",
    "credited_quantity",
    "credited_amount",
    "currency",
    "uom",
    "credit_stream_key",
    "event_type",
    "derived_from_credit_event",
    "reverses_event",
    "cumulative_reversed_amount",
    "cumulative_reversed_quantity",
    "event_key",
    "calculation_snapshot",
)

# Identity hash input: the same credit under the same frozen policy is one
# event, even after reprocessing. Amounts and snapshots are deliberately not
# part of it - a changed amount is a different event only through its stream
# or event type, never through silent mutation.
IDENTITY_FIELDS = (
    "source_doctype",
    "source_document",
    "source_row",
    "credit_rule_version",
    "rollup_policy_version",
    "recipient_type",
    "recipient_id",
    "position_assignment",
    "credit_pool",
    "credit_type",
    "metric",
    "credit_stream_key",
    "event_type",
    "derived_from_credit_event",
    "reverses_event",
    # Discriminator for successive partial corrections of one original: the
    # cumulative reversed amount/quantity after this event (None on credits).
    # Without it two different partials would share one identity.
    "cumulative_reversed_amount",
    "cumulative_reversed_quantity",
)

# Quantity is not money: it is rounded and compared at UOM precision, never at
# the GL currency precision (a 0.004 kg difference is real, a 0.004 cent is not).
QUANTITY_PRECISION = 6

_CUMULATIVE_FIELDS = ("cumulative_reversed_amount", "cumulative_reversed_quantity")

_SALES_PERSON = "Sales Person"
_SALES_PARTNER = "Sales Partner"


def _get(obj, fieldname, default=None):
    if obj is None:
        return default
    getter = getattr(obj, "get", None)
    if callable(getter):
        return getter(fieldname, default)
    return getattr(obj, fieldname, default)


def _precision(precision=None):
    if precision is not None:
        return int(precision)
    from sales_commission_management.sales_commission_management.utils import (
        currency_precision,
    )

    return currency_precision()


def _tolerance(precision):
    """Half of the smallest accounting unit at ``precision`` decimals."""
    return 0.5 * 10 ** -int(precision)


def _quantity_tolerance():
    return 0.5 * 10 ** -QUANTITY_PRECISION


def _amount(value, precision):
    return flt(value, precision)


def _allocate_units(total, weights, precision):
    """Largest-remainder allocation so splits sum exactly to ``total``.

    Works in integer units of the accounting precision; a negative total (a
    return) is allocated on its absolute value and keeps its sign.
    """
    unit = 10 ** -int(precision)
    sign = -1 if flt(total) < 0 else 1
    total_units = round(abs(flt(total)) / unit)
    weight_total = sum(weights)
    if weight_total <= 0:
        frappe.throw(_("Cannot allocate credit over zero weights."))
    raw = [total_units * weight / weight_total for weight in weights]
    units = [math.floor(value) for value in raw]
    remaining = total_units - sum(units)
    order = sorted(
        range(len(weights)),
        key=lambda index: (raw[index] - units[index], index),
        reverse=True,
    )
    for step in range(remaining):
        units[order[step % len(order)]] += 1
    return [flt(sign * value * unit, precision) for value in units]


def _as_bool(value):
    """Strict flag: only real truthy flags, never the non-empty string "false"."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return value in (True, 1)


def _identity_value(value):
    """Normalize an identity value so equivalent representations hash alike.

    A row name that one code path produced as ``1`` and another as ``"1"`` is
    the same identity; ``None`` stays ``None`` (a missing value is not the
    string "None").
    """
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def build_credit_event_key(event):
    """Deterministic credit event identity (SHA-256 of canonical JSON)."""
    payload = {}
    for field in IDENTITY_FIELDS:
        value = _get(event, field)
        if field in _CUMULATIVE_FIELDS:
            # A persisted Float column reads back 0.0 where a fresh event has
            # None; both are the same identity, a non-zero value is distinct.
            value = flt(value)
        payload[field] = _identity_value(value)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _calculation_snapshot(event):
    snapshot = _get(event, "calculation_snapshot")
    if isinstance(snapshot, str):
        try:
            snapshot = json.loads(snapshot)
        except (TypeError, ValueError):
            return {}
    return snapshot or {}


def _base_event(
    source,
    dimensions,
    measurement,
    credit_rule,
    credit_rule_version,
    credit_stream_key,
):
    return {
        "source_doctype": _get(source, "source_doctype"),
        "source_document": _get(source, "source_document"),
        "source_row": _get(source, "source_row"),
        "credit_rule": credit_rule,
        "credit_rule_version": credit_rule_version,
        "rollup_policy_version": None,
        "company": _get(dimensions, "company"),
        "region": _get(dimensions, "region"),
        "item_code": _get(dimensions, "item_code"),
        "item_group": _get(dimensions, "item_group"),
        "customer": _get(dimensions, "customer"),
        "metric": _get(measurement, "metric") or "Net Sales",
        "currency": _get(measurement, "currency"),
        "uom": _get(measurement, "uom"),
        "credit_stream_key": credit_stream_key,
        "event_type": EVENT_TYPE_CREDIT,
        "position": None,
        "position_assignment": None,
        "derived_from_credit_event": None,
        "reverses_event": None,
        "cumulative_reversed_amount": None,
        "cumulative_reversed_quantity": None,
    }


def _validated_split(value):
    pct = flt(value)
    if not math.isfinite(pct) or pct < 0:
        frappe.throw(_("Contributor split percentage {0} is invalid.").format(value))
    return pct


def _allocation_row(contributor, partner_policy, recipient_resolver, on_date):
    """One recipient's requested allocation (pool, type and split)."""
    ctype = _get(contributor, "contributor_type") or _SALES_PERSON
    pct = _validated_split(_get(contributor, "allocated_percentage", 0))
    if ctype == _SALES_PERSON:
        recipient = _get(contributor, "sales_person")
        if not recipient:
            frappe.throw(_("Sales Person contributor is missing its Sales Person."))
        seat = (recipient_resolver(recipient, on_date) or {}) if recipient_resolver else {}
        return {
            "recipient_type": _SALES_PERSON,
            "recipient_id": recipient,
            "position": _get(seat, "position"),
            "position_assignment": _get(seat, "position_assignment"),
            "credit_pool": CREDIT_POOL_PRIMARY,
            "credit_type": None,  # Direct or Split, decided after allocation
            "credit_split_pct": pct,
            "contributor_type": ctype,
            "pool_code": _get(contributor, "pool_code"),
            "is_overlay": False,
        }
    if ctype == _SALES_PARTNER:
        partner = _get(contributor, "sales_partner")
        if not partner:
            frappe.throw(_("Sales Partner contributor is missing its Sales Partner."))
        shared = partner_policy == PARTNER_POLICY_SHARED_PRIMARY
        return {
            "recipient_type": _SALES_PARTNER,
            "recipient_id": partner,
            "position": None,
            "position_assignment": None,
            "credit_pool": CREDIT_POOL_PRIMARY if shared else CREDIT_POOL_PARTNER_OVERLAY,
            "credit_type": None if shared else CREDIT_TYPE_PARTNER_OVERLAY,
            "credit_split_pct": pct,
            "contributor_type": ctype,
            "pool_code": _get(contributor, "pool_code"),
            "is_overlay": not shared,
        }
    frappe.throw(_("Contributor type {0} is invalid.").format(ctype))


def build_primary_credit_events(
    source,
    measurement,
    contributors,
    credit_rule,
    credit_rule_version,
    credit_stream_key,
    dimensions=None,
    partner_policy=PARTNER_POLICY_ADDITIVE_OVERLAY,
    recipient_resolver=None,
    on_date=None,
    precision=None,
):
    """Credit events for one frozen contributor list (direct / split / partner).

    The primary pool must total exactly 100% within this stream. Partner rows
    follow ``partner_policy``: additive overlay credit is independent, shared
    primary credit competes inside the same exclusive 100%.
    """
    if partner_policy not in (
        PARTNER_POLICY_ADDITIVE_OVERLAY,
        PARTNER_POLICY_SHARED_PRIMARY,
    ):
        frappe.throw(_("Sales Partner policy {0} is invalid.").format(partner_policy))
    if not credit_rule_version:
        frappe.throw(_("Sales credit requires a frozen credit rule version."))
    if not credit_stream_key:
        frappe.throw(_("Sales credit requires a credit stream key."))
    precision = _precision(precision)
    on_date = on_date or _get(source, "posting_date")
    amount = flt(_get(measurement, "amount"))
    quantity = flt(_get(measurement, "quantity"))
    if not math.isfinite(amount) or not math.isfinite(quantity):
        frappe.throw(_("Sales credit measurement must be a finite number."))

    rows = []
    seen = set()
    primary_total = 0.0
    for contributor in contributors or []:
        row = _allocation_row(contributor, partner_policy, recipient_resolver, on_date)
        if row["is_overlay"] and row["credit_split_pct"] <= 0:
            # No attribution reason: never materialize a zero overlay credit.
            continue
        identity = (row["recipient_type"], row["recipient_id"])
        if identity in seen:
            frappe.throw(
                _("Contributor {0} appears more than once in one credit stream.").format(
                    row["recipient_id"]
                )
            )
        seen.add(identity)
        if not row["is_overlay"]:
            primary_total += row["credit_split_pct"]
        rows.append(row)

    primary_rows = [row for row in rows if not row["is_overlay"]]
    if primary_rows and abs(primary_total - 100.0) > _tolerance(precision):
        frappe.throw(
            _(
                "Primary seller allocation totals {0}%, not 100%; resolve the "
                "contributor split before generating sales credit."
            ).format(flt(primary_total, precision))
        )
    for row in primary_rows:
        if row["credit_type"] is None:
            row["credit_type"] = (
                CREDIT_TYPE_DIRECT if len(primary_rows) == 1 else CREDIT_TYPE_SPLIT
            )
    if primary_rows:
        weights = [row["credit_split_pct"] for row in primary_rows]
        for row, row_amount, row_quantity in zip(
            primary_rows,
            _allocate_units(amount, weights, precision),
            _allocate_units(quantity, weights, QUANTITY_PRECISION),
        ):
            row["allocated_amount"] = row_amount
            row["allocated_quantity"] = row_quantity
    for row in rows:
        if row["is_overlay"]:
            # Independent overlay credit is not part of the exclusive pool.
            row["allocated_amount"] = _amount(
                amount * row["credit_split_pct"] / 100, precision
            )
            row["allocated_quantity"] = flt(
                quantity * row["credit_split_pct"] / 100, QUANTITY_PRECISION
            )

    events = []
    for row in rows:
        event = _base_event(
            source,
            dimensions,
            measurement,
            credit_rule,
            credit_rule_version,
            credit_stream_key,
        )
        event.update(
            {
                "credit_type": row["credit_type"],
                "credit_pool": row["credit_pool"],
                "recipient_type": row["recipient_type"],
                "recipient_id": row["recipient_id"],
                "position": row["position"],
                "position_assignment": row["position_assignment"],
                "credit_split_pct": row["credit_split_pct"],
                "credited_amount": row["allocated_amount"],
                "credited_quantity": row["allocated_quantity"],
                "calculation_snapshot": {
                    "partner_policy": partner_policy,
                    "contributor_type": row["contributor_type"],
                    "pool_code": row["pool_code"],
                    "allocated_percentage": row["credit_split_pct"],
                    "measurement_amount": amount,
                    "measurement_quantity": quantity,
                },
            }
        )
        event["event_key"] = build_credit_event_key(event)
        events.append(event)
    return events


def _default_rollup_resolver(position, on_date):
    """Parents of ``position`` over Commission Roll-up on ``on_date``.

    HR Reporting relationships are deliberately excluded: reporting never
    grants commission credit.
    """
    from sales_commission_management.sales_commission_management import organization

    return organization.get_parent_positions(
        position, on_date, relationship_type="Commission Roll-up"
    )


def _default_assignment_resolver(position, on_date):
    from sales_commission_management.sales_commission_management import organization

    row = organization.get_active_assignment(position, on_date)
    return _get(row, "name")


def derive_rollup_credit_events(
    events,
    rollup_policy,
    rollup_resolver=None,
    assignment_resolver=None,
    on_date=None,
    precision=None,
):
    """Controlled manager roll-up over primary credit events.

    Each roll-up is a derived ``Management Roll-up`` credit in the independent
    ``TEAM_ROLLUP`` pool, scaled by ``rollup_credit_factor_pct`` of the
    originating event. A roll-up is never primary credit and never rolls up
    again unless ``allow_rollup_of_rollup`` is set.
    """
    factor = flt(_get(rollup_policy, "rollup_credit_factor_pct"))
    if not math.isfinite(factor) or factor <= 0 or factor > 100:
        frappe.throw(
            _("Roll-up credit factor {0} must be greater than 0 and at most 100.").format(
                _get(rollup_policy, "rollup_credit_factor_pct")
            )
        )
    policy_version = _get(rollup_policy, "policy_version")
    if not policy_version:
        # A changed policy must produce a new event identity, never silently
        # rewrite the amount behind an existing key.
        frappe.throw(_("A roll-up needs a frozen policy version."))
    allow_rollup_of_rollup = _as_bool(_get(rollup_policy, "allow_rollup_of_rollup", False))
    rollup_resolver = rollup_resolver or _default_rollup_resolver
    assignment_resolver = assignment_resolver or _default_assignment_resolver
    precision = _precision(precision)

    derived = []
    seen = set()
    for event in events or []:
        if _get(event, "event_type") != EVENT_TYPE_CREDIT:
            continue
        pool = _get(event, "credit_pool")
        if _get(event, "derived_from_credit_event"):
            # A roll-up only rolls up again when the policy explicitly allows it.
            if not allow_rollup_of_rollup or pool != CREDIT_POOL_TEAM_ROLLUP:
                continue
        elif pool != CREDIT_POOL_PRIMARY:
            continue
        position = _get(event, "position")
        if not position:
            continue
        for parent in rollup_resolver(position, on_date) or []:
            rollup = dict(event)
            rollup.update(
                {
                    "recipient_type": "Position",
                    "recipient_id": parent,
                    "position": parent,
                    "position_assignment": assignment_resolver(parent, on_date),
                    "rollup_policy_version": policy_version,
                    "credit_type": CREDIT_TYPE_MANAGEMENT_ROLLUP,
                    "credit_pool": CREDIT_POOL_TEAM_ROLLUP,
                    "credit_split_pct": _amount(factor, precision),
                    "credited_amount": _amount(
                        flt(_get(event, "credited_amount")) * factor / 100, precision
                    ),
                    "credited_quantity": _amount(
                        flt(_get(event, "credited_quantity")) * factor / 100, precision
                    ),
                    "derived_from_credit_event": event["event_key"],
                    "calculation_snapshot": {
                        "source_event": event["event_key"],
                        "source_credit_split_pct": _get(event, "credit_split_pct"),
                        "source_credited_amount": _get(event, "credited_amount"),
                        "rollup_credit_factor_pct": factor,
                    },
                }
            )
            rollup["event_key"] = build_credit_event_key(rollup)
            if rollup["event_key"] in seen:
                continue
            seen.add(rollup["event_key"])
            derived.append(rollup)
    return derived


def reverse_credit_event(
    original,
    reversed_amount=None,
    already_reversed=0.0,
    reversed_quantity=None,
    already_reversed_quantity=0.0,
    reason=None,
    precision=None,
    source_doctype=None,
    source_document=None,
):
    """The signed inverse of one original credit event.

    A reversal references exactly one original event. The unit follows the
    original: a credit with an amount is reversed by amount (its quantity
    follows proportionally); a quantity-only credit is reversed by quantity.
    A partial reversal keeps a defined remaining balance in its calculation
    snapshot, and the cumulative reversed amount/quantity is part of the
    reversal identity, so successive partials are distinct while replaying the
    same one stays idempotent.
    """
    if _get(original, "event_type") != EVENT_TYPE_CREDIT:
        frappe.throw(_("Only a credit event can be reversed."))
    if not _get(original, "event_key"):
        frappe.throw(_("Cannot reverse a credit event without an identity."))
    precision = _precision(precision)
    tolerance = _tolerance(precision)
    original_pct = flt(_get(original, "credit_split_pct"))
    signed_amount = flt(_get(original, "credited_amount"))
    signed_quantity = flt(_get(original, "credited_quantity"))
    original_amount = abs(signed_amount)
    original_quantity = abs(signed_quantity)
    if not math.isfinite(original_amount) or not math.isfinite(original_quantity):
        frappe.throw(_("A reversal requires a finite original credit."))

    if original_amount > tolerance:
        already = abs(flt(already_reversed))
        if not math.isfinite(already):
            frappe.throw(_("A reversal requires finite credit amounts."))
        if already > original_amount + tolerance:
            frappe.throw(
                _("Already reversed {0} exceeds the original credit {1}.").format(
                    already, original_amount
                )
            )
        remaining = _amount(original_amount - already, precision)
        amount = remaining if reversed_amount is None else abs(flt(reversed_amount))
        if not math.isfinite(amount):
            frappe.throw(_("Reversal amount must be a finite number."))
        amount = _amount(amount, precision)
        if amount <= 0:
            frappe.throw(_("Reversal amount must be greater than zero."))
        if amount > remaining + tolerance:
            frappe.throw(
                _("Reversal amount {0} exceeds the remaining credit {1}.").format(
                    amount, remaining
                )
            )
        ratio = amount / original_amount
        # Percentage and both measurements always follow the reversed amount.
        split_pct = -_amount(original_pct * ratio, precision)
        if abs(amount - remaining) <= tolerance:
            # Final partial: clear exactly the quantity still outstanding so
            # earlier reversals are never reversed twice.
            already_qty = abs(flt(already_reversed_quantity))
            quantity_magnitude = max(original_quantity - already_qty, 0.0)
        else:
            quantity_magnitude = original_quantity * ratio
        quantity_magnitude = flt(quantity_magnitude, QUANTITY_PRECISION)
        cumulative_amount = _amount(already + amount, precision)
        cumulative_quantity = None
        credited_amount = -math.copysign(amount, signed_amount)
        credited_quantity = (
            -math.copysign(quantity_magnitude, signed_quantity)
            if signed_quantity
            else -quantity_magnitude
        )
        remaining_balance = _amount(original_amount - cumulative_amount, precision)
        balance_unit = "Amount"
    elif original_quantity > _quantity_tolerance():
        # Quantity-only credit: the balance and its discriminator are
        # quantities, so every bound here is a UOM bound, not a money bound.
        quantity_tolerance = _quantity_tolerance()
        already_qty = abs(flt(already_reversed_quantity))
        if not math.isfinite(already_qty):
            frappe.throw(_("A reversal requires finite credit quantities."))
        if already_qty > original_quantity + quantity_tolerance:
            frappe.throw(
                _("Already reversed {0} exceeds the original quantity {1}.").format(
                    already_qty, original_quantity
                )
            )
        remaining_qty = flt(original_quantity - already_qty, QUANTITY_PRECISION)
        qty = remaining_qty if reversed_quantity is None else abs(flt(reversed_quantity))
        if not math.isfinite(qty):
            frappe.throw(_("Reversal quantity must be a finite number."))
        qty = flt(qty, QUANTITY_PRECISION)
        if qty <= 0:
            frappe.throw(_("Reversal quantity must be greater than zero."))
        if qty > remaining_qty + quantity_tolerance:
            frappe.throw(
                _("Reversal quantity {0} exceeds the remaining credit {1}.").format(
                    qty, remaining_qty
                )
            )
        split_pct = -_amount(original_pct * qty / original_quantity, precision)
        cumulative_amount = None
        cumulative_quantity = flt(already_qty + qty, QUANTITY_PRECISION)
        credited_amount = 0.0
        credited_quantity = (
            -math.copysign(qty, signed_quantity) if signed_quantity else -qty
        )
        remaining_balance = flt(
            original_quantity - cumulative_quantity, QUANTITY_PRECISION
        )
        balance_unit = "Quantity"
    else:
        frappe.throw(_("The original credit has nothing to reverse."))

    original_snapshot = _calculation_snapshot(original)
    reversal_snapshot = dict(original_snapshot)
    reversal_snapshot.update(
        {
            "reverses_event": _get(original, "event_key"),
            "original_credited_amount": original_amount,
            "original_credited_quantity": original_quantity,
            "already_reversed": already_reversed,
            "already_reversed_quantity": already_reversed_quantity,
            "reversed_amount": abs(flt(reversed_amount))
            if reversed_amount is not None
            else None,
            "reversed_quantity": abs(flt(reversed_quantity))
            if reversed_quantity is not None
            else None,
            "remaining_balance": remaining_balance,
            "balance_unit": balance_unit,
            "reason": reason,
        }
    )
    reversal = dict(original)
    reversal.update(
        {
            "event_type": EVENT_TYPE_REVERSAL,
            "reverses_event": _get(original, "event_key"),
            "source_doctype": source_doctype if source_doctype is not None else _get(original, "source_doctype"),
            "source_document": source_document if source_document is not None else _get(original, "source_document"),
            "credit_split_pct": split_pct,
            "credited_amount": credited_amount,
            "credited_quantity": credited_quantity,
            "cumulative_reversed_amount": cumulative_amount,
            "cumulative_reversed_quantity": cumulative_quantity,
            "calculation_snapshot": reversal_snapshot,
        }
    )
    reversal["event_key"] = build_credit_event_key(reversal)
    return reversal


def _stream_key(event):
    return (
        _get(event, "source_doctype"),
        _get(event, "source_document"),
        _get(event, "source_row"),
        _get(event, "credit_rule_version"),
        _get(event, "credit_stream_key"),
        _get(event, "credit_pool"),
        _get(event, "metric"),
    )


def validate_credit_ledger(events, precision=None):
    """Validate a complete credit ledger; returns True or fails closed.

    Enforces the contract's invariants: unique identities, 100% primary
    allocation per stream, pool/type agreement, roll-ups are never primary and
    always traceable, and reversals are one-per-original signed inverses with a
    truthful remaining balance.
    """
    precision = _precision(precision)
    tolerance = _tolerance(precision)
    events = list(events or [])
    by_key = {}
    for event in events:
        for field in EVENT_FIELDS:
            if field not in event:
                frappe.throw(
                    _("Credit event is missing required field {0}.").format(field)
                )
        if _get(event, "event_type") not in (EVENT_TYPE_CREDIT, EVENT_TYPE_REVERSAL):
            frappe.throw(
                _("Credit event type {0} is invalid.").format(_get(event, "event_type"))
            )
        expected = build_credit_event_key(event)
        if _get(event, "event_key") != expected:
            frappe.throw(
                _("Credit event identity mismatch for {0} on row {1}.").format(
                    _get(event, "recipient_id"), _get(event, "source_row")
                )
            )
        key = _get(event, "event_key")
        if key in by_key:
            frappe.throw(_("Duplicate credit event {0}.").format(key))
        by_key[key] = event

    streams = {}
    recipients = set()
    for event in events:
        for field in ("credit_split_pct", "credited_amount", "credited_quantity"):
            if not math.isfinite(flt(_get(event, field))):
                frappe.throw(
                    _("Credit event {0} has a non-finite {1}.").format(
                        _get(event, "event_key"), field
                    )
                )
        pool = _get(event, "credit_pool")
        ctype = _get(event, "credit_type")
        if pool not in (
            CREDIT_POOL_PRIMARY,
            CREDIT_POOL_TEAM_ROLLUP,
            CREDIT_POOL_PARTNER_OVERLAY,
            CREDIT_POOL_SPECIALIST_OVERLAY,
        ):
            frappe.throw(_("Credit pool {0} is invalid.").format(pool))
        if pool == CREDIT_POOL_PRIMARY and ctype not in (
            CREDIT_TYPE_DIRECT,
            CREDIT_TYPE_SPLIT,
        ):
            frappe.throw(
                _("Primary seller credit cannot have credit type {0}.").format(ctype)
            )
        if pool == CREDIT_POOL_PARTNER_OVERLAY and ctype != CREDIT_TYPE_PARTNER_OVERLAY:
            frappe.throw(
                _("Partner overlay credit cannot have credit type {0}.").format(ctype)
            )
        if pool == CREDIT_POOL_SPECIALIST_OVERLAY and ctype != CREDIT_TYPE_SPECIALIST_OVERLAY:
            frappe.throw(
                _("Specialist overlay credit cannot have credit type {0}.").format(ctype)
            )
        if pool == CREDIT_POOL_TEAM_ROLLUP and ctype not in (
            CREDIT_TYPE_TEAM_ROLLUP,
            CREDIT_TYPE_MANAGEMENT_ROLLUP,
        ):
            frappe.throw(
                _("Team roll-up pool cannot hold credit type {0}.").format(ctype)
            )
        if ctype in (CREDIT_TYPE_MANAGEMENT_ROLLUP, CREDIT_TYPE_TEAM_ROLLUP):
            if pool != CREDIT_POOL_TEAM_ROLLUP:
                frappe.throw(_("A roll-up credit is never primary credit."))
            if not _get(event, "derived_from_credit_event"):
                frappe.throw(_("A roll-up credit must name the event it derives from."))
        parent = _get(event, "derived_from_credit_event")
        if parent and parent not in by_key:
            frappe.throw(
                _("Roll-up {0} derives from an event missing from the ledger.").format(
                    _get(event, "event_key")
                )
            )
        if _get(event, "event_type") != EVENT_TYPE_CREDIT:
            continue
        if not _get(event, "derived_from_credit_event"):
            stream = _stream_key(event)
            identity = (
                stream,
                _get(event, "recipient_type"),
                _get(event, "recipient_id"),
            )
            if identity in recipients:
                frappe.throw(
                    _("Recipient {0} receives more than one credit in stream {1}.").format(
                        _get(event, "recipient_id"), stream[4] or stream[1]
                    )
                )
            recipients.add(identity)
        if pool == CREDIT_POOL_PRIMARY:
            stream = _stream_key(event)
            streams[stream] = streams.get(stream, 0.0) + flt(
                _get(event, "credit_split_pct")
            )

    for stream, total in streams.items():
        if abs(total - 100.0) > _tolerance(precision):
            frappe.throw(
                _(
                    "Primary seller credit for stream {0} totals {1}%, not 100%."
                ).format(stream[4] or stream[1], flt(total, precision))
            )

    reversed_totals = {}
    reversed_quantities = {}
    cumulative_amounts = {}
    cumulative_quantities = {}
    for event in events:
        if _get(event, "event_type") != EVENT_TYPE_REVERSAL:
            continue
        original_key = _get(event, "reverses_event")
        original = by_key.get(original_key)
        if original is None:
            frappe.throw(
                _("Reversal {0} references an event missing from the ledger.").format(
                    _get(event, "event_key")
                )
            )
        if _get(original, "event_type") != EVENT_TYPE_CREDIT:
            frappe.throw(_("A reversal must reference an original credit event."))
        for field in (
            "source_row",
            "credit_stream_key",
            "recipient_type",
            "recipient_id",
            "currency",
        ):
            if _get(event, field) != _get(original, field):
                frappe.throw(
                    _("A reversal must match its original on {0}.").format(field)
                )
        original_amount = abs(flt(_get(original, "credited_amount")))
        original_quantity = abs(flt(_get(original, "credited_quantity")))
        original_pct = flt(_get(original, "credit_split_pct"))
        reversal_pct = flt(_get(event, "credit_split_pct"))
        if reversal_pct > tolerance:
            frappe.throw(_("A reversal split percentage must not be positive."))
        for signed_original, signed_reversal, label in (
            (
                flt(_get(original, "credited_amount")),
                flt(_get(event, "credited_amount")),
                "amount",
            ),
            (
                flt(_get(original, "credited_quantity")),
                flt(_get(event, "credited_quantity")),
                "quantity",
            ),
        ):
            if signed_original and signed_reversal and signed_original * signed_reversal > 0:
                frappe.throw(
                    _(
                        "A reversal must have the opposite sign of its original "
                        "credit {0}."
                    ).format(label)
                )
        recorded = _get(_calculation_snapshot(event), "remaining_balance")
        if original_amount > tolerance:
            reversal_amount = abs(flt(_get(event, "credited_amount")))
            expected_pct = -original_pct * reversal_amount / original_amount
            if abs(reversal_pct - expected_pct) > tolerance:
                frappe.throw(
                    _("A reversal split percentage must match its reversed amount.")
                )
            cumulative = flt(_get(event, "cumulative_reversed_amount"))
            if cumulative < reversal_amount - tolerance:
                frappe.throw(
                    _("A reversal cumulative amount cannot be smaller than itself.")
                )
            if (
                recorded is None
                or abs(flt(recorded) - (original_amount - cumulative)) > tolerance
            ):
                frappe.throw(
                    _("A reversal must record its truthful remaining balance.")
                )
            reversed_totals[original_key] = (
                reversed_totals.get(original_key, 0.0) + reversal_amount
            )
            cumulative_amounts.setdefault(original_key, []).append(
                (cumulative, reversal_amount)
            )
        elif original_quantity > _quantity_tolerance():
            quantity_tolerance = _quantity_tolerance()
            reversal_quantity = abs(flt(_get(event, "credited_quantity")))
            if abs(flt(_get(event, "credited_amount"))) > tolerance:
                frappe.throw(_("A quantity reversal must not carry an amount."))
            expected_pct = -original_pct * reversal_quantity / original_quantity
            if abs(reversal_pct - expected_pct) > tolerance:
                frappe.throw(
                    _("A reversal split percentage must match its reversed quantity.")
                )
            cumulative = flt(_get(event, "cumulative_reversed_quantity"))
            if cumulative < reversal_quantity - quantity_tolerance:
                frappe.throw(
                    _("A reversal cumulative quantity cannot be smaller than itself.")
                )
            if (
                recorded is None
                or abs(flt(recorded) - (original_quantity - cumulative))
                > quantity_tolerance
            ):
                frappe.throw(
                    _("A reversal must record its truthful remaining balance.")
                )
            reversed_quantities[original_key] = (
                reversed_quantities.get(original_key, 0.0) + reversal_quantity
            )
            cumulative_quantities.setdefault(original_key, []).append(
                (cumulative, reversal_quantity)
            )
        else:
            frappe.throw(_("A reversal references a credit with nothing to reverse."))

    for original_key, total_reversed in reversed_totals.items():
        original_amount = abs(flt(_get(by_key[original_key], "credited_amount")))
        if total_reversed > original_amount + tolerance:
            frappe.throw(_("Reversals exceed the original credit amount."))
    for original_key, total_reversed in reversed_quantities.items():
        original_quantity = abs(flt(_get(by_key[original_key], "credited_quantity")))
        if total_reversed > original_quantity + _quantity_tolerance():
            frappe.throw(_("Reversals exceed the original credit quantity."))
    # Every claimed cumulative must be supported by the reversals that
    # actually exist, in cumulative order.
    for history in (cumulative_amounts, cumulative_quantities):
        for original_key, rows in history.items():
            running = 0.0
            for cumulative, reversed_value in sorted(rows):
                running += reversed_value
                if abs(cumulative - running) > tolerance:
                    frappe.throw(
                        _(
                            "Cumulative reversal {0} of {1} is not supported by "
                            "its reversal history ({2})."
                        ).format(cumulative, original_key, running)
                    )
    return True

"""Independent Performance Engine (Stage 5 of the incentive architecture plan).

Targets are measurements, not payments. This module answers "how much did
this owner achieve against this target" without depending on the commission
engine having produced a Commission Entry: it consumes the Stage 4 sales
credit events (and raw transaction facts for the non-credit bases) and never
reads commission, settlement or payout state.

A measurement basis is a policy, not a report: it decides whether a manager
target measures regional sales (Actual Transaction), the direct credit of the
sellers below (Direct Sales Credit), the controlled roll-up credit (Team or
Management Roll-up), partner credit, collected sales or gross profit. The
same source row may appear in several targets - company actual sales still
counts it once (a reporting invariant, not a per-target sum).

Quota distribution splits one parent target across child targets. 100% is
enforced only for a complete allocation group (every distributed child has a
percentage) with a compatible metric, UOM, currency, period and scope. A
roll-up target is never a distributed child and never adds into the parent.
"""

import math
import numbers

import frappe
from frappe import _
from frappe.utils import flt, getdate

from sales_commission_management.sales_performance.performance_contract import (
    SCOPE_DIMENSIONS,
)

BASIS_ACTUAL_TRANSACTION = "Actual Transaction"
BASIS_DIRECT_SALES_CREDIT = "Direct Sales Credit"
BASIS_TEAM_ROLLUP = "Team Roll-up"
BASIS_MANAGEMENT_ROLLUP = "Management Roll-up"
BASIS_PARTNER_CREDIT = "Partner Credit"
BASIS_COLLECTED_SALES = "Collected Sales"
BASIS_GROSS_PROFIT = "Gross Profit"
BASIS_COMPANY_PL = "Company P&L"

MEASUREMENT_BASES = (
    BASIS_ACTUAL_TRANSACTION,
    BASIS_DIRECT_SALES_CREDIT,
    BASIS_TEAM_ROLLUP,
    BASIS_MANAGEMENT_ROLLUP,
    BASIS_PARTNER_CREDIT,
    BASIS_COLLECTED_SALES,
    BASIS_GROSS_PROFIT,
    BASIS_COMPANY_PL,
)

DISTRIBUTION_METHODS = ("Manual", "Even", "Historical", "Weighted")
STATUS_NOT_STARTED = "Not Started"
STATUS_IN_PROGRESS = "In Progress"
STATUS_ACHIEVED = "Achieved"

QUANTITY_METRIC = "Quantity"

# Fact-based bases read raw transaction facts, not credit events. A basis with
# a required metric only accepts facts of exactly that metric.
_FACT_BASIS_METRICS = {
    BASIS_ACTUAL_TRANSACTION: None,
    BASIS_GROSS_PROFIT: "Gross Profit",
    BASIS_COLLECTED_SALES: "Collected Net Sales",
    BASIS_COMPANY_PL: "Net Profit",
}

_SCOPE_KEYS = SCOPE_DIMENSIONS

_MISSING = object()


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
    return 0.5 * 10 ** -int(precision)


def _amount(value, precision):
    return flt(value, precision)


def _number(value, label):
    """A real finite number; never flt() coercion of a non-number."""
    if isinstance(value, bool) or not isinstance(value, numbers.Number):
        frappe.throw(_("{0} must be a number.").format(label))
    number = flt(value)
    if not math.isfinite(number):
        frappe.throw(_("{0} must be a finite number.").format(label))
    return number


def _matches_scope(row, scope):
    scope = scope or {}
    unknown = set(scope) - set(_SCOPE_KEYS)
    if unknown:
        # An unknown scope key must never silently widen the measurement.
        frappe.throw(
            _("Unsupported scope dimensions: {0}; supported: {1}.").format(
                ", ".join(sorted(unknown)), ", ".join(_SCOPE_KEYS)
            )
        )
    for key in _SCOPE_KEYS:
        wanted = _get(scope, key)
        if wanted and _get(row, key) != wanted:
            return False
    return True


def _owner_identity(owner):
    if not owner:
        return None
    identity = (_get(owner, "owner_type"), _get(owner, "owner"))
    return identity if all(identity) else None


def _matches_owner(row, owner):
    identity = _owner_identity(owner)
    if identity is None:
        return True
    return (_get(row, "recipient_type"), _get(row, "recipient_id")) == identity


def _single(values, label, basis):
    known = {value for value in values if value not in (None, "")}
    if len(known) > 1:
        frappe.throw(
            _("Measurement {0} mixes several {1} values: {2}.").format(
                basis, label, ", ".join(sorted(str(value) for value in known))
            )
        )
    return known.pop() if known else None


def _summarize(rows, basis, amount_key, quantity_key, precision):
    precision = _precision(precision)
    amount = 0.0
    quantity = 0.0
    currencies = set()
    uoms = set()
    metrics = set()
    for row in rows:
        row_amount = _get(row, amount_key, _MISSING)
        row_quantity = _get(row, quantity_key, _MISSING)
        if row_amount is _MISSING or row_quantity is _MISSING:
            frappe.throw(
                _("Measurement {0} row is missing {1} or {2}.").format(
                    basis, amount_key, quantity_key
                )
            )
        row_amount = _number(row_amount, amount_key)
        row_quantity = _number(row_quantity, quantity_key)
        amount += row_amount
        quantity += row_quantity
        currencies.add(_get(row, "currency"))
        uoms.add(_get(row, "uom"))
        metrics.add(_get(row, "metric"))
    known_currencies = {value for value in currencies if value not in (None, "")}
    if len(known_currencies) > 1:
        frappe.throw(
            _("Measurement {0} mixes several currencies: {1}.").format(
                basis, ", ".join(sorted(str(value) for value in known_currencies))
            )
        )
    if known_currencies and len(currencies) != len(known_currencies):
        # Never label an untagged amount with another row's currency.
        frappe.throw(
            _("Measurement {0} mixes currency-tagged and untagged rows.").format(basis)
        )
    known_uoms = {value for value in uoms if value not in (None, "")}
    if len(known_uoms) > 1 or (known_uoms and len(uoms) != len(known_uoms)):
        # Never attribute an untagged quantity to another row's UOM, and never
        # combine quantities across units. The monetary total still stands.
        uom = None
        combined_quantity = None
    else:
        uom = known_uoms.pop() if known_uoms else None
        combined_quantity = _amount(quantity, precision)
    return {
        "basis": basis,
        "metric": _single(metrics, "metric", basis),
        "amount": _amount(amount, precision),
        "quantity": combined_quantity,
        "currency": known_currencies.pop() if known_currencies else None,
        "uom": uom,
        "count": len(rows),
    }


def _is_primary(event):
    return (
        _get(event, "credit_pool") == "PRIMARY_SELLER"
        and not _get(event, "derived_from_credit_event")
    )


_CREDIT_BASIS_SELECTORS = {
    # Direct Sales Credit is the seller allocation: direct and split, never a
    # roll-up or partner overlay.
    BASIS_DIRECT_SALES_CREDIT: _is_primary,
    BASIS_TEAM_ROLLUP: lambda event: (
        _get(event, "credit_pool") == "TEAM_ROLLUP"
        and _get(event, "credit_type") == "Team Roll-up"
    ),
    BASIS_MANAGEMENT_ROLLUP: lambda event: (
        _get(event, "credit_pool") == "TEAM_ROLLUP"
        and _get(event, "credit_type") == "Management Roll-up"
    ),
    BASIS_PARTNER_CREDIT: lambda event: _get(event, "recipient_type")
    == "Sales Partner",
}


def measure_credit_basis(credit_events, basis, scope=None, owner=None, precision=None):
    """Sum the credit events one measurement basis counts.

    Reversal events are included, so a reversed credit nets out. ``scope``
    filters by frozen dimensions (unknown keys fail closed). ``owner``
    (``{owner_type, owner}``) keeps only credit addressed to that recipient,
    which is what makes a roll-up basis measure one manager rather than every
    manager in the ledger. Returns the measurement contract
    ``{basis, metric, amount, quantity, currency, uom, count}`` plus the owner
    when one was requested.
    """
    selector = _CREDIT_BASIS_SELECTORS.get(basis)
    if selector is None:
        frappe.throw(_("Measurement basis {0} is not a credit basis.").format(basis))
    selected = [
        event
        for event in (credit_events or [])
        if selector(event)
        and _matches_scope(event, scope)
        and _matches_owner(event, owner)
    ]
    result = _summarize(
        selected, basis, "credited_amount", "credited_quantity", precision
    )
    identity = _owner_identity(owner)
    if identity is not None:
        result["owner_type"], result["owner"] = identity
    return result


def measure_fact_basis(facts, basis, scope=None, owner=None, precision=None):
    """Sum raw transaction facts for a non-credit measurement basis.

    ``Actual Transaction`` accepts the raw facts; ``Gross Profit`` and
    ``Collected Sales`` accept only facts of their metric and fail closed on
    anything else instead of silently filtering. ``owner`` is carried into the
    result so a target owned by a position can consume regional facts.
    """
    if basis not in _FACT_BASIS_METRICS:
        frappe.throw(_("Measurement basis {0} is not a transaction basis.").format(basis))
    required_metric = _FACT_BASIS_METRICS[basis]
    selected = []
    for fact in facts or []:
        if not _matches_scope(fact, scope):
            continue
        metric = _get(fact, "metric")
        if required_metric and metric != required_metric:
            frappe.throw(
                _("{0} measurement requires {1} facts, got {2}.").format(
                    basis, required_metric, metric
                )
            )
        selected.append(fact)
    result = _summarize(selected, basis, "amount", "quantity", precision)
    identity = _owner_identity(owner)
    if identity is not None:
        result["owner_type"], result["owner"] = identity
    return result


def _target_owner(target):
    """The target's owner value.

    The DocType field is ``target_owner``; ``owner`` is kept for callers that
    pass an abstract target dict (and is Frappe's record-creator field on a
    real document, so it must never be preferred).
    """
    return _get(target, "target_owner") or _get(target, "owner")


def evaluate_target(target, measurement, precision=None):
    """Attainment of one target against one measurement.

    The measurement metric must match the target metric (except for a
    Quantity target, which measures the quantity of its metric). A target
    value of zero or less is invalid: attainment is never faked.
    """
    precision = _precision(precision)
    target_value = _number(_get(target, "target_value"), "Target value")
    if target_value <= 0:
        frappe.throw(
            _("Performance target {0} has an invalid target value {1}.").format(
                _get(target, "name"), _get(target, "target_value")
            )
        )
    metric = _get(target, "metric")
    measured_metric = _get(measurement, "metric")
    measurement_owner = (
        _get(measurement, "owner_type"),
        _get(measurement, "owner"),
    )
    target_owner = (_get(target, "owner_type"), _target_owner(target))
    if any(target_owner) and measurement_owner != target_owner:
        # A target with an owner can only be measured by that owner - a
        # measurement without an owner is not proof it belongs to them.
        frappe.throw(
            _("Measurement belongs to {0} {1}, target {2} to {3} {4}.").format(
                measurement_owner[0] or "-",
                measurement_owner[1] or "-",
                _get(target, "name"),
                target_owner[0] or "-",
                target_owner[1] or "-",
            )
        )
    target_basis = _get(target, "measurement_basis")
    measured_basis = _get(measurement, "basis")
    if target_basis and measured_basis and target_basis != measured_basis:
        frappe.throw(
            _("Target {0} measures on {1}, measurement is {2}.").format(
                _get(target, "name"), target_basis, measured_basis
            )
        )
    is_empty = _get(measurement, "count") == 0
    if is_empty:
        # A verified empty measurement: the target's own units are used and
        # there is nothing to mismatch.
        achieved = 0.0
        uom = _get(target, "uom")
        currency = _get(target, "currency")
    elif metric == QUANTITY_METRIC:
        target_uom = _get(target, "uom")
        measured_uom = _get(measurement, "uom")
        if target_uom and measured_uom != target_uom:
            frappe.throw(
                _("Quantity target {0} is in {1}, measurement in {2}.").format(
                    _get(target, "name"), target_uom, measured_uom or "-"
                )
            )
        achieved = flt(_get(measurement, "quantity"))
        uom = target_uom or measured_uom
        currency = None
    else:
        if measured_metric and measured_metric != metric:
            frappe.throw(
                _("Target {0} measures {1}, measurement is {2}.").format(
                    _get(target, "name"), metric, measured_metric
                )
            )
        target_currency = _get(target, "currency")
        measured_currency = _get(measurement, "currency")
        if (target_currency or measured_currency) and target_currency != measured_currency:
            frappe.throw(
                _("Target {0} is in {1}, measurement in {2}.").format(
                    _get(target, "name"), target_currency or "-", measured_currency or "-"
                )
            )
        achieved = flt(_get(measurement, "amount"))
        uom = None
        currency = target_currency or measured_currency

    if not math.isfinite(achieved):
        frappe.throw(
            _("Measurement for target {0} is not a finite number.").format(
                _get(target, "name")
            )
        )
    if achieved <= 0:
        status = STATUS_NOT_STARTED
    elif achieved >= target_value - _tolerance(precision):
        # Compare unrounded: a miss that rounds up to 100% is still a miss.
        status = STATUS_ACHIEVED
    else:
        status = STATUS_IN_PROGRESS
    raw_attainment = achieved / target_value * 100
    return {
        "target": _get(target, "name"),
        "owner_type": _get(target, "owner_type"),
        "owner": _target_owner(target),
        "metric": metric,
        "measurement_basis": _get(measurement, "basis"),
        "target_value": target_value,
        "achieved_value": achieved,
        "attainment_pct": _amount(raw_attainment, precision),
        # Unrounded: accelerator tiers must not be selected on a rounded value.
        "attainment_raw_pct": raw_attainment,
        "status": status,
        "uom": uom,
        "currency": currency,
    }


def validate_distribution_method(method):
    if method not in DISTRIBUTION_METHODS:
        frappe.throw(
            _("Quota distribution method {0} is invalid; use one of {1}.").format(
                method, ", ".join(DISTRIBUTION_METHODS)
            )
        )
    return method


def _distribution_pct(child):
    """Normalized allocation: None/"" is unallocated, 0 is an explicit zero."""
    pct = _get(child, "distribution_pct")
    if pct in (None, ""):
        return None
    return _number(pct, "Distribution percentage")


def _distributed_children(parent, children):
    """Compatible, non-roll-up children of one distribution, validated.

    Compatibility is inherit-or-match: a child field left empty inherits the
    parent; a set child field must equal the parent's (including a parent
    with no value - a money parent cannot distribute a UOM child).
    """
    children = list(children or [])
    if not children:
        frappe.throw(_("A quota distribution needs at least one child target."))
    parent_metric = _get(parent, "metric")
    parent_uom = _get(parent, "uom")
    parent_currency = _get(parent, "currency")
    parent_from = _get(parent, "period_from")
    parent_to = _get(parent, "period_to")
    parent_scope = _get(parent, "scope") or {}
    seen = set()
    distributed = []
    for child in children:
        name = _get(child, "child")
        if not name:
            frappe.throw(_("A quota distribution row is missing its child target."))
        if name in seen:
            frappe.throw(
                _("Target {0} appears more than once in one distribution.").format(name)
            )
        seen.add(name)
        if _get(child, "is_rollup"):
            # A roll-up target is not a distributed child and never adds into
            # the parent; it is ignored by the allocation entirely.
            continue
        pct = _distribution_pct(child)
        if pct is not None and (not math.isfinite(pct) or pct < 0):
            frappe.throw(
                _("Distribution percentage {0} for {1} is invalid.").format(
                    pct, name
                )
            )
        for label, parent_value, child_value in (
            ("metric", parent_metric, _get(child, "metric")),
            ("UOM", parent_uom, _get(child, "uom")),
            ("currency", parent_currency, _get(child, "currency")),
        ):
            if child_value and child_value != parent_value:
                frappe.throw(
                    _("Target {0} has a {1} incompatible with its parent.").format(
                        name, label
                    )
                )
        if (_get(child, "scope") or {}) != parent_scope:
            frappe.throw(
                _("Target {0} has a scope incompatible with its parent.").format(name)
            )
        child_from = _get(child, "period_from")
        child_to = _get(child, "period_to")
        if child_from and child_to and getdate(child_from) > getdate(child_to):
            frappe.throw(_("Target {0} has an inverted period.").format(name))
        if parent_from and child_from and getdate(child_from) < getdate(parent_from):
            frappe.throw(_("Target {0} starts before its parent period.").format(name))
        if parent_to and child_to and getdate(child_to) > getdate(parent_to):
            frappe.throw(_("Target {0} ends after its parent period.").format(name))
        distributed.append(child)
    if not distributed:
        frappe.throw(
            _("A quota distribution needs at least one non-roll-up child target.")
        )
    return distributed


def validate_quota_distribution(parent, children, precision=None):
    """Validate one parent/child quota distribution; returns True.

    The 100% rule applies only to a complete allocation group: while any
    distributed child is still unallocated the group is a draft. A roll-up
    child is never part of the group.
    """
    precision = _precision(precision)
    distributed = _distributed_children(parent, children)
    # Cumulative ceiling: even an incomplete group must not exceed 100%.
    allocated = [_distribution_pct(child) for child in distributed if _distribution_pct(child) is not None]
    if allocated:
        total = sum(allocated)
        if total > 100.0 + _tolerance(precision):
            frappe.throw(
                _("Quota distribution totals {0}%, exceeding 100%.").format(
                    flt(total, precision)
                )
            )
    if all(_distribution_pct(child) is not None for child in distributed):
        total = sum(_distribution_pct(child) for child in distributed)
        if abs(total - 100.0) > _tolerance(precision):
            frappe.throw(
                _("Quota distribution totals {0}%, not 100%.").format(
                    flt(total, precision)
                )
            )
    return True


def validate_quota_distribution_for_approval(parent, children, precision=None):
    """Validate a distribution that is about to be approved; returns True.

    An incomplete allocation group stays a draft and is never approved
    (ADR-0008 decision 2). A complete group must total exactly 100% within the
    configured precision, which ``validate_quota_distribution`` enforces.
    """
    precision = _precision(precision)
    distributed = _distributed_children(parent, children)
    unallocated = [
        _get(child, "child")
        for child in distributed
        if _distribution_pct(child) is None
    ]
    if unallocated:
        frappe.throw(
            _(
                "Cannot approve an incomplete quota distribution; these child "
                "targets are unallocated: {0}."
            ).format(", ".join(unallocated))
        )
    return validate_quota_distribution(parent, children, precision=precision)


def _allocate_units(total, weights, precision):
    """Largest-remainder allocation of ``total`` over ``weights``.

    Works in integer units of the accounting precision, so the shares sum
    exactly to the total and no share can go negative when the total is
    smaller than the number of shares.
    """
    unit = 10 ** -int(precision)
    total_units = round(flt(total) / unit)
    if total_units < 0:
        frappe.throw(_("Cannot allocate a negative total."))
    weight_total = sum(weights)
    if weight_total <= 0:
        frappe.throw(_("Cannot allocate over zero weights."))
    raw = [total_units * weight / weight_total for weight in weights]
    units = [math.floor(value) for value in raw]
    remaining = total_units - sum(units)
    order = sorted(
        range(len(weights)), key=lambda index: (raw[index] - units[index], index), reverse=True
    )
    for step in range(remaining):
        units[order[step % len(order)]] += 1
    return [flt(value * unit, precision) for value in units]


def resolve_distribution_values(parent, children, precision=None):
    """Per-child resulting values; a complete group sums exactly to the parent.

    Values are allocated by largest remainder, so the children never add up
    to more or less than the parent target and no child goes negative.
    """
    precision = _precision(precision)
    parent_value = flt(_get(parent, "target_value"))
    if not math.isfinite(parent_value) or parent_value <= 0:
        frappe.throw(
            _("Parent target {0} has an invalid target value {1}.").format(
                _get(parent, "name"), _get(parent, "target_value")
            )
        )
    validate_quota_distribution(parent, children, precision=precision)
    distributed = _distributed_children(parent, children)
    complete = all(_distribution_pct(child) is not None for child in distributed)
    rows = []
    for child in distributed:
        pct = _distribution_pct(child)
        if pct is None:
            continue
        rows.append({"child": _get(child, "child"), "distribution_pct": pct})
    if complete and rows:
        values = _allocate_units(
            parent_value, [row["distribution_pct"] for row in rows], precision
        )
    else:
        values = [
            _amount(parent_value * row["distribution_pct"] / 100, precision)
            for row in rows
        ]
    for row, value in zip(rows, values):
        row["resulting_value"] = value
    return rows


def even_distribution(total, count, precision=None):
    """Split ``total`` into ``count`` equal shares without losing a unit."""
    precision = _precision(precision)
    total = flt(total)
    if not math.isfinite(total):
        frappe.throw(_("Even distribution needs a finite total."))
    if isinstance(count, float) and not count.is_integer():
        frappe.throw(_("Even distribution needs a whole number of shares."))
    count = int(count)
    if count <= 0:
        frappe.throw(_("Even distribution needs a positive number of shares."))
    return _allocate_units(total, [1] * count, precision)

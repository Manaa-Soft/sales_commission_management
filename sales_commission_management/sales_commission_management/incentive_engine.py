"""Incentive engine (Stage 6 of the incentive architecture plan).

Turns measured performance into commission amounts, keeping the seven
percentages of the plan distinct:

- **Direct commission** - a sales credit basis times ``commission_rate_pct``,
  optionally accelerated by attainment tiers (``attainment_pct`` is a
  calculated input here, never an allocation field).
- **Manager override** - ``management_override_pct`` applied to a defined
  basis (Net Sales, Gross Profit or Subordinate Commission), with optional
  own/partner sales inclusion and return/collection reductions, paid either
  additively or as a share of the subordinate commission.

``management_override_pct`` is never a sales-credit allocation, and
``credit_split_pct`` / ``rollup_credit_factor_pct`` are never reused as a
commission rate: this module produces compensation amounts only, it never
creates credit events or changes the primary seller allocation.

The manager override context is explicit about composition:

| Context key | Meaning |
|---|---|
| ``credited_net_sales`` / ``credited_gross_profit`` | The manager's credited basis after any roll-up factor - never raw team sales |
| ``credited_subordinate_commission`` | Sum of subordinate commission; also the Share-mode pool |
| ``own_net_sales`` / ``own_gross_profit`` / ``own_commission`` | The manager's own figures, added only by the matching ``include_own_sales`` basis |
| ``partner_net_sales`` | Partner-originated sales, added only on the Net Sales basis |
| ``returns_amount`` / ``uncollected_amount`` | Sales-side reductions, only on the sales bases |

The team figures never include the manager's own or partner sales: inclusions
are added exactly once by this engine.
"""

import math
import numbers

import frappe
from frappe import _
from frappe.utils import flt

OVERRIDE_BASIS_NET_SALES = "Net Sales"
OVERRIDE_BASIS_GROSS_PROFIT = "Gross Profit"
OVERRIDE_BASIS_SUBORDINATE_COMMISSION = "Subordinate Commission"

OVERRIDE_BASES = (
    OVERRIDE_BASIS_NET_SALES,
    OVERRIDE_BASIS_GROSS_PROFIT,
    OVERRIDE_BASIS_SUBORDINATE_COMMISSION,
)

OVERRIDE_MODE_ADDITIVE = "Additive"
OVERRIDE_MODE_SHARE = "Share"

OVERRIDE_MODES = (OVERRIDE_MODE_ADDITIVE, OVERRIDE_MODE_SHARE)

DEFAULT_ACCELERATOR_FACTOR = 1.0

# Percentages are reported with more than money precision: a rate is not a
# currency amount and must stay reproducible after rounding.
PCT_DECIMALS = 6

_MISSING = object()

_OWN_BASIS_FIELDS = {
    OVERRIDE_BASIS_NET_SALES: "own_net_sales",
    OVERRIDE_BASIS_GROSS_PROFIT: "own_gross_profit",
    OVERRIDE_BASIS_SUBORDINATE_COMMISSION: "own_commission",
}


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


def _as_bool(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return value in (True, 1)


def _finite(source, fieldname):
    """A required numeric context value; missing or non-numeric fails closed."""
    raw = _get(source, fieldname, _MISSING)
    if raw is _MISSING:
        frappe.throw(_("Context value {0} is required.").format(fieldname))
    if isinstance(raw, bool) or not isinstance(raw, numbers.Number):
        frappe.throw(_("Context value {0} must be a number.").format(fieldname))
    value = flt(raw)
    if not math.isfinite(value):
        frappe.throw(_("{0} must be a finite number.").format(fieldname))
    return value


def _normalized_tiers(tiers):
    """Validated ``(attainment_from_pct, rate_factor)`` pairs, ascending."""
    normalized = []
    for tier in tiers or []:
        threshold = _number(
            _get(tier, "attainment_from_pct"), "Accelerator threshold"
        )
        factor = _number(_get(tier, "rate_factor"), "Accelerator factor")
        if threshold < 0:
            frappe.throw(
                _("Accelerator threshold {0} is invalid.").format(
                    _get(tier, "attainment_from_pct")
                )
            )
        if factor <= 0:
            frappe.throw(
                _("Accelerator factor {0} must be greater than zero.").format(
                    _get(tier, "rate_factor")
                )
            )
        normalized.append((threshold, factor))
    normalized.sort(key=lambda pair: pair[0])
    if not normalized:
        return normalized
    if normalized[0][0] != 0:
        frappe.throw(_("Accelerator tiers must start at 0% attainment."))
    for index in range(1, len(normalized)):
        if normalized[index][0] <= normalized[index - 1][0]:
            frappe.throw(_("Accelerator thresholds must be strictly ascending."))
    return normalized


def accelerator_factor(attainment_pct, tiers=None):
    """Rate factor of the highest attainment tier reached (1.0 without tiers).

    The attainment is compared as given: pass it unrounded so a value that
    merely rounds up to a threshold does not earn that tier.
    """
    attainment = _number(
        attainment_pct if attainment_pct is not None else 0, "Attainment percentage"
    )
    normalized = _normalized_tiers(tiers)
    if not normalized:
        return DEFAULT_ACCELERATOR_FACTOR
    factor = normalized[0][1]
    for threshold, tier_factor in normalized:
        if attainment < threshold:
            break
        factor = tier_factor
    return factor


def compute_direct_commission(
    credited_amount,
    commission_rate_pct,
    attainment_pct=None,
    accelerator_tiers=None,
    precision=None,
):
    """Direct commission on a sales credit basis, with optional accelerators."""
    precision = _precision(precision)
    credited = _number(credited_amount, "Credited amount")
    rate = _number(commission_rate_pct, "Commission rate")
    if rate < 0 or rate > 100:
        frappe.throw(_("Commission rate {0} is invalid.").format(commission_rate_pct))
    factor = accelerator_factor(attainment_pct, accelerator_tiers)
    effective_rate = rate * factor
    return {
        "credited_amount": _amount(credited, precision),
        "commission_rate_pct": rate,
        "accelerator_factor": factor,
        "effective_rate_pct": flt(effective_rate, PCT_DECIMALS),
        "commission_amount": _amount(credited * effective_rate / 100, precision),
    }


def compute_manager_override(rule, context, precision=None):
    """Manager override commission under one Management Override Rule.

    ``rule`` carries ``management_override_pct``, ``basis``,
    ``include_own_sales`` (own sales, or own commission on the Subordinate
    Commission basis), ``include_partner_sales`` (Net Sales only),
    ``reduce_on_returns`` / ``reduce_on_collection_failure`` (sales bases
    only) and ``mode`` (Additive or Share).

    The basis is a compensation basis, never a credit allocation; reductions
    apply before the percentage and the basis never goes below zero. In
    ``Share`` mode the override is carved out of the subordinate commission
    (it redistributes, it does not add cost), the remaining commission and
    whether the cap bound are returned.
    """
    precision = _precision(precision)
    pct = _number(_get(rule, "management_override_pct"), "Management override percentage")
    if pct <= 0 or pct > 100:
        frappe.throw(
            _(
                "Management override percentage {0} must be greater than 0 "
                "and at most 100."
            ).format(_get(rule, "management_override_pct"))
        )
    basis = _get(rule, "basis") or OVERRIDE_BASIS_NET_SALES
    if basis not in OVERRIDE_BASES:
        frappe.throw(_("Management override basis {0} is invalid.").format(basis))
    mode = _get(rule, "mode") or OVERRIDE_MODE_ADDITIVE
    if mode not in OVERRIDE_MODES:
        frappe.throw(_("Management override mode {0} is invalid.").format(mode))
    include_own = _as_bool(_get(rule, "include_own_sales"))
    include_partner = _as_bool(_get(rule, "include_partner_sales"))
    reduce_on_returns = _as_bool(_get(rule, "reduce_on_returns"))
    reduce_on_collection = _as_bool(_get(rule, "reduce_on_collection_failure"))
    if include_partner and basis != OVERRIDE_BASIS_NET_SALES:
        frappe.throw(
            _("Partner sales can only be included in a Net Sales override basis.")
        )
    if (reduce_on_returns or reduce_on_collection) and (
        basis == OVERRIDE_BASIS_SUBORDINATE_COMMISSION
    ):
        # Sales-side returns are not a commission basis reduction: mixing the
        # units would double count return-driven commission reversals.
        frappe.throw(
            _(
                "Return and collection reductions apply to sales bases, not "
                "to the Subordinate Commission basis."
            )
        )

    if basis == OVERRIDE_BASIS_NET_SALES:
        base = _finite(context, "credited_net_sales")
    elif basis == OVERRIDE_BASIS_GROSS_PROFIT:
        base = _finite(context, "credited_gross_profit")
    else:
        base = _finite(context, "credited_subordinate_commission")
    if include_own:
        base += _finite(context, _OWN_BASIS_FIELDS[basis])
    if include_partner:
        base += _finite(context, "partner_net_sales")
    if reduce_on_returns:
        base -= max(_finite(context, "returns_amount"), 0.0)
    if reduce_on_collection:
        base -= max(_finite(context, "uncollected_amount"), 0.0)
    if not math.isfinite(base):
        frappe.throw(_("Manager override basis is not a finite number."))
    base = max(base, 0.0)

    computed_override = _amount(base * pct / 100, precision)
    override = computed_override
    subordinate_remaining = None
    cap_applied = None
    if mode == OVERRIDE_MODE_SHARE:
        subordinate = _amount(
            max(_finite(context, "credited_subordinate_commission"), 0.0),
            precision,
        )
        override = min(computed_override, subordinate)
        subordinate_remaining = _amount(subordinate - override, precision)
        cap_applied = override < computed_override
    return {
        "basis": basis,
        "mode": mode,
        "override_base_amount": _amount(base, precision),
        "management_override_pct": pct,
        "computed_override_amount": computed_override,
        "override_amount": override,
        "cap_applied": cap_applied,
        "subordinate_remaining": subordinate_remaining,
    }

"""ADR-0012 Conservative-package stacked-credit allocation.

Gated by ``Commission Settings.enable_stacked_credit_allocation`` (default off,
i.e. production activation disabled until the implementation and acceptance
gate pass). When the gate is off, ``build_credit_events_for_invoice`` keeps the
interim behavior (full value per component).

Allocation rules (Conservative package, recorded 2027-01-01 as technical
direction):
  #1 BASE primary only (B)   #2 Primary + overlay (D)
  #3 Largest remainder (A)    #4 Partner separate stream (C)
  #5 Follow original allocation (C)  #6 audit evidence required
  #7 forward-only, enable after implementation + CI.
"""

from __future__ import annotations

import math

import frappe
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_commission_management import sales_credit
from sales_commission_management.sales_commission_management.item_attribution import (
    STACK_BASE,
)

ALLOCATION_METHOD = "ADR-0012-conservative-v1"
ALLOCATION_VERSION = "ADR-0012-conservative-v1"
CREDIT_POOL_SPECIALIST_OVERLAY = sales_credit.CREDIT_POOL_SPECIALIST_OVERLAY
CREDIT_TYPE_SPECIALIST_OVERLAY = sales_credit.CREDIT_TYPE_SPECIALIST_OVERLAY


def is_enabled():
    """Production activation gate (default off)."""
    if getattr(frappe.flags, "enable_stacked_credit_allocation", None) is not None:
        return bool(frappe.flags.enable_stacked_credit_allocation)
    try:
        if frappe.db and frappe.db.exists("DocType", "Commission Settings"):
            value = frappe.db.get_single_value(
                "Commission Settings", "enable_stacked_credit_allocation"
            )
            return bool(value)
    except Exception:
        return False
    return False


def _precision(precision=None):
    return sales_credit._precision(precision)


def _allocate_units(total, weights, precision):
    return sales_credit._allocate_units(total, weights, precision)


def _base_event(source, dimensions, measurement, credit_rule, credit_rule_version, credit_stream_key):
    return sales_credit._base_event(
        source, dimensions, measurement, credit_rule, credit_rule_version, credit_stream_key
    )


def _audit_snapshot(component, row, amount, quantity, stream, contributor, partner_policy):
    return {
        "partner_policy": partner_policy,
        "contributor_type": contributor.get("contributor_type") if isinstance(contributor, dict) else None,
        "pool_code": (contributor.get("pool_code") if isinstance(contributor, dict) else None),
        "allocated_percentage": flt(contributor.get("allocated_percentage")) if isinstance(contributor, dict) else None,
        "measurement_amount": amount,
        "measurement_quantity": quantity,
        "allocation_method": ALLOCATION_METHOD,
        "allocation_version": ALLOCATION_VERSION,
        "allocation_percentage": (
            flt(contributor.get("allocated_percentage")) if isinstance(contributor, dict) else None
        ),
        "allocation_source": stream,
        "stack_group": (component.get("stack_group") if isinstance(component, dict) else None),
    }


def allocate_row_components(source, measurement, components, dimensions=None, precision=None, partner_policy=None, recipient_resolver=None, on_date=None):
    """Allocate one invoice row's credit under the Conservative package.

    Returns a list of credit-event dicts with computed event_keys. Primary BASE
    credit never exceeds the source row value; specialist and partner
    contributions are emitted as separate overlay streams so they never inflate
    primary company-sales totals.
    """
    precision = _precision(precision)
    partner_policy = partner_policy or sales_credit.PARTNER_POLICY_ADDITIVE_OVERLAY
    amount = sales_credit.flt(sales_credit._get(measurement, "amount"))
    quantity = sales_credit.flt(sales_credit._get(measurement, "quantity"))
    if not math.isfinite(amount) or not math.isfinite(quantity):
        frappe.throw(_("Sales credit measurement must be a finite number."))

    on_date = on_date or sales_credit._get(source, "posting_date")
    events = []

    for component in components or []:
        stack_group = component.get("stack_group")
        contributors = component.get("contributors") or []
        stream_key = component.get("attribution_id")
        if not stream_key:
            frappe.throw(_("Sales credit requires a credit stream key."))

        # External partner component (no contributors, but a partner_rate).
        if component.get("beneficiary_type") == "Sales Partner" and component.get("partner"):
            rate = sales_credit.flt(component.get("partner_rate", 0))
            if rate <= 0:
                continue
            allocated_amount = sales_credit._amount(amount * rate / 100.0, precision)
            allocated_quantity = sales_credit.flt(
                quantity * rate / 100.0, sales_credit.QUANTITY_PRECISION
            )
            event = _base_event(
                source, dimensions or {}, measurement,
                component.get("rule"), component.get("plan_version"), stream_key,
            )
            event.update(
                {
                    "credit_type": sales_credit.CREDIT_TYPE_PARTNER_OVERLAY,
                    "credit_pool": sales_credit.CREDIT_POOL_PARTNER_OVERLAY,
                    "recipient_type": "Sales Partner",
                    "recipient_id": component["partner"],
                    "position": None,
                    "position_assignment": None,
                    "credit_split_pct": rate,
                    "credited_amount": allocated_amount,
                    "credited_quantity": allocated_quantity,
                    "calculation_snapshot": {
                        "partner_policy": partner_policy,
                        "contributor_type": "Sales Partner",
                        "pool_code": "EXTERNAL_PARTNER",
                        "allocated_percentage": rate,
                        "measurement_amount": amount,
                        "measurement_quantity": quantity,
                        "allocation_method": ALLOCATION_METHOD,
                        "allocation_version": ALLOCATION_VERSION,
                        "allocation_percentage": rate,
                        "allocation_source": "PARTNER_OVERLAY",
                        "stack_group": stack_group,
                    },
                }
            )
            event["event_key"] = sales_credit.build_credit_event_key(event)
            events.append(event)
            continue

        if not contributors:
            continue

        if stack_group == STACK_BASE:
            # Primary stream: reuse existing deterministic largest-remainder
            # allocation for the BASE component's contributors. Partner
            # contributors inside BASE become independent overlay streams
            # (PARTNER_POLICY_ADDITIVE_OVERLAY), so they never inflate primary.
            evs = sales_credit.build_primary_credit_events(
                source,
                measurement,
                contributors,
                credit_rule=component.get("rule"),
                credit_rule_version=component.get("plan_version"),
                credit_stream_key=stream_key,
                dimensions=dimensions or {},
                partner_policy=sales_credit.PARTNER_POLICY_ADDITIVE_OVERLAY,
                recipient_resolver=recipient_resolver,
                on_date=on_date,
                precision=precision,
            )
            for ev in evs:
                snap = ev.get("calculation_snapshot") or {}
                snap.update(
                    {
                        "allocation_method": ALLOCATION_METHOD,
                        "allocation_version": ALLOCATION_VERSION,
                        "allocation_percentage": ev.get("credit_split_pct"),
                        "allocation_source": "BASE_PRIMARY",
                        "stack_group": stack_group,
                    }
                )
                ev["calculation_snapshot"] = snap
            events.extend(evs)
            continue

        # Specialist overlay stream: full row value for visibility, split across
        # contributors by largest remainder, but in a pool that is never summed
        # into primary company-sales totals.
        weights = [
            sales_credit._validated_split(c.get("allocated_percentage", 0))
            for c in contributors
        ]
        if sum(weights) <= 0:
            frappe.throw(_("Cannot allocate credit over zero weights."))
        allocated_amounts = _allocate_units(amount, weights, precision)
        allocated_quantities = _allocate_units(quantity, weights, sales_credit.QUANTITY_PRECISION)
        for contributor, amt, qty in zip(contributors, allocated_amounts, allocated_quantities):
            recipient = (
                contributor.get("sales_person")
                or contributor.get("recipient_id")
                or contributor.get("sales_partner")
            )
            if not recipient:
                frappe.throw(_("Contributor is missing its recipient."))
            ctype = contributor.get("contributor_type") or "Sales Person"
            recipient_type = "Sales Partner" if ctype == "Sales Partner" else "Sales Person"
            event = _base_event(
                source, dimensions or {}, measurement,
                component.get("rule"), component.get("plan_version"), stream_key,
            )
            event.update(
                {
                    "credit_type": CREDIT_TYPE_SPECIALIST_OVERLAY,
                    "credit_pool": CREDIT_POOL_SPECIALIST_OVERLAY,
                    "recipient_type": recipient_type,
                    "recipient_id": recipient,
                    "position": None,
                    "position_assignment": None,
                    "credit_split_pct": contributor.get("allocated_percentage"),
                    "credited_amount": amt,
                    "credited_quantity": qty,
                    "calculation_snapshot": _audit_snapshot(
                        component, {}, amount, quantity, "SPECIALIST_OVERLAY",
                        contributor, sales_credit.PARTNER_POLICY_ADDITIVE_OVERLAY,
                    ),
                }
            )
            event["event_key"] = sales_credit.build_credit_event_key(event)
            events.append(event)

    return events
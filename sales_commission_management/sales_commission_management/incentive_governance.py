"""Enterprise governance for the incentive ledger (Stage 7).

Governs the Stage 4 credit ledger and everything derived from it:

- **Reconciliation** - compare a freshly generated ledger with the persisted
  one: missing, unexpected and field-level drifting events (every field of the
  event contract, not only the identity hash inputs).
- **Replay** - prove generation is deterministic: the same sources produced
  twice yield the same identities and measurements, event identities are
  re-derived rather than trusted, and no identity appears twice across
  distinct sources.
- **Period close** - build the evidence a close decision needs: the ledger is
  valid, every credit of the period belongs to it, and every cancelled source
  is fully reversed or explicitly accounted for. The evidence binds every
  per-event fact and carries a deterministic hash so the decision is
  reproducible and auditable.
- **Performance** - bounded batching for large ledgers so governance never
  needs the whole history in one pass.

Governance only reads: it never creates, mutates or reverses a credit. The
evidence hash is an integrity check (unkeyed SHA-256), not an authenticity
proof.
"""

import hashlib
import json

import frappe
from frappe import _
from frappe.utils import flt, getdate

from sales_commission_management.sales_commission_management.sales_credit import (
    EVENT_FIELDS,
    build_credit_event_key,
    validate_credit_ledger,
)

RECONCILE_AMOUNT_FIELDS = ("credited_amount", "credited_quantity")
RECONCILE_PCT_FIELDS = ("credit_split_pct",)

_MEASURED_FIELDS = ("credited_amount", "credited_quantity", "credit_split_pct")

_REQUIRED_EVIDENCE_KEYS = (
    "period",
    "event_count",
    "totals_by_currency",
    "document_dates",
    "events",
    "out_of_period",
    "unreversed_cancelled",
    "cancelled_sources_without_credit",
    "fully_reversed_streams",
    "ready_to_close",
    "evidence_hash",
)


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


def _pct_tolerance(precision):
    """Percentages are not money: never loosen them below a hundredth."""
    return min(_tolerance(precision), 0.01)


def _amount(value, precision):
    return flt(value, precision)


def _index(events, label):
    indexed = {}
    for event in events or []:
        key = _get(event, "event_key")
        if not key:
            frappe.throw(_("{0} contains a credit event without identity.").format(label))
        if key in indexed:
            frappe.throw(_("{0} contains duplicate credit event {1}.").format(label, key))
        indexed[key] = event
    return indexed


def _field_drift(key, expected_event, actual_event, tolerance, pct_tolerance):
    drift = []
    for field in EVENT_FIELDS:
        if field == "event_key":
            continue
        if field not in expected_event or field not in actual_event:
            drift.append(
                {
                    "event_key": key,
                    "field": field,
                    "reason": "missing",
                    "expected": expected_event.get(field),
                    "actual": actual_event.get(field),
                }
            )
            continue
        expected_value = expected_event.get(field)
        actual_value = actual_event.get(field)
        if field in RECONCILE_AMOUNT_FIELDS:
            if abs(flt(expected_value) - flt(actual_value)) <= tolerance:
                continue
        elif field in RECONCILE_PCT_FIELDS:
            if abs(flt(expected_value) - flt(actual_value)) <= pct_tolerance:
                continue
        elif expected_value == actual_value:
            continue
        drift.append(
            {
                "event_key": key,
                "field": field,
                "expected": expected_value,
                "actual": actual_value,
            }
        )
    return drift


def reconcile_credit_ledger(expected, actual, precision=None):
    """Reconcile a regenerated ledger against the persisted one.

    Returns ``{matched, missing, unexpected, drift, vacuous, is_reconciled}``.
    Every contract field is compared: amounts and quantities at accounting
    tolerance, percentages at percentage tolerance, everything else exactly.
    A field missing on either side is drift - it is never read as zero.
    """
    precision = _precision(precision)
    tolerance = _tolerance(precision)
    pct_tolerance = _pct_tolerance(precision)
    expected_by_key = _index(expected, "Expected ledger")
    actual_by_key = _index(actual, "Actual ledger")
    common = set(expected_by_key) & set(actual_by_key)
    missing = sorted(set(expected_by_key) - set(actual_by_key))
    unexpected = sorted(set(actual_by_key) - set(expected_by_key))
    drift = []
    for key in sorted(common):
        drift.extend(
            _field_drift(
                key,
                expected_by_key[key],
                actual_by_key[key],
                tolerance,
                pct_tolerance,
            )
        )
    return {
        "matched": len(common),
        "missing": missing,
        "unexpected": unexpected,
        "drift": drift,
        "vacuous": not expected_by_key and not actual_by_key,
        "is_reconciled": not (missing or unexpected or drift),
    }


def _snapshot(events, label, precision):
    """Copy measured values now; a shared mutable buffer must not hide drift."""
    snapshot = {}
    for key, event in _index(events, label).items():
        if key != build_credit_event_key(event):
            frappe.throw(_("Replay produced a stale credit identity {0}.").format(key))
        snapshot[key] = tuple(
            flt(_get(event, field), precision) for field in _MEASURED_FIELDS
        )
    return snapshot


def _source_label(source):
    if isinstance(source, str):
        return source
    doctype = _get(source, "doctype")
    name = _get(source, "name")
    if doctype and name:
        return f"{doctype} {name}"
    return str(source)


def _measurements_match(first, second, tolerance, pct_tolerance):
    for index, field in enumerate(_MEASURED_FIELDS):
        limit = pct_tolerance if field in RECONCILE_PCT_FIELDS else tolerance
        if abs(first[index] - second[index]) > limit:
            return False
    return True


def replay_credit_generation(sources, generator, precision=None):
    """Prove that generation is deterministic for every distinct source.

    ``generator(source)`` is run twice per source and both passes are
    snapshotted immediately. Any difference in identities or measurements is
    drift, an identity emitted by two distinct sources is a duplicate, and a
    stale event identity fails closed. Repeated entries of the same source are
    processed once: they are not non-determinism.
    """
    precision = _precision(precision)
    tolerance = _tolerance(precision)
    pct_tolerance = _pct_tolerance(precision)
    first_pass = {}
    drift = []
    duplicates = []
    seen_sources = set()
    source_count = 0
    for source in sources or []:
        label = _source_label(source)
        if label in seen_sources:
            continue
        seen_sources.add(label)
        source_count += 1
        first = _snapshot(generator(source) or [], "Replay first pass", precision)
        second = _snapshot(generator(source) or [], "Replay second pass", precision)
        if set(first) != set(second):
            drift.append(
                {
                    "source": label,
                    "kind": "identity_set",
                    "first": sorted(first),
                    "second": sorted(second),
                }
            )
        for key in sorted(set(first) & set(second)):
            if not _measurements_match(
                first[key], second[key], tolerance, pct_tolerance
            ):
                drift.append(
                    {
                        "source": label,
                        "kind": "measurement",
                        "event_key": key,
                        "first": first[key],
                        "second": second[key],
                    }
                )
        for key in first:
            if key in first_pass:
                duplicates.append(key)
            else:
                first_pass[key] = first[key]
    return {
        "sources": source_count,
        "events": len(first_pass),
        "drift": drift,
        "duplicates": sorted(set(duplicates)),
        "vacuous": source_count == 0,
        "is_deterministic": not drift and not duplicates,
    }


def _stream_of(event):
    """One recipient stream: a reversal nets against exactly its original."""
    return (
        _get(event, "source_doctype"),
        _get(event, "source_document"),
        _get(event, "source_row"),
        _get(event, "credit_stream_key"),
        _get(event, "metric"),
        _get(event, "recipient_type"),
        _get(event, "recipient_id"),
    )


def _merge_ledgers(*ledgers):
    merged = {}
    for ledger in ledgers:
        for event in ledger:
            key = _get(event, "event_key")
            if not key:
                frappe.throw(_("Credit event without identity."))
            if key in merged and merged[key] != event:
                frappe.throw(
                    _("Credit event {0} appears with conflicting content.").format(key)
                )
            merged[key] = event
    return merged


def _period_bounds(period):
    from_date = _get(period, "from_date")
    to_date = _get(period, "to_date")
    if not from_date or not to_date:
        frappe.throw(_("A period close needs both a from_date and a to_date."))
    try:
        period_from = getdate(from_date)
        period_to = getdate(to_date)
    except (TypeError, ValueError):
        frappe.throw(_("The period bounds are not valid dates."))
    if period_from is None or period_to is None:
        frappe.throw(_("The period bounds are not valid dates."))
    if period_from > period_to:
        frappe.throw(_("The period ends before it starts."))
    return period_from, period_to


def _cancelled_keys(cancelled_sources):
    keys = set()
    for source in cancelled_sources or set():
        if (
            not isinstance(source, (tuple, list))
            or len(source) != 2
            or not all(isinstance(value, str) and value for value in source)
        ):
            frappe.throw(
                _("Cancelled source {0} must be a (doctype, document) pair.").format(
                    source
                )
            )
        keys.add((source[0], source[1]))
    return keys


def _fully_reversed_originals(events, tolerance):
    """Originals whose amount AND quantity are covered by their reversals."""
    originals = {}
    reversed_amounts = {}
    reversed_quantities = {}
    for event in events:
        key = _get(event, "event_key")
        if _get(event, "event_type") == "Credit":
            originals[key] = (
                abs(flt(_get(event, "credited_amount"))),
                abs(flt(_get(event, "credited_quantity"))),
            )
        elif _get(event, "event_type") == "Reversal":
            original = _get(event, "reverses_event")
            reversed_amounts[original] = reversed_amounts.get(original, 0.0) + abs(
                flt(_get(event, "credited_amount"))
            )
            reversed_quantities[original] = reversed_quantities.get(original, 0.0) + abs(
                flt(_get(event, "credited_quantity"))
            )
    count = 0
    for key, (amount, quantity) in originals.items():
        if key not in reversed_amounts:
            continue
        if (
            amount - reversed_amounts[key] <= tolerance
            and quantity - reversed_quantities[key] <= tolerance
        ):
            count += 1
    return count


def _canonical_event(event):
    """Every contract field, with a persisted JSON snapshot decoded."""
    payload = {}
    for field in EVENT_FIELDS:
        value = _get(event, field)
        if field == "calculation_snapshot" and isinstance(value, str):
            try:
                value = json.loads(value)
            except (TypeError, ValueError):
                pass
        payload[field] = value
    return payload


def build_period_evidence(
    credit_events,
    period,
    date_resolver=None,
    cancelled_sources=None,
    reference_events=None,
    precision=None,
):
    """Evidence for a period-close decision over a period's credit ledger.

    ``credit_events`` is the complete ledger of the period. ``reference_events``
    are prior events needed to validate this period's reversals; they are
    validated and netted but are not subject to period membership. Fails
    closed on an invalid ledger, an undated credit, or a malformed cancelled
    source. The returned ``evidence_hash`` binds every per-event fact.
    """
    precision = _precision(precision)
    tolerance = _tolerance(precision)
    events = list(credit_events or [])
    references = list(reference_events or [])
    if not date_resolver:
        frappe.throw(_("A period close needs a document date for every credit."))
    period_from, period_to = _period_bounds(period)
    cancelled = _cancelled_keys(cancelled_sources)
    union = _merge_ledgers(events, references)
    validate_credit_ledger(list(union.values()), precision=precision)

    out_of_period = []
    totals_by_currency = {}
    dates_by_key = {}
    facts = []
    for event in events:
        key = _get(event, "event_key")
        document_date = date_resolver(event)
        if not document_date:
            frappe.throw(
                _("No document date for credit {0}; the period cannot be proven.").format(
                    key
                )
            )
        parsed_date = getdate(document_date)
        if parsed_date is None:
            frappe.throw(
                _("Document date for credit {0} is not a date.").format(key)
            )
        dates_by_key[key] = str(parsed_date)
        if not (period_from <= parsed_date <= period_to):
            out_of_period.append(key)
        currency = _get(event, "currency") or ""
        totals_by_currency[currency] = totals_by_currency.get(currency, 0.0) + flt(
            _get(event, "credited_amount")
        )
        facts.append(_canonical_event(event))

    net_by_stream = {}
    quantity_by_stream = {}
    for event in union.values():
        stream = _stream_of(event)
        net_by_stream[stream] = net_by_stream.get(stream, 0.0) + flt(
            _get(event, "credited_amount")
        )
        quantity_by_stream[stream] = quantity_by_stream.get(stream, 0.0) + flt(
            _get(event, "credited_quantity")
        )
    unreversed_cancelled = []
    for stream, net in sorted(net_by_stream.items(), key=lambda item: str(item[0])):
        net_quantity = quantity_by_stream.get(stream, 0.0)
        if abs(net) <= tolerance and abs(net_quantity) <= tolerance:
            continue
        if (stream[0], stream[1]) in cancelled:
            unreversed_cancelled.append(
                {
                    "source_doctype": stream[0],
                    "source_document": stream[1],
                    "source_row": stream[2],
                    "recipient_type": stream[5],
                    "recipient_id": stream[6],
                    "net_amount": _amount(net, precision),
                    "net_quantity": _amount(net_quantity, precision),
                }
            )
    sources_with_credit = {(stream[0], stream[1]) for stream in net_by_stream}
    cancelled_without_credit = sorted(
        source for source in cancelled if source not in sources_with_credit
    )

    evidence = {
        "period": {"from_date": str(period_from), "to_date": str(period_to)},
        "event_count": len(events),
        "reference_event_count": len(references),
        "ledger_empty": not events,
        "totals_by_currency": {
            currency: _amount(total, precision)
            for currency, total in sorted(totals_by_currency.items())
        },
        "document_dates": dict(sorted(dates_by_key.items())),
        "events": sorted(facts, key=lambda fact: fact["event_key"]),
        "reference_events": [
            _canonical_event(event)
            for event in sorted(references, key=lambda event: _get(event, "event_key"))
        ],
        "out_of_period": sorted(out_of_period),
        "unreversed_cancelled": unreversed_cancelled,
        "cancelled_sources_without_credit": cancelled_without_credit,
        "fully_reversed_streams": _fully_reversed_originals(
            union.values(), tolerance
        ),
        "ready_to_close": not out_of_period
        and not unreversed_cancelled
        and not cancelled_without_credit,
    }
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), default=str)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return evidence


def iter_batches(items, size):
    """Yield bounded lists so a large ledger is processed in chunks."""
    if isinstance(size, float) and not size.is_integer():
        frappe.throw(_("Batch size must be a whole number."))
    size = int(size)
    if size <= 0:
        frappe.throw(_("Batch size must be a positive number."))
    batch = []
    for item in items or []:
        batch.append(item)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def verify_evidence_hash(evidence):
    """Whether period evidence is complete and its hash still matches.

    An integrity check of an unkeyed digest, not an authenticity proof.
    """
    if not isinstance(evidence, dict):
        return False
    if any(key not in evidence for key in _REQUIRED_EVIDENCE_KEYS):
        return False
    if not isinstance(evidence.get("period"), dict):
        return False
    payload = {key: value for key, value in evidence.items() if key != "evidence_hash"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return expected == evidence["evidence_hash"]

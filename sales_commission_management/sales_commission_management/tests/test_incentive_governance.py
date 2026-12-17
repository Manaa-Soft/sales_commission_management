"""Stage 7: Enterprise governance contract tests.

Reconciliation, replay, period-close evidence and bounded batching over the
Stage 4 credit ledger. Real credit events are built through the credit engine,
so governance is exercised against the same contract it governs.
"""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    incentive_governance as gov,
)
from sales_commission_management.sales_commission_management import sales_credit as sc

PERIOD = {"from_date": "2026-03-01", "to_date": "2026-03-31"}


def _events(
    persons=(("SP-1", 60), ("SP-2", 40)),
    source_document="SI-1",
    source_row="ROW-1",
    amount=1000.0,
    quantity=10.0,
):
    return sc.build_primary_credit_events(
        {
            "source_doctype": "Sales Invoice",
            "source_document": source_document,
            "source_row": source_row,
        },
        {
            "metric": "Net Sales",
            "amount": amount,
            "quantity": quantity,
            "currency": "YER",
        },
        [
            {
                "sales_person": name,
                "allocated_percentage": pct,
                "contributor_type": "Sales Person",
            }
            for name, pct in persons
        ],
        credit_rule="R-1",
        credit_rule_version="CPV-1",
        credit_stream_key="STREAM-" + source_row,
        dimensions={
            "company": "C1",
            "region": "T-WEST",
            "item_group": "Products",
            "item_code": "01111",
            "customer": "CUST-1",
        },
        recipient_resolver=lambda p, d: None,
        on_date="2026-03-01",
        precision=2,
    )


def _dates(**overrides):
    dates = {("Sales Invoice", "SI-1"): "2026-03-15"}
    dates.update(overrides)
    return dates


def _resolver(dates):
    return lambda event: dates.get(
        (event["source_doctype"], event["source_document"])
    )


class TestReconciliation(unittest.TestCase):
    def test_identical_ledgers_reconcile(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertTrue(report["is_reconciled"])
        self.assertEqual(report["matched"], 2)
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["unexpected"], [])
        self.assertEqual(report["drift"], [])

    def test_missing_event_reported(self):
        expected = _events()
        report = gov.reconcile_credit_ledger(expected, expected[1:], precision=2)
        self.assertFalse(report["is_reconciled"])
        self.assertEqual(report["missing"], [expected[0]["event_key"]])

    def test_unexpected_event_reported(self):
        expected = _events()
        extra = _events(source_row="ROW-2")[0]
        report = gov.reconcile_credit_ledger(expected, expected + [extra], precision=2)
        self.assertFalse(report["is_reconciled"])
        self.assertEqual(report["unexpected"], [extra["event_key"]])

    def test_amount_drift_reported(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        actual[0]["credited_amount"] += 10.0
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertFalse(report["is_reconciled"])
        self.assertEqual(report["drift"][0]["event_key"], expected[0]["event_key"])
        self.assertEqual(report["drift"][0]["field"], "credited_amount")

    def test_drift_within_tolerance_not_reported(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        actual[0]["credited_amount"] += 0.001
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertTrue(report["is_reconciled"])

    def test_recipient_drift_reported(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        actual[0]["recipient_id"] = "SP-X"
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertEqual(report["drift"][0]["field"], "recipient_id")

    def test_currency_drift_reported(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        actual[0]["currency"] = "USD"
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertFalse(report["is_reconciled"])
        self.assertEqual(report["drift"][0]["field"], "currency")

    def test_quantity_drift_reported(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        actual[0]["credited_quantity"] += 1.0
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertFalse(report["is_reconciled"])
        self.assertEqual(report["drift"][0]["field"], "credited_quantity")

    def test_missing_field_is_drift_not_zero(self):
        expected = _events()
        actual = [dict(event) for event in expected]
        del actual[0]["credited_amount"]
        report = gov.reconcile_credit_ledger(expected, actual, precision=2)
        self.assertFalse(report["is_reconciled"])
        self.assertEqual(report["drift"][0]["field"], "credited_amount")

    def test_empty_ledgers_reconcile(self):
        report = gov.reconcile_credit_ledger([], [], precision=2)
        self.assertTrue(report["is_reconciled"])
        self.assertTrue(report["vacuous"])


class TestReplay(unittest.TestCase):
    def test_deterministic_generation_replays(self):
        report = gov.replay_credit_generation(
            ["SI-1", "SI-2"],
            lambda source: _events(source_document=source),
            precision=2,
        )
        self.assertTrue(report["is_deterministic"])
        self.assertEqual(report["sources"], 2)
        self.assertEqual(report["events"], 4)
        self.assertEqual(report["drift"], [])
        self.assertEqual(report["duplicates"], [])

    def test_non_deterministic_generation_reports_drift(self):
        calls = {"n": 0}

        def generator(source):
            calls["n"] += 1
            # A different amount on every call: replay must detect it.
            return _events(source_document=source, amount=1000.0 + calls["n"])

        report = gov.replay_credit_generation(["SI-1"], generator, precision=2)
        self.assertFalse(report["is_deterministic"])
        self.assertEqual(len(report["drift"]), 2)

    def test_duplicate_keys_across_sources_reported(self):
        # A generator that ignores the source produces the same identity twice.
        report = gov.replay_credit_generation(
            ["SI-1", "SI-2"],
            lambda source: _events(source_document="SI-1"),
            precision=2,
        )
        self.assertFalse(report["is_deterministic"])
        self.assertEqual(len(report["duplicates"]), 2)

    def test_quantity_drift_detected(self):
        calls = {"n": 0}

        def generator(source):
            calls["n"] += 1
            events = _events(source_document=source)
            events[0]["credited_quantity"] += calls["n"]
            return events

        report = gov.replay_credit_generation(["SI-1"], generator, precision=2)
        self.assertFalse(report["is_deterministic"])

    def test_shared_mutable_buffer_detected(self):
        shared = _events(source_document="SI-1")

        def generator(source):
            for event in shared:
                event["credited_amount"] += 1.0
            return shared

        report = gov.replay_credit_generation(["SI-1"], generator, precision=2)
        self.assertFalse(report["is_deterministic"])

    def test_stale_event_key_rejected(self):
        def generator(source):
            events = _events(source_document=source)
            events[0]["event_key"] = "0" * 64
            return events

        with self.assertRaises(frappe.ValidationError):
            gov.replay_credit_generation(["SI-1"], generator, precision=2)

    def test_repeated_source_not_reported_as_duplicate(self):
        report = gov.replay_credit_generation(
            ["SI-1", "SI-1"],
            lambda source: _events(source_document="SI-1"),
            precision=2,
        )
        self.assertTrue(report["is_deterministic"])


class TestPeriodEvidence(unittest.TestCase):
    def _evidence(self, events, cancelled=None, dates=None):
        return gov.build_period_evidence(
            events,
            PERIOD,
            date_resolver=_resolver(dates or _dates()),
            cancelled_sources=cancelled or set(),
            precision=2,
        )

    def test_ready_to_close(self):
        evidence = self._evidence(_events())
        self.assertTrue(evidence["ready_to_close"])
        self.assertEqual(evidence["event_count"], 2)
        self.assertEqual(len(evidence["evidence_hash"]), 64)
        self.assertEqual(evidence["totals_by_currency"], {"YER": 1000.0})

    def test_out_of_period_event_blocks_close(self):
        evidence = self._evidence(
            _events(), dates={("Sales Invoice", "SI-1"): "2026-04-01"}
        )
        self.assertFalse(evidence["ready_to_close"])
        self.assertEqual(len(evidence["out_of_period"]), 2)

    def test_cancelled_source_must_be_fully_reversed(self):
        events = _events()
        evidence = self._evidence(
            events, cancelled={("Sales Invoice", "SI-1")}
        )
        self.assertFalse(evidence["ready_to_close"])
        self.assertEqual(len(evidence["unreversed_cancelled"]), 2)

    def test_cancelled_source_fully_reversed_is_ready(self):
        events = _events()
        reversals = [sc.reverse_credit_event(event, precision=2) for event in events]
        evidence = self._evidence(
            events + reversals, cancelled={("Sales Invoice", "SI-1")}
        )
        self.assertTrue(evidence["ready_to_close"])
        self.assertEqual(evidence["fully_reversed_streams"], 2)

    def test_invalid_ledger_is_rejected(self):
        events = _events()
        events[0]["credit_pool"] = "TEAM_ROLLUP"
        with self.assertRaises(frappe.ValidationError):
            self._evidence(events)

    def test_missing_document_date_fails_closed(self):
        with self.assertRaises(frappe.ValidationError):
            gov.build_period_evidence(
                _events(),
                PERIOD,
                date_resolver=lambda event: None,
                precision=2,
            )

    def test_evidence_hash_is_deterministic_and_content_bound(self):
        first = self._evidence(_events())
        second = self._evidence(_events())
        self.assertEqual(first["evidence_hash"], second["evidence_hash"])
        changed = self._evidence(
            _events(), dates={("Sales Invoice", "SI-1"): "2026-03-20"}
        )
        self.assertNotEqual(first["evidence_hash"], changed["evidence_hash"])

    def test_empty_period_is_ready(self):
        evidence = self._evidence([])
        self.assertTrue(evidence["ready_to_close"])
        self.assertTrue(evidence["ledger_empty"])
        self.assertEqual(evidence["event_count"], 0)

    def test_quantity_only_cancelled_source_blocks_close(self):
        events = _events(amount=0.0, quantity=10.0)
        evidence = self._evidence(events, cancelled={("Sales Invoice", "SI-1")})
        self.assertFalse(evidence["ready_to_close"])
        self.assertEqual(len(evidence["unreversed_cancelled"]), 2)

    def test_partial_quantity_reversal_not_fully_reversed(self):
        events = _events(amount=0.0, quantity=10.0)
        reversal = sc.reverse_credit_event(events[0], reversed_quantity=5, precision=2)
        evidence = self._evidence(events + [reversal])
        self.assertEqual(evidence["fully_reversed_streams"], 0)

    def test_evidence_hash_binds_every_event_fact(self):
        events = _events()
        changed = [dict(event) for event in events]
        changed[0]["region"] = "T-EAST"  # not an identity field
        self.assertNotEqual(
            self._evidence(events)["evidence_hash"],
            self._evidence(changed)["evidence_hash"],
        )

    def test_missing_period_bounds_rejected(self):
        for period in (None, {"from_date": "2026-03-01"}, {"to_date": "2026-03-31"}):
            with self.assertRaises(frappe.ValidationError):
                gov.build_period_evidence(
                    _events(), period, date_resolver=_resolver(_dates()), precision=2
                )

    def test_cancelled_source_without_credit_blocks_close(self):
        evidence = self._evidence(
            _events(), cancelled={("Sales Invoice", "SI-OTHER")}
        )
        self.assertFalse(evidence["ready_to_close"])
        self.assertEqual(
            evidence["cancelled_sources_without_credit"],
            [("Sales Invoice", "SI-OTHER")],
        )

    def test_malformed_cancelled_source_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._evidence(_events(), cancelled={"SI-1"})

    def test_redistribution_changes_evidence_hash(self):
        events = _events()
        swapped = [dict(event) for event in events]
        swapped[0]["credited_amount"], swapped[1]["credited_amount"] = (
            swapped[1]["credited_amount"],
            swapped[0]["credited_amount"],
        )
        first = self._evidence(events)
        second = self._evidence(swapped)
        self.assertEqual(first["totals_by_currency"], second["totals_by_currency"])
        self.assertNotEqual(first["evidence_hash"], second["evidence_hash"])

    def test_prior_period_original_resolves_with_reference_events(self):
        early = _events(source_document="SI-0")
        dates = _dates()
        dates[("Sales Invoice", "SI-0")] = "2026-02-10"
        reversal = sc.reverse_credit_event(early[0], precision=2)

        def resolver(event):
            if event["event_type"] == "Reversal":
                return "2026-03-05"
            return dates.get((event["source_doctype"], event["source_document"]))

        evidence = gov.build_period_evidence(
            [reversal],
            PERIOD,
            date_resolver=resolver,
            reference_events=early,
            precision=2,
        )
        self.assertTrue(evidence["ready_to_close"])
        self.assertEqual(evidence["reference_event_count"], 2)

    def test_verify_evidence_hash(self):
        evidence = self._evidence(_events())
        self.assertTrue(gov.verify_evidence_hash(evidence))
        tampered = dict(evidence)
        tampered["event_count"] = 99
        self.assertFalse(gov.verify_evidence_hash(tampered))
        # A self-consistent digest over an empty payload is not evidence.
        import hashlib

        self.assertFalse(
            gov.verify_evidence_hash(
                {"evidence_hash": hashlib.sha256(b"{}").hexdigest()}
            )
        )


class TestBatching(unittest.TestCase):
    def test_batches_with_remainder(self):
        self.assertEqual(list(gov.iter_batches([1, 2, 3, 4, 5], 2)), [[1, 2], [3, 4], [5]])

    def test_empty_input_yields_nothing(self):
        self.assertEqual(list(gov.iter_batches([], 3)), [])

    def test_invalid_size_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            list(gov.iter_batches([1], 0))
        with self.assertRaises(frappe.ValidationError):
            list(gov.iter_batches([1, 2, 3], 1.5))

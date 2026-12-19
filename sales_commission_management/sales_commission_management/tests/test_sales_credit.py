"""Stage 4: Sales Credit Engine contract tests.

Direct / split / partner / controlled manager roll-up, reversal lifecycle and
ledger invariants, with injected resolvers so the engine is testable without a
database.
"""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    sales_credit as sc,
)


def _source(**overrides):
    values = {
        "source_doctype": "Sales Invoice",
        "source_document": "SI-1",
        "source_row": "ROW-1",
    }
    values.update(overrides)
    return values


def _measurement(**overrides):
    values = {
        "metric": "Net Sales",
        "amount": 1000.0,
        "quantity": 10.0,
        "currency": "YER",
        "uom": None,
    }
    values.update(overrides)
    return values


def _person(name="SP-1", pct=100.0):
    return {
        "sales_person": name,
        "sales_partner": None,
        "allocated_percentage": pct,
        "contributor_type": "Sales Person",
        "pool_code": "INTERNAL_SALES",
    }


def _partner(name="PARTNER-1", pct=100.0):
    return {
        "sales_person": None,
        "sales_partner": name,
        "allocated_percentage": pct,
        "contributor_type": "Sales Partner",
        "pool_code": "EXTERNAL_PARTNER",
    }


def _dimensions(**overrides):
    values = {
        "company": "C1",
        "region": "T-WEST",
        "item_code": "01111",
        "item_group": "Products",
        "customer": "CUST-1",
    }
    values.update(overrides)
    return values


def _build(
    contributors,
    policy=sc.PARTNER_POLICY_ADDITIVE_OVERLAY,
    measurement=None,
    dimensions=None,
    recipient_resolver=None,
    stream="STREAM-1",
):
    return sc.build_primary_credit_events(
        _source(),
        measurement or _measurement(),
        contributors,
        credit_rule="R-A",
        credit_rule_version="CPV-A",
        credit_stream_key=stream,
        dimensions=dimensions or _dimensions(),
        partner_policy=policy,
        recipient_resolver=recipient_resolver or (lambda p, d: None),
        on_date="2026-03-01",
        precision=2,
    )


def _rekey(event):
    event["event_key"] = sc.build_credit_event_key(event)
    return event


class TestCreditEventIdentity(unittest.TestCase):
    def _event(self, **overrides):
        event = {
            "source_doctype": "Sales Invoice",
            "source_document": "SI-1",
            "source_row": "ROW-1",
            "credit_rule_version": "CPV-A",
            "recipient_type": "Sales Person",
            "recipient_id": "SP-1",
            "position_assignment": None,
            "credit_pool": "PRIMARY_SELLER",
            "credit_type": "Direct",
            "metric": "Net Sales",
            "credit_stream_key": "STREAM-1",
            "event_type": "Credit",
            "derived_from_credit_event": None,
            "reverses_event": None,
            "credited_amount": 100.0,
            "calculation_snapshot": {"anything": 1},
        }
        event.update(overrides)
        return event

    def test_key_is_deterministic_and_order_independent(self):
        first = self._event()
        second = dict(reversed(list(self._event().items())))
        self.assertEqual(sc.build_credit_event_key(first), sc.build_credit_event_key(second))

    def test_recipient_changes_key(self):
        base = sc.build_credit_event_key(self._event())
        self.assertNotEqual(base, sc.build_credit_event_key(self._event(recipient_id="SP-2")))

    def test_pool_changes_key(self):
        base = sc.build_credit_event_key(self._event())
        self.assertNotEqual(
            base, sc.build_credit_event_key(self._event(credit_pool="PARTNER_OVERLAY"))
        )

    def test_event_type_changes_key(self):
        base = sc.build_credit_event_key(self._event())
        self.assertNotEqual(base, sc.build_credit_event_key(self._event(event_type="Reversal")))

    def test_key_ignores_non_identity_fields(self):
        base = sc.build_credit_event_key(self._event())
        changed = self._event(credited_amount=999.0, calculation_snapshot={"x": 2})
        self.assertEqual(base, sc.build_credit_event_key(changed))

    def test_stream_changes_key(self):
        base = sc.build_credit_event_key(self._event())
        self.assertNotEqual(
            base, sc.build_credit_event_key(self._event(credit_stream_key="STREAM-2"))
        )

    def test_derived_from_changes_key(self):
        base = sc.build_credit_event_key(self._event())
        self.assertNotEqual(
            base, sc.build_credit_event_key(self._event(derived_from_credit_event="K-0"))
        )

    def test_reverses_event_changes_key(self):
        base = sc.build_credit_event_key(self._event())
        self.assertNotEqual(
            base, sc.build_credit_event_key(self._event(reverses_event="K-0"))
        )

    def test_numeric_identity_types_normalize(self):
        # The same logical row must not hash differently because one code path
        # produced "1" and another 1.
        self.assertEqual(
            sc.build_credit_event_key(self._event(source_row="1")),
            sc.build_credit_event_key(self._event(source_row=1)),
        )
        self.assertEqual(
            sc.build_credit_event_key(self._event(source_row=1.0)),
            sc.build_credit_event_key(self._event(source_row=1)),
        )


class TestPrimaryAllocation(unittest.TestCase):
    def test_single_contributor_is_direct(self):
        events = _build([_person(pct=100)])
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["credit_type"], "Direct")
        self.assertEqual(event["credit_pool"], "PRIMARY_SELLER")
        self.assertEqual(event["credit_split_pct"], 100.0)
        self.assertEqual(event["credited_amount"], 1000.0)
        self.assertEqual(event["credited_quantity"], 10.0)
        self.assertEqual(event["recipient_type"], "Sales Person")
        self.assertEqual(event["recipient_id"], "SP-1")

    def test_two_contributors_are_split(self):
        events = _build([_person("SP-1", 60), _person("SP-2", 40)])
        self.assertEqual({e["credit_type"] for e in events}, {"Split"})
        amounts = {e["recipient_id"]: e["credited_amount"] for e in events}
        self.assertEqual(amounts, {"SP-1": 600.0, "SP-2": 400.0})
        self.assertAlmostEqual(sum(e["credited_amount"] for e in events), 1000.0)

    def test_primary_allocation_must_total_100(self):
        with self.assertRaises(frappe.ValidationError):
            _build([_person("SP-1", 60), _person("SP-2", 30)])

    def test_negative_percentage_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            _build([_person("SP-1", 120), _person("SP-2", -20)])

    def test_duplicate_recipient_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            _build([_person("SP-1", 60), _person("SP-1", 40)])

    def test_empty_contributors_produce_no_events(self):
        self.assertEqual(_build([]), [])

    def test_partner_shared_primary_joins_allocation(self):
        events = _build(
            [_person("SP-1", 60), _partner("PARTNER-1", 40)],
            policy=sc.PARTNER_POLICY_SHARED_PRIMARY,
        )
        self.assertEqual(len(events), 2)
        self.assertEqual({e["credit_pool"] for e in events}, {"PRIMARY_SELLER"})
        self.assertEqual(
            {e["recipient_id"]: e["credit_split_pct"] for e in events},
            {"SP-1": 60.0, "PARTNER-1": 40.0},
        )

    def test_partner_additive_overlay_is_independent(self):
        events = _build(
            [_person("SP-1", 100), _partner("PARTNER-1", 40)],
            policy=sc.PARTNER_POLICY_ADDITIVE_OVERLAY,
        )
        by_recipient = {e["recipient_id"]: e for e in events}
        self.assertEqual(by_recipient["SP-1"]["credit_pool"], "PRIMARY_SELLER")
        self.assertEqual(by_recipient["SP-1"]["credit_type"], "Direct")
        self.assertEqual(by_recipient["PARTNER-1"]["credit_pool"], "PARTNER_OVERLAY")
        self.assertEqual(by_recipient["PARTNER-1"]["credit_type"], "Partner Overlay")
        self.assertEqual(by_recipient["PARTNER-1"]["credit_split_pct"], 40.0)

    def test_partner_additive_still_requires_primary_100(self):
        with self.assertRaises(frappe.ValidationError):
            _build(
                [_person("SP-1", 60), _partner("PARTNER-1", 40)],
                policy=sc.PARTNER_POLICY_ADDITIVE_OVERLAY,
            )

    def test_invalid_partner_policy_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            _build([_person()], policy="WHATEVER")

    def test_contributor_without_identity_rejected(self):
        row = _person()
        row["sales_person"] = None
        with self.assertRaises(frappe.ValidationError):
            _build([row])

    def test_missing_rule_version_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            sc.build_primary_credit_events(
                _source(),
                _measurement(),
                [_person()],
                credit_rule="R-A",
                credit_rule_version=None,
                credit_stream_key="STREAM-1",
                partner_policy=sc.PARTNER_POLICY_ADDITIVE_OVERLAY,
                precision=2,
            )

    def test_amounts_rounded_at_accounting_precision(self):
        events = _build(
            [_person(pct=100)],
            measurement=_measurement(amount=100.005, quantity=1),
        )
        self.assertEqual(events[0]["credited_amount"], 100.0)

    def test_events_carry_source_dimensions_and_policy(self):
        event = _build([_person()])[0]
        self.assertEqual(event["source_doctype"], "Sales Invoice")
        self.assertEqual(event["source_document"], "SI-1")
        self.assertEqual(event["source_row"], "ROW-1")
        self.assertEqual(event["credit_rule"], "R-A")
        self.assertEqual(event["credit_rule_version"], "CPV-A")
        self.assertEqual(event["region"], "T-WEST")
        self.assertEqual(event["item_code"], "01111")
        self.assertEqual(event["customer"], "CUST-1")
        self.assertEqual(event["company"], "C1")
        self.assertEqual(event["metric"], "Net Sales")
        self.assertEqual(event["currency"], "YER")
        self.assertEqual(event["event_type"], "Credit")
        self.assertIsNone(event["derived_from_credit_event"])
        self.assertIsNone(event["reverses_event"])

    def test_quantity_keeps_uom_precision(self):
        # Quantity is not money: six decimals survive the allocation.
        events = _build(
            [_person()], measurement=_measurement(amount=100.0, quantity=0.123456)
        )
        self.assertEqual(events[0]["credited_quantity"], 0.123456)

    def test_quantity_reversal_keeps_uom_precision(self):
        original = _build(
            [_person()], measurement=_measurement(amount=0.0, quantity=0.123456)
        )[0]
        reversal = sc.reverse_credit_event(
            original, reversed_quantity=0.123456, precision=2
        )
        self.assertEqual(reversal["credited_quantity"], -0.123456)
        self.assertTrue(
            sc.validate_credit_ledger([original, reversal], precision=2)
        )

    def test_small_quantity_only_credit_can_be_reversed(self):
        # 0.004 is below the 2-decimal money tolerance but a valid quantity at
        # UOM precision.
        original = _build(
            [_person()], measurement=_measurement(amount=0.0, quantity=0.004)
        )[0]
        reversal = sc.reverse_credit_event(original, precision=2)
        self.assertAlmostEqual(reversal["credited_quantity"], -0.004, places=6)
        self.assertTrue(sc.validate_credit_ledger([original, reversal], precision=2))

    def test_small_quantity_partial_and_over_reversal(self):
        original = _build(
            [_person()], measurement=_measurement(amount=0.0, quantity=0.004)
        )[0]
        partial = sc.reverse_credit_event(original, reversed_quantity=0.001, precision=2)
        self.assertAlmostEqual(partial["credited_quantity"], -0.001, places=6)
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(original, reversed_quantity=0.005, precision=2)

    def test_event_keys_unique_per_recipient(self):
        events = _build([_person("SP-1", 50), _person("SP-2", 50)])
        keys = [e["event_key"] for e in events]
        self.assertEqual(len(keys), len(set(keys)))

    def test_primary_amounts_sum_to_measurement(self):
        # Per-recipient rounding must not lose the residual.
        events = _build(
            [_person("SP-1", 33.33), _person("SP-2", 33.33), _person("SP-3", 33.34)],
            measurement=_measurement(amount=100.01, quantity=10.01),
        )
        self.assertAlmostEqual(
            sum(e["credited_amount"] for e in events), 100.01, places=2
        )
        self.assertAlmostEqual(
            sum(e["credited_quantity"] for e in events), 10.01, places=2
        )

    def test_allocation_boundary(self):
        # The 100% gate is at accounting precision, not a 0.5% band.
        with self.assertRaises(frappe.ValidationError):
            _build([_person("SP-1", 60), _person("SP-2", 39.6)])
        events = _build([_person("SP-1", 60), _person("SP-2", 40.004)])
        self.assertEqual(len(events), 2)

    def test_zero_overlay_not_materialized(self):
        events = _build([_person("SP-1", 100), _partner("PARTNER-1", 0)])
        self.assertEqual([e["recipient_id"] for e in events], ["SP-1"])


class TestManagerRollup(unittest.TestCase):
    def _primary(self, position="P-1", assignment="SPA-1", pct=100):
        return _build(
            [_person(pct=pct)],
            recipient_resolver=lambda p, d: {
                "position": position,
                "position_assignment": assignment,
            },
        )

    def _policy(self, factor=50, allow=False, version="MOR-1"):
        return {
            "rollup_credit_factor_pct": factor,
            "allow_rollup_of_rollup": allow,
            "policy_version": version,
        }

    def _derive(self, events, parents=("P-MGR",), policy=None):
        return sc.derive_rollup_credit_events(
            events,
            policy or self._policy(),
            rollup_resolver=lambda position, on_date: list(parents),
            assignment_resolver=lambda position, on_date: "SPA-" + position,
            on_date="2026-03-01",
            precision=2,
        )

    def test_manager_rollup_derived_from_primary(self):
        primary = self._primary()
        rollups = self._derive(primary)
        self.assertEqual(len(rollups), 1)
        event = rollups[0]
        self.assertEqual(event["credit_type"], "Management Roll-up")
        self.assertEqual(event["credit_pool"], "TEAM_ROLLUP")
        self.assertEqual(event["recipient_type"], "Position")
        self.assertEqual(event["recipient_id"], "P-MGR")
        self.assertEqual(event["position_assignment"], "SPA-P-MGR")
        self.assertEqual(event["derived_from_credit_event"], primary[0]["event_key"])
        self.assertEqual(event["credited_amount"], 500.0)
        self.assertEqual(event["credit_split_pct"], 50.0)

    def test_no_position_no_rollup(self):
        self.assertEqual(self._derive(self._primary(position=None, assignment=None)), [])

    def test_rollup_never_primary(self):
        event = self._derive(self._primary())[0]
        self.assertNotEqual(event["credit_pool"], "PRIMARY_SELLER")

    def test_rollup_of_rollup_blocked_by_default(self):
        first = self._derive(self._primary())
        second = self._derive(first, parents=("P-DIR",))
        self.assertEqual(second, [])

    def test_rollup_of_rollup_allowed_by_policy(self):
        first = self._derive(self._primary())
        second = self._derive(first, parents=("P-DIR",), policy=self._policy(allow=True))
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]["derived_from_credit_event"], first[0]["event_key"])

    def test_factor_required_and_bounded(self):
        primary = self._primary()
        for bad in (None, 0, -10, 150):
            with self.assertRaises(frappe.ValidationError):
                sc.derive_rollup_credit_events(
                    primary,
                    {"rollup_credit_factor_pct": bad},
                    rollup_resolver=lambda p, d: ["P-MGR"],
                    assignment_resolver=lambda p, d: None,
                    precision=2,
                )

    def test_one_rollup_per_parent(self):
        rollups = self._derive(self._primary(), parents=("P-MGR-1", "P-MGR-2"))
        self.assertEqual({e["recipient_id"] for e in rollups}, {"P-MGR-1", "P-MGR-2"})
        self.assertEqual(len({e["event_key"] for e in rollups}), 2)

    def test_false_string_does_not_allow_rollup_of_rollup(self):
        first = self._derive(self._primary())
        second = self._derive(
            first,
            parents=("P-DIR",),
            policy={
                "rollup_credit_factor_pct": 50,
                "allow_rollup_of_rollup": "false",
                "policy_version": "MOR-1",
            },
        )
        self.assertEqual(second, [])

    def test_rollup_policy_version_is_part_of_identity(self):
        primary = self._primary()
        first = self._derive(primary, policy=self._policy(version="MOR-1"))
        second = self._derive(primary, policy=self._policy(version="MOR-2"))
        self.assertNotEqual(first[0]["event_key"], second[0]["event_key"])
        self.assertEqual(first[0]["rollup_policy_version"], "MOR-1")

    def test_rollup_policy_version_required(self):
        with self.assertRaises(frappe.ValidationError):
            self._derive(
                self._primary(),
                policy={"rollup_credit_factor_pct": 50},
            )


class TestReversal(unittest.TestCase):
    def _credit(self):
        return _build([_person()])[0]

    def test_full_reversal_is_exact_inverse(self):
        original = self._credit()
        reversal = sc.reverse_credit_event(original, precision=2)
        self.assertEqual(reversal["event_type"], "Reversal")
        self.assertEqual(reversal["reverses_event"], original["event_key"])
        self.assertEqual(reversal["credited_amount"], -original["credited_amount"])
        self.assertEqual(reversal["credit_split_pct"], -original["credit_split_pct"])
        self.assertEqual(reversal["recipient_id"], original["recipient_id"])
        self.assertEqual(reversal["credit_pool"], original["credit_pool"])

    def test_reversal_key_differs_and_is_deterministic(self):
        original = self._credit()
        first = sc.reverse_credit_event(original, precision=2)
        second = sc.reverse_credit_event(original, precision=2)
        self.assertNotEqual(first["event_key"], original["event_key"])
        self.assertEqual(first["event_key"], second["event_key"])

    def test_partial_reversal_records_remaining(self):
        original = self._credit()
        reversal = sc.reverse_credit_event(original, reversed_amount=400, precision=2)
        self.assertEqual(reversal["credited_amount"], -400.0)
        self.assertEqual(reversal["calculation_snapshot"]["remaining_balance"], 600.0)

    def test_over_reversal_rejected(self):
        original = self._credit()
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(original, reversed_amount=1200, precision=2)
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(original, reversed_amount=600, already_reversed=500, precision=2)

    def test_zero_reversal_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(self._credit(), reversed_amount=0, precision=2)

    def test_reversal_of_reversal_rejected(self):
        reversal = sc.reverse_credit_event(self._credit(), precision=2)
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(reversal, precision=2)

    def test_partial_reversal_passes_ledger(self):
        events = _build([_person("SP-1", 60), _person("SP-2", 40)])
        reversal = sc.reverse_credit_event(events[0], reversed_amount=300, precision=2)
        self.assertTrue(
            sc.validate_credit_ledger(events + [reversal], precision=2)
        )

    def test_successive_partials_have_distinct_keys(self):
        original = self._credit()
        first = sc.reverse_credit_event(original, reversed_amount=400, precision=2)
        second = sc.reverse_credit_event(
            original, reversed_amount=300, already_reversed=400, precision=2
        )
        self.assertNotEqual(first["event_key"], second["event_key"])
        self.assertEqual(second["calculation_snapshot"]["remaining_balance"], 300.0)
        again = sc.reverse_credit_event(
            original, reversed_amount=300, already_reversed=400, precision=2
        )
        self.assertEqual(second["event_key"], again["event_key"])
        self.assertTrue(
            sc.validate_credit_ledger([original, first, second], precision=2)
        )

    def test_keyless_original_rejected(self):
        original = self._credit()
        original["event_key"] = None
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(original, precision=2)

    def _quantity_credit(self):
        return _build(
            [_person()],
            measurement=_measurement(amount=0.0, quantity=10.0),
        )[0]

    def test_quantity_only_credit_can_be_reversed(self):
        original = self._quantity_credit()
        reversal = sc.reverse_credit_event(original, reversed_quantity=4, precision=2)
        self.assertEqual(reversal["credited_amount"], 0.0)
        self.assertEqual(reversal["credited_quantity"], -4.0)
        self.assertEqual(reversal["calculation_snapshot"]["remaining_balance"], 6.0)
        self.assertTrue(
            sc.validate_credit_ledger([original, reversal], precision=2)
        )

    def test_quantity_partials_have_distinct_keys(self):
        original = self._quantity_credit()
        first = sc.reverse_credit_event(original, reversed_quantity=4, precision=2)
        second = sc.reverse_credit_event(
            original,
            reversed_quantity=3,
            already_reversed_quantity=4,
            precision=2,
        )
        self.assertNotEqual(first["event_key"], second["event_key"])
        self.assertTrue(
            sc.validate_credit_ledger([original, first, second], precision=2)
        )

    def test_quantity_over_reversal_rejected(self):
        original = self._quantity_credit()
        with self.assertRaises(frappe.ValidationError):
            sc.reverse_credit_event(original, reversed_quantity=11, precision=2)

    def test_negative_credit_reversal_is_positive(self):
        original = _build(
            [_person()], measurement=_measurement(amount=-1000.0, quantity=-10.0)
        )[0]
        reversal = sc.reverse_credit_event(original, precision=2)
        self.assertEqual(reversal["credited_amount"], 1000.0)
        self.assertEqual(reversal["credited_quantity"], 10.0)
        self.assertTrue(
            sc.validate_credit_ledger([original, reversal], precision=2)
        )

    def test_second_partial_clears_only_remaining(self):
        original = _build([_person()])[0]
        second = sc.reverse_credit_event(
            original,
            reversed_amount=600,
            already_reversed=400,
            already_reversed_quantity=4.5,
            precision=2,
        )
        # The outstanding quantity (10 - 4.5) is cleared, not the original 10.
        self.assertEqual(second["credited_quantity"], -5.5)
        self.assertEqual(second["credit_split_pct"], -60.0)

    def test_reloaded_event_keeps_identity(self):
        # Float columns read back 0.0 where a fresh event has None.
        original = _build([_person()])[0]
        reloaded = dict(original)
        reloaded["cumulative_reversed_amount"] = 0.0
        reloaded["cumulative_reversed_quantity"] = 0.0
        self.assertEqual(
            sc.build_credit_event_key(reloaded), original["event_key"]
        )

    def test_reversal_cannot_increase_original(self):
        original = _build([_person()])[0]
        reversal = sc.reverse_credit_event(original, precision=2)
        reversal["credited_amount"] = abs(reversal["credited_amount"])
        _rekey(reversal)
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger([original, reversal], precision=2)

    def test_cumulative_history_must_be_supported(self):
        original = _build([_person()])[0]
        reversal = sc.reverse_credit_event(original, reversed_amount=30, precision=2)
        snapshot = dict(reversal["calculation_snapshot"])
        # Truthful remaining balance for a claimed cumulative of 70, so only
        # the cumulative-history check can reject it.
        snapshot["remaining_balance"] = 930.0
        reversal["calculation_snapshot"] = snapshot
        reversal["cumulative_reversed_amount"] = 70.0
        _rekey(reversal)
        with self.assertRaisesRegex(frappe.ValidationError, "not supported by"):
            sc.validate_credit_ledger([original, reversal], precision=2)


class TestLedgerValidation(unittest.TestCase):
    def _ledger(self):
        return _build([_person("SP-1", 60), _person("SP-2", 40)])

    def test_valid_ledger_passes(self):
        self.assertTrue(sc.validate_credit_ledger(self._ledger(), precision=2))

    def test_valid_ledger_with_rollup_and_reversal_passes(self):
        primary = _build(
            [_person("SP-1", 100)],
            recipient_resolver=lambda p, d: {
                "position": "P-1",
                "position_assignment": "SPA-1",
            },
        )
        rollups = sc.derive_rollup_credit_events(
            primary,
            {"rollup_credit_factor_pct": 50, "policy_version": "MOR-1"},
            rollup_resolver=lambda p, d: ["P-MGR"],
            assignment_resolver=lambda p, d: "SPA-MGR",
            precision=2,
        )
        split = _build([_person("SP-1", 60), _person("SP-2", 40)], stream="STREAM-2")
        reversal = sc.reverse_credit_event(split[0], precision=2)
        self.assertTrue(
            sc.validate_credit_ledger(
                primary + rollups + split + [reversal], precision=2
            )
        )

    def test_primary_stream_not_100_fails(self):
        events = self._ledger()
        events[1]["credit_split_pct"] = 30
        _rekey(events[1])
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events, precision=2)

    def test_rollup_in_primary_pool_fails(self):
        primary = _build(
            [_person()],
            recipient_resolver=lambda p, d: {"position": "P-1", "position_assignment": "SPA-1"},
        )
        rollup = sc.derive_rollup_credit_events(
            primary,
            {"rollup_credit_factor_pct": 50, "policy_version": "MOR-1"},
            rollup_resolver=lambda p, d: ["P-MGR"],
            assignment_resolver=lambda p, d: "SPA-MGR",
            precision=2,
        )[0]
        rollup["credit_pool"] = "PRIMARY_SELLER"
        _rekey(rollup)
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(primary + [rollup], precision=2)

    def test_duplicate_event_key_fails(self):
        events = self._ledger()
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events + [dict(events[0])], precision=2)

    def test_tampered_event_key_fails(self):
        events = self._ledger()
        # recipient_id is part of the identity hash; changing it without
        # re-keying must be detected.
        events[0]["recipient_id"] = "SP-X"
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events, precision=2)

    def test_reversal_without_original_fails(self):
        reversal = sc.reverse_credit_event(self._ledger()[0], precision=2)
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger([reversal], precision=2)

    def test_reversal_not_exact_inverse_fails(self):
        events = self._ledger()
        reversal = sc.reverse_credit_event(events[0], precision=2)
        reversal["credited_amount"] = -100.0
        _rekey(reversal)
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events + [reversal], precision=2)

    def test_reversal_must_match_original_identity(self):
        events = _build([_person()])
        reversal = sc.reverse_credit_event(events[0], precision=2)
        reversal["recipient_id"] = "SP-X"
        _rekey(reversal)
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events + [reversal], precision=2)

    def test_partner_overlay_excluded_from_primary_total(self):
        events = _build([_person("SP-1", 100), _partner("PARTNER-1", 40)])
        self.assertTrue(sc.validate_credit_ledger(events, precision=2))

    def test_missing_required_field_fails(self):
        events = self._ledger()
        del events[0]["recipient_id"]
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events, precision=2)

    def test_non_finite_value_fails(self):
        events = self._ledger()
        events[0]["credit_split_pct"] = float("nan")
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events, precision=2)
        events = self._ledger()
        events[0]["credited_amount"] = float("nan")
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events, precision=2)

    def test_team_rollup_pool_rejects_non_rollup_type(self):
        events = self._ledger()
        events[0]["credit_pool"] = "TEAM_ROLLUP"
        _rekey(events[0])
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger([events[0]], precision=2)

    def test_duplicate_recipient_in_stream_fails(self):
        events = self._ledger()
        events[0]["credit_type"] = "Direct"
        _rekey(events[0])
        events[1]["recipient_id"] = events[0]["recipient_id"]
        _rekey(events[1])
        with self.assertRaises(frappe.ValidationError):
            sc.validate_credit_ledger(events, precision=2)

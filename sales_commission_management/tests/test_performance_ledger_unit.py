import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_ledger as ledger


class _Row(dict):
    """dict with attribute access, like frappe._dict rows returned by get_all."""

    __getattr__ = dict.get


class TestPerformanceLedgerUnit(unittest.TestCase):
    def test_aggregate_counts_only_active_contributions(self):
        rows = [
            {"name": "A", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 100, "credited_quantity": None, "metric_amount": 100, "metric": "Gross Profit"},
            {"name": "R-A", "event_type": "Reversal", "reverses_event": "A", "calculation_status": "Complete", "credited_amount": -100, "credited_quantity": None, "metric_amount": -100, "metric": "Gross Profit"},
            {"name": "B", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 80, "credited_quantity": None, "metric_amount": 80, "metric": "Gross Profit"},
            {"name": "C", "event_type": "Credit", "reverses_event": None, "calculation_status": "Incomplete", "credited_amount": None, "credited_quantity": None, "metric_amount": None, "metric": "Gross Profit"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows) as get_all:
            agg = ledger.aggregate_target_from_events("PT-1", plan_version="PPV-1", config_hash="H-1")
        filters = get_all.call_args.kwargs.get("filters") or get_all.call_args[1].get("filters")
        self.assertEqual(filters.get("plan_version"), "PPV-1")
        self.assertEqual(filters.get("config_hash"), "H-1")
        self.assertEqual(agg["achieved_amount"], 80)
        self.assertEqual(agg["complete"], 1)
        self.assertEqual(agg["incomplete"], 1)
        self.assertEqual(agg["count"], 2)
        self.assertEqual(agg["reversed_count"], 1)
        self.assertEqual(agg["measurement_status"], "Incomplete")

    def test_aggregate_is_complete_without_unresolved_evidence(self):
        rows = [
            {"name": "A", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 50, "credited_quantity": None, "metric_amount": 50, "metric": "Gross Profit"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows):
            agg = ledger.aggregate_target_from_events("PT-1")
        self.assertEqual(agg["measurement_status"], "Complete")
        self.assertEqual(agg["unresolved_count"], 0)

    def test_aggregate_respects_knowledge_cutoff(self):
        rows = [
            {"name": "A", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 100, "credited_quantity": None, "metric_amount": 100, "metric": "Gross Profit", "recorded_at": "2026-12-10 10:00:00"},
            {"name": "R-A", "event_type": "Reversal", "reverses_event": "A", "calculation_status": "Complete", "credited_amount": -100, "credited_quantity": None, "metric_amount": -100, "metric": "Gross Profit", "recorded_at": "2026-12-20 10:00:00"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows):
            at_cutoff = ledger.aggregate_target_from_events("PT-1", knowledge_cutoff="2026-12-15 00:00:00")
            current = ledger.aggregate_target_from_events("PT-1")
        self.assertEqual(at_cutoff["achieved_amount"], 100)
        self.assertEqual(at_cutoff["reversed_count"], 0)
        self.assertEqual(current["achieved_amount"], 0)
        self.assertEqual(current["reversed_count"], 1)

    def test_period_filter_excludes_cross_period_events(self):
        rows = [
            {"name": "IN", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 100, "credited_quantity": None, "metric_amount": 100, "metric": "Gross Profit", "posting_date": "2026-12-05"},
            {"name": "OUT", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 40, "credited_quantity": None, "metric_amount": 40, "metric": "Gross Profit", "posting_date": "2026-11-20"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows):
            agg = ledger.aggregate_target_from_events("PT-1", period_from="2026-12-01", period_to="2026-12-31")
        self.assertEqual(agg["achieved_amount"], 100)
        self.assertEqual(agg["count"], 1)

    def test_date_only_knowledge_cutoff_includes_the_final_day(self):
        rows = [
            {"name": "A", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 100, "credited_quantity": None, "metric_amount": 100, "metric": "Gross Profit", "recorded_at": "2026-12-15 10:00:00", "posting_date": "2026-12-10"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows):
            same_day = ledger.aggregate_target_from_events("PT-1", knowledge_cutoff="2026-12-15")
            day_before = ledger.aggregate_target_from_events("PT-1", knowledge_cutoff="2026-12-14")
        self.assertEqual(same_day["achieved_amount"], 100)
        self.assertEqual(day_before["achieved_amount"], 0)

    def test_effective_and_knowledge_cutoffs_are_independent(self):
        rows = [
            {"name": "NOV_POST", "event_type": "Credit", "reverses_event": None, "calculation_status": "Complete", "credited_amount": 100, "credited_quantity": None, "metric_amount": 100, "metric": "Gross Profit", "posting_date": "2026-11-01", "effective_at": "2026-11-01 00:00:00", "recorded_at": "2026-12-15 09:00:00"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows):
            by_effective = ledger.aggregate_target_from_events("PT-1", effective_cutoff="2026-10-15")
            by_knowledge = ledger.aggregate_target_from_events("PT-1", knowledge_cutoff="2026-12-20")
        # Business time excludes the November posting; knowledge time does not
        # care about the posting date, only about when evidence was recorded.
        self.assertEqual(by_effective["achieved_amount"], 0)
        self.assertEqual(by_knowledge["achieved_amount"], 100)

    def test_make_event_key_stable(self):
        a = ledger.make_event_key(logical_key="x", event_type="Credit")
        b = ledger.make_event_key(logical_key="x", event_type="Credit")
        c = ledger.make_event_key(logical_key="x", event_type="Reversal", reverses_event="y")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_three_state_calculation_status_is_preserved(self):
        for resolution_status, expected in (
            ("Resolved", "Complete"),
            ("Unresolved", "Incomplete"),
            ("Error", "Error"),
        ):
            row = {
                "source_doctype": "Sales Invoice",
                "source_document": "SINV-1",
                "source_row": "ROW-1",
                "resolution_status": resolution_status,
                "amount": 10 if resolution_status == "Resolved" else None,
                "quantity": 1,
            }
            target = SimpleNamespace(
                name="PT-1", plan_version="PPV-1", config_hash="H-1", owner_type="Sales Person",
                target_owner="SP-1", metric="Gross Profit", measurement_basis="Gross Profit",
                company="ACME", period_from="2026-12-01", period_to="2026-12-31",
            )
            with patch.object(ledger, "_find_latest_credit", return_value=None), \
                 patch.object(ledger, "create_progress_event") as create:
                ledger._record_credit_for_row(target, {}, row)
            payload = create.call_args.args[0]
            self.assertEqual(payload.get("calculation_status"), expected, resolution_status)

    def test_reversal_evidence_hash_covers_complete_payload(self):
        row = _Row(
            name="EV-1", logical_key="LK-1", metric="Gross Profit", credited_amount=100,
            posting_date="2026-12-10", company="ACME", performance_target="PT-1",
            plan_version="PPV-1", config_hash="H-1", owner_type="Sales Person",
            target_owner="SP-1", source_doctype="Sales Invoice", source_document="SINV-1",
            source_row="ROW-1", measurement_basis="Gross Profit", period_from="2026-12-01",
            period_to="2026-12-31", currency="USD", uom="Nos", effective_at="2026-12-10 00:00:00",
        )
        with patch.object(ledger, "_event_exists", return_value=False), \
             patch.object(ledger, "create_progress_event") as create:
            key = ledger._reverse_event_row(row)
        payload = create.call_args.args[0]
        self.assertEqual(payload["name"], key)
        semantic = {
            field: value
            for field, value in payload.items()
            if field not in ledger.OPERATIONAL_EVENT_FIELDS and field != "evidence_hash"
        }
        self.assertEqual(payload["evidence_hash"], ledger.make_evidence_hash(semantic))
        self.assertEqual(
            payload["name"],
            ledger.make_event_key_v2(
                logical_key="LK-1",
                event_type="Reversal",
                evidence_hash=payload["evidence_hash"],
                reverses_event="EV-1",
            ),
        )

    def test_stale_source_revision_never_overwrites_newer_credit(self):
        latest = _Row(name="EV-NEW", logical_key="LK-1", source_modified="2026-12-15 10:00:00")
        row = {
            "source_doctype": "Sales Invoice",
            "source_document": "SINV-1",
            "source_row": "ROW-1",
            "source_modified": "2026-12-14 09:00:00",
            "amount": 100,
            "quantity": 1,
        }
        target = SimpleNamespace(
            name="PT-1", plan_version="PPV-1", config_hash="H-1", owner_type="Sales Person",
            target_owner="SP-1", metric="Gross Profit", measurement_basis="Gross Profit",
            company="ACME", period_from="2026-12-01", period_to="2026-12-31",
        )
        with patch.object(ledger, "_find_latest_credit", return_value=latest), \
             patch.object(ledger, "_reverse_event_row") as reverse, \
             patch.object(ledger, "create_progress_event") as create:
            event_key, logical_key = ledger._record_credit_for_row(target, {}, row)
        self.assertIsNone(event_key)
        self.assertTrue(logical_key)
        reverse.assert_not_called()
        create.assert_not_called()

    def test_newer_revision_reverses_and_supersedes_prior_credit(self):
        latest = _Row(name="EV-OLD", logical_key="LK-1", source_modified="2026-12-14 09:00:00")
        row = {
            "source_doctype": "Sales Invoice",
            "source_document": "SINV-1",
            "source_row": "ROW-1",
            "source_modified": "2026-12-15 10:00:00",
            "amount": 120,
            "quantity": 1,
        }
        target = SimpleNamespace(
            name="PT-1", plan_version="PPV-1", config_hash="H-1", owner_type="Sales Person",
            target_owner="SP-1", metric="Gross Profit", measurement_basis="Gross Profit",
            company="ACME", period_from="2026-12-01", period_to="2026-12-31",
        )
        with patch.object(ledger, "_find_latest_credit", return_value=latest), \
             patch.object(ledger, "_reverse_event_row") as reverse, \
             patch.object(ledger, "create_progress_event", return_value="EV-NEW") as create:
            event_key, _logical_key = ledger._record_credit_for_row(target, {}, row)
        self.assertEqual(event_key, "EV-NEW")
        reverse.assert_called_once()
        self.assertEqual(reverse.call_args.args[0]["name"], "EV-OLD")
        payload = create.call_args.args[0]
        self.assertEqual(payload.get("supersedes_event"), "EV-OLD")

    def test_cancellation_reverses_each_credit_exactly_once(self):
        rows = [
            {"name": "A", "logical_key": "LK-A", "metric": "Gross Profit", "credited_amount": 100, "posting_date": "2026-12-10"},
            {"name": "B", "logical_key": "LK-B", "metric": "Gross Profit", "credited_amount": 50, "posting_date": "2026-12-11"},
        ]
        created = set()

        def fake_exists(doctype, filters=None, *args, **kwargs):
            if isinstance(filters, dict):
                return filters.get("reverses_event") in created
            return filters in created

        def fake_create(values, **kwargs):
            if values["event_key"] in created:
                return None
            created.add(values["event_key"])
            return values["event_key"]

        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows), \
             patch.object(ledger.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(ledger, "create_progress_event", side_effect=fake_create):
            first = ledger.reverse_source_events_for_target(
                target_name="PT-1", source_doctype="Sales Invoice", source_name="SINV-1"
            )
            second = ledger.reverse_source_events_for_target(
                target_name="PT-1", source_doctype="Sales Invoice", source_name="SINV-1"
            )
        self.assertEqual(first, 2)
        self.assertEqual(second, 0)
        self.assertEqual(len(created), 2)

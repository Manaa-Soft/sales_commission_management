import os, sys, unittest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_ledger as ledger


class TestPerformanceLedgerUnit(unittest.TestCase):
    def test_aggregate_target_from_events_sums_and_tracks_incomplete(self):
        rows = [
            {"event_type": "Credit", "calculation_status": "Complete", "credited_amount": 100, "credited_quantity": None, "metric_amount": 100, "metric": "Gross Profit"},
            {"event_type": "Reversal", "calculation_status": "Complete", "credited_amount": -20, "credited_quantity": None, "metric_amount": -20, "metric": "Gross Profit"},
            {"event_type": "Credit", "calculation_status": "Incomplete", "credited_amount": 50, "credited_quantity": None, "metric_amount": 50, "metric": "Gross Profit"},
        ]
        with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
             patch.object(ledger.frappe, "get_all", return_value=rows):
            agg = ledger.aggregate_target_from_events("PT-1")
        self.assertEqual(agg["achieved_amount"], 80)
        self.assertEqual(agg["incomplete"], 1)
        self.assertEqual(agg["complete"], 2)

    def test_make_event_key_stable(self):
        a = ledger.make_event_key(logical_key="x", event_type="Credit")
        b = ledger.make_event_key(logical_key="x", event_type="Credit")
        c = ledger.make_event_key(logical_key="x", event_type="Reversal", reverses_event="y")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

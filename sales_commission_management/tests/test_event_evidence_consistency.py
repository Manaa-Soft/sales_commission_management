"""Unit tests for the B1 evidence-consistency corrections (C1-C4)."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_ledger as ledger
from sales_commission_management.sales_performance import performance_measurement as pm


class TestEventEvidenceConsistency(unittest.TestCase):
	def _fact(self, **overrides):
		fact = {
			"metric": "Gross Profit",
			"amount": 25660,
			"quantity": 4,
			"currency": "YER",
			"source_currency": "YER",
			"company_currency": "YER",
			"uom": "500 ????",
			"company": "Manaa-soft",
			"item_code": "01111",
			"item_group": "Products",
			"customer": "Faissal Mannaa",
			"source_doctype": "Sales Invoice",
			"source_document": "ACC-SINV-2026-00700",
			"source_row": "8hasmf6vt2",
			"posting_date": "2026-12-24",
			"source_modified": "2026-12-24 18:54:22.255434",
			"source_revision": "2026-12-24 18:54:22.255434",
			"qty": 4,
			"stock_qty": 2000,
			"stock_uom": "seed",
			"net_amount": 100000,
			"exchange_rate": 1.0,
			"customer_group": "Individual",
			"base_net_amount": 100000,
			"resolved_cost_company": 74340,
			"allocation_percentage": 100,
			"team_allocation_percentage": 100,
			"target_credit_method": "Full Value",
			"cost_evidence": {
				"amount_company": 74340,
				"currency": "YER",
				"resolution_status": "Resolved",
				"resolver_version": "cost-resolver-v1",
				"source": "valuation",
				"inputs": {"rate": 37.17, "qty": 2000},
			},
		}
		fact.update(overrides)
		return fact

	def _target(self):
		return SimpleNamespace(
			name="PT-2026-0001",
			plan_version="PPV-2026-0002",
			config_hash="b21829ac4634e23c3753498b349fb8d11f2767af3622e580e408c48571450ace",
			owner_type="Sales Person",
			target_owner="Manaa",
			metric="Gross Profit",
			measurement_basis="Gross Profit",
			company="Manaa-soft",
			period_from="2026-01-01",
			period_to="2026-12-31",
		)

	def test_structured_event_fields_match_source_evidence(self):
		fact = self._fact()
		result = {"measurement_rows": [fact], "currency": "YER", "uom": "500 ????", "as_of_cutoff": "2026-12-24 18:54:22.255434"}
		target = self._target()
		with patch.object(ledger, "_find_latest_credit", return_value=None), \
		     patch.object(ledger, "create_progress_event") as create:
			ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="ACC-SINV-2026-00700")
		payload = create.call_args.args[0]
		self.assertEqual(payload["net_amount"], 100000)
		self.assertEqual(payload["qty"], 4)
		self.assertEqual(payload["stock_qty"], 2000)
		self.assertEqual(payload["uom"], "500 ????")
		self.assertEqual(payload["stock_uom"], "seed")
		self.assertEqual(payload["base_net_amount"], 100000)
		self.assertEqual(payload["resolved_cost_company"], 74340)
		self.assertEqual(payload["exchange_rate"], 1.0)
		self.assertEqual(payload["customer_group"], "Individual")
		self.assertEqual(payload["source_modified"], "2026-12-24 18:54:22.255434")
		self.assertEqual(payload["source_revision"], "2026-12-24 18:54:22.255434")
		self.assertEqual(payload["credited_amount"], 25660)
		self.assertEqual(payload["metric_amount"], 25660)
		self.assertEqual(payload["source_currency"], "YER")
		self.assertEqual(payload["company_currency"], "YER")
		self.assertEqual(payload["cost_evidence_hash"], ledger.make_cost_evidence_hash(fact["cost_evidence"]))
		self.assertEqual(payload["source_snapshot_hash"], ledger.make_source_snapshot_hash(fact))
		evidence = json.loads(payload["evidence_json"])
		self.assertEqual(evidence["qty"], 4)
		self.assertEqual(evidence["stock_qty"], 2000)
		self.assertEqual(evidence["net_amount"], 100000)
		self.assertEqual(evidence["base_net_amount"], 100000)

	def test_source_quantity_preserved_under_partial_allocation(self):
		fact = self._fact(allocation_percentage=60, amount=15396, quantity=2.4)
		result = {"measurement_rows": [fact], "currency": "YER", "uom": "500 ????", "as_of_cutoff": "2026-12-24 18:54:22.255434"}
		target = self._target()
		with patch.object(ledger, "_find_latest_credit", return_value=None), \
		     patch.object(ledger, "create_progress_event") as create:
			ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="ACC-SINV-2026-00700")
		payload = create.call_args.args[0]
		# Source quantity is never the allocation-adjusted quantity.
		self.assertEqual(payload["qty"], 4)
		self.assertEqual(payload["stock_qty"], 2000)
		self.assertIsNone(payload["credited_quantity"])
		# Allocation-adjusted quantity remains in the measurement evidence.
		evidence = json.loads(payload["evidence_json"])
		self.assertAlmostEqual(evidence["quantity"], 2.4)
		self.assertAlmostEqual(evidence["amount"], 15396)
		self.assertEqual(evidence["allocation_percentage"], 60)

	def test_foreign_currency_event_preserves_distinct_currencies(self):
		fact = self._fact(currency="USD", source_currency="USD", company_currency="YER", net_amount=100, base_net_amount=53000, amount=25.66, resolved_cost_company=14000)
		fact["cost_evidence"] = {
			"amount_company": 14000,
			"currency": "YER",
			"resolution_status": "Resolved",
			"resolver_version": "cost-resolver-v1",
			"source": "valuation",
			"inputs": {"rate": 7, "qty": 2000},
		}
		result = {"measurement_rows": [fact], "currency": "USD", "uom": "500 ????", "as_of_cutoff": "2026-12-24 18:54:22.255434"}
		target = self._target()
		with patch.object(ledger, "_find_latest_credit", return_value=None), \
		     patch.object(ledger, "create_progress_event") as create:
			ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="ACC-SINV-2026-00700")
		payload = create.call_args.args[0]
		self.assertEqual(payload["currency"], "USD")
		self.assertEqual(payload["source_currency"], "USD")
		self.assertEqual(payload["company_currency"], "YER")
		self.assertEqual(payload["net_amount"], 100)
		self.assertEqual(payload["base_net_amount"], 53000)


try:
	from frappe.tests.utils import FrappeTestCase
except Exception:
	FrappeTestCase = unittest.TestCase


class TestEventEvidencePersistence(FrappeTestCase):
	def _persisted_fact(self, **overrides):
		fact = {
			"metric": "Gross Profit",
			"amount": 25660,
			"quantity": 4,
			"currency": "YER",
			"source_currency": "YER",
			"company_currency": "YER",
			"uom": "500 ????",
			"company": "Manaa-soft",
			"item_code": "01111",
			"item_group": "Products",
			"customer": "Faissal Mannaa",
			"source_doctype": "Sales Invoice",
			"source_document": "ACC-SINV-2026-00700",
			"source_row": "8hasmf6vt2",
			"posting_date": "2026-12-24",
			"source_modified": "2026-12-24 18:54:22.255434",
			"source_revision": "2026-12-24 18:54:22.255434",
			"qty": 4,
			"stock_qty": 2000,
			"stock_uom": "seed",
			"net_amount": 100000,
			"exchange_rate": 1.0,
			"customer_group": "Individual",
			"base_net_amount": 100000,
			"resolved_cost_company": 74340,
			"allocation_percentage": 100,
			"team_allocation_percentage": 100,
			"target_credit_method": "Full Value",
			"cost_evidence": {
				"amount_company": 74340,
				"currency": "YER",
				"resolution_status": "Resolved",
				"resolver_version": "cost-resolver-v1",
				"source": "valuation",
				"inputs": {"rate": 37.17, "qty": 2000},
			},
		}
		fact.update(overrides)
		return fact

	def _target(self):
		return SimpleNamespace(
			name="PT-2026-0001",
			plan_version="PPV-2026-0002",
			config_hash="b21829ac4634e23c3753498b349fb8d11f2767af3622e580e408c48571450ace",
			owner_type="Sales Person",
			target_owner="Manaa",
			metric="Gross Profit",
			measurement_basis="Gross Profit",
			company="Manaa-soft",
			period_from="2026-01-01",
			period_to="2026-12-31",
		)

	def test_inserted_event_round_trips_structured_fields(self):
		import frappe

		if not frappe.db.table_exists("Performance Target Progress Event"):
			self.skipTest("Performance Target Progress Event table not available")
		if not frappe.db.exists("Performance Target", "PT-2026-0001"):
			self.skipTest("PT-2026-0001 not available on this site")

		fact = self._persisted_fact(uom="Nos", stock_uom="Nos")
		result = {"measurement_rows": [fact], "currency": "YER", "uom": "Nos", "as_of_cutoff": "2026-12-24 18:54:22.255434"}
		target = frappe.get_doc("Performance Target", "PT-2026-0001")
		key = "test-persist-" + frappe.generate_hash(length=12)
		with patch.object(ledger, "_find_latest_credit", return_value=None), \
		     patch.object(ledger, "make_event_key_v2", return_value=key):
			ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="ACC-SINV-2026-00700")
		event = frappe.get_doc("Performance Target Progress Event", key)
		self.assertEqual(event.qty, 4)
		self.assertEqual(event.stock_qty, 2000)
		self.assertEqual(event.net_amount, 100000)
		self.assertEqual(event.base_net_amount, 100000)
		self.assertEqual(event.resolved_cost_company, 74340)
		self.assertEqual(event.exchange_rate, 1.0)
		self.assertEqual(event.stock_uom, "Nos")
		self.assertEqual(event.uom, "Nos")
		self.assertEqual(event.company_currency, "YER")
		self.assertEqual(event.source_currency, "YER")
		self.assertEqual(event.currency, "YER")
		evidence = json.loads(event.evidence_json)
		self.assertEqual(evidence["qty"], 4)
		self.assertEqual(evidence["stock_qty"], 2000)
		self.assertEqual(evidence["net_amount"], 100000)
		self.assertEqual(evidence["base_net_amount"], 100000)


if __name__ == "__main__":
	unittest.main()

"""Unit tests for the B1 evidence-consistency corrections (C1-C4)."""

import unittest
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
			"uom": "500 بذرة",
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
		result = {"measurement_rows": [fact], "currency": "YER", "uom": "500 بذرة", "as_of_cutoff": "2026-12-24 18:54:22.255434"}
		target = self._target()
		with patch.object(ledger, "_find_latest_credit", return_value=None), \
		     patch.object(ledger, "create_progress_event") as create:
			ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="ACC-SINV-2026-00700")
		payload = create.call_args.args[0]
		self.assertEqual(payload["qty"], 4)
		self.assertEqual(payload["stock_qty"], 2000)
		self.assertEqual(payload["uom"], "500 بذرة")
		self.assertEqual(payload["stock_uom"], "seed")
		self.assertEqual(payload["base_net_amount"], 100000)
		self.assertEqual(payload["resolved_cost_company"], 74340)
		self.assertEqual(payload["exchange_rate"], 1.0)
		self.assertEqual(payload["customer_group"], "Individual")
		self.assertEqual(payload["source_modified"], "2026-12-24 18:54:22.255434")
		self.assertEqual(payload["source_revision"], "2026-12-24 18:54:22.255434")
		self.assertEqual(payload["credited_amount"], 25660)
		self.assertEqual(payload["metric_amount"], 25660)
		self.assertEqual(payload["cost_evidence_hash"], ledger.make_cost_evidence_hash(fact["cost_evidence"]))
		self.assertEqual(payload["source_snapshot_hash"], ledger.make_source_snapshot_hash(fact))

	def test_source_quantity_preserved_under_partial_allocation(self):
		fact = self._fact(allocation_percentage=60, amount=15396, quantity=2.4)
		result = {"measurement_rows": [fact], "currency": "YER", "uom": "500 بذرة", "as_of_cutoff": "2026-12-24 18:54:22.255434"}
		target = self._target()
		with patch.object(ledger, "_find_latest_credit", return_value=None), \
		     patch.object(ledger, "create_progress_event") as create:
			ledger.record_target_measurement(target, result, source_doctype="Sales Invoice", source_name="ACC-SINV-2026-00700")
		payload = create.call_args.args[0]
		# Source quantity is never the allocation-adjusted quantity.
		self.assertEqual(payload["qty"], 4)
		self.assertEqual(payload["stock_qty"], 2000)
		self.assertEqual(payload["credited_quantity"], None)
		self.assertAlmostEqual(payload["quantity"], 2.4)

	def test_gross_profit_fact_preserves_original_source_fields(self):
		target = self._target()
		target.get = lambda key, default=None: getattr(target, key, default)
		row = SimpleNamespace(
			source_document="ACC-SINV-2026-00700",
			source_row="8hasmf6vt2",
			item_code="01111",
			item_group="Products",
			customer="Faissal Mannaa",
			customer_group="Individual",
			qty=4,
			stock_qty=2000,
			uom="500 بذرة",
			stock_uom="seed",
			base_net_amount=100000,
			net_amount=100000,
			conversion_rate=1.0,
			currency="YER",
			company="Manaa-soft",
			warehouse="Stores - MS",
			delivered_by_supplier=0,
			dn_detail=None,
			delivery_note=None,
			so_detail=None,
			sales_order=None,
			income_account="4110 - Sales - MS",
			cost_center="Main - MS",
			posting_date="2026-12-24",
			posting_time="18:54:22.308039",
			source_modified="2026-12-24 18:54:22.255434",
		)
		doc_ctx = SimpleNamespace(
			doctype="Sales Invoice",
			name="ACC-SINV-2026-00700",
			posting_date="2026-12-24",
			posting_time="18:54:22.308039",
			company="Manaa-soft",
			update_stock=0,
			set_warehouse="Stores - MS",
		)
		with patch.object(pm.frappe, "get_cached_value", return_value="YER"), \
		     patch.object(pm, "_owners_for_invoice", return_value=[{"allocated_percentage": 100}]), \
		     patch.object(pm, "resolve_posted_cost_result", return_value={
		         "resolution_status": "Resolved", "amount_company": 74340, "currency": "YER",
		         "source": "valuation", "inputs": {}, "resolver_version": "cost-resolver-v1",
		     }), \
		     patch.object(pm, "_invoice_rows_for_scope", return_value=[row]):
			facts, diagnostics, coverage = pm._gross_profit_facts(target, as_of_cutoff="2026-12-24 23:59:59")
		self.assertEqual(coverage, "Covered")
		self.assertEqual(len(facts), 1)
		fact = facts[0]
		self.assertEqual(fact["qty"], 4)
		self.assertEqual(fact["stock_qty"], 2000)
		self.assertEqual(fact["uom"], "500 بذرة")
		self.assertEqual(fact["stock_uom"], "seed")
		self.assertEqual(fact["net_amount"], 100000)
		self.assertEqual(fact["exchange_rate"], 1.0)
		self.assertEqual(fact["customer_group"], "Individual")
		self.assertEqual(fact["base_net_amount"], 100000)
		self.assertEqual(fact["resolved_cost_company"], 74340)
		self.assertEqual(fact["qty"], 4)
		self.assertEqual(fact["cost_evidence"]["amount_company"], 74340)
		self.assertEqual(fact["cost_evidence"]["resolver_version"], "cost-resolver-v1")


from types import SimpleNamespace
if __name__ == "__main__":
	unittest.main()

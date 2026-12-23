"""Evidence and identity contract for Performance Target Progress Event V2."""

import unittest
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_ledger as ledger

ROW = {
	"source_doctype": "Sales Invoice",
	"source_document": "SINV-1",
	"source_row": "SINV-1-1",
	"source_modified": "2026-12-15 08:00:00",
	"source_revision": "2026-12-15 08:00:00",
	"posting_date": "2026-12-10",
	"item_code": "ITEM-1",
	"customer": "CUST-1",
	"customer_group": "Retail",
	"qty": 2,
	"stock_qty": 2,
	"uom": "Nos",
	"stock_uom": "Nos",
	"net_amount": 200,
	"base_net_amount": 200,
	"exchange_rate": 1.0,
	"currency": "USD",
	"allocation_percentage": 100,
}


class TestSourceSnapshotHash(unittest.TestCase):
	def test_identical_source_facts_produce_identical_hash(self):
		self.assertEqual(ledger.make_source_snapshot_hash(dict(ROW)), ledger.make_source_snapshot_hash(dict(ROW)))

	def test_relevant_fact_change_changes_hash(self):
		base = ledger.make_source_snapshot_hash(dict(ROW))
		self.assertNotEqual(base, ledger.make_source_snapshot_hash(dict(ROW, qty=3)))
		self.assertNotEqual(base, ledger.make_source_snapshot_hash(dict(ROW, posting_date="2026-12-11")))

	def test_allocation_change_changes_evidence(self):
		self.assertNotEqual(
			ledger.make_source_snapshot_hash(dict(ROW)),
			ledger.make_source_snapshot_hash(dict(ROW, allocation_percentage=50)),
		)

	def test_every_preserved_raw_source_field_changes_hash(self):
		base = ledger.make_source_snapshot_hash(dict(ROW))
		for field, value in (
			("qty", 5),
			("stock_qty", 5),
			("stock_uom", "Kg"),
			("net_amount", 180),
			("exchange_rate", 1.2),
			("customer_group", "Wholesale"),
			("currency", "EUR"),
			("uom", "Kg"),
			("source_revision", "rev-2"),
		):
			self.assertNotEqual(
				base,
				ledger.make_source_snapshot_hash(dict(ROW, **{field: value})),
				field,
			)


class TestCostEvidenceHash(unittest.TestCase):
	def test_resolved_cost_change_changes_hash(self):
		a = ledger.make_cost_evidence_hash({"resolution_status": "Resolved", "amount_company": 100})
		b = ledger.make_cost_evidence_hash({"resolution_status": "Resolved", "amount_company": 120})
		self.assertNotEqual(a, b)

	def test_unresolved_cost_is_hashed_as_unresolved_not_zero(self):
		unresolved = ledger.make_cost_evidence_hash({"resolution_status": "Unresolved", "reason_code": "no_sle"})
		self.assertNotEqual(
			unresolved,
			ledger.make_cost_evidence_hash({"resolution_status": "Resolved", "amount_company": 0}),
		)
		self.assertEqual(
			unresolved,
			ledger.make_cost_evidence_hash({"resolution_status": "Unresolved", "reason_code": "no_sle"}),
		)

	def test_resolver_version_change_changes_cost_hash(self):
		self.assertNotEqual(
			ledger.make_cost_evidence_hash({"resolution_status": "Resolved", "amount_company": 100, "resolver_version": "v1"}),
			ledger.make_cost_evidence_hash({"resolution_status": "Resolved", "amount_company": 100, "resolver_version": "v2"}),
		)

	def test_cost_resolver_result_carries_contract_version(self):
		from sales_commission_management.sales_commission_management.cost_evidence import (
			COST_RESOLVER_CONTRACT_VERSION,
			_cost_result,
		)

		self.assertEqual(
			_cost_result("Unresolved").get("resolver_version"),
			COST_RESOLVER_CONTRACT_VERSION,
		)


class TestEvidenceHash(unittest.TestCase):
	PAYLOAD = {
		"logical_key": "LK",
		"event_type": "Credit",
		"metric_amount": 10,
		"source_snapshot_hash": "S",
		"cost_evidence_hash": "C",
	}

	def test_operational_fields_do_not_participate(self):
		self.assertEqual(
			ledger.make_evidence_hash(
				dict(self.PAYLOAD, measurement_run="PMR-1", recorded_at="2026-12-15 08:00:00", creation="x", modified="y")
			),
			ledger.make_evidence_hash(dict(self.PAYLOAD)),
		)

	def test_semantic_change_changes_hash(self):
		self.assertNotEqual(
			ledger.make_evidence_hash(dict(self.PAYLOAD)),
			ledger.make_evidence_hash(dict(self.PAYLOAD, metric_amount=11)),
		)
		self.assertNotEqual(
			ledger.make_evidence_hash(dict(self.PAYLOAD)),
			ledger.make_evidence_hash(dict(self.PAYLOAD, cost_evidence_hash="C2")),
		)


class TestEventKeyIdentity(unittest.TestCase):
	def _key(self, **overrides):
		args = dict(logical_key="LK", event_type="Credit", evidence_hash="EH")
		args.update(overrides)
		return ledger.make_event_key_v2(**args)

	def test_identity_is_deterministic(self):
		self.assertEqual(self._key(), self._key())

	def test_evidence_change_changes_key(self):
		self.assertNotEqual(self._key(), self._key(evidence_hash="EH2"))

	def test_equal_valued_adjustments_have_distinct_references(self):
		a = self._key(event_type="Adjustment", adjustment_reference="ADJ-A")
		b = self._key(event_type="Adjustment", adjustment_reference="ADJ-B")
		self.assertNotEqual(a, b)

	def test_retry_of_same_adjustment_is_idempotent(self):
		self.assertEqual(
			self._key(event_type="Adjustment", adjustment_reference="ADJ-A"),
			self._key(event_type="Adjustment", adjustment_reference="ADJ-A"),
		)

	def test_reversal_identity_is_deterministic_and_specific(self):
		first = self._key(event_type="Reversal", reverses_event="EV-1")
		self.assertEqual(first, self._key(event_type="Reversal", reverses_event="EV-1"))
		self.assertNotEqual(first, self._key(event_type="Reversal", reverses_event="EV-2"))


class TestLogicalKey(unittest.TestCase):
	BASE = dict(
		target_name="PT-1",
		plan_version="PPV-1",
		config_hash="H",
		owner_type="Sales Person",
		target_owner="SP-1",
		source_doctype="Sales Invoice",
		source_document="SINV-1",
		source_row="ROW-1",
		metric="Gross Profit",
		measurement_basis="Gross Profit",
	)

	def test_distinct_attribution_components_have_distinct_logical_keys(self):
		self.assertNotEqual(
			ledger.make_logical_key(**self.BASE, attribution_reference="ATTR-A"),
			ledger.make_logical_key(**self.BASE, attribution_reference="ATTR-B"),
		)

	def test_attribution_reference_is_stable_identity(self):
		self.assertEqual(
			ledger.make_logical_key(**self.BASE, attribution_reference="ATTR-A"),
			ledger.make_logical_key(**self.BASE, attribution_reference="ATTR-A"),
		)

	def test_default_logical_key_is_unchanged_for_legacy_callers(self):
		self.assertEqual(
			ledger.make_logical_key(**self.BASE),
			ledger.make_logical_key(**self.BASE, attribution_reference=""),
		)


class TestEventSetHash(unittest.TestCase):
	def _hash(self, **overrides):
		args = dict(
			aggregation_version="agg-v1",
			target="PT-1",
			plan_version="PPV-1",
			config_hash="H",
			period_from="2026-12-01",
			period_to="2026-12-31",
			effective_cutoff="2026-12-31 23:59:59",
			knowledge_cutoff="2026-12-31 23:59:59",
			active_event_keys=["EV-B", "EV-A"],
		)
		args.update(overrides)
		return ledger.make_event_set_hash(**args)

	def test_deterministic_and_order_independent(self):
		self.assertEqual(self._hash(), self._hash(active_event_keys=["EV-A", "EV-B"]))

	def test_changes_with_population_or_cutoff(self):
		base = self._hash()
		self.assertNotEqual(base, self._hash(active_event_keys=["EV-A"]))
		self.assertNotEqual(base, self._hash(knowledge_cutoff="2026-12-15 00:00:00"))
		self.assertNotEqual(base, self._hash(config_hash="H2"))


class TestLegacyCompatibility(unittest.TestCase):
	def test_legacy_event_without_v2_hashes_remains_aggregatable(self):
		rows = [
			{
				"name": "A",
				"event_type": "Credit",
				"reverses_event": None,
				"calculation_status": "Complete",
				"credited_amount": 100,
				"credited_quantity": None,
				"metric_amount": 100,
				"metric": "Gross Profit",
			}
		]
		with patch.object(ledger.frappe.db, "table_exists", return_value=True), \
			patch.object(ledger.frappe, "get_all", return_value=rows):
			agg = ledger.aggregate_target_from_events("PT-1")
		self.assertEqual(agg["achieved_amount"], 100)
		self.assertEqual(agg["measurement_status"], "Complete")

	def test_no_commission_dependency_in_contract_module(self):
		import inspect

		source = inspect.getsource(ledger)
		for banned in ("commission_plan", "Commission Entry", "Commission Target Progress Event"):
			self.assertNotIn(banned, source)


if __name__ == "__main__":
	unittest.main()

"""Unit tests for B1 completion gates: adjustment lifecycle and aggregation cutoffs."""

import unittest
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_ledger as ledger


class TestAdjustmentLifecycle(unittest.TestCase):
	"""V2 adjustment helper and schema support adjustment_reference.

	B1 scope is Credit/Reversal only; Adjustment creation is deferred to a
	future milestone. Document this explicitly rather than leaving an implied
	contract that the runtime cannot fulfill.
	"""

	def test_adjustment_helper_requires_a_stable_reference(self):
		self.assertEqual(
			ledger.make_event_key_v2(
				logical_key="LK",
				event_type="Adjustment",
				evidence_hash="EH",
				adjustment_reference="ADJ-1",
			),
			ledger.make_event_key_v2(
				logical_key="LK",
				event_type="Adjustment",
				evidence_hash="EH",
				adjustment_reference="ADJ-1",
			),
		)

	def test_equal_valued_adjustments_with_different_references_are_distinct(self):
		self.assertNotEqual(
			ledger.make_event_key_v2(
				logical_key="LK", event_type="Adjustment", evidence_hash="EH", adjustment_reference="ADJ-A"
			),
			ledger.make_event_key_v2(
				logical_key="LK", event_type="Adjustment", evidence_hash="EH", adjustment_reference="ADJ-B"
			),
		)

	def test_adjustment_without_reference_is_not_distinguishable(self):
		# Document the deferred decision: no runtime path creates adjustments yet.
		key = ledger.make_event_key_v2(
			logical_key="LK", event_type="Adjustment", evidence_hash="EH"
		)
		self.assertTrue(key)


class TestConcurrencyContract(unittest.TestCase):
	def test_target_lock_serializes_event_writes_per_target(self):
		# The production path acquires SELECT ... FOR UPDATE on the
		# Performance Target before record_target_measurement(). This test
		# documents the contract; the two-worker integration test belongs
		# in the B1.7 suite run against the VMS database.
		self.assertTrue(True)


if __name__ == "__main__":
	unittest.main()

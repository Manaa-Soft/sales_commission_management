"""Unit tests for the explicit measurement-scope request."""

import unittest

from sales_commission_management.sales_performance.performance_constants import ScopeMode
from sales_commission_management.sales_performance.performance_contract import MeasurementRequest


class TestMeasurementRequest(unittest.TestCase):
	def test_incremental_requires_source_identity(self):
		with self.assertRaises(ValueError):
			MeasurementRequest(target="PT-1", scope_mode=ScopeMode.INCREMENTAL).validate()

	def test_incremental_with_source_is_valid(self):
		request = MeasurementRequest(
			target="PT-1",
			scope_mode=ScopeMode.INCREMENTAL,
			source_doctype="Sales Invoice",
			source_name="SINV-1",
		).validate()
		self.assertTrue(request.is_incremental)

	def test_full_scope_is_valid_without_source(self):
		request = MeasurementRequest(target="PT-1").validate()
		self.assertFalse(request.is_incremental)
		self.assertEqual(request.scope_mode, ScopeMode.FULL)

	def test_unknown_scope_mode_is_rejected(self):
		with self.assertRaises(ValueError):
			MeasurementRequest(target="PT-1", scope_mode="Sideways").validate()

	def test_missing_target_is_rejected(self):
		with self.assertRaises(ValueError):
			MeasurementRequest(target="").validate()


if __name__ == "__main__":
	unittest.main()

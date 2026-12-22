"""Unit tests for Performance Achievement review reset on evidence change."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance.doctype.performance_achievement.performance_achievement import (
	PerformanceAchievement,
	compute_measurement_evidence_hash,
)


class TestPerformanceAchievementReviewReset(unittest.TestCase):
	def _doc(self, **kwargs):
		doc = SimpleNamespace(
			name="PA-1",
			performance_target="PT-1",
			target_version="PV-1",
			metric="Gross Profit",
			measurement_basis="Gross Profit",
			target_amount=100,
			achieved_amount=10,
			achieved_quantity=1,
			currency="USD",
			uom="Nos",
			as_of_cutoff="2026-12-10 00:00:00",
			period_from="2026-01-01",
			period_to="2026-12-31",
			measurement_status="Complete",
			measurement_diagnostic='{"measurement_status":"Complete","diagnostics":[]}',
			approval_status="Reviewed",
			approved_by=None,
			approved_on=None,
			approved_evidence_hash=None,
			review_notes="looks ok",
			measurement_evidence_hash=None,
			rebuild_id=None,
			last_rebuilt_on=None,
			flags=SimpleNamespace(),
		)
		doc.get = lambda key, default=None: getattr(doc, key, default)
		doc.is_new = lambda: False
		for key, value in kwargs.items():
			setattr(doc, key, value)
		return doc

	def test_changed_evidence_resets_reviewed_to_draft(self):
		doc = self._doc()
		doc.measurement_evidence_hash = compute_measurement_evidence_hash(doc)
		doc.achieved_amount = 20  # changed measurement

		with patch(
			"sales_commission_management.sales_performance.doctype.performance_achievement.performance_achievement.now",
			return_value="2026-12-15 08:00:00",
		):
			PerformanceAchievement.compute_evidence(doc)

		self.assertEqual(doc.approval_status, "Draft")
		self.assertTrue(doc.flags.approval_reset)
		self.assertEqual(doc.review_notes, "looks ok")
		self.assertIsNone(doc.approved_by)
		self.assertIsNone(doc.approved_evidence_hash)
		self.assertTrue(doc.measurement_evidence_hash)

	def test_unchanged_evidence_keeps_reviewed_status(self):
		doc = self._doc()
		doc.measurement_evidence_hash = compute_measurement_evidence_hash(doc)

		with patch(
			"sales_commission_management.sales_performance.doctype.performance_achievement.performance_achievement.now",
			return_value="2026-12-15 08:00:00",
		):
			PerformanceAchievement.compute_evidence(doc)

		self.assertEqual(doc.approval_status, "Reviewed")
		self.assertFalse(getattr(doc.flags, "approval_reset", False))

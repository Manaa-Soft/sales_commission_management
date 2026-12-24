"""Contract tests: runtime vocabulary must match DocType metadata.

These are metadata contracts, not characterization tests: they fail when code
and schema drift apart in either direction. DocType Select options are strings
in JSON; `performance_constants` is the Python source of truth.
"""

import json
import unittest
from pathlib import Path

from sales_commission_management.sales_performance import performance_constants as pc

APP_ROOT = Path(__file__).resolve().parents[1]
PERFORMANCE_ROOT = APP_ROOT / "sales_performance"
DOCTYPE_ROOT = PERFORMANCE_ROOT / "doctype"

# Literals that must never reappear in runtime modules (they are not valid
# Select options and their use silently aborted measurement-run creation).
LEGACY_TRIGGER_LITERALS = ("Invoice Submit", "Invoice Cancel", "Manual Rebuild")


def _select_options(doctype_folder, fieldname):
	path = DOCTYPE_ROOT / doctype_folder / f"{doctype_folder}.json"
	data = json.loads(path.read_text(encoding="utf-8"))
	for field in data.get("fields") or []:
		if field.get("fieldname") == fieldname:
			options = field.get("options") or ""
			return [line.strip() for line in options.splitlines() if line.strip()]
	raise AssertionError(f"Field {fieldname} not found in {path}")


class TestPerformanceVocabularyContract(unittest.TestCase):
	def test_measurement_run_trigger_options_match_constants(self):
		options = _select_options("performance_measurement_run", "trigger")
		self.assertEqual(sorted(options), sorted(pc.Trigger.ALL))

	def test_measurement_run_status_options_cover_constants(self):
		options = _select_options("performance_measurement_run", "status")
		for status in pc.RunStatus.ALL:
			self.assertIn(status, options, f"RunStatus.{status} missing from DocType options")

	def test_measurement_run_outcome_options_cover_constants(self):
		options = _select_options("performance_measurement_run", "measurement_outcome")
		for outcome in pc.MeasurementOutcome.ALL:
			self.assertIn(outcome, options, f"MeasurementOutcome.{outcome} missing from DocType options")

	def test_progress_event_type_options_match_constants(self):
		options = _select_options("performance_target_progress_event", "event_type")
		self.assertEqual(sorted(options), sorted(pc.EventType.ALL))

	def test_progress_event_calculation_status_options_match_constants(self):
		options = _select_options("performance_target_progress_event", "calculation_status")
		self.assertEqual(sorted(options), sorted(pc.CalculationStatus.ALL))

	def test_achievement_measurement_status_options_match_constants(self):
		options = _select_options("performance_achievement", "measurement_status")
		self.assertEqual(sorted(options), sorted(pc.MeasurementStatus.ALL))

	def test_target_metric_options_match_constants(self):
		options = _select_options("performance_target", "metric")
		self.assertEqual(sorted(options), sorted(pc.Metric.ALL))

	def test_target_measurement_basis_options_match_constants(self):
		options = _select_options("performance_target", "measurement_basis")
		self.assertEqual(sorted(options), sorted(pc.MeasurementBasis.ALL))

	def test_runtime_modules_use_no_legacy_trigger_literals(self):
		for module in ("performance_refresh.py", "performance_ledger.py"):
			source = (PERFORMANCE_ROOT / module).read_text(encoding="utf-8")
			for legacy in LEGACY_TRIGGER_LITERALS:
				self.assertTrue(
					legacy not in source,
					f"{module} still writes legacy trigger literal {legacy!r}; use performance_constants.Trigger",
				)


class TestPerformanceTargetFieldContract(unittest.TestCase):
	def _doctype_fields(self):
		path = DOCTYPE_ROOT / "performance_target" / "performance_target.json"
		data = json.loads(path.read_text(encoding="utf-8"))
		return {f.get("fieldname") for f in (data.get("fields") or [])}

	def test_select_affected_targets_requested_fields_exist(self):
		# Every field requested by select_affected_targets() (candidate and
		# successor queries) must exist in the Performance Target DocType.
		requested = {
			"target_owner",
			"item_code",
			"item_group",
			"customer",
			"customer_group",
			"region",
			"channel",
			"effective_from",
			"effective_to",
			"supersedes",
		}
		fields = self._doctype_fields()
		for field in requested:
			self.assertIn(field, fields, f"{field} missing from Performance Target DocType")

	def test_legacy_supersession_fields_are_not_requested(self):
		# Guard against regression to the old, non-existent field names.
		fields = self._doctype_fields()
		self.assertNotIn("superseded_by_target", fields)
		self.assertNotIn("superseded_on", fields)


if __name__ == "__main__":
	unittest.main()

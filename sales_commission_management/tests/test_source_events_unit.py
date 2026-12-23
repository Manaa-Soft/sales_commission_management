"""Unit tests for the durable Performance Source Event outbox."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance import source_events as se

SI = SimpleNamespace(
	doctype="Sales Invoice",
	name="SINV-1",
	docstatus=1,
	modified="2026-12-15 08:00:00",
	company="ACME",
)


class TestSourceEventsUnit(unittest.TestCase):
	def test_capture_is_idempotent_for_same_source_revision(self):
		with patch.object(se.frappe.db, "table_exists", return_value=True), \
			patch.object(se.frappe.db, "exists", return_value="existing-key"), \
			patch.object(se.frappe, "get_doc") as get_doc:
			name = se.capture_source_event(SI, event_type="Submit")
		self.assertEqual(name, "existing-key")
		get_doc.assert_not_called()

	def test_capture_inserts_pending_event_in_caller_transaction(self):
		inserted = {}

		class FakeDoc:
			def __init__(self, values):
				inserted.update(values)
				self.name = values["event_key"]

			def insert(self, **kwargs):
				inserted["inserted"] = True

		with patch.object(se.frappe.db, "table_exists", return_value=True), \
			patch.object(se.frappe.db, "exists", return_value=None), \
			patch.object(se.frappe, "get_doc", side_effect=lambda values: FakeDoc(values)):
			name = se.capture_source_event(SI, event_type="Submit")
		self.assertTrue(inserted.get("inserted"))
		self.assertEqual(name, inserted["event_key"])
		self.assertEqual(inserted["status"], "Pending")
		self.assertEqual(inserted["source_doctype"], "Sales Invoice")
		self.assertEqual(inserted["source_name"], "SINV-1")

	def test_capture_returns_none_when_outbox_not_installed(self):
		with patch.object(se.frappe.db, "table_exists", return_value=False):
			self.assertIsNone(se.capture_source_event(SI, event_type="Submit"))

	def test_claim_is_atomic(self):
		with patch.object(se.frappe.db, "sql", return_value=1):
			self.assertTrue(se._claim_source_event("EV-1"))
		with patch.object(se.frappe.db, "sql", return_value=0):
			self.assertFalse(se._claim_source_event("EV-1"))

	def test_process_marks_processed_after_successful_run(self):
		event = SimpleNamespace(
			source_doctype="Sales Invoice", source_name="SINV-1", source_docstatus=1,
			source_modified="2026-12-15 08:00:00", company="ACME",
		)
		with patch.object(se.frappe.db, "exists", return_value=True), \
			patch.object(se, "_claim_source_event", return_value=True), \
			patch.object(se.frappe, "get_doc", return_value=event), \
			patch.object(se.frappe.db, "get_value", return_value="Completed"), \
			patch(
				"sales_commission_management.sales_performance.performance_refresh.refresh_for_invoice",
				return_value="PMR-1",
			), \
			patch.object(se, "_finish_source_event") as finish:
			se.process_source_event("EV-1")
		finish.assert_called_once()
		self.assertEqual(finish.call_args.args[1], "Processed")
		self.assertEqual(finish.call_args.kwargs.get("run"), "PMR-1")

	def test_process_retries_when_measurement_raises(self):
		event = SimpleNamespace(
			source_doctype="Sales Invoice", source_name="SINV-1", source_docstatus=1,
			source_modified="2026-12-15 08:00:00", company="ACME",
		)
		with patch.object(se.frappe.db, "exists", return_value=True), \
			patch.object(se, "_claim_source_event", return_value=True), \
			patch.object(se.frappe, "get_doc", return_value=event), \
			patch(
				"sales_commission_management.sales_performance.performance_refresh.refresh_for_invoice",
				side_effect=Exception("boom"),
			), \
			patch.object(se, "_retry_or_fail") as retry:
			se.process_source_event("EV-1")
		retry.assert_called_once()

	def test_process_retries_when_run_failed(self):
		event = SimpleNamespace(
			source_doctype="Sales Invoice", source_name="SINV-1", source_docstatus=1,
			source_modified="2026-12-15 08:00:00", company="ACME",
		)
		with patch.object(se.frappe.db, "exists", return_value=True), \
			patch.object(se, "_claim_source_event", return_value=True), \
			patch.object(se.frappe, "get_doc", return_value=event), \
			patch.object(se.frappe.db, "get_value", return_value="Failed"), \
			patch(
				"sales_commission_management.sales_performance.performance_refresh.refresh_for_invoice",
				return_value="PMR-1",
			), \
			patch.object(se, "_retry_or_fail") as retry, \
			patch.object(se, "_finish_source_event") as finish:
			se.process_source_event("EV-1")
		retry.assert_called_once()
		finish.assert_not_called()

	def test_process_marks_pos_unsupported(self):
		event = SimpleNamespace(
			source_doctype="POS Invoice", source_name="POS-1", source_docstatus=1,
			source_modified="2026-12-15 09:00:00", company="ACME",
		)
		with patch.object(se.frappe.db, "exists", return_value=True), \
			patch.object(se, "_claim_source_event", return_value=True), \
			patch.object(se.frappe, "get_doc", return_value=event), \
			patch(
				"sales_commission_management.sales_performance.performance_refresh.refresh_for_pos_invoice"
			), \
			patch.object(se, "_finish_source_event") as finish:
			se.process_source_event("EV-POS")
		finish.assert_called_once()
		self.assertEqual(finish.call_args.args[1], "Unsupported")

	def test_recovery_redispatches_pending_and_retry_events(self):
		with patch.object(se.frappe.db, "table_exists", return_value=True), \
			patch.object(se.frappe, "get_all", side_effect=[[], ["EV-1", "EV-2"]]), \
			patch.object(se, "dispatch_source_event") as dispatch:
			recovered = se.recover_pending_source_events()
		self.assertEqual(recovered, ["EV-1", "EV-2"])
		self.assertEqual(dispatch.call_count, 2)


if __name__ == "__main__":
	unittest.main()

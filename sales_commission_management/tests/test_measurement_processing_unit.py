"""Unit tests for the unified measurement-run processing path."""

import unittest
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_refresh as pr
from sales_commission_management.sales_performance.performance_ledger import (
	make_run_idempotency_key,
)

RUN = {
	"name": "PMR-1",
	"source_doctype": "Sales Invoice",
	"source_name": "SINV-1",
	"source_docstatus": 1,
	"trigger": "Submit",
	"status": "Pending",
}


class TestMeasurementProcessingUnit(unittest.TestCase):
	def test_process_claims_before_work_and_finishes(self):
		summary = {"run": "PMR-1", "totals": {"unresolved_count": 0}, "outcomes": [], "failure": None}
		with patch.object(pr.frappe.db, "exists", return_value=True), \
			patch.object(pr.frappe.db, "get_value", return_value=RUN), \
			patch(
				"sales_commission_management.sales_performance.performance_ledger.claim_measurement_run",
				return_value="PMR-1",
			) as claim, \
			patch.object(pr, "refresh_for_invoice", return_value=summary) as refresh, \
			patch.object(pr, "_finish_source_run") as finish:
			pr.process_measurement_run("PMR-1")
		claim.assert_called_once()
		refresh.assert_called_once_with("Sales Invoice", "SINV-1", measurement_run="PMR-1")
		finish.assert_called_once()

	def test_terminal_run_is_not_reprocessed(self):
		run = dict(RUN, status="Completed")
		with patch.object(pr.frappe.db, "exists", return_value=True), \
			patch.object(pr.frappe.db, "get_value", return_value=run), \
			patch.object(pr, "refresh_for_invoice") as refresh:
			pr.process_measurement_run("PMR-1")
		refresh.assert_not_called()

	def test_lost_claim_does_nothing(self):
		with patch.object(pr.frappe.db, "exists", return_value=True), \
			patch.object(pr.frappe.db, "get_value", return_value=RUN), \
			patch(
				"sales_commission_management.sales_performance.performance_ledger.claim_measurement_run",
				return_value=None,
			), \
			patch.object(pr, "refresh_for_invoice") as refresh:
			pr.process_measurement_run("PMR-1")
		refresh.assert_not_called()

	def test_pos_source_is_finished_as_unsupported(self):
		run = dict(RUN, source_doctype="POS Invoice", source_name="POS-1")
		with patch.object(pr.frappe.db, "exists", return_value=True), \
			patch.object(pr.frappe.db, "get_value", return_value=run), \
			patch(
				"sales_commission_management.sales_performance.performance_ledger.claim_measurement_run",
				return_value="PMR-1",
			), \
			patch.object(pr, "_finish_source_run") as finish:
			pr.process_measurement_run("PMR-1")
		finish.assert_called_once()
		self.assertEqual(finish.call_args.kwargs.get("outcome_override"), "Unsupported")

	def test_delivery_note_run_is_shared_with_linked_invoices(self):
		run = dict(RUN, source_doctype="Delivery Note", source_name="DN-1")
		summary = {"run": "PMR-1", "totals": {}, "outcomes": [], "failure": None}
		with patch.object(pr.frappe.db, "exists", return_value=True), \
			patch.object(pr.frappe.db, "get_value", return_value=run), \
			patch(
				"sales_commission_management.sales_performance.performance_ledger.claim_measurement_run",
				return_value="PMR-1",
			), \
			patch.object(pr, "refresh_for_delivery_note", return_value=summary) as refresh, \
			patch.object(pr, "_finish_source_run"):
			pr.process_measurement_run("PMR-1")
		refresh.assert_called_once_with("DN-1", measurement_run="PMR-1")

	def test_recovery_redispatches_expired_run(self):
		with patch.object(pr.frappe.db, "table_exists", return_value=True), \
			patch.object(pr.frappe.db, "exists", return_value=True), \
			patch(
				"sales_commission_management.sales_performance.performance_ledger.stalled_measurement_runs",
				return_value=[dict(RUN, status="Running", attempt_count=1)],
			), \
			patch("sales_commission_management.sales_performance.performance_ledger.release_measurement_run"), \
			patch.object(pr, "dispatch_measurement_run") as dispatch:
			recovered = pr.recover_stalled_measurement_runs()
		dispatch.assert_called_once_with("PMR-1", after_commit=False)
		self.assertEqual(recovered, [{"run": "PMR-1", "action": "redispatched"}])

	def test_recovery_fails_run_when_source_is_gone(self):
		with patch.object(pr.frappe.db, "table_exists", return_value=True), \
			patch.object(pr.frappe.db, "exists", return_value=False), \
			patch(
				"sales_commission_management.sales_performance.performance_ledger.stalled_measurement_runs",
				return_value=[dict(RUN, status="Running", attempt_count=1)],
			), \
			patch("sales_commission_management.sales_performance.performance_ledger.finish_measurement_run") as finish, \
			patch.object(pr, "dispatch_measurement_run") as dispatch:
			recovered = pr.recover_stalled_measurement_runs()
		finish.assert_called_once()
		dispatch.assert_not_called()
		self.assertEqual(recovered, [{"run": "PMR-1", "action": "failed_missing_source"}])

	def test_canonical_identity_is_source_identity_plus_revision(self):
		base = dict(
			source_doctype="Sales Invoice",
			source_name="SINV-1",
			source_event_type="Submit",
			source_revision="2026-12-15 08:00:00",
		)
		self.assertEqual(make_run_idempotency_key(**base), make_run_idempotency_key(**base))
		self.assertNotEqual(
			make_run_idempotency_key(**base),
			make_run_idempotency_key(**dict(base, source_revision="2026-12-15 09:00:00")),
		)
		manual = make_run_idempotency_key(target="PT-1", trigger="Backfill", cutoff="2026-12-15 08:00:00")
		self.assertNotEqual(make_run_idempotency_key(**base), manual)


if __name__ == "__main__":
	unittest.main()

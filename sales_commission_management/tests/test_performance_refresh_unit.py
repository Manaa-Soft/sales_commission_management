"""Unit tests for Sales Performance invoice refresh trigger."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_refresh as pr


class TestPerformanceRefresh(unittest.TestCase):
	def setUp(self):
		# Unit tests below exercise the legacy direct-enqueue fallback; the
		# durable run path is covered by test_measurement_processing_unit.
		dispatch = patch.object(pr, "dispatch_measurement_run", return_value=False)
		dispatch.start()
		self.addCleanup(dispatch.stop)

	def test_enqueue_only_for_submitted_or_cancelled_sales_invoice(self):
		doc = SimpleNamespace(doctype="Sales Invoice", docstatus=1, name="SINV-1")
		with patch.object(pr.frappe.db, "table_exists", return_value=True), patch.object(
			pr.frappe, "enqueue"
		) as enqueue:
			pr.enqueue_invoice_refresh(doc)
		enqueue.assert_called_once()
		_, kwargs = enqueue.call_args
		self.assertTrue(kwargs.get("enqueue_after_commit"))
		self.assertEqual(kwargs.get("source_doctype"), "Sales Invoice")
		self.assertEqual(kwargs.get("source_name"), "SINV-1")

	def test_draft_invoice_does_not_enqueue(self):
		doc = SimpleNamespace(doctype="Sales Invoice", docstatus=0, name="SINV-1")
		with patch.object(pr.frappe, "enqueue") as enqueue:
			pr.enqueue_invoice_refresh(doc)
		enqueue.assert_not_called()

	def test_refresh_advances_existing_draft_cutoff(self):
		draft = {"name": "PA-OLD", "as_of_cutoff": "2026-12-10 00:00:00", "approval_status": "Draft"}
		with patch.object(pr, "_current_draft_snapshot", return_value=draft), patch.object(
			pr, "now_datetime", return_value="2026-12-15 08:00:00"
		), patch.object(pr.frappe.db, "sql") as sql, patch.object(
			pr.frappe.db,
			"table_exists",
			side_effect=lambda dt, *a, **k: dt != "Performance Target Progress Event",
		), patch.object(pr, "_finish_source_run"), patch(
			"sales_commission_management.sales_performance.performance_ledger.start_measurement_run",
			return_value="PMR-1",
		), patch(
			"sales_commission_management.sales_performance.performance_measurement._measure_performance_target",
			return_value={"measurement_status": "Complete"},
		), patch(
			"sales_commission_management.sales_performance.performance_measurement._rebuild_performance_achievement"
		) as rebuild:
			pr._rebuild_target_snapshot("PT-1")

		sql.assert_called_once()
		args = sql.call_args[0]
		self.assertIn("for update", args[0].lower())
		rebuild.assert_called_once()
		self.assertEqual(rebuild.call_args.args[0], "PT-1")
		self.assertEqual(rebuild.call_args.kwargs["as_of_cutoff"], "2026-12-15 08:00:00")
		self.assertEqual(rebuild.call_args.kwargs["refresh_draft_name"], "PA-OLD")
		self.assertIn("result", rebuild.call_args.kwargs)

	def test_refresh_uses_fresh_cutoff_when_no_draft_exists(self):
		with patch.object(pr, "_current_draft_snapshot", return_value=None), patch.object(
			pr, "now_datetime", return_value="2026-12-15 08:00:00"
		), patch.object(pr.frappe.db, "sql"), patch.object(
			pr.frappe.db,
			"table_exists",
			side_effect=lambda dt, *a, **k: dt != "Performance Target Progress Event",
		), patch.object(pr, "_finish_source_run"), patch(
			"sales_commission_management.sales_performance.performance_ledger.start_measurement_run",
			return_value="PMR-1",
		), patch(
			"sales_commission_management.sales_performance.performance_measurement._measure_performance_target",
			return_value={"measurement_status": "Complete"},
		), patch(
			"sales_commission_management.sales_performance.performance_measurement._rebuild_performance_achievement"
		) as rebuild:
			pr._rebuild_target_snapshot("PT-1")

		rebuild.assert_called_once()
		self.assertEqual(rebuild.call_args.args[0], "PT-1")
		self.assertEqual(rebuild.call_args.kwargs["as_of_cutoff"], "2026-12-15 08:00:00")
		self.assertIsNone(rebuild.call_args.kwargs["refresh_draft_name"])
		self.assertIn("result", rebuild.call_args.kwargs)

	def test_target_matching_is_conservative(self):
		invoice = {
			"name": "SINV-1",
			"company": "ACME",
			"posting_date": "2026-12-10",
			"customer": "CUST-1",
			"customer_group": "Retail",
		}
		targets = [
			{
				"name": "PT-OK",
				"item_code": "ITEM-1",
				"item_group": "G1",
				"customer": "CUST-1",
				"customer_group": "Retail",
				"region": None,
				"channel": None,
			},
			{
				"name": "PT-WRONG-ITEM",
				"item_code": "OTHER",
				"item_group": "G1",
				"customer": "CUST-1",
				"customer_group": "Retail",
				"region": None,
				"channel": None,
			},
			{
				"name": "PT-WRONG-CUSTOMER",
				"item_code": "ITEM-1",
				"item_group": "G1",
				"customer": "OTHER",
				"customer_group": "Retail",
				"region": None,
				"channel": None,
			},
			{
				"name": "PT-REGION",
				"item_code": None,
				"item_group": None,
				"customer": None,
				"customer_group": None,
				"region": "R1",
				"channel": None,
			},
		]
		with patch.object(pr.frappe, "get_all") as get_all:
			def side_effect(doctype, *args, **kwargs):
				if doctype == "Sales Invoice Item":
					return [{"item_code": "ITEM-1", "item_group": "G1"}]
				if doctype == "Sales Team":
					return [{"sales_person": "SP-1"}]
				if doctype == "Performance Target":
					filters = kwargs.get("filters", {}) or {}
					if filters.get("supersedes"):
						return []
					# Ensure selector requests the schema fields used by matching.
					self.assertIn("customer", kwargs.get("fields", []))
					self.assertIn("customer_group", kwargs.get("fields", []))
					return targets
				return []

			get_all.side_effect = side_effect
			names = pr._affected_targets(invoice)
		self.assertEqual(names, ["PT-OK"])

	def test_refresh_for_invoice_logs_target_selection_failure(self):
		invoice = {
			"name": "SINV-1",
			"docstatus": 1,
			"company": "ACME",
			"posting_date": "2026-12-10",
			"posting_time": "20:01:00",
			"customer": "CUST-1",
			"customer_group": "Retail",
		}
		with patch.object(pr.frappe.db, "exists", return_value=True), 			patch.object(pr.frappe.db, "table_exists", return_value=True), 			patch.object(pr.frappe.db, "get_value", return_value=invoice), 			patch.object(pr, "_affected_targets", side_effect=Exception("boom")), 			patch.object(pr.frappe, "log_error") as log_error, 			patch.object(pr, "_rebuild_target_snapshot") as rebuild:
			pr.refresh_for_invoice("Sales Invoice", "SINV-1")
		log_error.assert_called()
		self.assertTrue(
			any("SINV-1" in (call.args[1] if len(call.args) > 1 else "") for call in log_error.call_args_list)
		)
		rebuild.assert_not_called()

	def test_delivery_note_refresh_maps_linked_sales_invoices(self):
		doc = SimpleNamespace(doctype="Delivery Note", docstatus=1, name="DN-1")
		with patch.object(pr.frappe.db, "table_exists", return_value=True), patch.object(
			pr.frappe, "enqueue"
		) as enqueue:
			pr.enqueue_delivery_note_refresh(doc)
		enqueue.assert_called_once()
		_, kwargs = enqueue.call_args
		self.assertEqual(kwargs.get("delivery_note"), "DN-1")

		with patch.object(pr.frappe, "get_all") as get_all, patch.object(
			pr.frappe.db, "exists", return_value=True
		), patch.object(pr.frappe.db, "table_exists", return_value=True), patch.object(
			pr, "refresh_for_invoice"
		) as refresh:
			def side_effect(doctype, *args, **kwargs):
				if doctype == "Sales Invoice Item":
					if kwargs.get("filters", {}).get("delivery_note") == "DN-1":
						return ["SINV-1"]
					if "dn_detail" in kwargs.get("filters", {}):
						return ["SINV-1", "SINV-2"]
				if doctype == "Delivery Note Item":
					return ["DNI-1"]
				return []

			get_all.side_effect = side_effect
			pr.refresh_for_delivery_note("DN-1")

		self.assertEqual([c.args for c in refresh.call_args_list], [("Sales Invoice", "SINV-1"), ("Sales Invoice", "SINV-2")])

	def test_enqueue_creates_pending_measurement_run_before_enqueue(self):
		doc = SimpleNamespace(doctype="Sales Invoice", docstatus=1, name="SINV-1", modified="2026-12-15 08:00:00", company="ACME")
		with patch.object(pr.frappe.db, "table_exists", return_value=True), 			patch.object(pr, "_ensure_pending_measurement_run") as ensure_pending, 			patch.object(pr.frappe, "enqueue") as enqueue:
			pr.enqueue_invoice_refresh(doc)
		ensure_pending.assert_called_once_with(
			source_doctype="Sales Invoice",
			source_name="SINV-1",
			source_docstatus=1,
			source_modified="2026-12-15 08:00:00",
			company="ACME",
			trigger="Submit",
			source_event_type="Submit",
			source_facts={
				"company": "ACME",
				"posting_date": "",
				"customer": None,
				"currency": None,
				"grand_total": None,
				"docstatus": 1,
			},
		)
		enqueue.assert_called_once()

	def test_pos_enqueue_creates_pending_run_and_enqueues_adapter(self):
		doc = SimpleNamespace(doctype="POS Invoice", docstatus=2, name="POS-1", modified="2026-12-15 09:00:00", company="ACME")
		with patch.object(pr.frappe.db, "table_exists", return_value=True), 			patch.object(pr, "_ensure_pending_measurement_run") as ensure_pending, 			patch.object(pr.frappe, "enqueue") as enqueue:
			pr.enqueue_pos_invoice_refresh(doc)
		ensure_pending.assert_called_once()
		kwargs = ensure_pending.call_args.kwargs
		self.assertEqual(kwargs["source_doctype"], "POS Invoice")
		self.assertEqual(kwargs["trigger"], "Cancel")
		enqueue.assert_called_once()
		self.assertIn("refresh_for_pos_invoice", enqueue.call_args.args[0])

	def test_pos_refresh_marks_unsupported_when_adapter_not_implemented(self):
		with patch.object(pr.frappe.db, "table_exists", return_value=True), 			patch("sales_commission_management.sales_performance.performance_ledger.start_measurement_run", return_value="PMR-1") as start_run, 			patch("sales_commission_management.sales_performance.performance_ledger.finish_measurement_run") as finish_run:
			pr.refresh_for_pos_invoice("POS Invoice", "POS-1", source_docstatus=1, source_modified="2026-12-15 09:00:00", company="ACME", trigger="Submit")
		start_run.assert_called_once()
		finish_run.assert_called_once()
		self.assertEqual(finish_run.call_args.kwargs["status"], "Completed")
		self.assertEqual(finish_run.call_args.kwargs["measurement_outcome"], "Unsupported")

	def test_superseded_target_excluded_after_watermark(self):
		invoice = {
			"name": "SINV-1",
			"company": "ACME",
			"posting_date": "2026-12-10",
			"customer": "CUST-1",
			"customer_group": "Retail",
		}
		targets = [
			{"name": "PT-OLD", "item_code": None, "item_group": None, "customer": None, "customer_group": None, "region": None, "channel": None, "effective_from": None, "effective_to": None},
			{"name": "PT-ACTIVE", "item_code": None, "item_group": None, "customer": None, "customer_group": None, "region": None, "channel": None, "effective_from": None, "effective_to": None},
			{"name": "PT-FUTURE-SUPERSEDED", "item_code": None, "item_group": None, "customer": None, "customer_group": None, "region": None, "channel": None, "effective_from": None, "effective_to": None},
		]
		successors = [
			{"name": "PT-NEW", "supersedes": "PT-OLD", "effective_from": "2026-12-01"},
			{"name": "PT-NEW2", "supersedes": "PT-FUTURE-SUPERSEDED", "effective_from": "2026-12-31"},
		]
		with patch.object(pr.frappe, "get_all") as get_all:
			def side_effect(doctype, *args, **kwargs):
				if doctype == "Sales Invoice Item":
					return [{"item_code": "ITEM-1", "item_group": "G1"}]
				if doctype == "Sales Team":
					return [{"sales_person": "SP-1"}]
				if doctype == "Performance Target":
					filters = kwargs.get("filters", {}) or {}
					sup_filter = filters.get("supersedes")
					if sup_filter:
						names = sup_filter[1] if isinstance(sup_filter, (list, tuple)) and len(sup_filter) == 2 else sup_filter
						return [s for s in successors if s["supersedes"] in names]
					return targets
				return []
			get_all.side_effect = side_effect
			names = pr._affected_targets(invoice)
		self.assertEqual(names, ["PT-ACTIVE", "PT-FUTURE-SUPERSEDED"])

	def test_measurement_request_is_incremental_for_sales_invoice_source(self):
		request = pr._measurement_request(
			"PT-1",
			trigger="Submit",
			source_doctype="Sales Invoice",
			source_name="SINV-1",
			knowledge_cutoff="2026-12-15 08:00:00",
		)
		self.assertEqual(request.scope_mode, "Incremental")
		self.assertEqual(request.source_name, "SINV-1")
		self.assertEqual(request.knowledge_cutoff, "2026-12-15 08:00:00")

	def test_measurement_request_is_full_for_target_rebuild(self):
		request = pr._measurement_request(
			"PT-1",
			trigger="Rebuild",
			source_doctype="Performance Target",
			source_name="PT-1",
		)
		self.assertEqual(request.scope_mode, "Full")
		self.assertIsNone(request.source_name)

	def test_unsupported_scope_target_is_reported_not_silently_skipped(self):
		invoice = {
			"name": "SINV-1",
			"company": "ACME",
			"posting_date": "2026-12-10",
			"customer": "CUST-1",
			"customer_group": "Retail",
		}
		targets = [
			{"name": "PT-REGION", "item_code": None, "item_group": None, "customer": None, "customer_group": None, "region": "Riyadh", "channel": None, "effective_from": None, "effective_to": None},
		]
		with patch.object(pr.frappe, "get_all") as get_all:
			def side_effect(doctype, *args, **kwargs):
				if doctype == "Sales Invoice Item":
					return [{"item_code": "ITEM-1", "item_group": "G1"}]
				if doctype == "Sales Team":
					return [{"sales_person": "SP-1"}]
				if doctype == "Performance Target":
					return targets
				return []
			get_all.side_effect = side_effect
			affected, skipped = pr.select_affected_targets(invoice)
		self.assertEqual(affected, [])
		self.assertEqual(skipped, [{"performance_target": "PT-REGION", "reason": "unsupported_scope_dimension"}])

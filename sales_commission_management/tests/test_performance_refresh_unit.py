"""Unit tests for Sales Performance invoice refresh trigger."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_performance import performance_refresh as pr


class TestPerformanceRefresh(unittest.TestCase):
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
		with patch.object(pr, "_current_draft_snapshot", return_value=draft), \
			patch.object(pr, "now_datetime", return_value="2026-12-15 08:00:00"), \
			patch.object(pr.frappe.db, "sql") as sql, \
			patch.object(pr.frappe.db, "table_exists", return_value=True), \
			patch("sales_commission_management.sales_performance.performance_measurement._rebuild_performance_achievement") as rebuild:
			pr._rebuild_target_snapshot("PT-1")

		sql.assert_called_once()
		args = sql.call_args[0]
		self.assertIn("for update", args[0].lower())
		rebuild.assert_called_once_with(
			"PT-1",
			as_of_cutoff="2026-12-15 08:00:00",
			refresh_draft_name="PA-OLD",
		)

	def test_refresh_uses_fresh_cutoff_when_no_draft_exists(self):
		with patch.object(pr, "_current_draft_snapshot", return_value=None), \
			patch.object(pr, "now_datetime", return_value="2026-12-15 08:00:00"), \
			patch.object(pr.frappe.db, "sql"), \
			patch.object(pr.frappe.db, "table_exists", return_value=True), \
			patch("sales_commission_management.sales_performance.performance_measurement._rebuild_performance_achievement") as rebuild:
			pr._rebuild_target_snapshot("PT-1")

		rebuild.assert_called_once_with(
			"PT-1",
			as_of_cutoff="2026-12-15 08:00:00",
			refresh_draft_name=None,
		)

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
		log_error.assert_called_once()
		self.assertIn("SINV-1", log_error.call_args.args[1])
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

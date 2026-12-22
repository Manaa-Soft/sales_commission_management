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
					return targets
				return []

			get_all.side_effect = side_effect
			names = pr._affected_targets(invoice)
		self.assertEqual(names, ["PT-OK"])

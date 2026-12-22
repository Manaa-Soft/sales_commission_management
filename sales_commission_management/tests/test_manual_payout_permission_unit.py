"""Unit tests for manual payout permission guards."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.sales_commission_management.payout import manual_payment as mp


class TestManualPayoutPermission(unittest.TestCase):
	def _settlement(self):
		return SimpleNamespace(name="CS-1", company="ACME", docstatus=1, settlement_method="Manual Approved Route")

	def test_public_manual_payout_requires_voucher_write_permission(self):
		settlement = self._settlement()

		def has_perm(dt, ptype="read", doc=None, user=None):
			if dt == "Payment Entry" and ptype == "write":
				return False
			return True

		with patch.object(mp.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(mp, "_privileged", return_value=True), \
			patch.object(mp, "_resolve_settlement", return_value=("CS-1", settlement)), \
			patch.object(mp.frappe, "has_permission", side_effect=has_perm) as has_perm_mock, \
			patch.object(mp.frappe.db, "exists", return_value=True):
			with self.assertRaises(Exception):
				mp._assert_manual_payout_permission(
					settlement="CS-1",
					source_doctype="Payment Entry",
					source_name="PE-1",
				)

		# Must require write on the voucher (endpoint can link/mutate it).
		self.assertTrue(any(
			c.args[0] == "Payment Entry" and c.kwargs.get("ptype") == "write" and c.kwargs.get("doc") == "PE-1"
			for c in has_perm_mock.call_args_list
		))

	def test_public_manual_payout_allows_authorized_voucher_write(self):
		settlement = self._settlement()

		def has_perm(dt, ptype="read", doc=None, user=None):
			return True

		with patch.object(mp.frappe, "session", SimpleNamespace(user="u@example.com")), \
			patch.object(mp, "_privileged", return_value=True), \
			patch.object(mp, "_resolve_settlement", return_value=("CS-1", settlement)), \
			patch.object(mp.frappe, "has_permission", side_effect=has_perm) as has_perm_mock, \
			patch.object(mp.frappe.db, "exists", return_value=True):
			mp._assert_manual_payout_permission(
				settlement="CS-1",
				source_doctype="Payment Entry",
				source_name="PE-1",
			)

		self.assertTrue(any(
			c.args[0] == "Payment Entry" and c.kwargs.get("ptype") == "write" and c.kwargs.get("doc") == "PE-1"
			for c in has_perm_mock.call_args_list
		))

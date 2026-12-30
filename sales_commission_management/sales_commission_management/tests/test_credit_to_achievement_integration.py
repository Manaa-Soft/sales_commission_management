"""Real-document P1-R1 integration tests: Sales Credit -> Performance reversal -> Achievement.

Reuses _LedgerFixture from test_credit_ledger for invoice/return fixtures.
"""

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.tests.test_credit_ledger import _LedgerFixture


class TestCreditToAchievementIntegration(_LedgerFixture):
    def setUp(self):
        super().setUp()
        self._set_settings(enabled=1)

    def _performance_credit_events(self, invoice):
        return frappe.get_all(
            "Performance Target Progress Event",
            filters={"source_document": invoice.name, "event_type": "Credit"},
            fields=["name", "event_key", "logical_key", "credited_amount", "credited_quantity", "attribution_reference"],
        )

    def _performance_reversals(self, invoice):
        # Reversals reference the return invoice as source_document.
        return frappe.get_all(
            "Performance Target Progress Event",
            filters={"source_document": invoice.name, "event_type": "Reversal"},
            fields=["name", "event_key", "logical_key", "reverses_event", "credited_amount", "credited_quantity", "adjustment_reference"],
        )

    def test_original_invoice_creates_performance_credit(self):
        invoice = self._make_invoice()
        credits = self._performance_credit_events(invoice)
        self.assertGreater(len(credits), 0)
        self.assertEqual(credits[0]["credited_amount"], 100.0)

    def test_first_partial_return_creates_performance_reversal(self):
        invoice = self._make_invoice()
        original_credits = self._performance_credit_events(invoice)
        self.assertGreater(len(original_credits), 0)
        original_pe = original_credits[0]

        # 40% return
        return_inv = self._make_return_invoice(invoice, qty=-0.4)
        reversals = self._performance_reversals(return_inv)
        self.assertEqual(len(reversals), 1)
        rev = reversals[0]
        self.assertEqual(rev["reverses_event"], original_pe["name"])
        self.assertEqual(rev["logical_key"], original_pe["logical_key"])
        self.assertEqual(rev["credited_amount"], -40.0)
        # original credit unchanged
        orig_after = frappe.get_doc("Performance Target Progress Event", original_pe["name"])
        self.assertEqual(orig_after.docstatus, 1)

    def test_second_partial_return_reverses_remaining(self):
        invoice = self._make_invoice()
        original_credits = self._performance_credit_events(invoice)
        original_pe = original_credits[0]

        # First return 40%
        self._make_return_invoice(invoice, qty=-0.4)
        # Second return 30%
        return_inv2 = self._make_return_invoice(invoice, qty=-0.3)
        reversals2 = self._performance_reversals(return_inv2)
        self.assertEqual(len(reversals2), 1)
        rev2 = reversals2[0]
        self.assertEqual(rev2["reverses_event"], original_pe["name"])
        self.assertEqual(rev2["credited_amount"], -30.0)

    def test_replay_return_does_not_duplicate_reversal(self):
        invoice = self._make_invoice()
        return_inv = self._make_return_invoice(invoice, qty=-0.4)
        before = len(self._performance_reversals(return_inv))
        # Re-submit same return (idempotency): call create_return_credit_events again
        from sales_commission_management.sales_commission_management import credit_ledger as cl
        cl.create_return_credit_events(frappe.get_doc("Sales Invoice", return_inv.name))
        after = len(self._performance_reversals(return_inv))
        self.assertEqual(before, after)

    def test_disable_flag_still_reverses_existing_credit(self):
        invoice = self._make_invoice()
        self._set_settings(enabled=0)
        return_inv = self._make_return_invoice(invoice, qty=-0.4)
        reversals = self._performance_reversals(return_inv)
        self.assertEqual(len(reversals), 1)

    def test_cancel_return_guard_remains_effective(self):
        invoice = self._make_invoice()
        return_inv = self._make_return_invoice(invoice, qty=-0.4)
        # cancellation should be blocked because reversal exists
        try:
            frappe.get_doc("Sales Invoice", return_inv.name).cancel()
            cancelled = True
        except Exception:
            cancelled = False
        self.assertFalse(cancelled)

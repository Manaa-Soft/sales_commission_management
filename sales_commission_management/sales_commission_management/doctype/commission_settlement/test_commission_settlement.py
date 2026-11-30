from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import (
    _available_balance_for_entry,
    _reserved_for_entry,
    _resolve_settlement_accounts,
)


class TestCommissionSettlement(IntegrationTestCase):
    def test_helpers_importable(self):
        self.assertTrue(callable(_available_balance_for_entry))
        self.assertTrue(callable(_reserved_for_entry))
        self.assertTrue(callable(_resolve_settlement_accounts))

    def test_resolve_settlement_accounts_signature(self):
        # _resolve_settlement_accounts now returns a 6-tuple including the
        # Commission Settlement Clearing account (index 2).
        import inspect

        sig = inspect.signature(_resolve_settlement_accounts)
        self.assertEqual(list(sig.parameters.keys()), ["company"])

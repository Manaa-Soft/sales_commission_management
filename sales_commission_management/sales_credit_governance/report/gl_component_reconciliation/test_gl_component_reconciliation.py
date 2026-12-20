"""Stage 8: GL/Component Reconciliation - GL attributed to credit components.

Each commission liability account's GL balance is compared with the amount
attributable to credit components through accrual batch items, settlement
Journal Entry lines and payout events; the difference is unattributed GL.
"""

from unittest.mock import patch

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_credit_governance.report.gl_component_reconciliation import (
    gl_component_reconciliation as report,
)


class TestGlComponentReconciliation(_BaseTestCase):
    def test_company_is_required(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data({})

    def test_from_date_after_to_date_raises(self):
        with self.assertRaises(frappe.ValidationError):
            report.get_data(
                {"company": "C1", "from_date": "2026-12-31", "to_date": "2026-01-01"}
            )

    def test_component_key_uses_frozen_identity(self):
        self.assertEqual(
            report._component_key(
                frappe._dict(plan="CP-1", plan_version="CPV-1", stack_group="BASE")
            ),
            ("CP-1", "CPV-1", "BASE"),
        )

    def test_component_key_marks_entries_without_identity(self):
        self.assertEqual(
            report._component_key(frappe._dict(plan=None, plan_version=None, stack_group=None)),
            ("", "", ""),
        )

    def test_settlement_line_allocation_is_proportional_and_complete(self):
        allocations = report._allocate_line(
            100.0, [("CE-1", 60.0), ("CE-2", 40.0)]
        )
        self.assertEqual([entry for entry, _ in allocations], ["CE-1", "CE-2"])
        self.assertAlmostEqual(allocations[0][1], 60.0, places=6)
        self.assertAlmostEqual(allocations[1][1], 40.0, places=6)
        self.assertAlmostEqual(sum(amount for _, amount in allocations), 100.0, places=6)

    def test_settlement_line_allocation_with_zero_weights_is_empty(self):
        self.assertEqual(report._allocate_line(100.0, [("CE-1", 0.0)]), [])

    def test_payout_sign_follows_the_liability(self):
        self.assertEqual(report._payout_signed_amount("Payout", 250.0), -250.0)
        self.assertEqual(report._payout_signed_amount("Payout Reversal", 250.0), 250.0)
        self.assertEqual(report._payout_signed_amount("Manual Adjustment", 250.0), 0.0)

    def test_attribution_aggregates_by_account_and_component(self):
        component_of = {
            "CE-1": ("CP-1", "CPV-1", "BASE"),
        }
        attributed = report._attribute_sources(
            accrual_items=[frappe._dict(account="ACC-1", entry="CE-1", amount=100.0)],
            settlement_allocations=[
                frappe._dict(account="ACC-1", entry="CE-1", amount=-40.0)
            ],
            payout_events=[frappe._dict(account="ACC-1", entry="CE-1", amount=-10.0)],
            component_of=lambda entry: component_of.get(entry, ("", "", "")),
        )
        self.assertEqual(attributed, {("ACC-1", ("CP-1", "CPV-1", "BASE")): 50.0})

    def test_attribution_keeps_legacy_entries_under_an_empty_component(self):
        attributed = report._attribute_sources(
            accrual_items=[frappe._dict(account="ACC-1", entry="CE-LEGACY", amount=70.0)],
            settlement_allocations=[],
            payout_events=[],
            component_of=lambda entry: ("", "", ""),
        )
        self.assertEqual(attributed, {("ACC-1", ("", "", "")): 70.0})

    def test_build_rows_reconciles_and_shows_unattributed(self):
        rows = report._build_rows(
            gl_balances={"ACC-1": 80.0},
            attributed={("ACC-1", ("CP-1", "CPV-1", "BASE")): 50.0},
        )
        account_row = rows[0]
        self.assertEqual(account_row["account"], "ACC-1")
        self.assertEqual(account_row["indent"], 0)
        self.assertEqual(account_row["gl_balance"], 80.0)
        self.assertEqual(account_row["attributed_amount"], 50.0)
        self.assertEqual(account_row["difference"], 30.0)
        self.assertEqual(account_row["status"], "Unattributed difference")
        component_row = rows[1]
        self.assertEqual(component_row["indent"], 1)
        self.assertEqual(component_row["plan"], "CP-1")
        self.assertEqual(component_row["attributed_amount"], 50.0)
        unattributed = rows[-1]
        self.assertEqual(unattributed["indent"], 1)
        self.assertEqual(unattributed["attributed_amount"], 30.0)

    def test_build_rows_marks_a_reconciled_account(self):
        rows = report._build_rows(
            gl_balances={"ACC-1": 50.0},
            attributed={("ACC-1", ("CP-1", "CPV-1", "BASE")): 50.0},
        )
        self.assertEqual(rows[0]["status"], "Reconciled")
        self.assertEqual(len(rows), 2)

    def test_gl_balance_is_credit_minus_debit_and_permission_aware(self):
        captured = {}

        def fake_get_list(doctype, filters=None, fields=None, limit_page_length=None):
            captured.update(
                {
                    "doctype": doctype,
                    "filters": filters,
                    "fields": fields,
                    "limit_page_length": limit_page_length,
                }
            )
            return [frappe._dict(credit=10.0, debit=4.0)]

        with patch.object(report.frappe, "get_list", side_effect=fake_get_list), \
                patch.object(report.frappe, "get_all") as get_all:
            balance = report._gl_balance("ACC-1", "C1", "2026-12-31")

        self.assertEqual(balance, 6.0)
        self.assertEqual(captured["doctype"], "GL Entry")
        self.assertEqual(captured["filters"]["is_cancelled"], 0)
        self.assertEqual(captured["filters"]["posting_date"], ["<=", "2026-12-31"])
        self.assertEqual(captured["limit_page_length"], 0)
        get_all.assert_not_called()

    def test_get_data_uses_permission_aware_get_list(self):
        seen = []

        def fake_get_list(doctype, **kwargs):
            seen.append(doctype)
            return []

        with patch.object(report.frappe, "get_list", side_effect=fake_get_list), \
                patch.object(report.frappe, "get_all") as get_all:
            data = report.get_data({"company": "C1", "to_date": "2026-12-31"})

        self.assertIsInstance(data, list)
        # Frappe's own meta loading may use get_all; the report must never
        # read its financial data through it.
        data_doctypes = {
            "Commission Accrual Batch",
            "Commission Accrual Batch Item",
            "Commission Settlement",
            "Commission Settlement Item",
            "Commission Payout Event",
            "Commission Entry",
            "Journal Entry",
            "Journal Entry Account",
            "GL Entry",
        }
        for get_all_call in get_all.call_args_list:
            if get_all_call.args:
                self.assertNotIn(get_all_call.args[0], data_doctypes)
        for doctype in (
            "Commission Accrual Batch",
            "Commission Settlement",
            "Commission Payout Event",
        ):
            self.assertIn(doctype, seen)

    def test_execute_returns_columns_and_data(self):
        with patch.object(report, "get_data", return_value=[{"account": "ACC-1"}]):
            columns, data = report.execute({"company": "C1"})
        self.assertTrue(any(c["fieldname"] == "difference" for c in columns))
        self.assertTrue(any(c["fieldname"] == "indent" for c in columns))
        self.assertEqual(data, [{"account": "ACC-1"}])

    def test_seller_cannot_run_the_report(self):
        user = "gl-component-seller@example.com"
        if not frappe.db.exists("User", user):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": user,
                    "first_name": "GL Component Seller",
                    "send_welcome_email": 0,
                    "roles": [{"role": "Sales Person"}],
                }
            ).insert(ignore_permissions=True)
        frappe.set_user(user)  # nosemgrep - test impersonates a restricted user
        try:
            with self.assertRaises(frappe.PermissionError):
                report.execute({})
        finally:
            frappe.set_user("Administrator")  # nosemgrep - restore the test user

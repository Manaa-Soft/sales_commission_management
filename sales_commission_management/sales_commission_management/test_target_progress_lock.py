from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.target_progress import (
    _load_plan_targets,
)


class TestTargetProgressPlanLock(IntegrationTestCase):
    """Regression coverage for the plan-level row lock in _load_plan_targets."""

    def test_plan_lock_query_uses_correct_table_reference(self):
        plan_name = "_Test Lock Plan"

        fake_plan = MagicMock()
        fake_plan.name = plan_name
        fake_plan.get.return_value = []

        captured = {}

        def fake_sql(query, params=None):
            captured["query"] = query
            captured["params"] = params
            return []

        with patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.db.sql",
            side_effect=fake_sql,
        ) as mock_sql, patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.get_doc",
            return_value=fake_plan,
        ) as mock_get_doc:
            plan, targets = _load_plan_targets(plan_name, raise_on_error=True)

        self.assertIsNotNone(plan)
        self.assertEqual(targets, [])
        mock_get_doc.assert_called_once_with("Commission Plan", plan_name)
        self.assertIn("`tabCommission Plan`", captured["query"])
        self.assertIn("for update", captured["query"].lower())
        self.assertEqual(captured["params"], (plan_name,))

    def test_lock_acquisition_failure_propagates(self):
        plan_name = "_Test Lock Plan Fail"

        def failing_sql(query, params=None):
            raise RuntimeError("lock unavailable")

        with patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.db.sql",
            side_effect=failing_sql,
        ), patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.get_doc",
        ) as mock_get_doc:
            with self.assertRaises(RuntimeError):
                _load_plan_targets(plan_name, raise_on_error=True)
            mock_get_doc.assert_not_called()

    def test_lock_failure_fails_closed_for_read_only_path(self):
        plan_name = "_Test Lock Plan Readonly"

        def failing_sql(query, params=None):
            raise RuntimeError("lock unavailable")

        with patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.db.sql",
            side_effect=failing_sql,
        ), patch(
            "sales_commission_management.sales_commission_management.target_progress.frappe.get_doc",
        ) as mock_get_doc:
            plan, targets = _load_plan_targets(plan_name, raise_on_error=False)

        self.assertIsNone(plan)
        self.assertEqual(targets, [])
        mock_get_doc.assert_not_called()

from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.target_performance import (
    get_target_performance_details,
    number_card_incomplete_targets,
)


class TestNumberCardIncompleteTargets(IntegrationTestCase):
    """Regression coverage for C-6: distinct commission_target counting."""

    def test_counts_distinct_commission_targets(self):
        rows = [
            {"commission_target": "T1", "incomplete": 1},
            {"commission_target": "T1", "incomplete": 1},  # duplicate period row
            {"commission_target": "T2", "incomplete": 0},
            {"commission_target": "T3", "incomplete": 1},
            {"commission_target": None, "incomplete": 1},
        ]
        with patch(
            "sales_commission_management.sales_commission_management.target_performance._number_card_target_rows",
            return_value=rows,
        ):
            self.assertEqual(number_card_incomplete_targets({}), 2)

    def test_returns_zero_when_no_incomplete_targets(self):
        rows = [
            {"commission_target": "T1", "incomplete": 0},
            {"commission_target": "T2", "incomplete": 0},
        ]
        with patch(
            "sales_commission_management.sales_commission_management.target_performance._number_card_target_rows",
            return_value=rows,
        ):
            self.assertEqual(number_card_incomplete_targets({}), 0)


class TestGetTargetPerformanceDetailsPageSize(IntegrationTestCase):
    """Regression coverage for P-4: max page size reduced to 500."""

    def _call(self, limit_page_length):
        with patch(
            "sales_commission_management.sales_commission_management.target_performance.compute_rows",
            return_value=[],
        ):
            return get_target_performance_details(
                filters={},
                row_key=None,
                limit_page_length=limit_page_length,
            )

    def test_max_page_size_clamped_to_500(self):
        result = self._call(5000)
        self.assertEqual(result["limit_page_length"], 500)

    def test_default_page_size_retained(self):
        result = self._call(None)
        self.assertEqual(result["limit_page_length"], 100)

    def test_requested_size_within_cap_retained(self):
        result = self._call(250)
        self.assertEqual(result["limit_page_length"], 250)
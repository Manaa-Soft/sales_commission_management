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


class TestSourceDocumentPermission(IntegrationTestCase):
    """Regression coverage for S-3: hide source-document links without read permission."""

    def _bucket_row(self):
        return {
            "commission_target": "CT-1",
            "commission_plan": "CP-1",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-1",
            "target_metric": "Net Sales",
            "period": "2026-01",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "target_scope": "All",
            "credit_method": "Full Value",
            "currency_or_uom": "USD",
        }

    def _call(self, has_permission):
        bucket = self._bucket_row()
        event = {
            "name": "EVT-1",
            "source_doctype": "Sales Invoice",
            "source_document": "SINV-001",
        }

        def _get_list(doctype, filters=None, fields=None, as_list=False, limit_page_length=None, limit_start=None, order_by=None):
            if as_list:
                return [[1]]
            return [dict(event)]

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.compute_rows",
            return_value=[bucket],
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_list",
            side_effect=_get_list,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.has_permission",
            side_effect=lambda dt, ptype=None, doc=None: (
                True if doc is None else has_permission
            ),
        ):
            return get_target_performance_details(filters={}, row_key=bucket, limit_page_length=100)

    def test_source_link_visible_with_read_permission(self):
        result = self._call(True)
        rec = (result.get("records") or [])[0]
        self.assertTrue(rec.get("can_read_source"))

    def test_source_link_hidden_without_read_permission(self):
        result = self._call(False)
        rec = (result.get("records") or [])[0]
        self.assertFalse(rec.get("can_read_source"))


class TestMissingSourcesReconciliation(IntegrationTestCase):
    """Regression coverage for S-4: missing_sources surfaced with remediation."""

    def test_reconciliation_returns_missing_sources(self):
        from sales_commission_management.sales_commission_management.target_performance import (
            get_target_progress_reconciliation,
        )
        with patch(
            "sales_commission_management.sales_commission_management.target_performance.dry_run_target_progress_reconciliation",
            return_value={"missing_sources": {"missing": [{"source_type": "Sales Invoice", "source_name": "SINV-1", "reason": "missing_expected_progress_event", "details": None, "remediation": "Rebuild progress."}]}, "rows": []},
        ):
            res = get_target_progress_reconciliation({})
            ms = res.get("missing_sources")
            self.assertTrue(ms is not None)
            missing = ms.get("missing") if isinstance(ms, dict) else ms
            self.assertEqual(len(missing), 1)
            self.assertTrue(missing[0].get("remediation") or missing[0].get("guidance"))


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
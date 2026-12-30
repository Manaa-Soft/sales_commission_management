"""Tests for B2.4.4.2 dashboard methods."""

import frappe
import unittest
import unittest.mock as mock


class TestPerformanceDashboard(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")

    def test_active_targets_returns_int(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.number_card_active_targets()
        self.assertIsInstance(result, int)

    def test_targets_met_returns_int(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.number_card_targets_met()
        self.assertIsInstance(result, int)

    def test_average_attainment_returns_dict_or_none(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.number_card_average_attainment()
        self.assertTrue(result is None or isinstance(result, dict))

    def test_pending_reviews_returns_int(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.number_card_pending_reviews()
        self.assertIsInstance(result, int)

    def test_pending_approvals_returns_int(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.number_card_pending_approvals()
        self.assertIsInstance(result, int)

    def test_attainment_by_target_returns_dict(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.chart_attainment_by_target()
        self.assertIsInstance(result, dict)

    def test_measurement_status_returns_dict(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.chart_measurement_status()
        self.assertIsInstance(result, dict)
        self.assertIn("labels", result)
        self.assertIn("datasets", result)

    def test_coverage_status_returns_dict(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.chart_coverage_status()
        self.assertIsInstance(result, dict)
        self.assertIn("labels", result)
        self.assertIn("datasets", result)

    def test_empty_authorized_set_returns_zero(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        with mock.patch("sales_commission_management.sales_performance.performance_authorization.authorized_targets", return_value=[]):
            self.assertEqual(pd.number_card_active_targets(), 0)
            self.assertEqual(pd.number_card_targets_met(), 0)
            self.assertEqual(pd.number_card_pending_reviews(), 0)
            self.assertEqual(pd.number_card_pending_approvals(), 0)
            self.assertEqual(pd.chart_attainment_by_target(), {"labels": ["0-25%", "26-50%", "51-75%", "76-100%", ">100%"], "datasets": [{"name": "Targets", "values": [0, 0, 0, 0, 0]}]})
            self.assertEqual(pd.chart_measurement_status(), {"labels": ["No Evidence", "Complete", "Incomplete"], "datasets": [{"name": "Targets", "values": [0, 0, 0]}]})
            self.assertEqual(pd.chart_coverage_status(), {"labels": ["Covered", "Uncovered", "Unknown"], "datasets": [{"name": "Targets", "values": [0, 0, 0]}]})


class TestOrganizationDashboard(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")

    def test_active_positions_returns_int(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        result = od.number_card_active_positions()
        self.assertIsInstance(result, int)

    def test_filled_positions_returns_int(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        result = od.number_card_filled_positions()
        self.assertIsInstance(result, int)

    def test_open_positions_returns_int(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        result = od.number_card_open_positions()
        self.assertIsInstance(result, int)

    def test_coverage_gaps_returns_int(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        result = od.number_card_coverage_gaps()
        self.assertIsInstance(result, int)

    def test_chart_position_coverage_returns_dict(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        result = od.chart_position_coverage_by_territory()
        self.assertIsInstance(result, dict)

    def test_chart_assignment_status_returns_dict(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        result = od.chart_assignment_status()
        self.assertIsInstance(result, dict)
        self.assertIn("labels", result)
        self.assertIn("datasets", result)
        self.assertIn("Filled", result.get("labels", []))
        self.assertIn("Open", result.get("labels", []))

    def test_unauthorized_company_raises(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        original = frappe.has_permission
        def mock_perm(doctype, ptype, doc=None, user=None):
            if doctype == "Company" and doc == "UnauthorizedCompany":
                return False
            return original(doctype, ptype, doc, user)
        frappe.has_permission = mock_perm
        try:
            with self.assertRaises(frappe.PermissionError):
                od.number_card_active_positions({"company": "UnauthorizedCompany"})
        finally:
            frappe.has_permission = original


class TestCreditGovernanceDashboard(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")

    def test_total_sales_credit_returns_string(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.number_card_total_sales_credit()
        self.assertIsInstance(result, str)
        # Should contain a space (currency + amount) or be "N/A"
        self.assertTrue(len(result) > 0)

    def test_total_sales_credit_no_company_returns_na(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        original = frappe.db.get_single_value
        def mock_get_single(doctype, field):
            if doctype == "Global Defaults" and field == "default_company":
                return None
            return original(doctype, field)
        frappe.db.get_single_value = mock_get_single
        try:
            result = cgd.number_card_total_sales_credit()
            self.assertEqual(result, "N/A")
        finally:
            frappe.db.get_single_value = original

    def test_total_sales_credit_unauthorized_company_raises(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        original = frappe.has_permission
        def mock_perm(doctype, ptype, doc=None, user=None):
            if doctype == "Company" and doc == "UnauthorizedCompany":
                return False
            return original(doctype, ptype, doc, user)
        frappe.has_permission = mock_perm
        try:
            with self.assertRaises(frappe.PermissionError):
                cgd.number_card_total_sales_credit({"company": "UnauthorizedCompany"})
        finally:
            frappe.has_permission = original

    def test_recipient_populated_returns_string(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.number_card_attributed_credit()
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 0)

    def test_recipient_empty_returns_string(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.number_card_unattributed_credit()
        self.assertIsInstance(result, str)
        self.assertTrue(len(result) > 0)

    def test_gl_reconciliation_returns_int(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.number_card_gl_reconciliation_status()
        self.assertIsInstance(result, int)
        self.assertGreaterEqual(result, 0)

    def test_credit_by_source_returns_dict(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.chart_credit_by_source()
        self.assertIsInstance(result, dict)

    def test_attribution_coverage_returns_dict(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.chart_attribution_coverage()
        self.assertIsInstance(result, dict)
        self.assertIn("labels", result)
        self.assertIn("datasets", result)

    def test_gl_reconciliation_status_returns_dict(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.chart_gl_reconciliation_status()
        self.assertIsInstance(result, dict)
        self.assertIn("labels", result)
        self.assertIn("datasets", result)
        self.assertIn("Reconciled", result.get("labels", []))
        self.assertIn("Unreconciled", result.get("labels", []))

    def test_credit_currency_formatting(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with mock.patch.object(cgd, "_sum_credit", return_value=(12345.67, "YER")):
            result = cgd.number_card_total_sales_credit()
            self.assertIsInstance(result, str)
            # Should contain currency code and formatted amount
            self.assertIn("12,345.67", result)

    def test_credit_card_returns_formatted_currency(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        # Mock _sum_credit to return a known value
        with mock.patch.object(cgd, "_sum_credit", return_value=(12345.67, "YER")):
            result = cgd.number_card_total_sales_credit()
            self.assertIsInstance(result, str)
            self.assertIn("12,345.67", result)

    def test_credit_card_no_currency_returns_na(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with mock.patch.object(cgd, "_sum_credit", return_value=(100.0, None)):
            result = cgd.number_card_total_sales_credit()
            self.assertEqual(result, "N/A")

    def test_credit_card_precision_zero(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with mock.patch.object(cgd, "_sum_credit", return_value=(100.5, "VUV")):
            result = cgd.number_card_total_sales_credit()
            self.assertIsInstance(result, str)
            # VUV has 0 decimal places (fraction_units=0)
            self.assertIn("100", result)
            self.assertNotIn(".50", result)
            self.assertNotIn(".5", result)

    def test_credit_card_precision_three(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with mock.patch.object(cgd, "_sum_credit", return_value=(100.5, "KWD")):
            result = cgd.number_card_total_sales_credit()
            self.assertIsInstance(result, str)
            # KWD has 3 decimal places (fraction_units=1000)
            self.assertIn("100.500", result)

    def test_credit_card_precision_two(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with mock.patch.object(cgd, "_sum_credit", return_value=(100.5, "YER")):
            result = cgd.number_card_total_sales_credit()
            self.assertIsInstance(result, str)
            # YER has 2 decimal places (fraction_units=100)
            self.assertIn("100.50", result)

    def test_credit_card_precision_non_power_of_ten(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with mock.patch.object(cgd, "_sum_credit", return_value=(100.5, "MGA")):
            result = cgd.number_card_total_sales_credit()
            self.assertIsInstance(result, str)
            # MGA has non-standard fraction_units (5), falls back to global precision (2)
            self.assertTrue(len(result) > 0)

    def test_non_power_of_ten_preserves_zero_global_precision(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with (
            mock.patch.object(cgd.frappe.db, "get_value", return_value=5),
            mock.patch.object(cgd.frappe.db, "get_single_value", return_value=0),
        ):
            self.assertEqual(cgd._currency_precision("MGA"), 0)

    def test_fraction_units_none_preserves_zero_global_precision(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with (
            mock.patch.object(cgd.frappe.db, "get_value", return_value=None),
            mock.patch.object(cgd.frappe.db, "get_single_value", return_value=0),
        ):
            self.assertEqual(cgd._currency_precision("VUV"), 0)

    def test_fraction_units_none_with_global_precision_two(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with (
            mock.patch.object(cgd.frappe.db, "get_value", return_value=None),
            mock.patch.object(cgd.frappe.db, "get_single_value", return_value=2),
        ):
            self.assertEqual(cgd._currency_precision("VUV"), 2)

    def test_non_power_of_ten_with_global_precision_two(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        with (
            mock.patch.object(cgd.frappe.db, "get_value", return_value=5),
            mock.patch.object(cgd.frappe.db, "get_single_value", return_value=2),
        ):
            self.assertEqual(cgd._currency_precision("MGA"), 2)

    def test_unauthorized_company_credit_raises(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        original = frappe.has_permission
        def mock_perm(doctype, ptype, doc=None, user=None):
            if doctype == "Company" and doc == "UnauthorizedCompany":
                return False
            return original(doctype, ptype, doc, user)
        frappe.has_permission = mock_perm
        try:
            with self.assertRaises(frappe.PermissionError):
                cgd.chart_credit_by_source({"company": "UnauthorizedCompany"})
        finally:
            frappe.has_permission = original
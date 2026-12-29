"""Tests for B2.4.4.2 dashboard methods."""

import frappe
import unittest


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
        self.assertIn("No Evidence", result)
        self.assertIn("Complete", result)
        self.assertIn("Incomplete", result)

    def test_coverage_status_returns_dict(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        result = pd.chart_coverage_status()
        self.assertIsInstance(result, dict)
        self.assertIn("Covered", result)
        self.assertIn("Uncovered", result)
        self.assertIn("Unknown", result)

    def test_empty_authorized_set_returns_zero(self):
        from sales_commission_management.sales_commission_management import performance_dashboard as pd
        # Mock authorized_targets to return empty set
        import unittest.mock as mock
        with mock.patch("sales_commission_management.sales_performance.performance_authorization.authorized_targets", return_value=[]):
            self.assertEqual(pd.number_card_active_targets(), 0)
            self.assertEqual(pd.number_card_targets_met(), 0)
            self.assertEqual(pd.number_card_pending_reviews(), 0)
            self.assertEqual(pd.number_card_pending_approvals(), 0)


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
        self.assertIn("Filled", result)
        self.assertIn("Open", result)

    def test_unauthorized_company_raises(self):
        from sales_commission_management.sales_commission_management import organization_dashboard as od
        import unittest.mock as mock
        # Mock has_permission to return False for a specific company
        original = frappe.has_permission
        def mock_perm(doctype, ptype, doc=None, user=None):
            if doctype == "Company" and doc == "Unauthorized Company":
                return False
            return original(doctype, ptype, doc, user)
        frappe.has_permission = mock_perm
        try:
            with self.assertRaises(frappe.PermissionError):
                od.number_card_active_positions({"company": "Unauthorized Company"})
        finally:
            frappe.has_permission = original


class TestCreditGovernanceDashboard(unittest.TestCase):
    def setUp(self):
        frappe.set_user("Administrator")

    def test_total_sales_credit_returns_string(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.number_card_total_sales_credit()
        self.assertIsInstance(result, str)
        # Should contain currency symbol and formatted amount
        self.assertTrue(len(result) > 0)

    def test_total_sales_credit_no_company_returns_na(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        # Mock get_single_value to return None for default_company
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
        import unittest.mock as mock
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

    def test_credit_currency_formatting(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        # Verify the method returns a formatted string with currency
        result = cgd.number_card_total_sales_credit()
        self.assertIsInstance(result, str)
        # The result should not be "N/A" for the default company
        self.assertNotEqual(result, "N/A")
        # Should contain a space (currency + amount)
        self.assertIn(" ", result)

    def test_gl_reconciliation_returns_int(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.number_card_gl_reconciliation_status()
        self.assertIsInstance(result, int)

    def test_credit_by_source_returns_dict(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.chart_credit_by_source()
        self.assertIsInstance(result, dict)

    def test_attribution_coverage_returns_dict(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.chart_attribution_coverage()
        self.assertIsInstance(result, dict)
        self.assertIn("Recipient-populated", result)
        self.assertIn("Recipient-empty", result)

    def test_gl_reconciliation_status_returns_dict(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        result = cgd.chart_gl_reconciliation_status()
        self.assertIsInstance(result, dict)
        self.assertIn("Reconciled", result)
        self.assertIn("Unreconciled", result)

    def test_unauthorized_company_raises(self):
        from sales_commission_management.sales_commission_management import credit_governance_dashboard as cgd
        import unittest.mock as mock
        original = frappe.has_permission
        def mock_perm(doctype, ptype, doc=None, user=None):
            if doctype == "Company" and doc == "Unauthorized Company":
                return False
            return original(doctype, ptype, doc, user)
        frappe.has_permission = mock_perm
        try:
            with self.assertRaises(frappe.PermissionError):
                cgd.number_card_total_sales_credit({"company": "Unauthorized Company"})
        finally:
            frappe.has_permission = original
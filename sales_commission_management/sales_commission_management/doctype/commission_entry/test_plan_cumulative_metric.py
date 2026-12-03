from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _plan_cumulative_metric,
)


class TestPlanCumulativeMetricDecoupling(IntegrationTestCase):
    """P1B: plan cumulative metric must be independent of Commission Rule basis."""

    def _plan(self, target_metric):
        return SimpleNamespace(
            name="PLAN-1",
            target_metric=target_metric,
            targets=[SimpleNamespace(period_type="Monthly")],
        )

    def test_gross_profit_rule_basis_does_not_exclude_net_sales_target(self):
        plan = self._plan("Net Sales")
        entries = [
            {
                "name": "CE-1",
                "event_type": "Invoice Earned",
                "commission_basis": "Gross Profit",
                "company_basis_amount": 400,
                "source_name": "SINV-1",
                "source_row": "ROW-1",
                "sales_invoice": "SINV-1",
                "target_net_sales_company_amount": 1000,
                "target_gross_profit_company_amount": 400,
                "target_cogs_company_amount": 600,
                "commission_qty": 1,
                "source_qty": 1,
            }
        ]
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            return_value=entries,
        ):
            total = _plan_cumulative_metric(plan, "Test Co", "2026-01-15")
        self.assertAlmostEqual(total, 1000.0, places=2)

    def test_net_sales_rule_basis_does_not_exclude_gross_profit_target(self):
        plan = self._plan("Gross Profit")
        entries = [
            {
                "name": "CE-1",
                "event_type": "Invoice Earned",
                "commission_basis": "Net Total",
                "company_basis_amount": 1000,
                "source_name": "SINV-1",
                "source_row": "ROW-1",
                "sales_invoice": "SINV-1",
                "target_net_sales_company_amount": 1000,
                "target_gross_profit_company_amount": 400,
                "target_cogs_company_amount": 600,
                "commission_qty": 1,
                "source_qty": 1,
            }
        ]
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            return_value=entries,
        ):
            total = _plan_cumulative_metric(plan, "Test Co", "2026-01-15")
        self.assertAlmostEqual(total, 400.0, places=2)

    def test_gross_profit_rule_basis_with_collected_net_sales_target_uses_collection_events(self):
        plan = self._plan("Collected Net Sales")
        entries = [
            {
                "name": "CE-1",
                "event_type": "Invoice Earned",
                "commission_basis": "Gross Profit",
                "company_basis_amount": 400,
                "source_name": "SINV-1",
                "source_row": "ROW-1",
                "sales_invoice": "SINV-1",
                "source_doctype": "Sales Invoice",
                "target_net_sales_company_amount": 1000,
                "target_gross_profit_company_amount": 400,
                "beneficiary_allocation_pct": 100,
            }
        ]
        events = [
            {
                "name": "EV-1",
                "posting_date": "2026-01-10",
                "allocation_operation_id": "op-1",
                "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Collection",
                "company_currency_allocation_delta": 500,
                "is_reversal": 0,
            }
        ]
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            return_value=entries,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry",
            return_value=events,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_net_grand",
            return_value=(1000, 1000),
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount",
            return_value=1000,
        ):
            total = _plan_cumulative_metric(plan, "Test Co", "2026-01-15")
        self.assertAlmostEqual(total, 500.0, places=2)

    def test_net_sales_rule_basis_with_collected_net_sales_target_uses_collection_events(self):
        plan = self._plan("Collected Net Sales")
        entries = [
            {
                "name": "CE-1",
                "event_type": "Invoice Earned",
                "commission_basis": "Net Total",
                "company_basis_amount": 1000,
                "source_name": "SINV-1",
                "source_row": "ROW-1",
                "sales_invoice": "SINV-1",
                "source_doctype": "Sales Invoice",
                "target_net_sales_company_amount": 1000,
                "beneficiary_allocation_pct": 100,
            }
        ]
        events = [
            {
                "name": "EV-1",
                "posting_date": "2026-01-10",
                "allocation_operation_id": "op-1",
                "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Collection",
                "company_currency_allocation_delta": 1000,
                "is_reversal": 0,
            }
        ]
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            return_value=entries,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry",
            return_value=events,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_net_grand",
            return_value=(1000, 1000),
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount",
            return_value=1000,
        ):
            total = _plan_cumulative_metric(plan, "Test Co", "2026-01-15")
        self.assertAlmostEqual(total, 1000.0, places=2)

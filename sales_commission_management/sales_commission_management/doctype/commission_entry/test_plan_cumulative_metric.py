from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _plan_cumulative_metric,
    _target_metric_current_delta,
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

    def test_cancellation_reversal_same_period_is_not_deduped(self):
        """P1: original and reversal must both count as signed movements."""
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
                "plan": "PLAN-1",
                "pool_code": "INTERNAL_SALES",
                "target_net_sales_company_amount": 1000,
                "target_gross_profit_company_amount": 400,
                "commission_qty": 1,
                "source_qty": 1,
            },
            {
                "name": "CE-2",
                "event_type": "Cancellation Reversal",
                "commission_basis": "Gross Profit",
                "company_basis_amount": -400,
                "source_name": "SINV-1",
                "source_row": "ROW-1",
                "sales_invoice": "SINV-1",
                "plan": "PLAN-1",
                "pool_code": "INTERNAL_SALES",
                "target_net_sales_company_amount": -1000,
                "target_gross_profit_company_amount": -400,
                "commission_qty": -1,
                "source_qty": -1,
            },
        ]
        for ordering in (entries, list(reversed(entries))):
            with patch(
                "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
                return_value=ordering,
            ):
                total = _plan_cumulative_metric(plan, "Test Co", "2026-01-15")
            self.assertAlmostEqual(total, 0.0, places=2)

    def test_collected_net_sales_counts_collection_event_date_not_invoice_date(self):
        """P1: Collected Net Sales should include invoices outside period if collected in period."""
        plan = self._plan("Collected Net Sales")
        entries = [
            {
                "name": "CE-1",
                "event_type": "Invoice Earned",
                "commission_basis": "Net Total",
                "company_basis_amount": 1000,
                "source_name": "SINV-OLD",
                "source_row": "ROW-1",
                "sales_invoice": "SINV-OLD",
                "source_doctype": "Sales Invoice",
                "posting_date": "2025-11-28",
                "target_net_sales_company_amount": 1000,
                "beneficiary_allocation_pct": 100,
            }
        ]
        events = [
            {
                "name": "EV-1",
                "posting_date": "2026-01-10",
                "allocation_operation_id": "op-1",
                "collection_source_key": "PE-1|R1|Sales Invoice|SINV-OLD|Collection",
                "company_currency_allocation_delta": 1000,
                "is_reversal": 0,
            }
        ]

        def fake_get_all(doctype, *args, **kwargs):
            if doctype == "Commission Entry":
                filters = kwargs.get("filters", {})
                self.assertNotIn("posting_date", filters)
                return entries
            return []

        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_all",
            side_effect=fake_get_all,
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.exists",
            return_value=False,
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

    def test_target_metric_current_delta_independent_of_commission_basis(self):
        """P1: current item delta must follow plan target metric, not rule basis."""
        doc = SimpleNamespace(
            company="Test Co",
            name="SINV-1",
            base_grand_total=1000,
            base_net_total=1000,
            net_total=1000,
        )
        item = SimpleNamespace(item_code="ITEM-1", name="ROW-1", base_net_amount=1000, net_amount=1000, qty=1)

        net_sales_plan = self._plan("Net Sales")
        gp_plan = self._plan("Gross Profit")

        delta_ns = _target_metric_current_delta(net_sales_plan, item, doc, 1)
        self.assertAlmostEqual(delta_ns, 1000.0, places=2)

        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry._resolve_cost_for_item",
            return_value={
                "resolution_status": "Resolved",
                "amount_company": 600.0,
                "currency": "USD",
                "source": "test",
                "reason_code": None,
                "posting_date": "2026-01-01",
                "inputs": {},
            },
        ):
            delta_gp = _target_metric_current_delta(gp_plan, item, doc, 1)
        self.assertAlmostEqual(delta_gp, 400.0, places=2)

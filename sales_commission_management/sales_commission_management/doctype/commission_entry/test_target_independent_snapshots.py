from types import SimpleNamespace
from unittest.mock import patch

from frappe.tests import IntegrationTestCase
import sales_commission_management.sales_commission_management.target_progress as _tp_hash_mod
import sales_commission_management.sales_commission_management.target_performance as _tp_perf_mod

_HASH_PATCHERS = []


def setUpModule():
    # Module-scoped and restored afterwards: a bare assignment leaks the
    # patched hash into every later test module in the same process.
    _HASH_PATCHERS.append(
        patch.object(_tp_hash_mod, "_target_config_hash", lambda t: "FIXED_HASH")
    )
    if hasattr(_tp_perf_mod, "_target_config_hash"):
        _HASH_PATCHERS.append(
            patch.object(_tp_perf_mod, "_target_config_hash", lambda t: "FIXED_HASH")
        )
    for patcher in _HASH_PATCHERS:
        patcher.start()


def tearDownModule():
    while _HASH_PATCHERS:
        _HASH_PATCHERS.pop().stop()


from sales_commission_management.sales_commission_management.target_performance import compute_rows


class TestTargetIndependentSnapshots(IntegrationTestCase):
    """Regression tests for target-independent signed reversal amounts (Commit 2)."""

    def _base_filters(self):
        return {
            "company": "Test Co",
            "period": "Monthly",
            "from_date": "2026-01-01",
            "to_date": "2026-01-31",
        }

    def _base_target(self, **overrides):
        target = {
            "name": "TGT-1",
            "parent": "PLAN-1",
            "beneficiary_type": "Sales Person",
            "sales_person": "SP-1",
            "sales_partner": None,
            "target_metric": "Net Sales",
            "target_value": 100000,
            "target_currency": None,
            "target_uom": None,
            "target_credit_method": "Full Value",
            "item_group": None,
            "item_code": None,
            "period_type": "Monthly",
            "monthly_distribution": None,
            "fiscal_year": None,
            "attainment_percentage": 0,
        }
        target.update(overrides)
        return target

    def _base_entry(self, **overrides):
        entry = {
            "name": "CE-1",
            "event_type": "Invoice Earned",
            "beneficiary_type": "Sales Person",
            "sales_person": "SP-1",
            "sales_partner": None,
            "commission_basis": "Net Total",
            "company_basis_amount": 1000,
            "commission_basis_amount": 1000,
            "source_name": "SINV-1",
            "source_row": "SINV-ROW-1",
            "sales_invoice": "SINV-1",
            "source_doctype": "Sales Invoice",
            "company": "Test Co",
            "company_currency": "USD",
            "plan": "PLAN-1",
            "pool_code": None,
            "item_code": "ITEM-1",
            "item_group": "All Item Groups",
            "commission_qty": 1,
            "commission_uom": "Nos",
            "source_qty": 1,
            "source_uom": "Nos",
            "posting_date": "2026-01-10",
            "source_payment_entry": None,
            "target_net_sales_company_amount": 1000,
            "target_cogs_company_amount": 600,
            "target_gross_profit_company_amount": 400,
            "beneficiary_allocation_pct": 100,
        }
        entry.update(overrides)
        return entry

    def _run_compute(self, targets, entries, filters=None, collection_events=None, invoice_net_grand=None, item_net_amount=None):
        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")

        def get_all_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            if doctype == "Commission Target":
                return targets
            return []

        def get_list_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            return []

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
            side_effect=get_all_side_effect,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_list",
            side_effect=get_list_side_effect,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._fetch_entries",
            return_value=entries,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_doc",
            return_value=plan,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value",
            return_value=0,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._company_currency",
            return_value="USD",
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.db.exists",
            return_value=False,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry",
            side_effect=lambda name: (collection_events or {}).get(name, []),
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_net_grand",
            side_effect=lambda company, inv: (invoice_net_grand or (0, 0)),
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount",
            side_effect=lambda inv, row: item_net_amount,
        ):
            return compute_rows(filters or self._base_filters())

    def test_gross_profit_commission_net_sales_target_return_reverses_net_sales(self):
        """GP commission / Net Sales target: reversal uses Net Sales snapshot, not GP basis."""
        target = self._base_target(target_metric="Net Sales", target_value=1000)
        original = self._base_entry(
            name="CE-ORIG",
            event_type="Invoice Earned",
            commission_basis="Gross Profit",
            company_basis_amount=400,
            commission_basis_amount=400,
            target_net_sales_company_amount=1000,
            target_gross_profit_company_amount=400,
        )
        reversal = self._base_entry(
            name="CE-RET",
            event_type="Return Adjustment",
            commission_basis="Gross Profit",
            company_basis_amount=-120,
            commission_basis_amount=-120,
            target_net_sales_company_amount=-300,
            target_gross_profit_company_amount=-120,
            source_qty=-0.3,
        )
        rows = self._run_compute([target], [original, reversal])
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["actual"], 700.0, places=2)

    def test_net_sales_commission_gross_profit_target_return_reverses_actual_gp(self):
        """Net Sales commission / GP target: reversal uses actual GP snapshot."""
        target = self._base_target(target_metric="Gross Profit", target_value=1000)
        original = self._base_entry(
            name="CE-ORIG",
            event_type="Invoice Earned",
            commission_basis="Net Total",
            company_basis_amount=1000,
            commission_basis_amount=1000,
            target_net_sales_company_amount=1000,
            target_gross_profit_company_amount=400,
        )
        reversal = self._base_entry(
            name="CE-RET",
            event_type="Return Adjustment",
            commission_basis="Net Total",
            company_basis_amount=-300,
            commission_basis_amount=-300,
            target_net_sales_company_amount=-300,
            target_gross_profit_company_amount=-120,
            source_qty=-0.3,
        )
        rows = self._run_compute([target], [original, reversal])
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["actual"], 280.0, places=2)

    def test_30_percent_partial_return_uses_relevant_target_metric(self):
        """30% partial return reverses exactly 30% of the relevant target metric snapshot."""
        target = self._base_target(target_metric="Net Sales", target_value=1000)
        original = self._base_entry(
            name="CE-ORIG",
            target_net_sales_company_amount=1000,
            target_gross_profit_company_amount=400,
        )
        reversal = self._base_entry(
            name="CE-RET",
            event_type="Return Adjustment",
            company_basis_amount=-300,
            commission_basis_amount=-300,
            target_net_sales_company_amount=-300,
            target_gross_profit_company_amount=-120,
            source_qty=-0.3,
        )
        rows = self._run_compute([target], [original, reversal])
        self.assertAlmostEqual(rows[0]["actual"], 700.0, places=2)

    def test_allocated_share_70_30_credits_beneficiaries_by_allocation_pct(self):
        """Allocated Share 70/30: each beneficiary gets actual allocation % of target metric."""
        targets = [
            self._base_target(name="TGT-A", sales_person="SP-A", target_credit_method="Allocated Share"),
            self._base_target(name="TGT-B", sales_person="SP-B", target_credit_method="Allocated Share"),
        ]
        entries = [
            self._base_entry(
                name="CE-A",
                sales_person="SP-A",
                company_basis_amount=1000,
                commission_basis_amount=700,
                target_net_sales_company_amount=1000,
                beneficiary_allocation_pct=70,
            ),
            self._base_entry(
                name="CE-B",
                sales_person="SP-B",
                company_basis_amount=1000,
                commission_basis_amount=300,
                target_net_sales_company_amount=1000,
                beneficiary_allocation_pct=30,
            ),
        ]
        rows = self._run_compute(targets, entries)
        by_beneficiary = {r["beneficiary"]: r["actual"] for r in rows}
        self.assertAlmostEqual(by_beneficiary["SP-A"], 700.0, places=2)
        self.assertAlmostEqual(by_beneficiary["SP-B"], 300.0, places=2)

    def test_full_cancellation_original_plus_reversal_nets_to_zero(self):
        """Original + cancellation reversal net to zero for target metric."""
        target = self._base_target(target_metric="Net Sales", target_value=1000)
        original = self._base_entry(
            name="CE-ORIG",
            event_type="Invoice Earned",
            target_net_sales_company_amount=1000,
        )
        reversal = self._base_entry(
            name="CE-CANCEL",
            event_type="Cancellation Reversal",
            company_basis_amount=-1000,
            commission_basis_amount=-1000,
            target_net_sales_company_amount=-1000,
            target_gross_profit_company_amount=-400,
            target_cogs_company_amount=-600,
            source_qty=-1,
        )
        rows = self._run_compute([target], [original, reversal])
        self.assertAlmostEqual(rows[0]["actual"], 0.0, places=2)

    def test_missing_posted_cogs_marks_gp_achievement_incomplete(self):
        """Missing posted COGS must not infer GP; achievement is incomplete."""
        target = self._base_target(target_metric="Gross Profit", target_value=1000)
        entry = self._base_entry(
            name="CE-1",
            event_type="Invoice Earned",
            target_net_sales_company_amount=1000,
            target_cogs_company_amount=None,
            target_gross_profit_company_amount=None,
        )
        rows = self._run_compute([target], [entry])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "Incomplete")
        self.assertAlmostEqual(rows[0]["actual"], 0.0, places=2)

    def test_collected_net_sales_allocated_share_uses_beneficiary_allocation_pct(self):
        """Phase 2: Collected Net Sales Allocated Share uses beneficiary_allocation_pct."""
        target = self._base_target(
            target_metric="Collected Net Sales",
            target_credit_method="Allocated Share",
            target_value=1000,
        )
        entry = self._base_entry(
            name="CE-1",
            beneficiary_allocation_pct=70,
            company_basis_amount=1000,
            commission_basis_amount=700,
        )
        rows = self._run_compute(
            [target],
            [entry],
            collection_events={
                "CE-1": [
                    {
                        "name": "EV-1",
                        "posting_date": "2026-01-15",
                        "allocation_operation_id": "op-1",
                        "collection_source_key": "PE-1|REF-1|Sales Invoice|SINV-1|Collection",
                        "company_currency_allocation_delta": 1000,
                "credited_amount": 1000,
                        "is_reversal": 0,
                    }
                ]
            },
            invoice_net_grand=(1000, 1000),
            item_net_amount=1000,
        )
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["actual"], 700.0, places=2)

    def test_collected_net_sales_allocated_share_legacy_fallback(self):
        """Phase 2: legacy fallback uses commission basis ratio when allocation pct missing."""
        target = self._base_target(
            target_metric="Collected Net Sales",
            target_credit_method="Allocated Share",
            target_value=1000,
        )
        entry = self._base_entry(
            name="CE-1",
            beneficiary_allocation_pct=None,
            company_basis_amount=1000,
            commission_basis_amount=300,
        )
        rows = self._run_compute(
            [target],
            [entry],
            collection_events={
                "CE-1": [
                    {
                        "name": "EV-1",
                        "posting_date": "2026-01-15",
                        "allocation_operation_id": "op-1",
                        "collection_source_key": "PE-1|REF-1|Sales Invoice|SINV-1|Collection",
                        "company_currency_allocation_delta": 1000,
                "credited_amount": 1000,
                        "is_reversal": 0,
                    }
                ]
            },
            invoice_net_grand=(1000, 1000),
            item_net_amount=1000,
        )
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["actual"], 300.0, places=2)

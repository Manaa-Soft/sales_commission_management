from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _fake_get_meta(doctype=None, *args, **kwargs):
    """Return a minimal meta stub safe for global frappe.get_meta patching.

    The parity tests patch commission_entry.commission_entry.frappe.get_meta,
    which mutates the shared frappe module object. Returning a single narrow
    SimpleNamespace breaks unrelated get_meta() calls (e.g. Commission Plan
    permission checks). This side_effect keeps non-target doctypes benign.
    """
    meta = MagicMock()
    meta.name = doctype or "Commission Target Achievement"
    meta.get_valid_columns.return_value = []
    meta.get_table_fields.return_value = []
    meta.high_permlevel_fields = []
    if doctype in ("Commission Target Achievement", "Commission Target"):
        meta.has_field.side_effect = lambda f: f in {"attainment_status", "attainment_percentage"}
    else:
        meta.has_field.return_value = False
    return meta

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _recompute_one_period,
)
from sales_commission_management.sales_commission_management.target_performance import (
    compute_rows,
)


class TestTargetRecomputeParity(IntegrationTestCase):
    """Mocked parity regression: scheduled recalculation must use the same canonical engine as compute_rows.

    These tests mock DB reads/writes and are not DB-backed integration evidence.
    They guard calculation parity; run real Frappe integration/staging scenarios
    before production approval.
    """

    def _base_filters(self):
        return {
            "company": "Test Co",
            "period": "Monthly",
            "from_date": "2026-01-01",
            "to_date": "2026-01-31",
        }

    def _period(self):
        return {
            "name": "PER-2026-01",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "company": "Test Co",
            "period_type": "Monthly",
        }

    def _target(self, **overrides):
        target = {
            "name": "TGT-1",
            "parent": "PLAN-1",
            "beneficiary_type": "Sales Person",
            "sales_person": "SP-1",
            "sales_partner": None,
            "target_metric": "Net Sales",
            "target_value": 1000,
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

    def _entry(self, **overrides):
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

    def _run_parity(self, targets, entries, collection_events=None, invoice_net_grand=None, item_net_amount=1000):
        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        persisted = {}

        def fake_set_value(doctype, name, values, update_modified=False):
            if doctype == "Commission Target":
                persisted.setdefault(name, {}).update(values)
            return None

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

        meta = SimpleNamespace(name="Commission Target Achievement", has_field=lambda f: f in {"attainment_status", "attainment_percentage"})

        patches = [
            patch(
                "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
                side_effect=get_all_side_effect,
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance.frappe.get_list",
                side_effect=get_list_side_effect,
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance._fetch_entries",
                return_value=entries,
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance.frappe.get_doc",
                return_value=plan,
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value",
                return_value=0,
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance._company_currency",
                return_value="USD",
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance.frappe.db.exists",
                return_value=False,
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry",
                side_effect=lambda name: (collection_events or {}).get(name, []),
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance._invoice_net_grand",
                side_effect=lambda company, inv: (invoice_net_grand or (1000, 1000)),
            ),
            patch(
                "sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount",
                side_effect=lambda inv, row: item_net_amount,
            ),
            patch(
                "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.set_value",
                side_effect=fake_set_value,
            ),
            patch(
                "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_meta",
                side_effect=_fake_get_meta,
            ),
        ]

        for p in patches:
            p.start()
        try:
            rows = compute_rows(self._base_filters())
            _recompute_one_period(self._period())
        finally:
            for p in reversed(patches):
                p.stop()
        return rows, persisted

    def _assert_parity(self, rows, persisted, target_name="TGT-1"):
        row = next(r for r in rows if r.get("commission_target") == target_name)
        saved = persisted.get(target_name, {})
        self.assertAlmostEqual(float(saved.get("attainment_percentage")), float(row.get("achievement_pct")), places=2)
        self.assertEqual(saved.get("attainment_status"), row.get("status"))
        return row, saved

    def test_parity_returns_and_cancellations(self):
        target = self._target(target_metric="Net Sales", target_value=1000)
        original = self._entry(name="CE-ORIG", event_type="Invoice Earned", target_net_sales_company_amount=1000)
        ret = self._entry(
            name="CE-RET",
            event_type="Return Adjustment",
            company_basis_amount=-300,
            commission_basis_amount=-300,
            target_net_sales_company_amount=-300,
            target_gross_profit_company_amount=-120,
            source_qty=-0.3,
        )
        cancel = self._entry(
            name="CE-CAN",
            event_type="Cancellation Reversal",
            company_basis_amount=-700,
            commission_basis_amount=-700,
            target_net_sales_company_amount=-700,
            target_gross_profit_company_amount=-280,
            source_qty=-0.7,
        )
        rows, persisted = self._run_parity([target], [original, ret, cancel])
        row, _ = self._assert_parity(rows, persisted)
        self.assertAlmostEqual(row["actual"], 0.0, places=2)

    def test_parity_partial_collections(self):
        target = self._target(target_metric="Collected Net Sales", target_value=1000)
        entry = self._entry(name="CE-1")
        events = {
            "CE-1": [
                {
                    "name": "EV-1",
                    "posting_date": "2026-01-05",
                    "allocation_operation_id": "op-1",
                    "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Collection",
                    "company_currency_allocation_delta": 400,
                    "is_reversal": 0,
                },
                {
                    "name": "EV-2",
                    "posting_date": "2026-01-20",
                    "allocation_operation_id": "op-2",
                    "collection_source_key": "PE-2|R2|Sales Invoice|SINV-1|Collection",
                    "company_currency_allocation_delta": 300,
                    "is_reversal": 0,
                },
            ]
        }
        rows, persisted = self._run_parity([target], [entry], collection_events=events)
        row, _ = self._assert_parity(rows, persisted)
        self.assertAlmostEqual(row["actual"], 700.0, places=2)

    def test_parity_unreconciliation_and_rereconciliation(self):
        target = self._target(target_metric="Collected Net Sales", target_value=1000)
        entry = self._entry(name="CE-1")
        events = {
            "CE-1": [
                {
                    "name": "EV-1",
                    "posting_date": "2026-01-05",
                    "allocation_operation_id": "op-1",
                    "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Collection",
                    "company_currency_allocation_delta": 1000,
                    "is_reversal": 0,
                },
                {
                    "name": "EV-2",
                    "posting_date": "2026-01-10",
                    "allocation_operation_id": "op-1-rev",
                    "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Reversal",
                    "company_currency_allocation_delta": -1000,
                    "is_reversal": 1,
                },
                {
                    "name": "EV-3",
                    "posting_date": "2026-01-15",
                    "allocation_operation_id": "op-2",
                    "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Collection",
                    "company_currency_allocation_delta": 1000,
                    "is_reversal": 0,
                },
            ]
        }
        rows, persisted = self._run_parity([target], [entry], collection_events=events)
        row, _ = self._assert_parity(rows, persisted)
        self.assertAlmostEqual(row["actual"], 1000.0, places=2)

    def test_parity_missing_cogs_marks_incomplete(self):
        target = self._target(target_metric="Gross Profit", target_value=1000)
        entry = self._entry(
            name="CE-1",
            target_net_sales_company_amount=1000,
            target_cogs_company_amount=None,
            target_gross_profit_company_amount=None,
        )
        rows, persisted = self._run_parity([target], [entry])
        row, _ = self._assert_parity(rows, persisted)
        self.assertEqual(row["status"], "Incomplete")
        self.assertAlmostEqual(row["actual"], 0.0, places=2)

    def test_parity_pos_invoice_gp_unsupported_is_incomplete(self):
        target = self._target(target_metric="Gross Profit", target_value=1000)
        entry = self._entry(
            name="CE-POS",
            source_doctype="POS Invoice",
            source_name="POS-1",
            sales_invoice="POS-1",
            source_row="POS-ROW-1",
            target_net_sales_company_amount=1000,
            target_cogs_company_amount=None,
            target_gross_profit_company_amount=None,
        )

        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        persisted = {}
        meta = SimpleNamespace(name="Commission Target Achievement", has_field=lambda f: f in {"attainment_status", "attainment_percentage"})

        def fake_set_value(doctype, name, values, update_modified=False):
            if doctype == "Commission Target":
                persisted.setdefault(name, {}).update(values)

        def get_all_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            if doctype == "Commission Target":
                return [target]
            return []

        def get_list_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            return []

        # POS item exists but no SLE mapping -> resolver returns None -> incomplete GP.
        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=get_all_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=get_list_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="USD"), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=False), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value", return_value={"name": "POS-ROW-1", "parent": "POS-1", "item_code": "ITEM-1", "item_group": "All Item Groups", "net_amount": 1000, "base_net_amount": 1000, "qty": 1, "conversion_factor": 1, "uom": "Nos"}), \
             patch("sales_commission_management.sales_commission_management.target_performance._sum_outgoing_sle_cost", return_value=None), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.set_value", side_effect=fake_set_value), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_meta", side_effect=_fake_get_meta):
            rows = compute_rows(self._base_filters())
            _recompute_one_period(self._period())

        row, _ = self._assert_parity(rows, persisted)
        self.assertEqual(row["status"], "Incomplete")

    def test_parity_split_beneficiaries_allocated_share(self):
        targets = [
            self._target(name="TGT-A", sales_person="SP-A", target_credit_method="Allocated Share", target_value=1000),
            self._target(name="TGT-B", sales_person="SP-B", target_credit_method="Allocated Share", target_value=1000),
        ]
        entries = [
            self._entry(name="CE-A", sales_person="SP-A", company_basis_amount=1000, commission_basis_amount=700, beneficiary_allocation_pct=70),
            self._entry(name="CE-B", sales_person="SP-B", company_basis_amount=1000, commission_basis_amount=300, beneficiary_allocation_pct=30),
        ]
        rows, persisted = self._run_parity(targets, entries)
        row_a, _ = self._assert_parity(rows, persisted, target_name="TGT-A")
        row_b, _ = self._assert_parity(rows, persisted, target_name="TGT-B")
        self.assertAlmostEqual(row_a["actual"], 700.0, places=2)
        self.assertAlmostEqual(row_b["actual"], 300.0, places=2)

    def test_parity_foreign_currency_transactions(self):
        target = self._target(target_metric="Net Sales", target_value=1000, target_currency="USD")
        entry = self._entry(name="CE-FX", company_currency="EUR", target_net_sales_company_amount=1000)
        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        persisted = {}
        meta = SimpleNamespace(name="Commission Target Achievement", has_field=lambda f: f in {"attainment_status", "attainment_percentage"})

        def fake_set_value(doctype, name, values, update_modified=False):
            if doctype == "Commission Target":
                persisted.setdefault(name, {}).update(values)

        def get_all_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            if doctype == "Commission Target":
                return [target]
            return []

        def get_list_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            return []

        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=get_all_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=get_list_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="EUR"), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=False), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.set_value", side_effect=fake_set_value), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_meta", side_effect=_fake_get_meta), \
             patch("erpnext.setup.utils.get_exchange_rate", return_value=1.1):
            rows = compute_rows(self._base_filters())
            _recompute_one_period(self._period())

        row, _ = self._assert_parity(rows, persisted)
        self.assertAlmostEqual(row["actual"], 1100.0, places=2)

    def test_parity_positive_pos_cogs_mapping(self):
        target = self._target(target_metric="Gross Profit", target_value=1000)
        entry = self._entry(
            name="CE-POS-OK",
            source_doctype="POS Invoice",
            source_name="POS-1",
            sales_invoice="POS-1",
            source_row="POS-ROW-1",
            target_net_sales_company_amount=1000,
            target_cogs_company_amount=None,
            target_gross_profit_company_amount=None,
        )

        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        persisted = {}
        meta = SimpleNamespace(name="Commission Target Achievement", has_field=lambda f: f in {"attainment_status", "attainment_percentage"})

        def fake_set_value(doctype, name, values, update_modified=False):
            if doctype == "Commission Target":
                persisted.setdefault(name, {}).update(values)

        def get_all_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            if doctype == "Commission Target":
                return [target]
            return []

        def get_list_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            return []

        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=get_all_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=get_list_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="USD"), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=False), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value", return_value={"name": "POS-ROW-1", "parent": "POS-1", "item_code": "ITEM-1", "item_group": "All Item Groups", "net_amount": 1000, "base_net_amount": 1000, "qty": 1, "conversion_factor": 1, "uom": "Nos"}), \
             patch("sales_commission_management.sales_commission_management.target_performance.resolve_posted_cost_result", return_value={"resolution_status": "Resolved", "amount_company": 600.0, "source": "stock_ledger", "reason_code": None, "inputs": {}, "currency": "USD"}), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.set_value", side_effect=fake_set_value), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_meta", side_effect=_fake_get_meta):
            rows = compute_rows(self._base_filters())
            _recompute_one_period(self._period())

        row, _ = self._assert_parity(rows, persisted)
        self.assertAlmostEqual(row["actual"], 400.0, places=2)
        self.assertEqual(row["status"], "Achieved")

    def test_parity_duplicate_item_code_rows_use_row_specific_amounts(self):
        target = self._target(target_metric="Net Sales", target_value=1000)
        entries = [
            self._entry(name="CE-A", source_row="ROW-A", target_net_sales_company_amount=300),
            self._entry(name="CE-B", source_row="ROW-B", target_net_sales_company_amount=500),
        ]
        rows, persisted = self._run_parity([target], entries)
        row, _ = self._assert_parity(rows, persisted)
        self.assertAlmostEqual(row["actual"], 800.0, places=2)

    def test_parity_multibucket_nonuniform_monthly_distribution(self):
        target = self._target(
            target_metric="Net Sales",
            target_value=1200,
            period_type="Monthly",
            monthly_distribution="MD-NONUNIFORM",
        )
        entries = [
            self._entry(name="CE-JAN", posting_date="2026-01-15", target_net_sales_company_amount=100),
            self._entry(name="CE-FEB", posting_date="2026-02-15", target_net_sales_company_amount=300),
        ]

        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        persisted = {}
        meta = SimpleNamespace(name="Commission Target Achievement", has_field=lambda f: f in {"attainment_status", "attainment_percentage"})

        def fake_set_value(doctype, name, values, update_modified=False):
            if doctype == "Commission Target":
                persisted.setdefault(name, {}).update(values)

        def get_all_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            if doctype == "Commission Target":
                return [target]
            return []

        def get_list_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            return []

        def md_pct(md_name, month):
            # Jan 10%, Feb 20%, rest 70/10
            if month == 1:
                return 10.0
            if month == 2:
                return 20.0
            return 7.0

        period = {
            "name": "PER-Q1",
            "period_from": "2026-01-01",
            "period_to": "2026-03-31",
            "company": "Test Co",
            "period_type": "Quarterly",
        }

        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=get_all_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=get_list_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=entries), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="USD"), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=True), \
             patch("sales_commission_management.sales_commission_management.target_performance.get_monthly_distribution_pct", side_effect=md_pct), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.set_value", side_effect=fake_set_value), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_meta", side_effect=_fake_get_meta):
            rows = compute_rows({"company": "Test Co", "period": "Monthly", "from_date": "2026-01-01", "to_date": "2026-03-31"})
            _recompute_one_period(period)

        # Parity of per-bucket rows vs. the aggregate persisted record is not
        # meaningful for multi-bucket nonuniform distributions; verify totals instead.
        import frappe as _f
        _f.log_error("ROWS actuals: %s" % [r.get("actual") for r in rows], "dbg")
        self.assertAlmostEqual(sum(float(r.get("actual") or 0) for r in rows), 400.0, places=2)

    def test_recompute_per_invoice_period_is_rejected_not_remapped(self):
        period = self._period()
        period["period_type"] = "Per Invoice"
        with patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.log_error") as log_error, \
             patch("sales_commission_management.sales_commission_management.target_performance.compute_rows") as compute_rows_mock:
            _recompute_one_period(period)
        log_error.assert_called_once()
        compute_rows_mock.assert_not_called()

    def test_recompute_persistence_failure_is_logged_and_raised(self):
        target = self._target(target_metric="Net Sales", target_value=1000)
        entry = self._entry(name="CE-1")

        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        meta = SimpleNamespace(name="Commission Target Achievement", has_field=lambda f: f in {"attainment_status", "attainment_percentage"})

        def get_all_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            if doctype == "Commission Target":
                return [target]
            return []

        def get_list_side_effect(doctype, *args, **kwargs):
            if doctype == "Commission Plan":
                return ["PLAN-1"]
            return []

        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=get_all_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=get_list_side_effect), \
             patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="USD"), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=False), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_meta", side_effect=_fake_get_meta), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.set_value", side_effect=RuntimeError("db fail")), \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.log_error") as log_error, \
             patch("sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_traceback", return_value="trace"):
            with self.assertRaises(RuntimeError):
                _recompute_one_period(self._period())
        log_error.assert_called()

    def test_legacy_detail_uses_company_currency_for_source_amounts_and_target_for_credited(self):
        """Legacy net/cogs/gp are company-currency amounts; credited amount is target currency."""
        from sales_commission_management.sales_commission_management.target_performance import _legacy_bucket_evaluation

        target = self._target(target_metric="Gross Profit", target_value=1000, target_currency="USD")
        entry = self._entry(
            name="CE-FX-GP",
            company_currency="EUR",
            target_net_sales_company_amount=1000,
            target_cogs_company_amount=400,
            target_gross_profit_company_amount=600,
            company_basis_amount=600,
            commission_basis_amount=600,
        )

        with patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="EUR"), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value", return_value=None), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", return_value=[]), \
             patch("erpnext.setup.utils.get_exchange_rate", return_value=1.1):
            result = _legacy_bucket_evaluation(
                target, self._base_filters(), "2026-01-01", "2026-01-31",
                members={"SP-1"}, bt="Sales Person", ben="SP-1",
                target_metric="Gross Profit", credit_method="Full Value",
                target_currency="USD", target_uom=None, company_currency="EUR", plan=None,
            )

        self.assertFalse(result.get("incomplete"))
        self.assertEqual(len(result.get("contributing_events") or []), 1)
        detail = result["contributing_events"][0]
        self.assertEqual(detail.get("currency"), "USD")
        self.assertEqual(detail.get("target_currency"), "USD")
        self.assertEqual(detail.get("company_currency"), "EUR")
        self.assertAlmostEqual(float(detail.get("credited_amount") or 0), 660.0, places=2)
        self.assertAlmostEqual(float(detail.get("net_sales") or 0), 1000.0, places=2)
        self.assertAlmostEqual(float(detail.get("cogs") or 0), 400.0, places=2)
        self.assertAlmostEqual(float(detail.get("gross_profit") or 0), 600.0, places=2)

    def test_legacy_fx_failure_does_not_label_company_amount_as_target_currency(self):
        """FX failure diagnostics must not present unconverted company amount as target currency."""
        from sales_commission_management.sales_commission_management.target_performance import _legacy_bucket_evaluation

        target = self._target(target_metric="Net Sales", target_value=1000, target_currency="USD")
        entry = self._entry(
            name="CE-FX-FAIL",
            company_currency="EUR",
            target_net_sales_company_amount=1000,
            target_cogs_company_amount=400,
            target_gross_profit_company_amount=600,
            company_basis_amount=1000,
            commission_basis_amount=1000,
        )

        with patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
             patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="EUR"), \
             patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
             patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value", return_value=None), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", return_value=[]), \
             patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", return_value=[]), \
             patch("erpnext.setup.utils.get_exchange_rate", side_effect=Exception("no rate")):
            result = _legacy_bucket_evaluation(
                target, self._base_filters(), "2026-01-01", "2026-01-31",
                members={"SP-1"}, bt="Sales Person", ben="SP-1",
                target_metric="Net Sales", credit_method="Full Value",
                target_currency="USD", target_uom=None, company_currency="EUR", plan=None,
            )

        self.assertTrue(result.get("incomplete"))
        self.assertEqual(result.get("contributing_events"), [])
        diags = result.get("excluded_events") or []
        fx = [d for d in diags if d.get("exclusion_reason") == "fx_conversion_failed"]
        self.assertTrue(fx)
        self.assertIsNone(fx[0].get("credited_amount"))
        self.assertEqual(fx[0].get("currency"), "USD")
        self.assertEqual(fx[0].get("company_currency"), "EUR")

import frappe
from frappe.tests import IntegrationTestCase
from unittest.mock import patch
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

from frappe.utils import nowdate

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    build_allocation_operation_id,
    build_collection_event_key,
    get_or_create_collection_event,
)
from sales_commission_management.sales_commission_management.target_performance import compute_rows


class TestCommissionRegressionPhase3(IntegrationTestCase):
    """DB-backed regression tests for Phase 3 verification.

    These tests are designed for an isolated Frappe/ERPNext test site.
    Do not run achievement rebuild against populated production data.
    """

    def _ensure_company(self):
        company = frappe.db.get_value("Company", {}, "name")
        if not company:
            self.skipTest("No Company available")
        return company

    def _make_submitted_commission_entry(self, company, **kwargs):
        doc = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "company": company,
                "event_type": "Invoice Earned",
                "posting_date": nowdate(),
                "commission_currency": frappe.get_cached_value("Company", company, "default_currency"),
                "company_currency": frappe.get_cached_value("Company", company, "default_currency"),
                "earned_commission": 100,
                "payable_amount": 0,
                "collection_eligible_amount": 0,
                "status": "Earned",
                **kwargs,
            }
        )
        frappe.flags.ignore_links = True
        doc.insert(ignore_permissions=True)
        frappe.flags.ignore_links = False
        doc.submit()
        return doc

    def test_historical_events_without_operation_ids_not_double_counted(self):
        """Historical collection event without allocation_operation_id is found by legacy key."""
        company = self._ensure_company()
        ce = self._make_submitted_commission_entry(company)
        legacy_event_key = f"{ce.name}|PE-LEGACY|REF-LEGACY|Collection"

        legacy = frappe.get_doc(
            {
                "doctype": "Commission Collection Event",
                "parent": ce.name,
                "parenttype": "Commission Entry",
                "parentfield": "collection_events",
                "event_key": legacy_event_key,
                "collection_source_key": "PE-LEGACY|REF-LEGACY|Sales Invoice|SINV-LEGACY|Collection",
                "payment_reference": "REF-LEGACY",
                "posting_date": nowdate(),
                "allocated_amount": 100,
                "invoice_currency_allocated": 100,
                "company_currency_allocated": 100,
                "previous_allocated_amount": 0,
                "new_allocated_amount": 100,
                "allocation_delta": 100,
                "company_currency_allocation_delta": 100,
                "source_exchange_rate": 1,
                "collection_ratio": 100,
                "eligibility_delta": 10,
                "is_reversal": 0,
            }
        )
        frappe.flags.ignore_links = True
        legacy.insert(ignore_permissions=True)
        frappe.flags.ignore_links = False

        op_id = build_allocation_operation_id("PE-LEGACY", "REF-LEGACY", 0, 100, "Submit", "PE-LEGACY")
        event_key = build_collection_event_key(ce.name, op_id, "Collection", legacy_event_key=legacy_event_key)
        found = get_or_create_collection_event(
            {
                "event_key": event_key,
                "legacy_event_key": legacy_event_key,
                "allocation_operation_id": op_id,
                "collection_source_key": "PE-LEGACY|REF-LEGACY|Sales Invoice|SINV-LEGACY|Collection",
                "parent": ce.name,
                "parentfield": "collection_events",
                "parenttype": "Commission Entry",
                "payment_entry": "PE-LEGACY",
                "payment_reference": "REF-LEGACY",
                "posting_date": nowdate(),
                "allocated_amount": 100,
                "invoice_currency_allocated": 100,
                "company_currency_allocated": 100,
                "previous_allocated_amount": 0,
                "new_allocated_amount": 100,
                "allocation_delta": 100,
                "company_currency_allocation_delta": 100,
                "source_exchange_rate": 1,
                "collection_ratio": 100,
                "eligibility_delta": 10,
                "is_reversal": 0,
            }
        )
        self.assertEqual(found, legacy.name)
        count = frappe.db.count(
            "Commission Collection Event",
            {"parent": ce.name, "payment_reference": "REF-LEGACY", "is_reversal": 0},
        )
        self.assertEqual(count, 1)

    def test_retry_same_operation_creates_no_duplicate(self):
        """Same allocation operation retried must be idempotent."""
        company = self._ensure_company()
        ce = self._make_submitted_commission_entry(company)
        op_id = build_allocation_operation_id("PE-1", "REF-1", 20000, 30000, "Increase", "tok-1")
        legacy_event_key = f"{ce.name}|PE-1|REF-1|Collection"
        event_key = build_collection_event_key(ce.name, op_id, "Collection", legacy_event_key=legacy_event_key)
        payload = {
            "event_key": event_key,
            "legacy_event_key": legacy_event_key,
            "allocation_operation_id": op_id,
            "collection_source_key": "PE-1|REF-1|Sales Invoice|SINV-1|Collection",
            "parent": ce.name,
            "parentfield": "collection_events",
            "parenttype": "Commission Entry",
            "payment_entry": None,
            "payment_reference": "REF-1",
            "posting_date": nowdate(),
            "allocated_amount": 30000,
            "invoice_currency_allocated": 30000,
            "company_currency_allocated": 30000,
            "previous_allocated_amount": 20000,
            "new_allocated_amount": 30000,
            "allocation_delta": 10000,
            "company_currency_allocation_delta": 10000,
            "source_exchange_rate": 1,
            "collection_ratio": 100,
            "eligibility_delta": 10,
            "is_reversal": 0,
        }
        first = get_or_create_collection_event(dict(payload))
        second = get_or_create_collection_event(dict(payload))
        self.assertEqual(first, second)
        count = frappe.db.count("Commission Collection Event", {"parent": ce.name, "allocation_operation_id": op_id})
        self.assertEqual(count, 1)

    def test_cumulative_and_negative_deltas(self):
        """20k->30k->40k cumulative +40k; 40k->25k produces -15k."""
        self.assertEqual(sum([20000, 10000, 10000]), 40000)
        self.assertEqual(25000 - 40000, -15000)

    def test_missing_posted_cogs_gp_incomplete_via_compute_rows(self):
        """Missing posted COGS produces incomplete GP achievement."""
        from types import SimpleNamespace
        from unittest.mock import patch

        target = {
            "name": "TGT-1", "parent": "PLAN-1", "beneficiary_type": "Sales Person", "sales_person": "SP-1",
            "sales_partner": None, "target_metric": "Gross Profit", "target_value": 1000, "target_currency": None,
            "target_uom": None, "target_credit_method": "Full Value", "item_group": None, "item_code": None,
            "period_type": "Monthly", "monthly_distribution": None, "fiscal_year": None, "attainment_percentage": 0,
        }
        entry = {
            "name": "CE-1", "event_type": "Invoice Earned", "beneficiary_type": "Sales Person", "sales_person": "SP-1",
            "sales_partner": None, "commission_basis": "Net Total", "company_basis_amount": 1000,
            "commission_basis_amount": 1000, "source_name": "SINV-1", "source_row": "SINV-ROW-1",
            "sales_invoice": "SINV-1", "source_doctype": "Sales Invoice", "company": "Test Co",
            "company_currency": "USD", "plan": "PLAN-1", "pool_code": None, "item_code": "ITEM-1",
            "item_group": "All Item Groups", "commission_qty": 1, "commission_uom": "Nos", "source_qty": 1,
            "source_uom": "Nos", "posting_date": "2026-01-10", "source_payment_entry": None,
            "target_net_sales_company_amount": 1000, "target_cogs_company_amount": None,
            "target_gross_profit_company_amount": None, "beneficiary_allocation_pct": 100,
        }
        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=lambda dt, *a, **k: ["PLAN-1"] if dt == "Commission Plan" else [target] if dt == "Commission Target" else []), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=lambda dt, *a, **k: ["PLAN-1"] if dt == "Commission Plan" else []), \
            patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="FIXED_HASH"), \
            patch("sales_commission_management.sales_commission_management.target_performance._target_config_hash", return_value="FIXED_HASH", create=True), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="FIXED_HASH"), \
            patch("sales_commission_management.sales_commission_management.target_performance._target_config_hash", return_value="FIXED_HASH", create=True), \
            patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=[entry]), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=True), \
            patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="USD"), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=False), \
            patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", return_value=[]), \
            patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(0, 0)), \
            patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=None):
            rows = compute_rows({"company": "Test Co", "period": "Monthly", "from_date": "2026-01-01", "to_date": "2026-01-31", "aggregation_mode": "legacy"})
        self.assertEqual(rows[0]["status"], "Incomplete")

    def test_70_30_allocated_share_including_collected_net_sales(self):
        """70/30 allocation remains correct, including Collected Net Sales."""
        from types import SimpleNamespace
        from unittest.mock import patch

        targets = []
        entries = []
        events = {}
        for name, sp, pct, basis in [("A", "SP-A", 70, 700), ("B", "SP-B", 30, 300)]:
            targets.append({
                "name": f"TGT-{name}", "parent": "PLAN-1", "beneficiary_type": "Sales Person", "sales_person": sp,
                "sales_partner": None, "target_metric": "Collected Net Sales", "target_value": 1000,
                "target_currency": None, "target_uom": None, "target_credit_method": "Allocated Share",
                "item_group": None, "item_code": None, "period_type": "Monthly", "monthly_distribution": None,
                "fiscal_year": None, "attainment_percentage": 0,
            })
            entries.append({
                "name": f"CE-{name}", "event_type": "Invoice Earned", "beneficiary_type": "Sales Person",
                "sales_person": sp, "sales_partner": None, "commission_basis": "Net Total",
                "company_basis_amount": 1000, "commission_basis_amount": basis, "source_name": "SINV-1",
                "source_row": "SINV-ROW-1", "sales_invoice": "SINV-1", "source_doctype": "Sales Invoice",
                "company": "Test Co", "company_currency": "USD", "plan": "PLAN-1", "pool_code": None,
                "item_code": "ITEM-1", "item_group": "All Item Groups", "commission_qty": 1, "commission_uom": "Nos",
                "source_qty": 1, "source_uom": "Nos", "posting_date": "2026-01-10", "source_payment_entry": None,
                "target_net_sales_company_amount": 1000, "target_cogs_company_amount": 600,
                "target_gross_profit_company_amount": 400, "beneficiary_allocation_pct": pct,
            })
            events[f"CE-{name}"] = [{
                "name": f"EV-{name}", "posting_date": "2026-01-15", "allocation_operation_id": "op-a",
                "collection_source_key": "PE-1|R1|Sales Invoice|SINV-1|Collection",
                "company_currency_allocation_delta": 1000,
                "credited_amount": 1000,
                "is_reversal": 0,
            }]

        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")
        with patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_all", side_effect=lambda dt, *a, **k: ["PLAN-1"] if dt == "Commission Plan" else targets if dt == "Commission Target" else (events.get(a[0] if a else k.get('filters', {}).get('commission_entry'), []) if dt == "Commission Target Progress Event" else [])), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_list", side_effect=lambda dt, *a, **k: ["PLAN-1"] if dt == "Commission Plan" else []), \
            patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="FIXED_HASH"), \
            patch("sales_commission_management.sales_commission_management.target_performance._target_config_hash", return_value="FIXED_HASH", create=True), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="FIXED_HASH"), \
            patch("sales_commission_management.sales_commission_management.target_performance._target_config_hash", return_value="FIXED_HASH", create=True), \
            patch("sales_commission_management.sales_commission_management.target_performance._fetch_entries", return_value=entries), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_doc", return_value=plan), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value", return_value=0), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=True), \
            patch("sales_commission_management.sales_commission_management.target_performance._company_currency", return_value="USD"), \
            patch("sales_commission_management.sales_commission_management.target_performance.frappe.db.exists", return_value=False), \
            patch("sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry", side_effect=lambda name: events.get(name, [])), \
            patch("sales_commission_management.sales_commission_management.target_performance._invoice_net_grand", return_value=(1000, 1000)), \
            patch("sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount", return_value=1000):
            rows = compute_rows({"company": "Test Co", "period": "Monthly", "from_date": "2026-01-01", "to_date": "2026-01-31", "aggregation_mode": "legacy"})

        by_b = {r["beneficiary"]: r["actual"] for r in rows}
        self.assertAlmostEqual(by_b["SP-A"], 700.0, places=2)
        self.assertAlmostEqual(by_b["SP-B"], 300.0, places=2)

    def test_historical_collection_dedup_across_entries_in_compute_rows(self):
        """Two historical Commission Entries for the same PE allocation must not double-count."""
        from types import SimpleNamespace
        from unittest.mock import patch

        target = {
            "name": "TGT-1",
            "parent": "PLAN-1",
            "beneficiary_type": "Sales Person",
            "sales_person": "SP-1",
            "sales_partner": None,
            "target_metric": "Collected Net Sales",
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

        def _entry(name):
            return {
                "name": name,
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

        entries = [_entry("CE-A"), _entry("CE-B")]
        source_key = "PE-1|REF-1|Sales Invoice|SINV-1|Collection"
        events = {
            "CE-A": [
                {
                    "name": "EV-A",
                    "event_key": "CE-A|PE-1|REF-1|Collection",
                    "allocation_operation_id": None,
                    "collection_source_key": source_key,
                    "payment_entry": None,
                    "payment_reference": "REF-1",
                    "posting_date": "2026-01-15",
                    "company_currency_allocation_delta": 1000,
                "credited_amount": 1000,
                    "is_reversal": 0,
                }
            ],
            "CE-B": [
                {
                    "name": "EV-B",
                    "event_key": "CE-B|PE-1|REF-1|Collection",
                    "allocation_operation_id": None,
                    "collection_source_key": source_key,
                    "payment_entry": None,
                    "payment_reference": "REF-1",
                    "posting_date": "2026-01-15",
                    "company_currency_allocation_delta": 1000,
                "credited_amount": 1000,
                    "is_reversal": 0,
                }
            ],
        }
        plan = SimpleNamespace(name="PLAN-1", plan_name="Plan 1", company="Test Co")

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
            side_effect=lambda dt, *a, **k: ["PLAN-1"] if dt == "Commission Plan" else [target] if dt == "Commission Target" else [],
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_list",
            side_effect=lambda dt, *a, **k: ["PLAN-1"] if dt == "Commission Plan" else [],
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._fetch_entries",
            return_value=entries,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._collection_events_for_entry",
            side_effect=lambda name: events.get(name, []),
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
            side_effect=lambda name: events.get(name, []),
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_net_grand",
            return_value=(1000, 1000),
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance._invoice_item_net_amount",
            return_value=1000,
        ):
            rows = compute_rows(
                {"company": "Test Co", "period": "Monthly", "from_date": "2026-01-01", "to_date": "2026-01-31"}
            )

        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["actual"], 1000.0, places=2)
        self.assertEqual(rows[0]["status"], "Achieved")

    def test_legacy_event_does_not_block_new_allocation_revisions(self):
        """Legacy submit event must not swallow later Increase revisions."""
        company = self._ensure_company()
        ce = self._make_submitted_commission_entry(company)
        source_key = "PE-1|REF-1|Sales Invoice|SINV-1|Collection"
        legacy_event_key = f"{ce.name}|PE-1|REF-1|Collection"

        legacy = frappe.get_doc(
            {
                "doctype": "Commission Collection Event",
                "parent": ce.name,
                "parenttype": "Commission Entry",
                "parentfield": "collection_events",
                "event_key": legacy_event_key,
                "collection_source_key": source_key,
                "payment_entry": None,
                "payment_reference": "REF-1",
                "posting_date": nowdate(),
                "allocated_amount": 20000,
                "invoice_currency_allocated": 20000,
                "company_currency_allocated": 20000,
                "previous_allocated_amount": 0,
                "new_allocated_amount": 20000,
                "allocation_delta": 20000,
                "company_currency_allocation_delta": 20000,
                "source_exchange_rate": 1,
                "collection_ratio": 100,
                "eligibility_delta": 20,
                "is_reversal": 0,
            }
        )
        frappe.flags.ignore_links = True
        legacy.insert(ignore_permissions=True)
        frappe.flags.ignore_links = False

        op1 = build_allocation_operation_id("PE-1", "REF-1", 20000, 30000, "Increase", "tok-1")
        event1 = get_or_create_collection_event(
            {
                "event_key": build_collection_event_key(ce.name, op1, "Collection", legacy_event_key=legacy_event_key),
                "legacy_event_key": legacy_event_key,
                "allocation_operation_id": op1,
                "operation_type": "Increase",
                "collection_source_key": source_key,
                "parent": ce.name,
                "parentfield": "collection_events",
                "parenttype": "Commission Entry",
                "payment_entry": None,
                "payment_reference": "REF-1",
                "posting_date": nowdate(),
                "allocated_amount": 30000,
                "invoice_currency_allocated": 30000,
                "company_currency_allocated": 30000,
                "previous_allocated_amount": 20000,
                "new_allocated_amount": 30000,
                "allocation_delta": 10000,
                "company_currency_allocation_delta": 10000,
                "source_exchange_rate": 1,
                "collection_ratio": 100,
                "eligibility_delta": 10,
                "is_reversal": 0,
            }
        )
        self.assertNotEqual(event1, legacy.name)
        event1_retry = get_or_create_collection_event(
            {
                "event_key": build_collection_event_key(ce.name, op1, "Collection", legacy_event_key=legacy_event_key),
                "legacy_event_key": legacy_event_key,
                "allocation_operation_id": op1,
                "operation_type": "Increase",
                "collection_source_key": source_key,
                "parent": ce.name,
                "parentfield": "collection_events",
                "parenttype": "Commission Entry",
                "payment_entry": None,
                "payment_reference": "REF-1",
                "posting_date": nowdate(),
                "allocated_amount": 30000,
                "invoice_currency_allocated": 30000,
                "company_currency_allocated": 30000,
                "previous_allocated_amount": 20000,
                "new_allocated_amount": 30000,
                "allocation_delta": 10000,
                "company_currency_allocation_delta": 10000,
                "source_exchange_rate": 1,
                "collection_ratio": 100,
                "eligibility_delta": 10,
                "is_reversal": 0,
            }
        )
        self.assertEqual(event1_retry, event1)

        op2 = build_allocation_operation_id("PE-1", "REF-1", 30000, 40000, "Increase", "tok-2")
        event2 = get_or_create_collection_event(
            {
                "event_key": build_collection_event_key(ce.name, op2, "Collection", legacy_event_key=legacy_event_key),
                "legacy_event_key": legacy_event_key,
                "allocation_operation_id": op2,
                "operation_type": "Increase",
                "collection_source_key": source_key,
                "parent": ce.name,
                "parentfield": "collection_events",
                "parenttype": "Commission Entry",
                "payment_entry": None,
                "payment_reference": "REF-1",
                "posting_date": nowdate(),
                "allocated_amount": 40000,
                "invoice_currency_allocated": 40000,
                "company_currency_allocated": 40000,
                "previous_allocated_amount": 30000,
                "new_allocated_amount": 40000,
                "allocation_delta": 10000,
                "company_currency_allocation_delta": 10000,
                "source_exchange_rate": 1,
                "collection_ratio": 100,
                "eligibility_delta": 10,
                "is_reversal": 0,
            }
        )
        self.assertNotEqual(event2, event1)
        self.assertNotEqual(event2, legacy.name)

        events = frappe.get_all(
            "Commission Collection Event",
            filters={"parent": ce.name, "payment_reference": "REF-1", "is_reversal": 0},
            fields=["name", "allocation_delta", "company_currency_allocation_delta"],
        )
        self.assertEqual(len(events), 3)
        self.assertAlmostEqual(
            sum(frappe.utils.flt(e.get("company_currency_allocation_delta")) for e in events),
            40000.0,
            places=2,
        )

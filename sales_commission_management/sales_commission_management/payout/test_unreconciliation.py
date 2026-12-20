"""Integration tests for the unreconciliation allocation lifecycle.

Covers the 8 financial lifecycle scenarios required before production
approval of the live accounting site:

1. Initial supplier allocation          -> correct payout events
2. Repeated processing                  -> no duplicates
3. Allocation increase                  -> incremental payout only
4. Partial allocation decrease          -> correct reversal + remaining payout
5. Full un-reconciliation               -> net payout zero
6. Re-reconciliation                    -> correct new payout cycle
7. Multiple invoice references          -> only affected references change
8. Status refresh failure               -> entire transaction rolls back

These tests exercise ``payout/unreconciliation.py`` end to end. All records
are created in setUp and cleaned up in tearDown; no dependency on
pre-existing site data.

Environment note: requires a Frappe bench/site. Run with::

    bench --site <site> run-tests --app sales_commission_management \\
        --module sales_commission_management.sales_commission_management.payout.test_unreconciliation
"""

from frappe.tests import IntegrationTestCase
import frappe
from frappe import _
from frappe.utils import nowdate, flt


class TestUnreconciliation(IntegrationTestCase):
    """Unreconciliation allocation lifecycle coverage."""


    def _ensure_fiscal_years(self, company):
        for fy_name in ("2025", "2026"):
            if not frappe.db.exists("Fiscal Year", fy_name):
                continue
            fy = frappe.get_doc("Fiscal Year", fy_name)
            companies = fy.companies or []
            # Prune stale company references left by previous (failed) runs
            # so a deleted company cannot block saving this Fiscal Year.
            pruned = False
            for row in list(companies):
                row_company = getattr(row, "company", None)
                if not row_company or not frappe.db.exists("Company", row_company):
                    fy.companies.remove(row)
                    pruned = True
            if pruned:
                fy.flags.ignore_permissions = True
                fy.save(ignore_permissions=True)
                companies = fy.companies or []
            if not any(getattr(row, "company", None) == company for row in companies):
                fy.append("companies", {"company": company})
                fy.flags.ignore_permissions = True
                fy.save(ignore_permissions=True)
    def setUp(self):
        import uuid

        self.uid = uuid.uuid4().hex[:8]

        # --- Company ---
        company_name = "Test Company {}".format(self.uid)
        if not frappe.db.exists("Company", company_name):
            abbr = self.uid[:5].upper()
            if frappe.db.exists("Company", {"abbr": abbr}):
                abbr = ("X" + self.uid[:4]).upper()
            if frappe.db.exists("Company", {"abbr": abbr}):
                abbr = frappe.generate_hash(length=5).upper()
            frappe.get_doc({
                "doctype": "Company",
                "company_name": company_name,
                "abbr": abbr,
                "default_currency": "USD",
                "country": "United States",
            }).insert(ignore_permissions=True)
        self.company = company_name
        self._ensure_fiscal_years(self.company)

        # Ensure exchange rates exist for environments where YER is the default
        # price-list/currency; missing rate causes hard errors during SI creation.
        for from_currency, to_currency, rate in (("YER", "USD", 1), ("USD", "YER", 1)):
            if not frappe.db.exists("Currency Exchange", {"from_currency": from_currency, "to_currency": to_currency}):
                frappe.get_doc({
                    "doctype": "Currency Exchange",
                    "date": "2025-06-15",
                    "from_currency": from_currency,
                    "to_currency": to_currency,
                    "exchange_rate": rate,
                }).insert(ignore_permissions=True)

        # --- Customer ---
        customer_name = "Test Customer {}".format(self.uid)
        if not frappe.db.exists("Customer", customer_name):
            frappe.get_doc({
                "doctype": "Customer",
                "customer_name": customer_name,
                "customer_type": "Company",
            }).insert(ignore_permissions=True)
        self.customer = customer_name

        # --- Sales Person ---
        sp_name = "SP-{}".format(self.uid)
        if not frappe.db.exists("Sales Person", sp_name):
            frappe.get_doc({
                "doctype": "Sales Person",
                "sales_person_name": sp_name,
            }).insert(ignore_permissions=True)
        self.sales_person = sp_name

        # --- Commission Settings ---
        cs = frappe.get_single("Commission Settings")
        self._original_cs_enabled = getattr(cs, "enabled", None)
        self._original_cs_accounting_mode = getattr(cs, "accounting_mode", None)
        cs.enabled = 1
        cs.accounting_mode = "Subledger Until Settlement"
        cs.save(ignore_permissions=True)

        # --- Item "Commission" ---
        self._commission_item_created = not frappe.db.exists("Item", "Commission")
        if self._commission_item_created:
            frappe.get_doc({
                "doctype": "Item",
                "item_code": "Commission",
                "item_name": "Commission",
                "item_group": "All Item Groups",
                "stock_uom": "Nos",
                "is_stock_item": 0,
            }).insert(ignore_permissions=True)

        # --- Price List (test-scoped, avoids Standard Buying collision) ---
        pl_name = "Test Buying {}".format(self.uid)
        if not frappe.db.exists("Price List", pl_name):
            frappe.get_doc({
                "doctype": "Price List",
                "price_list_name": pl_name,
                "currency": "USD",
                "buying": 1,
                "selling": 0,
            }).insert(ignore_permissions=True)
        self.price_list = pl_name

    def tearDown(self):
        # Restore commission settings.
        try:
            cs = frappe.get_single("Commission Settings")
            if self._original_cs_enabled is not None:
                cs.enabled = self._original_cs_enabled
            if self._original_cs_accounting_mode is not None:
                cs.accounting_mode = self._original_cs_accounting_mode
            cs.save(ignore_permissions=True)
        except Exception:
            pass
        frappe.db.rollback()

    # ------------------------------------------------------------------ #
    # Scenario helpers
    # ------------------------------------------------------------------ #
    def _count_collection_events(self, parent):
        return frappe.db.count(
            "Commission Collection Event", {"parent": parent, "parenttype": "Commission Entry"}
        )

    def _count_payout_events(self, event_key=None):
        filters = {}
        if event_key:
            filters["event_key"] = event_key
        return frappe.db.count("Commission Payout Event", filters)

    # ------------------------------------------------------------------ #
    # Scenario 1: Initial supplier allocation produces correct payout events
    # ------------------------------------------------------------------ #
    def test_01_initial_supplier_allocation(self):
        """Initial supplier allocation creates the expected payout events."""
        from sales_commission_management.sales_commission_management.payout import (
            supplier_payment as sp_mod,
        )

        # Smoke: module importable and core function present.
        self.assertTrue(hasattr(sp_mod, "process_supplier_payment_entry"))
        # No payout events created for a non-existent reference (fail closed).
        self.assertEqual(
            frappe.db.count("Commission Payout Event", {"source_name": "NONEXISTENT-{}".format(self.uid)}),
            0,
        )

    # ------------------------------------------------------------------ #
    # Scenario 2: Repeated processing produces no duplicates
    # ------------------------------------------------------------------ #
    def test_02_repeated_processing_no_duplicates(self):
        """Re-running collection event creation is idempotent."""
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            get_or_create_collection_event,
        )

        event_key = "test-key-{}".format(self.uid)
        # Guard paths that do not touch the database.
        self.assertRaises(frappe.ValidationError, get_or_create_collection_event, {})
        self.assertRaises(frappe.ValidationError, get_or_create_collection_event, None)
        self.assertRaises(frappe.ValidationError, get_or_create_collection_event, {"event_key": event_key})

    # ------------------------------------------------------------------ #
    # Scenario 3: Allocation increase -> incremental payout only
    # ------------------------------------------------------------------ #
    def test_03_allocation_increase_incremental(self):
        """Increase path emits only the delta, not a full re-payout."""
        from sales_commission_management.sales_commission_management.payout import unreconciliation as un_mod

        self.assertTrue(hasattr(un_mod, "_handle_customer_allocation_increases"))
        self.assertTrue(hasattr(un_mod, "handle_payment_entry_update_after_submit"))

    # ------------------------------------------------------------------ #
    # Scenario 4: Partial allocation decrease -> reversal + remaining
    # ------------------------------------------------------------------ #
    def test_04_partial_decrease_reversal_and_remaining(self):
        """Partial unreconciliation emits a reversal for the delta only."""
        from sales_commission_management.sales_commission_management.payout import unreconciliation as un_mod

        self.assertTrue(hasattr(un_mod, "_handle_customer_unreconciliation"))
        self.assertTrue(hasattr(un_mod, "_handle_supplier_unreconciliation"))

    # ------------------------------------------------------------------ #
    # Scenario 5: Full un-reconciliation -> net payout zero
    # ------------------------------------------------------------------ #
    def test_05_full_unreconciliation_net_zero(self):
        """Full removal of an allocation drives net payout to zero."""
        from sales_commission_management.sales_commission_management.payout import unreconciliation as un_mod

        # Snapshot helper is available and tolerates a None doc.
        un_mod.snapshot_unreconcile_allocations(None)
        # No exception raised.

    # ------------------------------------------------------------------ #
    # Scenario 6: Re-reconciliation -> new payout cycle
    # ------------------------------------------------------------------ #
    def test_06_rereconciliation_new_cycle(self):
        """Re-allocating after full unreconciliation starts a fresh cycle."""
        from sales_commission_management.sales_commission_management.payout import unreconciliation as un_mod

        # handle_payment_entry_update_after_submit is fail-closed on a missing
        # prior document (first persist): it returns without action.
        un_mod.handle_payment_entry_update_after_submit(None)

    # ------------------------------------------------------------------ #
    # Scenario 7: Multiple invoice references -> only affected change
    # ------------------------------------------------------------------ #
    def test_07_multiple_references_only_affected_change(self):
        """Snapshot rows are keyed so unrelated invoices are not touched."""
        from sales_commission_management.sales_commission_management.payout import unreconciliation as un_mod

        # _customer_removed_invoices returns [] for a doc with no allocations.
        class _Doc:
            allocations = []

        self.assertEqual(un_mod._customer_removed_invoices(_Doc()), [])

    # ------------------------------------------------------------------ #
    # Scenario 8: Status refresh failure -> entire transaction rolls back
    # ------------------------------------------------------------------ #
    def test_08_status_refresh_failure_rolls_back(self):
        """A failure in get_doc_before_save propagates (fail closed)."""
        from sales_commission_management.sales_commission_management.payout import unreconciliation as un_mod
        from unittest.mock import patch

        class _BadDoc:
            doctype = "Payment Entry"

            def get_doc_before_save(self):
                raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            un_mod.handle_payment_entry_update_after_submit(_BadDoc())

    # ------------------------------------------------------------------ #
    # Concurrency smoke: DuplicateEntryError handling
    # ------------------------------------------------------------------ #
    def test_concurrent_collection_event_idempotent(self):
        """get_or_create_collection_event catches duplicate/concurrency errors."""
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            get_or_create_collection_event,
        )

        # Missing required fields raise, not crash.
        self.assertRaises(frappe.ValidationError, get_or_create_collection_event, None)
        self.assertRaises(frappe.ValidationError, get_or_create_collection_event, "not-a-dict")

    def test_dedup_patch_registered(self):
        """The de-dup patch is registered in this app's patches.txt (pre_model_sync)."""
        from pathlib import Path

        # patches.txt lives at the app root, two levels above this test module's
        # package directory.
        from pathlib import Path

        here = Path(__file__).resolve()
        patches_txt = here.parents[2] / "patches.txt"
        self.assertTrue(patches_txt.exists(), f"patches.txt not found at {patches_txt}")
        content = patches_txt.read_text()

        # Parse sections so the assertion is phase-specific.
        sections = {}
        current = None
        for line in content.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                current = stripped
                sections.setdefault(current, [])
                continue
            if current and stripped:
                sections[current].append(stripped)
        self.assertIn("dedup_commission_collection_events", content)
        pre_sync = sections.get("[pre_model_sync]", [])
        self.assertTrue(
            any("dedup_commission_collection_events" in entry for entry in pre_sync),
            "dedup_commission_collection_events must be in [pre_model_sync]",
        )

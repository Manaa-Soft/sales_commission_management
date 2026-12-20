from unittest import mock

from frappe.tests import IntegrationTestCase

import frappe

from sales_commission_management.sales_commission_management.payout import (
    supplier_payment as sp_mod,
)
from sales_commission_management.sales_commission_management.payout.supplier_payment import (
    allocate_supplier_payment_across_items,
    get_supplier_settlement_for_reference,
    resolve_supplier_payment_currencies,
)


class TestSupplierPaymentAllocation(IntegrationTestCase):
    def test_proportional_allocation(self):
        items = [
            {"item": "A", "settlement_amount": 100, "previously_paid": 0},
            {"item": "B", "settlement_amount": 200, "previously_paid": 0},
        ]
        res = allocate_supplier_payment_across_items(
            payment_allocation=90,
            source_allocation=90,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        # 1/3 and 2/3
        self.assertEqual(len(res), 2)
        total = sum(r["allocation"] for r in res)
        self.assertAlmostEqual(total, 90, places=2)

    def test_over_allocation_is_retained_as_non_commission_excess(self):
        items = [{"item": "A", "settlement_amount": 50, "previously_paid": 0}]
        result = allocate_supplier_payment_across_items(
            payment_allocation=60,
            source_allocation=60,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0]["settlement_amount"], 50, places=2)
        self.assertAlmostEqual(result[0]["commission_amount"], 50, places=2)
        self.assertAlmostEqual(result[0]["source_amount"], 50, places=2)
        self.assertAlmostEqual(result[0]["company_amount"], 50, places=2)
        self.assertAlmostEqual(result[0]["excess_settlement_amount"], 10, places=2)
        self.assertAlmostEqual(result[0]["excess_source_amount"], 10, places=2)
        self.assertAlmostEqual(result[0]["excess_company_amount"], 10, places=2)

    def test_deterministic_rounding(self):
        items = [
            {"item": "A", "settlement_amount": 100, "previously_paid": 0},
            {"item": "B", "settlement_amount": 100, "previously_paid": 0},
            {"item": "C", "settlement_amount": 100, "previously_paid": 0},
        ]
        r1 = allocate_supplier_payment_across_items(
            payment_allocation=100,
            source_allocation=100,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        r2 = allocate_supplier_payment_across_items(
            payment_allocation=100,
            source_allocation=100,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        self.assertEqual(r1, r2)

    def test_explicit_target_rate_zero_rejected(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        with self.assertRaises(ValueError):
            allocate_supplier_payment_across_items(
                payment_allocation=10,
                source_allocation=10,
                target_exchange_rate=0,
                settlement_fx_rate=1,
                items=items,
            )

    def test_explicit_settlement_fx_zero_rejected(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        with self.assertRaises(ValueError):
            allocate_supplier_payment_across_items(
                payment_allocation=10,
                source_allocation=10,
                target_exchange_rate=1,
                settlement_fx_rate=0,
                items=items,
            )

    def test_missing_exchange_rates_rejected(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        with self.assertRaises(ValueError):
            allocate_supplier_payment_across_items(
                payment_allocation=10,
                source_allocation=10,
                items=items,
            )

    def test_string_typed_amounts_and_rates_are_coerced(self):
        items = [{"item": "A", "settlement_amount": "100", "previously_paid": "0"}]
        res = allocate_supplier_payment_across_items(
            payment_allocation="60",
            source_allocation="60",
            target_exchange_rate="1",
            settlement_fx_rate="1",
            items=items,
        )
        self.assertEqual(len(res), 1)
        self.assertAlmostEqual(res[0]["settlement_amount"], 60, places=2)

    def test_nan_and_inf_rates_rejected(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                allocate_supplier_payment_across_items(
                    payment_allocation=10,
                    source_allocation=10,
                    target_exchange_rate=bad,
                    settlement_fx_rate=1,
                    items=items,
                )
            with self.assertRaises(ValueError):
                allocate_supplier_payment_across_items(
                    payment_allocation=10,
                    source_allocation=10,
                    target_exchange_rate=1,
                    settlement_fx_rate=bad,
                    items=items,
                )

    def test_negative_and_non_numeric_rates_rejected(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        for bad in (-1, "not-a-number", None):
            with self.assertRaises(ValueError):
                allocate_supplier_payment_across_items(
                    payment_allocation=10,
                    source_allocation=10,
                    target_exchange_rate=bad,
                    settlement_fx_rate=1,
                    items=items,
                )

    def test_same_currency_rate_one_does_not_divide(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        res = allocate_supplier_payment_across_items(
            payment_allocation=100,
            source_allocation=100,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        self.assertAlmostEqual(res[0]["settlement_amount"], 100, places=2)
        self.assertAlmostEqual(res[0]["company_amount"], 100, places=2)

    def test_multi_currency_minor_unit_reconciles(self):
        items = [
            {"item": "A", "settlement_amount": 0.02, "previously_paid": 0},
            {"item": "B", "settlement_amount": 0.01, "previously_paid": 0},
        ]
        res = allocate_supplier_payment_across_items(
            payment_allocation=0.01,
            source_allocation=0.02,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["item"], "A")
        self.assertAlmostEqual(res[0]["settlement_amount"], 0.01, places=2)
        self.assertAlmostEqual(res[0]["source_amount"], 0.01, places=2)
        total_sett = sum(r["settlement_amount"] for r in res)
        total_src = sum(r["source_amount"] + r["excess_source_amount"] for r in res)
        self.assertAlmostEqual(total_sett, 0.01, places=2)
        self.assertAlmostEqual(total_src, 0.02, places=2)
        self.assertAlmostEqual(res[0]["source_amount"], 0.01, places=2)
        self.assertAlmostEqual(res[0]["excess_source_amount"], 0.01, places=2)

    def test_zero_share_settlement_no_lost_allocations(self):
        items = [
            {"item": "A", "settlement_amount": 0.02, "previously_paid": 0},
            {"item": "B", "settlement_amount": 0.01, "previously_paid": 0},
        ]
        res = allocate_supplier_payment_across_items(
            payment_allocation=0.01,
            source_allocation=0.02,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        # Item B receives no commission allocation. Only the source amount
        # attributable to item A is a payout; the source residual is tracked
        # separately as non-commission excess.
        self.assertEqual(len(res), 1)
        total_src = sum(
            r["source_amount"] + r["excess_source_amount"] for r in res
        )
        self.assertAlmostEqual(total_src, 0.02, places=2)
        self.assertAlmostEqual(res[0]["source_amount"], 0.01, places=2)
        self.assertAlmostEqual(res[0]["excess_source_amount"], 0.01, places=2)

    def test_three_equal_items_minor_distribution(self):
        items = [
            {"item": "A", "settlement_amount": 100, "previously_paid": 0},
            {"item": "B", "settlement_amount": 100, "previously_paid": 0},
            {"item": "C", "settlement_amount": 100, "previously_paid": 0},
        ]
        res = allocate_supplier_payment_across_items(
            payment_allocation=100,
            source_allocation=100,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        allocs = sorted(r["allocation"] for r in res)
        # 10000 minor / 3 = 3333.333; largest remainder gives 33.34,33.33,33.33
        self.assertEqual(allocs, [33.33, 33.33, 33.34])

    def test_reference_list_empty_rejected(self):
        pe = {
            "name": "PE-1",
            "docstatus": 1,
            "payment_type": "Pay",
            "party_type": "Supplier",
            "company": "C",
            "party": "S",
            "references": [],
        }
        pr = {
            "parent": "PE-1",
            "reference_doctype": "Purchase Invoice",
            "reference_name": "PI-1",
            "allocated_amount": 10,
        }
        self.assertIsNone(get_supplier_settlement_for_reference(pe, pr))

    def test_matching_child_name_altered_fields_rejected(self):
        pe = {
            "name": "PE-1",
            "docstatus": 1,
            "payment_type": "Pay",
            "party_type": "Supplier",
            "company": "C",
            "party": "S",
            "references": [
                {
                    "name": "REF-1",
                    "reference_doctype": "Purchase Invoice",
                    "reference_name": "PI-1",
                    "allocated_amount": 10,
                }
            ],
        }
        pr = {
            "name": "REF-1",
            "parent": "PE-1",
            "reference_doctype": "Purchase Invoice",
            "reference_name": "PI-1",
            "allocated_amount": 999,
        }
        self.assertIsNone(get_supplier_settlement_for_reference(pe, pr))

    def test_reference_from_another_payment_entry_rejected(self):
        pe = {
            "name": "PE-1",
            "docstatus": 1,
            "payment_type": "Pay",
            "party_type": "Supplier",
            "company": "C",
            "party": "S",
            "references": [],
        }
        pr = {
            "parent": "OTHER-PE",
            "reference_doctype": "Purchase Invoice",
            "reference_name": "PI-1",
            "allocated_amount": 10,
        }
        self.assertIsNone(get_supplier_settlement_for_reference(pe, pr))

    def test_amount_included_converted_through_fx_snapshot(self):
        # Single project-wide convention: the FX snapshot is "company units per
        # 1 settlement unit". The legacy single amount (amount_included) is
        # denominated in commission currency, which equals company currency here.
        # So 100 commission/company units -> 100 / 2 = 50 settlement units.
        items = [{"item": "A", "amount_included": 100, "previously_paid": 0}]
        res = allocate_supplier_payment_across_items(
            payment_allocation=50,
            source_allocation=100,
            target_exchange_rate=1,
            settlement_fx_rate=2,
            items=items,
        )
        self.assertEqual(len(res), 1)
        self.assertAlmostEqual(res[0]["settlement_amount"], 50, places=2)
        self.assertAlmostEqual(res[0]["commission_amount"], 100, places=2)
        self.assertAlmostEqual(res[0]["source_amount"], 100, places=2)
        self.assertAlmostEqual(res[0]["company_amount"], 100, places=2)

    def test_previous_partial_payment_allocates_outstanding(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 40}]
        res = allocate_supplier_payment_across_items(
            payment_allocation=60,
            source_allocation=60,
            target_exchange_rate=1,
            settlement_fx_rate=1,
            items=items,
        )
        self.assertEqual(len(res), 1)
        self.assertAlmostEqual(res[0]["allocation"], 60, places=2)

    def test_zero_commission_allocation_rejected(self):
        # Three items each 0.01 commission (comm currency), FX rate 3 so settlement
        # 0.03 each. Payment 0.03 settlement -> commission total 0.01, which
        # cannot be split across three items at 2-decimal precision.
        items = [
            {"item": "A", "settlement_amount": 0.01, "previously_paid": 0},
            {"item": "B", "settlement_amount": 0.01, "previously_paid": 0},
            {"item": "C", "settlement_amount": 0.01, "previously_paid": 0},
        ]
        with self.assertRaises(ValueError):
            allocate_supplier_payment_across_items(
                payment_allocation=0.03,
                source_allocation=0.03,
                target_exchange_rate=1,
                settlement_fx_rate=3,
                items=items,
            )

    def test_negative_nan_infinite_rejected(self):
        items = [{"item": "A", "settlement_amount": 100, "previously_paid": 0}]
        for bad in (-1, float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                allocate_supplier_payment_across_items(
                    payment_allocation=bad if bad != -1 else -5,
                    source_allocation=10,
                    target_exchange_rate=1,
                    settlement_fx_rate=1,
                    items=items,
                )
        with self.assertRaises(ValueError):
            allocate_supplier_payment_across_items(
                payment_allocation=10,
                source_allocation=10,
                target_exchange_rate=-1,
                settlement_fx_rate=1,
                items=items,
            )
        with self.assertRaises(ValueError):
            allocate_supplier_payment_across_items(
                payment_allocation=10,
                source_allocation=10,
                target_exchange_rate=1,
                settlement_fx_rate=float("nan"),
                items=items,
            )


# ---------------------------------------------------------------------------
# Supplier payment currency / FX direction unit tests
# ---------------------------------------------------------------------------


class TestSupplierPaymentCurrencyResolution(IntegrationTestCase):
    """Unit tests for resolve_supplier_payment_currencies().

    These exercise the single project-wide FX convention without touching real
    accounting documents: settlement_fx_rate is always "company units per 1
    settlement unit", and a snapshot for a different currency pair must never
    be reused.
    """

    def _settlement(self, **overrides):
        values = {
            "name": "FAKE-CS-FX",
            "company": "FAKE-COMPANY-FX",
            "commission_currency": "USD",
            "settlement_currency": "EUR",
            "settlement_fx_rate": None,
            "settlement_fx_date": None,
            "settlement_fx_from_currency": None,
            "settlement_fx_to_currency": None,
            "settlement_fx_source": None,
            "entries": [],
        }
        values.update(overrides)
        return frappe._dict(values)

    def _payment_entry(self, settlement_amount=100.0):
        pe = frappe._dict(
            {
                "name": "FAKE-PE-FX",
                "company": "FAKE-COMPANY-FX",
                "posting_date": "2026-01-01",
                "paid_to_account_currency": "USD",
                "paid_from_account_currency": "USD",
                # Real Payment Entries fetch this from the party account;
                # the conversion helper depends on it.
                "party_account_currency": "USD",
                "source_exchange_rate": 1,
                "target_exchange_rate": 1,
            }
        )
        pe.get_allocated_amount_in_transaction_currency = (
            lambda amount, doctype, name: settlement_amount
        )
        return pe

    def _reference(self):
        return frappe._dict(
            {
                "name": "FAKE-PER-FX",
                "reference_doctype": "Purchase Invoice",
                "reference_name": "FAKE-PI-FX",
                "allocated_amount": 100,
            }
        )

    @staticmethod
    def _pi_lookup(currency="EUR", conversion_rate=1.25, posting_date="2026-01-01"):
        values = {
            "currency": currency,
            "conversion_rate": conversion_rate,
            "posting_date": posting_date,
        }

        def _get_value(doctype, name, fields, *args, **kwargs):
            if doctype != "Purchase Invoice" or name != "FAKE-PI-FX":
                return None
            if isinstance(fields, (list, tuple)):
                # Production reads several fields in one as_dict call.
                if kwargs.get("as_dict"):
                    return frappe._dict({f: values.get(f) for f in fields})
                return tuple(values.get(f) for f in fields)
            return values.get(fields)

        return _get_value

    def test_inverse_snapshot_is_not_reused(self):
        # Snapshot describes USD->EUR (the inverse direction) and must be
        # ignored in favour of the linked Purchase Invoice's conversion_rate,
        # which is company units per settlement unit.
        settlement = self._settlement(
            settlement_fx_rate=0.8,
            settlement_fx_from_currency="USD",
            settlement_fx_to_currency="EUR",
            settlement_fx_date="2026-01-01",
            settlement_fx_source="Legacy inverse snapshot",
        )
        with mock.patch.object(
            sp_mod, "get_supplier_settlement_for_reference", return_value=settlement
        ), mock.patch.object(
            sp_mod, "_company_currency", return_value="USD"
        ), mock.patch.object(
            frappe.db, "get_value", side_effect=self._pi_lookup()
        ), mock.patch(
            "frappe.db.set_value"
        ) as set_value, mock.patch(
            "frappe.clear_cache"
        ):
            resolved = resolve_supplier_payment_currencies(
                self._payment_entry(), self._reference()
            )

        self.assertAlmostEqual(resolved["settlement_fx_rate"], 1.25, places=6)
        self.assertEqual(resolved["settlement_currency"], "EUR")
        self.assertEqual(resolved["company_currency"], "USD")
        set_value.assert_called_once()
        persisted = set_value.call_args[0][2]
        self.assertEqual(persisted["settlement_fx_from_currency"], "EUR")
        self.assertEqual(persisted["settlement_fx_to_currency"], "USD")
        self.assertAlmostEqual(persisted["settlement_fx_rate"], 1.25, places=6)

    def test_same_currency_settlement_uses_rate_one(self):
        settlement = self._settlement(settlement_currency="USD")
        with mock.patch.object(
            sp_mod, "get_supplier_settlement_for_reference", return_value=settlement
        ), mock.patch.object(
            sp_mod, "_company_currency", return_value="USD"
        ), mock.patch.object(
            frappe.db, "get_value", side_effect=self._pi_lookup(currency="USD", conversion_rate=1)
        ), mock.patch(
            "frappe.db.set_value"
        ) as set_value, mock.patch(
            "frappe.clear_cache"
        ):
            resolved = resolve_supplier_payment_currencies(
                self._payment_entry(), self._reference()
            )

        self.assertEqual(resolved["settlement_fx_rate"], 1.0)
        persisted = set_value.call_args[0][2]
        self.assertEqual(persisted["settlement_fx_from_currency"], "USD")
        self.assertEqual(persisted["settlement_fx_to_currency"], "USD")
        self.assertEqual(persisted["settlement_fx_rate"], 1.0)

    def test_pi_conversion_rate_used_without_erpnext_helper(self):
        # Link currency differs from company currency, but the Purchase
        # Invoice carries a saved rate: use it and never call ERPNext's
        # exchange-rate helper.
        settlement = self._settlement(settlement_currency="EUR")
        with mock.patch.object(
            sp_mod, "get_supplier_settlement_for_reference", return_value=settlement
        ), mock.patch.object(
            sp_mod, "_company_currency", return_value="USD"
        ), mock.patch.object(
            frappe.db, "get_value", side_effect=self._pi_lookup(currency="EUR", conversion_rate=1.25)
        ), mock.patch(
            "erpnext.setup.utils.get_exchange_rate"
        ) as erp_rate, mock.patch(
            "frappe.db.set_value"
        ), mock.patch(
            "frappe.clear_cache"
        ):
            resolved = resolve_supplier_payment_currencies(
                self._payment_entry(), self._reference()
            )
        self.assertAlmostEqual(resolved["settlement_fx_rate"], 1.25, places=6)
        erp_rate.assert_not_called()

    def test_string_typed_pi_rate_is_coerced(self):
        settlement = self._settlement(settlement_currency="EUR")
        with mock.patch.object(
            sp_mod, "get_supplier_settlement_for_reference", return_value=settlement
        ), mock.patch.object(
            sp_mod, "_company_currency", return_value="USD"
        ), mock.patch.object(
            frappe.db, "get_value", side_effect=self._pi_lookup(currency="EUR", conversion_rate="1.25")
        ), mock.patch(
            "frappe.db.set_value"
        ), mock.patch(
            "frappe.clear_cache"
        ):
            resolved = resolve_supplier_payment_currencies(
                self._payment_entry(), self._reference()
            )
        self.assertAlmostEqual(resolved["settlement_fx_rate"], 1.25, places=6)

    def test_unresolvable_foreign_pair_fails_closed(self):
        # Settlement currency differs from company currency, the linked invoice
        # rate is unusable, no Currency Exchange record exists, and the stored
        # snapshot is for the wrong pair. The resolver must raise instead of
        # falling back to rate 1 or reusing an unrelated rate.
        settlement = self._settlement(
            settlement_fx_rate=0.8,
            settlement_fx_from_currency="USD",
            settlement_fx_to_currency="EUR",
            settlement_fx_date="2026-01-01",
            settlement_fx_source="Legacy inverse snapshot",
        )
        with mock.patch.object(
            sp_mod, "get_supplier_settlement_for_reference", return_value=settlement
        ), mock.patch.object(
            sp_mod, "_company_currency", return_value="USD"
        ), mock.patch.object(
            frappe.db, "get_value", side_effect=self._pi_lookup(conversion_rate=0)
        ), mock.patch(
            "erpnext.setup.utils.get_exchange_rate", return_value=None
        ), mock.patch(
            "frappe.db.set_value"
        ), mock.patch(
            "frappe.clear_cache"
        ):
            with self.assertRaises(frappe.ValidationError) as ctx:
                resolve_supplier_payment_currencies(
                    self._payment_entry(), self._reference()
                )
        # The app-owned conversion helper rejects the unusable Purchase
        # Invoice rate before the settlement FX snapshot logic runs; either
        # way resolution must fail closed (never rate 1 / unrelated pair).
        self.assertIn("conversion rate", str(ctx.exception))


# ---------------------------------------------------------------------------
# P3.2.2 — Supplier Payment Entry handler integration tests
# ---------------------------------------------------------------------------


class TestSupplierPaymentHandler(IntegrationTestCase):
    """Integration tests for process_supplier_payment_entry() (P3.2.2)."""


    def _ensure_fiscal_years(self, company):
        # Match by date coverage, not by name: test sites may already have a
        # covering year under another name, and creating a second overlapping
        # year would fail validation.
        for probe_date in ("2025-06-15", "2026-06-15"):
            covering = frappe.get_all(
                "Fiscal Year",
                filters={
                    "year_start_date": ["<=", probe_date],
                    "year_end_date": [">=", probe_date],
                },
                pluck="name",
                limit=1,
            )
            if covering:
                fy = frappe.get_doc("Fiscal Year", covering[0])
                companies = fy.companies or []
                # Prune stale company references left by previous (failed) runs
                # so a deleted company cannot block saving this Fiscal Year.
                pruned = False
                for row in list(companies):
                    if not frappe.db.exists("Company", getattr(row, "company", None)):
                        fy.companies.remove(row)
                        pruned = True
                if pruned:
                    fy.flags.ignore_permissions = True
                    fy.save(ignore_permissions=True)
                    companies = fy.companies or []
                # An empty companies table means the year applies globally;
                # appending one company would restrict it for everyone else.
                if companies and not any(
                    getattr(row, "company", None) == company for row in companies
                ):
                    fy.append("companies", {"company": company})
                    fy.flags.ignore_permissions = True
                    fy.save(ignore_permissions=True)
                continue
            year = probe_date[:4]
            frappe.get_doc({
                "doctype": "Fiscal Year",
                "year": year,
                "year_start_date": "{0}-01-01".format(year),
                "year_end_date": "{0}-12-31".format(year),
                "companies": [{"company": company}],
            }).insert(ignore_permissions=True)
    def setUp(self):
        import uuid

        self.uid = uuid.uuid4().hex[:8]

        company_name = f"Test Company {self.uid}"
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

        # Ensure currency exchange rate exists for company currency (USD) and
        # any price-list currency (YER) used by the test environment.
        for from_currency, to_currency, rate in (("YER", "USD", 1), ("USD", "YER", 1)):
            if not frappe.db.exists("Currency Exchange", {"from_currency": from_currency, "to_currency": to_currency}):
                frappe.get_doc({
                    "doctype": "Currency Exchange",
                    "date": "2025-06-15",
                    "from_currency": from_currency,
                    "to_currency": to_currency,
                    "exchange_rate": rate,
                }).insert(ignore_permissions=True)

        # A fresh site has no Sales Person tree. Without a group root, the
        # first test-created person becomes a non-group root and the next
        # test cannot parent under it.
        if not frappe.db.exists("Sales Person", {"is_group": 1}):
            frappe.get_doc({
                "doctype": "Sales Person",
                "sales_person_name": "Test Sales Group",
                "is_group": 1,
            }).insert(ignore_permissions=True)

        sp_name = f"SP-{self.uid}"
        if not frappe.db.exists("Sales Person", sp_name):
            frappe.get_doc({
                "doctype": "Sales Person",
                "sales_person_name": sp_name,
            }).insert(ignore_permissions=True)
        self.sales_person = sp_name

        cs = frappe.get_single("Commission Settings")
        self._original_cs_enabled = getattr(cs, "enabled", None)
        self._original_cs_accounting_mode = getattr(cs, "accounting_mode", None)
        cs.enabled = 1
        cs.accounting_mode = "Subledger Until Settlement"
        cs.save(ignore_permissions=True)

        self._commission_item_created = not frappe.db.exists("Item", "Commission")
        if self._commission_item_created:
            if not frappe.db.exists("UOM", "Nos"):
                frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"}).insert(ignore_permissions=True)
            if not frappe.db.exists("Item Group", "All Item Groups"):
                frappe.get_doc({
                    "doctype": "Item Group",
                    "item_group_name": "All Item Groups",
                    "is_group": 1,
                    "parent_item_group": "",
                }).insert(ignore_permissions=True)
            frappe.get_doc({
                "doctype": "Item",
                "item_code": "Commission",
                "item_name": "Commission",
                "item_group": "All Item Groups",
                "stock_uom": "Nos",
                "is_stock_item": 0,
            }).insert(ignore_permissions=True)
        self.commission_item = frappe.db.get_value("Item", "Commission", "name")

        customer_name = f"Test Customer {self.uid}"
        if not frappe.db.exists("Customer", customer_name):
            # A fresh site has only the group root; Customer rejects a group.
            customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
            if not customer_group:
                root = frappe.db.get_value("Customer Group", {"is_group": 1}, "name")
                customer_group = frappe.get_doc({
                    "doctype": "Customer Group",
                    "customer_group_name": "Test Customer Group",
                    "parent_customer_group": root,
                    "is_group": 0,
                }).insert(ignore_permissions=True).name
            frappe.get_doc({
                "doctype": "Customer",
                "customer_name": customer_name,
                "customer_type": "Company",
                "customer_group": customer_group,
            }).insert(ignore_permissions=True)
        self.customer = customer_name

        # A fresh site may have no price list, leaving the invoice's
        # selling_price_list/price_list_currency/plc_conversion_rate empty.
        for price_list_name, selling, buying in (
            ("Standard Selling", 1, 0),
            ("Standard Buying", 0, 1),
        ):
            if not frappe.db.exists("Price List", price_list_name):
                frappe.get_doc({
                    "doctype": "Price List",
                    "price_list_name": price_list_name,
                    "selling": selling,
                    "buying": buying,
                    "currency": "USD",
                    "enabled": 1,
                }).insert(ignore_permissions=True)

        si = frappe.get_doc({
            "doctype": "Sales Invoice",
            "customer": self.customer,
            "company": self.company,
            "posting_date": "2025-06-15",
            "set_posting_time": 1,
            "currency": "USD",
            "conversion_rate": 1,
            "selling_price_list": "Standard Selling",
            "price_list_currency": "USD",
            "plc_conversion_rate": 1,
            "items": [{"item_code": self.commission_item, "qty": 1, "rate": 1000}],
        })
        si.insert(ignore_permissions=True)
        si.submit()
        self.sales_invoice = si.name

        ce = frappe.get_doc({
            "doctype": "Commission Entry",
            "sales_invoice": self.sales_invoice,
            "posting_date": "2025-06-15",
            "company": self.company,
            "beneficiary_type": "Sales Person",
            "sales_person": self.sales_person,
            "earned_commission": 1000,
            "payable_amount": 1000,
            "collection_eligible_amount": 1000,
            "commission_currency": "USD",
            "company_currency": "USD",
            "status": "Earned",
            "docstatus": 1,
        })
        ce.insert(ignore_permissions=True)
        self.commission_entry = ce.name

        supplier_name = f"SUP-{self.uid}"
        if not frappe.db.exists("Supplier", supplier_name):
            frappe.get_doc({
                "doctype": "Supplier",
                "supplier_name": supplier_name,
                "supplier_type": "Company",
            }).insert(ignore_permissions=True)
        self.supplier = supplier_name

        sett = frappe.get_doc({
            "doctype": "Commission Settlement",
            "company": self.company,
            "beneficiary_type": "Sales Person",
            "sales_person": self.sales_person,
            "supplier": self.supplier,
            "status": "Draft",
            "settlement_method": "Supplier Purchase Invoice",
            "commission_currency": "USD",
            "total_payable": 1000,
            "entries": [{
                "commission_ledger_entry": self.commission_entry,
                "amount_included": 1000,
            }],
        })
        sett.insert(ignore_permissions=True)
        sett.submit()
        self.settlement = sett.name
        frappe.db.set_value("Commission Settlement", self.settlement, "supplier", self.supplier, update_modified=False)

        self.settlement_item = frappe.db.get_value(
            "Commission Settlement Item",
            {"parent": self.settlement, "commission_ledger_entry": self.commission_entry},
            "name",
        )

        pi = frappe.get_doc({
            "doctype": "Purchase Invoice",
            "supplier": self.supplier,
            "company": self.company,
            "posting_date": "2025-06-15",
            "set_posting_time": 1,
            "currency": "USD",
            "conversion_rate": 1,
            "items": [{"item_code": self.commission_item, "qty": 1, "rate": 2000}],
        })
        pi.insert(ignore_permissions=True)
        pi.submit()
        self.purchase_invoice = pi.name

        bank_account = frappe.db.get_value(
            "Account",
            {"account_type": "Bank", "company": self.company, "is_group": 0, "disabled": 0},
            "name",
        )
        if bank_account and int(frappe.db.get_value("Account", bank_account, "is_group") or 0):
            bank_account = None
        if not bank_account:
            parent = frappe.db.get_value(
                "Account", {"account_type": "Bank", "company": self.company, "is_group": 1}, "name"
            )
            acc = frappe.get_doc(
                {
                    "doctype": "Account",
                    "account_name": f"Test Bank {self.uid}",
                    "parent_account": parent,
                    "company": self.company,
                    "account_type": "Bank",
                    "is_group": 0,
                }
            )
            acc.insert(ignore_permissions=True)
            bank_account = acc.name
        payable_account = frappe.db.get_value(
            "Account",
            {"account_type": "Payable", "company": self.company, "is_group": 0},
            "name",
        )
        if payable_account and int(frappe.db.get_value("Account", payable_account, "is_group") or 0):
            payable_account = None
        self.bank_account = bank_account
        self.payable_account = payable_account

        pe = frappe.get_doc({
            "doctype": "Payment Entry",
            "payment_type": "Pay",
            "party_type": "Supplier",
            "party": self.supplier,
            "company": self.company,
            "posting_date": "2025-06-15",
            "reference_no": "REF-001",
            "reference_date": "2025-06-15",
            "paid_amount": 1000,
            "received_amount": 1000,
            "paid_from": self.bank_account,
            "paid_to": self.payable_account,
            "target_exchange_rate": 1,
            "references": [{
                "reference_doctype": "Purchase Invoice",
                "reference_name": self.purchase_invoice,
                "allocated_amount": 1000,
            }],
        })
        pe.insert(ignore_permissions=True)
        pe.submit()
        self.payment_entry = pe.name

        self.source_row = frappe.db.get_value(
            "Payment Entry Reference",
            {"parent": self.payment_entry, "reference_name": self.purchase_invoice},
            "name",
        )

        # Enable supplier settlement matching only after the primary Payment Entry
        # has been submitted, so the on_submit hook does not auto-process it.
        frappe.db.set_value("Commission Settlement", self.settlement, {
            "settlement_document_type": "Purchase Invoice",
            "settlement_document": self.purchase_invoice,
            "settlement_method": "Supplier Purchase Invoice",
            # Complete FX snapshot. Every rate is "to-units per 1 from-unit",
            # so a same-currency (USD->USD) snapshot must be exactly 1.
            "settlement_currency": "USD",
            "settlement_fx_rate": 1,
            "settlement_fx_date": "2025-06-15",
            "settlement_fx_from_currency": "USD",
            "settlement_fx_to_currency": "USD",
            "settlement_fx_source": "Test fixture",
        }, update_modified=False)

    def _cleanup_uid_records(self, commit=False):
        uid = getattr(self, "uid", None)
        try:
            if uid:
                frappe.db.sql(
                    "DELETE FROM `tabCommission Payout Event` WHERE event_key LIKE %s",
                    (f"%{uid}%",),
                )
            # Payout events created by the settlement handler have a
            # deterministic event key without the test uid. Remove them before
            # the Commission Entry is deleted: deleting the entry reverts the
            # naming series, and the next test's entry would otherwise inherit
            # this test's payout history under the recycled name.
            for field, attr in (
                ("commission_entry", "commission_entry"),
                ("settlement", "settlement"),
                ("source_name", "payment_entry"),
            ):
                value = getattr(self, attr, None)
                if value:
                    frappe.db.delete("Commission Payout Event", {field: value})
        except Exception as _ce:
            frappe.logger().debug(frappe.get_traceback())
            try:
                frappe.db.rollback()
            except Exception as _ce2:
                frappe.logger().debug(frappe.get_traceback())

        for doctype, attr in [
            ("Payment Entry", "payment_entry"),
            ("Purchase Invoice", "purchase_invoice"),
            ("Commission Settlement", "settlement"),
            ("Commission Entry", "commission_entry"),
            ("Sales Invoice", "sales_invoice"),
        ]:
            name = getattr(self, attr, None)
            if name and frappe.db.exists(doctype, name):
                try:
                    doc = frappe.get_doc(doctype, name)
                    if getattr(doc, "docstatus", 0) == 1:
                        try:
                            doc.cancel()
                        except Exception as _ce:
                            frappe.logger().debug(frappe.get_traceback())
                    frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
                except Exception as _ce:
                    frappe.logger().debug(frappe.get_traceback())

        # second payment entry if created
        pe2 = getattr(self, "payment_entry_2", None)
        if pe2 and frappe.db.exists("Payment Entry", pe2):
            try:
                doc = frappe.get_doc("Payment Entry", pe2)
                if getattr(doc, "docstatus", 0) == 1:
                    try:
                        doc.cancel()
                    except Exception as _ce:
                        frappe.logger().debug(frappe.get_traceback())
                frappe.delete_doc("Payment Entry", pe2, ignore_permissions=True, force=True)
            except Exception as _ce:
                frappe.logger().debug(frappe.get_traceback())

        for doctype, attr in [
            ("Supplier", "supplier"),
            ("Customer", "customer"),
            ("Sales Person", "sales_person"),
            ("Company", "company"),
        ]:
            name = getattr(self, attr, None)
            if name and frappe.db.exists(doctype, name):
                try:
                    frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
                except Exception as _ce:
                    frappe.logger().debug(frappe.get_traceback())

        try:
            cs = frappe.get_single("Commission Settings")
            if getattr(self, "_original_cs_enabled", None) is not None:
                cs.enabled = self._original_cs_enabled
            if getattr(self, "_original_cs_accounting_mode", None) is not None:
                cs.accounting_mode = self._original_cs_accounting_mode
            cs.save(ignore_permissions=True)
        except Exception as _ce:
            frappe.logger().debug(frappe.get_traceback())

        if getattr(self, "_commission_item_created", False):
            try:
                if frappe.db.exists("Item", "Commission"):
                    frappe.delete_doc("Item", "Commission", ignore_permissions=True, force=True)
            except Exception as _ce:
                frappe.logger().debug(frappe.get_traceback())

        if commit:
            try:
                frappe.db.commit()
            except Exception as _ce:
                frappe.logger().debug(frappe.get_traceback())
                try:
                    frappe.db.rollback()
                except Exception as _ce2:
                    frappe.logger().debug(frappe.get_traceback())

    def tearDown(self):
        self._cleanup_uid_records()

    # ------------------------------------------------------------------
    # Test 3: Multiple settlements matched to one PI -> validation error
    # ------------------------------------------------------------------
    def test_multiple_settlements_same_pi_raises(self):
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            process_supplier_payment_entry,
        )

        # Create a second Commission Entry with its own available balance, so
        # the second settlement is not rejected for exhausting CE1.
        ce2 = frappe.get_doc({
            "doctype": "Commission Entry",
            "sales_invoice": self.sales_invoice,
            "posting_date": "2025-06-15",
            "company": self.company,
            "beneficiary_type": "Sales Person",
            "sales_person": self.sales_person,
            "earned_commission": 1000,
            "payable_amount": 1000,
            "collection_eligible_amount": 1000,
            "commission_currency": "USD",
            "company_currency": "USD",
            "status": "Earned",
            "docstatus": 1,
        })
        ce2.insert(ignore_permissions=True)
        ce2_name = ce2.name

        # Create a second submitted settlement linked to the same PI.
        sett2 = frappe.get_doc({
            "doctype": "Commission Settlement",
            "company": self.company,
            "beneficiary_type": "Sales Person",
            "sales_person": self.sales_person,
            "supplier": self.supplier,
            "status": "Draft",
            "settlement_method": "Supplier Purchase Invoice",
            "commission_currency": "USD",
            "total_payable": 1000,
            "entries": [{
                "commission_ledger_entry": ce2_name,
                "amount_included": 1000,
            }],
        })
        sett2.insert(ignore_permissions=True)
        sett2.submit()
        sett2_name = sett2.name
        frappe.db.set_value("Commission Settlement", sett2_name, {
            "settlement_document_type": "Purchase Invoice",
            "settlement_document": self.purchase_invoice,
            "settlement_method": "Supplier Purchase Invoice",
        }, update_modified=False)
        # Ensure supplier linkage.
        frappe.db.set_value("Commission Settlement", sett2_name, "supplier", self.supplier, update_modified=False)

        try:
            with self.assertRaises(frappe.ValidationError) as ctx:
                process_supplier_payment_entry(self.payment_entry)
            self.assertIn("Multiple submitted Commission Settlements", str(ctx.exception))
        finally:
            # cleanup second settlement
            try:
                if frappe.db.exists("Commission Settlement", sett2_name):
                    d = frappe.get_doc("Commission Settlement", sett2_name)
                    if getattr(d, "docstatus", 0) == 1:
                        d.cancel()
                    frappe.delete_doc("Commission Settlement", sett2_name, ignore_permissions=True, force=True)
            except Exception as _ce:
                frappe.log_error(
                    frappe.get_traceback(),
                    f"Test cleanup failed: Commission Settlement {sett2_name}",
                )
            # cleanup second commission entry
            try:
                if frappe.db.exists("Commission Entry", ce2_name):
                    d = frappe.get_doc("Commission Entry", ce2_name)
                    if getattr(d, "docstatus", 0) == 1:
                        d.cancel()
                    frappe.delete_doc("Commission Entry", ce2_name, ignore_permissions=True, force=True)
            except Exception as _ce:
                frappe.log_error(
                    frappe.get_traceback(),
                    f"Test cleanup failed: Commission Entry {ce2_name}",
                )

    # ------------------------------------------------------------------
    # Test 4: Database failure during settlement matching -> transaction fails
    # ------------------------------------------------------------------
    def test_db_failure_during_settlement_matching_fails(self):
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            process_supplier_payment_entry,
        )

        import sales_commission_management.sales_commission_management.payout.supplier_payment as sp_mod

        original_get_all = frappe.get_all

        def boom(*a, **k):
            raise RuntimeError("simulated db failure")

        frappe.get_all = boom
        try:
            with self.assertRaises(RuntimeError) as ctx:
                process_supplier_payment_entry(self.payment_entry)
            self.assertIn("simulated db failure", str(ctx.exception))
        finally:
            frappe.get_all = original_get_all

    # ------------------------------------------------------------------
    # Test 5: Fully reconciled existing payout events -> idempotent skip
    # ------------------------------------------------------------------
    def test_idempotent_skip_fully_reconciled(self):
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            process_supplier_payment_entry,
        )

        created1 = process_supplier_payment_entry(self.payment_entry)
        self.assertTrue(created1)

        # Second call should skip (idempotent) and return empty list.
        created2 = process_supplier_payment_entry(self.payment_entry)
        self.assertEqual(created2, [])

    # ------------------------------------------------------------------
    # Test 6: Partial / inconsistent existing payout history -> transaction fails
    # ------------------------------------------------------------------
    def test_partial_existing_payout_history_fails(self):
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            process_supplier_payment_entry,
        )

        # First process to create events.
        process_supplier_payment_entry(self.payment_entry)

        # Tamper an event amount to make history inconsistent.
        ev_name = frappe.db.get_value(
            "Commission Payout Event",
            {"source_name": self.payment_entry, "source_row": self.source_row, "docstatus": 1},
            "name",
        )
        self.assertIsNotNone(ev_name)
        frappe.db.set_value("Commission Payout Event", ev_name, "source_amount", 999, update_modified=False)

        with self.assertRaises(frappe.ValidationError) as ctx:
            process_supplier_payment_entry(self.payment_entry)
        self.assertIn("do not fully reconcile", str(ctx.exception))

    # ------------------------------------------------------------------
    # Test 7: Non-Payout event sharing same source identity -> excluded
    # ------------------------------------------------------------------
    def test_non_payout_event_excluded_from_aggregate(self):
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            process_supplier_payment_entry,
        )
        from sales_commission_management.sales_commission_management.payout.lifecycle import (
            create_and_submit_payout_event,
        )

        # Create and submit a non-Payout (Manual Adjustment) event sharing the
        # same source identity, so it must be excluded from the Payout
        # aggregate.
        extra_key = f"nonpayout-{self.uid}"
        extra_data = {
            "event_key": extra_key,
            "event_type": "Manual Adjustment",
            "posting_date": "2025-06-15",
            "evidence_level": "ERP Payment Voucher",
            "settlement": self.settlement,
            "settlement_item": self.settlement_item,
            "commission_entry": self.commission_entry,
            "company": self.company,
            "beneficiary_type": "Sales Person",
            "beneficiary": self.sales_person,
            "source_doctype": "Payment Entry",
            "source_name": self.payment_entry,
            "source_row": self.source_row,
            "source_currency": "USD",
            "source_amount": 123,
            "settlement_currency": "USD",
            "settlement_amount": 123,
            "commission_currency": "USD",
            "commission_amount": 123,
            "company_currency": "USD",
            "company_amount": 123,
        }
        manual_event = create_and_submit_payout_event(extra_data)
        self.assertTrue(manual_event)
        manual_doc = frappe.get_doc("Commission Payout Event", manual_event)
        self.assertEqual(manual_doc.docstatus, 1)

        created = process_supplier_payment_entry(self.payment_entry)
        self.assertTrue(created)

    # ------------------------------------------------------------------
    # Concurrency: two Payment Entries same settlement -> no overpayment
    # ------------------------------------------------------------------
    def test_concurrent_supplier_payments_no_overpayment_mariadb(self):
        if frappe.db.db_type != "mariadb":
            self.skipTest("MariaDB locking reads required for concurrency test")

        import threading

        import sales_commission_management.sales_commission_management.payout.supplier_payment as sp_mod
        from sales_commission_management.sales_commission_management.payout.supplier_payment import (
            process_supplier_payment_entry,
        )

        # Create a second payment entry paying the same settlement. Suppress the
        # automatic supplier-payout hook while submitting, so the test can drive
        # the handler explicitly.
        import sales_commission_management.sales_commission_management.payout.supplier_payment as _sp_mod

        _orig_handler = _sp_mod.process_supplier_payment_entry
        _sp_mod.process_supplier_payment_entry = lambda *a, **k: []
        try:
            pe2 = frappe.get_doc({
                "doctype": "Payment Entry",
                "payment_type": "Pay",
                "party_type": "Supplier",
                "party": self.supplier,
                "company": self.company,
                "posting_date": "2025-06-15",
                "reference_no": f"REF-{self.uid}-2",
                "reference_date": "2025-06-15",
                "paid_amount": 1000,
                "received_amount": 1000,
                "paid_from": self.bank_account,
                "paid_to": self.payable_account,
                "target_exchange_rate": 1,
                "references": [{
                    "reference_doctype": "Purchase Invoice",
                    "reference_name": self.purchase_invoice,
                    "allocated_amount": 1000,
                }],
            })
            pe2.insert(ignore_permissions=True)
            pe2.submit()
        finally:
            _sp_mod.process_supplier_payment_entry = _orig_handler
        self.payment_entry_2 = pe2.name

        frappe.db.commit()

        site = frappe.local.site
        primary = frappe.local.db

        results = [None, None]
        errors = [None, None]
        # Synchronize both workers immediately before the settlement lock is
        # acquired, so both establish ordinary-read snapshots first.
        ready_barrier = threading.Barrier(2)
        lock_barrier = threading.Barrier(2)
        ready_event = threading.Event()
        start_event = threading.Event()

        # Install the barrier wrapper once, in the main thread.
        original_lock = sp_mod.lock_commission_settlements

        def locking_with_barrier(settlement_names):
            lock_barrier.wait(timeout=30)
            return original_lock(settlement_names)

        sp_mod.lock_commission_settlements = locking_with_barrier

        def worker(idx, pe_name):
            try:
                frappe.init(site=site)
                frappe.connect()
                frappe.set_user("Administrator")

                ready_barrier.wait(timeout=30)
                ready_event.set()
                start_event.wait(timeout=30)
                created = process_supplier_payment_entry(pe_name)
                frappe.db.commit()
                results[idx] = created
            except Exception as exc:
                errors[idx] = exc
                try:
                    frappe.db.rollback()
                except Exception as _ce:
                    frappe.log_error(
                        frappe.get_traceback(),
                        "Test cleanup failed",
                    )
            finally:
                try:
                    frappe.local.db.close()
                except Exception as _ce:
                    frappe.log_error(
                        frappe.get_traceback(),
                        "Test cleanup failed",
                    )

        t0 = threading.Thread(target=worker, args=(0, self.payment_entry), daemon=True)
        t1 = threading.Thread(target=worker, args=(1, self.payment_entry_2), daemon=True)
        t0.start()
        t1.start()
        try:
            if not ready_event.wait(timeout=30):
                raise RuntimeError("Worker threads did not become ready")
            # Ensure both workers cleared the ready barrier.
            start_event.set()
            t0.join(timeout=60)
            t1.join(timeout=60)
            self.assertFalse(t0.is_alive(), "worker 0 did not terminate")
            self.assertFalse(t1.is_alive(), "worker 1 did not terminate")

            frappe.local.db = primary

            # Both Payment Entries can complete. The settlement lock allows
            # only one to consume commission; the other may pay the remaining
            # Purchase Invoice balance without creating another payout event.
            successes = [r for r in results if r]
            failures = [e for e in errors if e is not None]
            self.assertEqual(len(successes), 1, "Only one worker may create commission payout events.")
            self.assertEqual(len(failures), 0, "Both valid Payment Entries should complete.")
            completed = [r for r in results if r is not None]
            self.assertEqual(len(completed), 2, "Both Payment Entry handlers must complete.")

            # Query the submitted payout ledger: net total must not exceed the
            # settlement balance.
            ledger_rows = frappe.db.sql(
                "SELECT COALESCE(SUM(settlement_amount), 0) "
                "FROM `tabCommission Payout Event` "
                "WHERE settlement = %s AND docstatus = 1 AND event_type = 'Payout'",
                (self.settlement,),
                as_list=True,
            )
            net_total = float(ledger_rows[0][0]) if ledger_rows else 0.0
            self.assertLessEqual(
                net_total, 1000.0 + 1e-9,
                "Payout ledger net total exceeds settlement balance.",
            )

        finally:
            start_event.set()
            t0.join(timeout=30)
            t1.join(timeout=30)
            frappe.local.db = primary
            sp_mod.lock_commission_settlements = original_lock
            try:
                frappe.db.sql("DELETE FROM `tabCommission Payout Event` WHERE source_name IN (%s, %s)", (self.payment_entry, self.payment_entry_2))
                frappe.db.commit()
            except Exception as _ce:
                frappe.logger().debug(frappe.get_traceback())
                try:
                    frappe.db.rollback()
                except Exception as _ce:
                    frappe.log_error(
                        frappe.get_traceback(),
                        "Test cleanup failed",
                    )
            try:
                self._cleanup_uid_records(commit=True)
            except Exception as _ce:
                frappe.logger().debug(frappe.get_traceback())
                try:
                    frappe.db.rollback()
                except Exception as _ce:
                    frappe.log_error(
                        frappe.get_traceback(),
                        "Test cleanup failed",
                    )



class TestSupplierPaymentRoundingAndOverpayment(IntegrationTestCase):
    """A rounded/overpaid PI must not increase commission attribution."""

    def _item(self):
        return {
            "item": "CS-ITEM-ROUNDING",
            "settlement_amount": 19985.13,
            "company_amount": 19985.13,
            "commission_to_company_rate": 1.0,
            "previously_paid": 0,
        }

    def test_erpnext_purchase_invoice_whole_unit_rounding(self):
        result = allocate_supplier_payment_across_items(
            payment_allocation=143.00,
            source_allocation=20048.60,
            target_exchange_rate=1.0,
            settlement_fx_rate=140.20,
            items=[self._item()],
        )
        self.assertEqual(len(result), 1)
        payout = result[0]
        self.assertAlmostEqual(payout["settlement_amount"], 142.55, places=2)
        self.assertAlmostEqual(payout["commission_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["company_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["source_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["excess_settlement_amount"], 0.45, places=2)
        self.assertAlmostEqual(payout["excess_company_amount"], 63.47, places=2)
        self.assertAlmostEqual(payout["excess_source_amount"], 63.47, places=2)
        self.assertLessEqual(len(payout["excess_reason"]), 140)
        self.assertIn("rounding", payout["excess_reason"].lower())

    def test_genuine_supplier_overpayment_is_not_commission(self):
        result = allocate_supplier_payment_across_items(
            payment_allocation=150.00,
            source_allocation=21030.00,
            target_exchange_rate=1.0,
            settlement_fx_rate=140.20,
            items=[self._item()],
        )
        payout = result[0]
        self.assertAlmostEqual(payout["settlement_amount"], 142.55, places=2)
        self.assertAlmostEqual(payout["commission_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["company_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["excess_settlement_amount"], 7.45, places=2)
        self.assertAlmostEqual(payout["excess_company_amount"], 1044.87, places=2)
        self.assertAlmostEqual(payout["excess_source_amount"], 1044.87, places=2)

    def test_exact_commission_payment_has_no_excess(self):
        result = allocate_supplier_payment_across_items(
            payment_allocation=142.55,
            source_allocation=19985.13,
            target_exchange_rate=1.0,
            settlement_fx_rate=140.20,
            items=[self._item()],
        )
        payout = result[0]
        self.assertAlmostEqual(payout["commission_amount"], 19985.13, places=2)
        self.assertEqual(payout["excess_source_amount"], 0)
        self.assertEqual(payout["excess_settlement_amount"], 0)
        self.assertEqual(payout["excess_company_amount"], 0)

class TestThreeCurrencyAllocation(IntegrationTestCase):
    """Regression: three distinct currencies (settlement != commission != company)
    must reconcile in all four currencies, pivoting per item through the
    commission-to-company rate.
    """

    def test_three_currency_allocation_reconciles(self):
        items = [
            {
                "item": "A",
                "settlement_amount": 100,
                "previously_paid": 0,
                "company_amount": 100,
                "commission_to_company_rate": 0.80,
            },
            {
                "item": "B",
                "settlement_amount": 200,
                "previously_paid": 0,
                "company_amount": 200,
                "commission_to_company_rate": 0.75,
            },
        ]
        payment_allocation = 240
        source_allocation = 204
        target_exchange_rate = 1.0
        settlement_fx_rate = 0.85

        res = allocate_supplier_payment_across_items(
            payment_allocation=payment_allocation,
            source_allocation=source_allocation,
            target_exchange_rate=target_exchange_rate,
            settlement_fx_rate=settlement_fx_rate,
            items=items,
        )

        self.assertEqual(len(res), 2)

        total_sett = sum(r["settlement_amount"] + r["excess_settlement_amount"] for r in res)
        total_src = sum(r["source_amount"] for r in res)
        total_comm = sum(r["commission_amount"] for r in res)
        total_comp = sum(r["company_amount"] for r in res)

        self.assertAlmostEqual(total_sett, payment_allocation, places=2)
        self.assertAlmostEqual(total_src, source_allocation, places=2)
        self.assertAlmostEqual(total_comp, source_allocation * target_exchange_rate, places=2)

        item_company = [100.0, 200.0]
        item_c2c = [0.80, 0.75]
        comm_balances = [c / r for c, r in zip(item_company, item_c2c)]
        sett_balances = [c / settlement_fx_rate for c in item_company]
        total_comm_rem = sum(comm_balances)
        total_sett_rem = sum(sett_balances)
        expected_comm_total = payment_allocation * (total_comm_rem / total_sett_rem)
        self.assertAlmostEqual(total_comm, expected_comm_total, places=2)

        for r in res:
            self.assertGreater(r["commission_amount"], 0)
            self.assertGreater(r["company_amount"], 0)

class TestERPNextRoundingExcess(IntegrationTestCase):
    """Regression: with disable_rounded_total=1 the PI amount stays unrounded.
    The conversion-precision difference (e.g. 0.38 YER) must be tracked as
    non-commission excess, never as commission."""

    def test_disable_rounded_total_pi_conversion_difference(self):
        result = allocate_supplier_payment_across_items(
            payment_allocation=142.55,
            source_allocation=19985.51,
            target_exchange_rate=1.0,
            settlement_fx_rate=140.20,
            items=[{
                "item": "CS-ITEM-FXDIFF",
                "settlement_amount": 19985.13,
                "company_amount": 19985.13,
                "commission_to_company_rate": 1.0,
                "previously_paid": 0,
            }],
        )
        self.assertEqual(len(result), 1)
        payout = result[0]
        self.assertAlmostEqual(payout["commission_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["company_amount"], 19985.13, places=2)
        self.assertAlmostEqual(payout["settlement_amount"], 142.5473, places=2)
        self.assertAlmostEqual(payout["excess_company_amount"], 0.38, places=2)
        self.assertAlmostEqual(payout["excess_source_amount"], 0.38, places=2)
        self.assertLessEqual(len(payout["excess_reason"]), 140)
        self.assertIn("rounding", payout["excess_reason"].lower())
        self.assertAlmostEqual(
            payout["settlement_amount"] + payout["excess_settlement_amount"],
            142.55, places=2,
        )

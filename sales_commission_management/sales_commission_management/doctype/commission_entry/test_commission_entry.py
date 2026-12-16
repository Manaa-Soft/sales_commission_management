import unittest
from types import SimpleNamespace

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _event_key,
    _item_group_path,
    _load_invoice_attribution,
    _freeze_invoice_attribution,
    reconcile_return_cancellation,
    _compute_refresh_target_eligible,
    _METRIC_TO_BASIS,
    _calculate_basis,
)
from sales_commission_management.sales_commission_management.doctype.commission_rule.commission_rule import (
    _BASIS_TO_CALCULATION_BASIS,
    synchronise_rule_basis_fields,
)


class TestCommissionEngine(IntegrationTestCase):
    def test_item_group_path(self):
        # basic smoke: function returns a list
        result = _item_group_path(None)
        self.assertIsInstance(result, list)

    def test_event_key_uniqueness(self):
        k1 = _event_key(
            "Sales Invoice",
            "SI-001",
            "row1",
            "PLAN-1",
            "INTERNAL",
            "Sales Person",
            "SP-1",
            "Invoice Earned",
        )
        k2 = _event_key(
            "Sales Invoice",
            "SI-001",
            "row1",
            "PLAN-1",
            "INTERNAL",
            "Sales Person",
            "SP-1",
            "Invoice Earned",
        )
        self.assertEqual(k1, k2)
        k3 = _event_key(
            "Sales Invoice",
            "SI-001",
            "row1",
            "PLAN-1",
            "INTERNAL",
            "Sales Person",
            "SP-1",
            "Return Adjustment",
        )
        self.assertNotEqual(k1, k3)

    def test_reconcile_function_callable(self):
        self.assertTrue(callable(reconcile_return_cancellation))

    def test_attribution_helpers_callable(self):
        self.assertTrue(callable(_freeze_invoice_attribution))
        self.assertTrue(callable(_load_invoice_attribution))

    def test_refresh_target_eligible_positive(self):
        # Ordinary positive entry tracks accrued, capped at earned.
        self.assertEqual(_compute_refresh_target_eligible(100, 100, False), 100)
        self.assertEqual(_compute_refresh_target_eligible(100, 40, False), 40)
        self.assertEqual(_compute_refresh_target_eligible(100, 0, False), 0)
        self.assertEqual(_compute_refresh_target_eligible(100, -5, False), 0)

    def test_refresh_target_eligible_return_fully_accrued(self):
        # Fully accrued return adjustment preserves negative eligibility.
        self.assertEqual(_compute_refresh_target_eligible(-100, -100, True), -100)

    def test_refresh_target_eligible_return_partially_accrued(self):
        # Partially accrued return adjustment capped by accrued.
        self.assertEqual(_compute_refresh_target_eligible(-100, -40, True), -40)

    def test_refresh_target_eligible_return_zero_accrual(self):
        # Return adjustment with zero accrual yields zero eligibility.
        self.assertEqual(_compute_refresh_target_eligible(-100, 0, True), 0)

    def test_refresh_target_eligible_return_not_over_negative(self):
        # Accrued more negative than earned is capped at earned.
        self.assertEqual(_compute_refresh_target_eligible(-40, -100, True), -40)

    def test_metric_to_basis_mapping(self):
        self.assertEqual(_METRIC_TO_BASIS["Net Sales"], "Net Total")
        self.assertEqual(_METRIC_TO_BASIS["Gross Profit"], "Gross Profit")
        self.assertEqual(_METRIC_TO_BASIS["Net Profit"], "Net Profit")
        self.assertEqual(_METRIC_TO_BASIS["Collected Net Sales"], "Net Total")

    def test_metric_to_basis_no_collapse(self):
        # Net Profit and Gross Profit must remain distinct so historical
        # aggregation cannot silently mix them.
        self.assertNotEqual(
            _METRIC_TO_BASIS["Net Profit"], _METRIC_TO_BASIS["Gross Profit"]
        )

    def test_sync_helper_net_profit(self):
        # Net Profit basis is intentionally blocked until item-level direct
        # expense/overhead allocation is implemented.
        import frappe

        row = type("Row", (), {})()
        row.basis = "Net Profit"
        row.calculation_basis = "Net Sales"
        with self.assertRaises(frappe.ValidationError):
            synchronise_rule_basis_fields(row)

    def test_sync_helper_gross_profit(self):
        row = type("Row", (), {})()
        row.basis = "Gross Profit"
        row.calculation_basis = "Net Sales"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Gross Profit")
        self.assertEqual(row.calculation_basis, "Gross Profit")

    def test_sync_helper_fixed_amount(self):
        row = type("Row", (), {})()
        row.basis = "Fixed Amount"
        row.calculation_basis = None
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.basis, "Fixed Amount")
        self.assertEqual(row.calculation_basis, "Fixed")

    def test_sync_helper_calculation_basis_backfills_basis(self):
        # Net Profit is rejected regardless of which field carries it.
        import frappe

        row = type("Row", (), {})()
        row.basis = None
        row.calculation_basis = "Net Profit"
        with self.assertRaises(frappe.ValidationError):
            synchronise_rule_basis_fields(row)

    def test_sync_helper_legacy_quantity_preserved(self):
        # Legacy Quantity calculation_basis is preserved; basis defaults to
        # Net Total (explicit compatibility policy, Phase A.1.1).
        row = type("Row", (), {})()
        row.basis = None
        row.calculation_basis = "Quantity"
        synchronise_rule_basis_fields(row)
        self.assertEqual(row.calculation_basis, "Quantity")
        self.assertEqual(row.basis, "Net Total")

    def test_sync_helper_conflict_prefers_basis(self):
        # Net Profit is rejected even when conflicting with another basis.
        import frappe

        row = type("Row", (), {})()
        row.basis = "Net Profit"
        row.calculation_basis = "Gross Profit"
        with self.assertRaises(frappe.ValidationError):
            synchronise_rule_basis_fields(row)

    def test_basis_to_calculation_mapping_complete(self):
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Net Total"], "Net Sales")
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Net Profit"], "Net Profit")
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Gross Profit"], "Gross Profit")
        self.assertEqual(_BASIS_TO_CALCULATION_BASIS["Fixed Amount"], "Fixed")

    def test_submitted_entry_rejects_target_snapshot_field_changes(self):
        """Phase 1: all four target snapshot fields must be immutable after submit."""
        import frappe
        from frappe.utils import nowdate

        company = frappe.db.get_value("Company", {}, "name")
        if not company:
            self.skipTest("No Company available for integration test")

        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "company": company,
                "event_type": "Invoice Earned",
                "posting_date": nowdate(),
                "target_net_sales_company_amount": 1000,
                "target_cogs_company_amount": 600,
                "target_gross_profit_company_amount": 400,
                "beneficiary_allocation_pct": 100,
            }
        )
        entry.insert(ignore_permissions=True)
        entry.submit()

        original_values = {
            "target_net_sales_company_amount": 1000,
            "target_cogs_company_amount": 600,
            "target_gross_profit_company_amount": 400,
            "beneficiary_allocation_pct": 100,
        }
        for fieldname, original in original_values.items():
            mutated = {
                "target_net_sales_company_amount": 900,
                "target_cogs_company_amount": 500,
                "target_gross_profit_company_amount": 300,
                "beneficiary_allocation_pct": 70,
            }[fieldname]
            submitted = frappe.get_doc("Commission Entry", entry.name)
            submitted.set(fieldname, mutated)
            with self.assertRaises(frappe.ValidationError, msg=fieldname):
                submitted.save(ignore_permissions=True)

            reloaded = frappe.get_doc("Commission Entry", entry.name)
            self.assertEqual(reloaded.get(fieldname), original, msg=fieldname)

    def test_resolve_posted_cost_is_row_specific_for_duplicate_item_codes(self):
        """Duplicate item codes on one invoice must not share SLE cost across rows."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _resolve_posted_cost,
        )

        # update_stock=1 models SI-posted SLE path (ERPNext parity: non-update_stock
        # SI without DN link uses DN aggregate by si_detail, not SI SLE).
        item_a = SimpleNamespace(
            name="SII-A",
            item_code="ITEM-A",
            parent="SINV-1",
            source_doctype="Sales Invoice",
            update_stock=1,
            warehouse="WH-1",
            stock_qty=2,
        )
        item_b = SimpleNamespace(
            name="SII-B",
            item_code="ITEM-A",
            parent="SINV-1",
            source_doctype="Sales Invoice",
            update_stock=1,
            warehouse="WH-1",
            stock_qty=1,
        )

        def fake_get_all(doctype, filters=None, fields=None, **kwargs):
            if doctype != "Stock Ledger Entry":
                return []
            # New resolver uses ERPNext-style SLE stream (company/item/warehouse) and
            # resolves row identity by (voucher_type, voucher_no, voucher_detail_no).
            # Stream is desc by posting_datetime/creation; previous row provides
            # previous_stock_value (ERPNext Gross Profit parity).
            if (filters or {}).get("company") == "Test Co" and (filters or {}).get("item_code") == "ITEM-A":
                return [
                    {
                        "name": "SLE-A",
                        "voucher_type": "Sales Invoice",
                        "voucher_no": "SINV-1",
                        "voucher_detail_no": "SII-A",
                        "stock_value_difference": -600,
                        "actual_qty": -2,
                        "stock_value": 400,
                        "posting_datetime": "2026-01-02 00:00:00",
                        "creation": "2026-01-02 00:00:01",
                    },
                    {
                        "name": "SLE-PREV-A",
                        "voucher_type": "Purchase Receipt",
                        "voucher_no": "PR-1",
                        "voucher_detail_no": "PRI-1",
                        "stock_value_difference": 1000,
                        "actual_qty": 5,
                        "stock_value": 1000,
                        "posting_datetime": "2026-01-01 00:00:00",
                        "creation": "2026-01-01 00:00:02",
                    },
                    {
                        "name": "SLE-B",
                        "voucher_type": "Sales Invoice",
                        "voucher_no": "SINV-1",
                        "voucher_detail_no": "SII-B",
                        "stock_value_difference": -400,
                        "actual_qty": -1,
                        "stock_value": 0,
                        "posting_datetime": "2026-01-01 00:00:00",
                        "creation": "2026-01-01 00:00:01",
                    },
                    {
                        "name": "SLE-PREV-B",
                        "voucher_type": "Purchase Receipt",
                        "voucher_no": "PR-0",
                        "voucher_detail_no": "PRI-0",
                        "stock_value_difference": 400,
                        "actual_qty": 2,
                        "stock_value": 400,
                        "posting_datetime": "2025-12-31 00:00:00",
                        "creation": "2025-12-31 00:00:01",
                    },
                ]
            return []

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value",
            return_value=1,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value",
            side_effect=lambda *args, **kwargs: None,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
            side_effect=fake_get_all,
        ):
            cost_a = _resolve_posted_cost(item_a, "Test Co", "USD")
            cost_b = _resolve_posted_cost(item_b, "Test Co", "USD")

        self.assertEqual(cost_a, 600.0)
        self.assertEqual(cost_b, 400.0)

    def test_resolve_posted_cost_dn_row_mapping_is_specific(self):
        """DN-linked SI rows must resolve COGS by corresponding DN item row."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _resolve_posted_cost,
        )

        item_a = SimpleNamespace(
            name="SII-A",
            item_code="ITEM-A",
            parent="SINV-1",
            source_doctype="Sales Invoice",
            dn_detail="DNI-A",
            delivery_note="DN-1",
            delivered_warehouse="WH-1",
            stock_qty=2,
        )
        item_b = SimpleNamespace(
            name="SII-B",
            item_code="ITEM-A",
            parent="SINV-1",
            source_doctype="Sales Invoice",
            dn_detail="DNI-B",
            delivery_note="DN-1",
            delivered_warehouse="WH-1",
            stock_qty=1,
        )

        def fake_get_all(doctype, filters=None, fields=None, **kwargs):
            if doctype != "Stock Ledger Entry":
                return []
            # SLE stream query is by company/item/warehouse; row identity is resolved
            # from the returned rows' (voucher_type, voucher_no, voucher_detail_no).
            # Include previous-stock-value rows for ERPNext Gross Profit parity.
            if (filters or {}).get("company") == "Test Co" and (filters or {}).get("item_code") == "ITEM-A":
                self.assertEqual(filters.get("warehouse"), "WH-1")
                return [
                    {
                        "name": "SLE-A",
                        "voucher_type": "Delivery Note",
                        "voucher_no": "DN-1",
                        "voucher_detail_no": "DNI-A",
                        "stock_value_difference": -600,
                        "actual_qty": -2,
                        "stock_value": 400,
                        "posting_datetime": "2026-01-02 00:00:00",
                        "creation": "2026-01-02 00:00:01",
                    },
                    {
                        "name": "SLE-PREV-A",
                        "voucher_type": "Purchase Receipt",
                        "voucher_no": "PR-1",
                        "voucher_detail_no": "PRI-1",
                        "stock_value_difference": 1000,
                        "actual_qty": 5,
                        "stock_value": 1000,
                        "posting_datetime": "2026-01-01 00:00:00",
                        "creation": "2026-01-01 00:00:02",
                    },
                    {
                        "name": "SLE-B",
                        "voucher_type": "Delivery Note",
                        "voucher_no": "DN-1",
                        "voucher_detail_no": "DNI-B",
                        "stock_value_difference": -400,
                        "actual_qty": -1,
                        "stock_value": 0,
                        "posting_datetime": "2026-01-01 00:00:00",
                        "creation": "2026-01-01 00:00:01",
                    },
                    {
                        "name": "SLE-PREV-B",
                        "voucher_type": "Purchase Receipt",
                        "voucher_no": "PR-0",
                        "voucher_detail_no": "PRI-0",
                        "stock_value_difference": 400,
                        "actual_qty": 2,
                        "stock_value": 400,
                        "posting_datetime": "2025-12-31 00:00:00",
                        "creation": "2025-12-31 00:00:01",
                    },
                ]
            return []

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value",
            return_value=1,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value",
            side_effect=lambda *args, **kwargs: None,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
            side_effect=fake_get_all,
        ):
            self.assertEqual(_resolve_posted_cost(item_a, "Test Co", "USD"), 600.0)
            self.assertEqual(_resolve_posted_cost(item_b, "Test Co", "USD"), 400.0)

    def test_resolve_posted_cost_returns_none_when_dn_row_mapping_unreliable(self):
        """If DN mapping cannot be established reliably, COGS must not be guessed."""
        from types import SimpleNamespace
        from unittest.mock import patch

        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            _resolve_posted_cost,
        )

        item = SimpleNamespace(name="SII-A", item_code="ITEM-A", parent="SINV-1")

        with patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_cached_value",
            return_value=1,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.db.get_value",
            side_effect=lambda doctype, name, field=None, *args, **kwargs: "DN-1"
            if doctype == "Sales Invoice" and field == "delivery_note"
            else None,
        ), patch(
            "sales_commission_management.sales_commission_management.target_performance.frappe.get_all",
            return_value=[{"stock_value_difference": -1000, "actual_qty": -3}],
        ) as mock_get_all:
            self.assertIsNone(_resolve_posted_cost(item, "Test Co", "USD"))
            mock_get_all.assert_not_called()


class TestCommissionCurrencyResolution(unittest.TestCase):
    """Fixed Currency must resolve the plan's currency, not company currency."""

    def _resolve(self, policy, plan_currency=None, company_currency="YER", txn_currency="YER", exchange_rate=1.0):
        from types import SimpleNamespace
        from unittest.mock import patch

        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        plan = SimpleNamespace(
            commission_currency_policy=policy, commission_currency=plan_currency
        )
        doc = SimpleNamespace(currency=txn_currency, posting_date="2026-01-01")
        with patch("erpnext.setup.utils.get_exchange_rate", return_value=0.5):
            return ce._resolve_commission_currency(
                plan, doc, company_currency, txn_currency, exchange_rate
            )

    def test_company_currency_policy(self):
        self.assertEqual(self._resolve("Company Currency"), ("YER", 1.0))

    def test_transaction_currency_policy(self):
        self.assertEqual(
            self._resolve("Transaction Currency", txn_currency="USD", exchange_rate=2.5),
            ("USD", 2.5),
        )

    def test_fixed_currency_policy_uses_plan_currency_and_real_rate(self):
        self.assertEqual(
            self._resolve("Fixed Currency", plan_currency="USD"),
            ("USD", 0.5),
        )

    def test_fixed_currency_without_plan_currency_falls_back(self):
        # Legacy rows may predate the plan field; the fallback is explicit.
        self.assertEqual(
            self._resolve("Fixed Currency", plan_currency=None), ("YER", 1.0)
        )


class TestCommissionEntryAuthority(unittest.TestCase):
    """The earning ledger only accepts trusted sources or approved adjustments."""

    def _entry(self, **fields):
        from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
            CommissionEntry,
        )

        entry = CommissionEntry.__new__(CommissionEntry)
        for key, value in fields.items():
            setattr(entry, key, value)
        return entry

    def _validate(self, entry, generation=True):
        import frappe
        from unittest.mock import patch

        flags = frappe._dict(
            in_test=True,
            enforce_commission_entry_authority=True,
            in_commission_generation=generation,
        )
        with patch.object(frappe, "flags", flags):
            entry._validate_entry_authority()

    def test_missing_source_identity_is_rejected(self):
        import frappe

        entry = self._entry(event_type="Invoice Earned", source_doctype="Sales Invoice")
        with self.assertRaises(frappe.ValidationError):
            self._validate(entry)

    def test_real_source_reference_is_accepted(self):
        import frappe
        from unittest.mock import patch

        entry = self._entry(
            event_type="Invoice Earned",
            source_doctype="Sales Invoice",
            source_name="SI-1",
            event_key="KEY-1",
            plan="CP-1",
            beneficiary_type="Sales Person",
        )
        with patch.object(frappe.db, "exists", return_value=True):
            self._validate(entry)

    def test_source_reference_without_generation_flag_is_rejected(self):
        # A valid-looking source is not proof the engine generated the entry.
        import frappe
        from unittest.mock import patch

        entry = self._entry(
            event_type="Invoice Earned",
            source_doctype="Sales Invoice",
            source_name="SI-1",
            event_key="KEY-1",
            plan="CP-1",
            beneficiary_type="Sales Person",
        )
        with patch.object(frappe.db, "exists", return_value=True):
            with self.assertRaises(frappe.ValidationError):
                self._validate(entry, generation=False)

    def test_manual_adjustment_requires_setting(self):
        import frappe
        from unittest.mock import patch

        entry = self._entry(event_type="Manual Adjustment")
        with patch.object(frappe, "get_single", return_value=SimpleNamespace(allow_manual_adjustments=0)):
            with self.assertRaises(frappe.ValidationError):
                self._validate(entry)

    def test_manual_adjustment_requires_manager_role(self):
        import frappe
        from unittest.mock import patch

        entry = self._entry(event_type="Manual Adjustment")
        with patch.object(frappe, "get_single", return_value=SimpleNamespace(allow_manual_adjustments=1)), \
             patch.object(frappe, "get_roles", return_value=["Sales Person"]):
            with self.assertRaises(frappe.PermissionError):
                self._validate(entry)

    def test_manual_adjustment_allowed_for_commission_manager(self):
        import frappe
        from unittest.mock import patch

        entry = self._entry(event_type="Manual Adjustment")
        with patch.object(frappe, "get_single", return_value=SimpleNamespace(allow_manual_adjustments=1)), \
             patch.object(frappe, "get_roles", return_value=["Commission Manager"]):
            self._validate(entry)

    def test_direct_cancel_and_delete_are_blocked(self):
        import frappe
        from unittest.mock import patch

        entry = self._entry()
        with patch.object(frappe, "flags", frappe._dict(in_test=False)):
            with self.assertRaises(frappe.ValidationError):
                entry.on_cancel()
            with self.assertRaises(frappe.ValidationError):
                entry.on_trash()


class TestMonetaryRoundingPolicy(unittest.TestCase):
    """One documented accounting precision, applied to every monetary field."""

    def test_resolver_is_site_wide_for_every_currency(self):
        from unittest.mock import patch

        from sales_commission_management.sales_commission_management.utils import (
            currency_precision,
        )

        module = "sales_commission_management.sales_commission_management.utils"
        for precision in (0, 2, 3):
            def get_default(key, _p=precision):
                return _p if key == "currency_precision" else "#,###.##"

            with patch(module + ".frappe.db.get_default", side_effect=get_default):
                for currency in ("USD", "JPY", "KWD"):
                    self.assertEqual(currency_precision(currency), precision, currency)

    def test_no_fixed_two_decimal_rounding_on_monetary_fields(self):
        import ast
        import inspect

        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry,
        )

        with open(inspect.getsourcefile(commission_entry), encoding="utf-8") as handle:
            src = handle.read()
        offenders = []
        for node in ast.walk(ast.parse(src)):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "id", None) != "flt" or len(node.args) < 2:
                continue
            precision = node.args[1]
            if isinstance(precision, ast.Constant) and precision.value == 2:
                offenders.append(ast.get_source_segment(src, node))
        # Attainment percentage is not money; any other 2-decimal rounding is
        # a precision regression regardless of how the expression is written.
        self.assertEqual(offenders, ["flt(pct, 2)"])


class TestSlabAndCancellationPrecision(unittest.TestCase):
    """Behavioral precision checks at site precisions 0, 2 and 3."""

    PRECISIONS = (0, 2, 3)

    def _slabs(self):
        return [
            SimpleNamespace(from_amount=0, to_amount=100, rate_percentage=10, fixed_bonus=0),
            SimpleNamespace(from_amount=100, to_amount=None, rate_percentage=20, fixed_bonus=0),
        ]

    def _with_precision(self, precision):
        from unittest.mock import patch

        module = (
            "sales_commission_management.sales_commission_management."
            "doctype.commission_entry.commission_entry"
        )
        return patch(module + "._cp", return_value=precision)

    def test_single_slab_rounds_at_site_precision(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        basis = 123.4567
        for precision in self.PRECISIONS:
            with self._with_precision(precision):
                amount = ce._calculate_slab_amount(
                    basis, self._slabs(), method="Single", attainment_pct=50
                )
            self.assertEqual(amount, ce.flt(basis * 0.10, precision))

    def test_progressive_slabs_round_at_site_precision(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        basis = 123.4567
        expected = basis * (100 / 150) * 0.10 + basis * (50 / 150) * 0.20
        for precision in self.PRECISIONS:
            with self._with_precision(precision):
                amount = ce._calculate_slab_amount(
                    basis,
                    self._slabs(),
                    method="Progressive",
                    attainment_pct=150,
                    prev_attainment_pct=0,
                )
            self.assertEqual(amount, ce.flt(expected, precision))

    def test_progressive_fallback_rounds_at_site_precision(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        basis = 123.4567
        for precision in self.PRECISIONS:
            with self._with_precision(precision):
                amount = ce._calculate_slab_amount(
                    basis,
                    self._slabs(),
                    method="Progressive",
                    attainment_pct=50,
                    prev_attainment_pct=50,
                )
            self.assertEqual(amount, ce.flt(basis * 0.10, precision))

    def test_cancellation_allocation_rounds_at_site_precision(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry as ce,
        )

        original = SimpleNamespace(commission_currency="USD", company_currency="USD")
        # Exact at each precision: with a fixed 2 decimals the 3-decimal case
        # leaves a remainder and the allocation fails closed.
        for precision, amount in ((0, 1.0), (2, 1.23), (3, 1.234)):
            excess = {
                "commission": amount, "basis": amount, "accrued": amount, "qty": 1,
            }
            adjustments = [
                {
                    "name": "ADJ-1", "commission": amount, "basis": amount,
                    "accrued": amount, "qty": 1,
                }
            ]
            with self._with_precision(precision):
                allocated = ce._allocate_cancellation_excess(
                    original, excess, adjustments
                )
            self.assertEqual(allocated[0]["commission"], amount, precision)
            self.assertEqual(allocated[0]["basis"], amount, precision)
            self.assertEqual(allocated[0]["accrued"], amount, precision)


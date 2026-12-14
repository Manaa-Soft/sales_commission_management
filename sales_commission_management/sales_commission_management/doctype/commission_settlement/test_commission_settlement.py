from unittest.mock import Mock, patch

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_settlement import (
    commission_settlement as settlement_module,
)
from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import (
    CommissionSettlement,
    _available_balance_for_entry,
    _reserved_for_entry,
    _resolve_settlement_accounts,
    _validate_additional_salary_component,
)


class TestCommissionSettlement(IntegrationTestCase):
    def test_salary_allocation_builder_is_deterministic_and_remainder_safe(self):
        settlement = CommissionSettlement.__new__(CommissionSettlement)
        settlement.name = "CS-TEST"
        settlement.employee = "HR-EMP-TEST"
        settlement.company = "Test Company"
        settlement.commission_currency = "USD"
        settlement.total_payable = 0.13
        settlement.entries = [
            frappe._dict(name=f"ROW-{i}", amount_included=0.01, commission_ledger_entry=f"CE-{i}")
            for i in range(1, 10)
        ] + [frappe._dict(name="ROW-10", amount_included=0.04, commission_ledger_entry="CE-10")]
        rows = settlement._build_salary_allocations(
            salary_amount_total=0.13,
            salary_currency="USD",
            commission_to_salary_rate=1.0,
        )
        self.assertEqual(sum(r["salary_amount"] for r in rows), 0.13)
        self.assertEqual(rows[-1]["salary_amount"], 0.04)
        self.assertEqual([r["allocation_sequence"] for r in rows], list(range(1, 11)))

    def test_helpers_importable(self):
        self.assertTrue(callable(_available_balance_for_entry))
        self.assertTrue(callable(_reserved_for_entry))
        self.assertTrue(callable(_resolve_settlement_accounts))
        self.assertTrue(callable(_validate_additional_salary_component))

    def test_resolve_settlement_accounts_signature(self):
        # _resolve_settlement_accounts now returns a 6-tuple including the
        # Commission Settlement Clearing account (index 2).
        import inspect

        sig = inspect.signature(_resolve_settlement_accounts)
        self.assertEqual(list(sig.parameters.keys()), ["company"])

    def test_additional_salary_requires_configured_component(self):
        with patch.object(frappe.db, "get_value") as get_value:
            with self.assertRaises(frappe.ValidationError):
                _validate_additional_salary_component(None)
        get_value.assert_not_called()

    def test_additional_salary_component_must_exist(self):
        with patch.object(frappe.db, "get_value", return_value=None):
            with self.assertRaises(frappe.ValidationError) as ctx:
                _validate_additional_salary_component("Sales Commission")
        self.assertIn("does not exist", str(ctx.exception))

    def test_additional_salary_component_must_be_enabled_earning(self):
        cases = (
            ({"disabled": 1, "type": "Earning"}, "is disabled"),
            ({"disabled": 0, "type": "Deduction"}, "must be an Earning"),
        )
        for component, expected_message in cases:
            with self.subTest(component=component):
                with patch.object(
                    frappe.db,
                    "get_value",
                    return_value=frappe._dict(component),
                ):
                    with self.assertRaises(frappe.ValidationError) as ctx:
                        _validate_additional_salary_component("Sales Commission")
                self.assertIn(expected_message, str(ctx.exception))

    def test_additional_salary_component_does_not_require_structure_membership(self):
        component = frappe._dict(disabled=0, type="Earning", depends_on_payment_days=0, round_to_the_nearest_integer=0, statistical_component=0)
        with patch.object(frappe.db, "get_value", return_value=component) as get_value, \
             patch.object(frappe.db, "exists", return_value=False), \
             patch.object(frappe, "get_all", return_value=[]):
            result = _validate_additional_salary_component("Sales Commission", employee="HR-EMP-TEST", company="Test Company", payroll_date="2026-12-01")

        self.assertEqual(result, "Sales Commission")
        get_value.assert_called_once_with(
            "Salary Component",
            "Sales Commission",
            ["disabled", "type", "depends_on_payment_days", "round_to_the_nearest_integer", "statistical_component"],
            as_dict=True,
        )

    def test_additional_salary_is_created_as_non_overwrite_earning(self):
        settlement = CommissionSettlement.__new__(CommissionSettlement)
        settlement.employee = "HR-EMP-TEST"
        settlement.company = "Test Company"
        settlement.commission_currency = "YER"
        settlement.total_payable = 19985.13
        settlement.period_from = "2026-12-01"
        settlement.period_to = "2026-12-31"
        settlement.name = "CS-TEST-COMPONENT"
        settlement.entries = [frappe._dict(name="ROW-1", amount_included=19985.13, commission_ledger_entry="CE-1")]
        additional_salary = Mock()
        additional_salary.name = "HR-ADS-TEST"
        captured_payload = {}

        def fake_get_doc(payload):
            captured_payload.update(payload)
            return additional_salary

        def fake_get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Employee":
                return "Test Company"
            if doctype == "Salary Component":
                return frappe._dict(disabled=0, type="Earning", depends_on_payment_days=0, round_to_the_nearest_integer=0, statistical_component=0)
            if doctype == "Salary Structure Assignment":
                return frappe._dict(salary_structure="SS-1")
            raise AssertionError(f"Unexpected get_value call: {doctype}.{name}.{fieldname}")

        def fake_get_all(doctype, *args, **kwargs):
            if doctype == "Salary Structure Assignment":
                return [{"currency": "YER", "from_date": "2026-01-01", "name": "SSA-1"}]
            if doctype == "Salary Detail":
                return []
            return []

        with (
            patch.object(
                settlement_module,
                "_commission_settings",
                return_value=frappe._dict(default_salary_component="Sales Commission"),
            ),
            patch.object(settlement_module, "_company_currency", return_value="YER"),
            patch.object(frappe.db, "exists", return_value=True),
            patch.object(frappe.db, "get_value", side_effect=fake_get_value),
            patch.object(frappe, "get_all", side_effect=fake_get_all),
            patch.object(frappe, "get_doc", side_effect=fake_get_doc),
            patch.object(CommissionSettlement, "_build_salary_allocations", return_value=[{
                "commission_settlement": "CS-TEST-COMPONENT",
                "settlement_item": "ROW-1",
                "allocation_sequence": 1,
                "commission_ledger_entry": "CE-1",
                "employee": "HR-EMP-TEST",
                "company": "Test Company",
                "commission_amount": 19985.13,
                "commission_currency": "YER",
                "salary_amount": 19985.13,
                "salary_currency": "YER",
                "commission_to_salary_rate": 1.0,
            }]),
            patch.object(CommissionSettlement, "_create_salary_allocations") as create_allocs,
        ):
            CommissionSettlement._create_additional_salary(settlement)

        self.assertEqual(captured_payload["salary_component"], "Sales Commission")
        self.assertEqual(captured_payload["overwrite_salary_structure_amount"], 0)
        self.assertEqual(captured_payload["amount"], 19985.13)
        self.assertEqual(captured_payload["commission_settlement"], "CS-TEST-COMPONENT")
        additional_salary.insert.assert_called_once_with(ignore_permissions=True)
        additional_salary.submit.assert_called_once_with()
        create_allocs.assert_called_once()
        self.assertEqual(settlement.settlement_document_type, "Additional Salary")
        self.assertEqual(settlement.settlement_document, "HR-ADS-TEST")

    def test_on_submit_persists_fx_snapshot_fields(self):
        """Verify on_submit update dict includes commission-to-salary FX snapshot."""
        settlement = frappe._dict(
            name="CS-FX-TEST",
            company="Test Company",
            commission_currency="USD",
            total_payable=100.0,
            period_from="2026-12-01",
            period_to="2026-12-31",
            employee="HR-EMP-TEST",
            settlement_document_type=None,
            settlement_document=None,
            settlement_journal_entry=None,
            settlement_fx_rate=None,
            settlement_fx_date=None,
            settlement_currency=None,
            settlement_fx_from_currency=None,
            settlement_fx_to_currency=None,
            settlement_fx_source=None,
            actual_paid_amount=None,
            outstanding_payout_amount=None,
            recoverable_amount=None,
            payout_status=None,
            commission_to_salary_rate=1.5,
            salary_currency_amount=150.0,
            salary_fx_date="2026-12-01",
            salary_fx_source="HRMS Salary Structure Assignment",
            company_currency_equivalent=150.0,
            entries=[],
        )
        captured_update = {}

        def fake_set_value(doctype, name, update, update_modified=False):
            captured_update.update(update)

        # Prevent _create_settlement_document and _clear_accrued_liability from running
        settlement._create_settlement_document = lambda: None
        settlement._clear_accrued_liability = lambda: None

        with patch.object(frappe.db, "set_value", side_effect=fake_set_value):
            CommissionSettlement.on_submit(settlement)

        for field in (
            "commission_to_salary_rate",
            "salary_currency_amount",
            "salary_fx_date",
            "salary_fx_source",
            "company_currency_equivalent",
        ):
            self.assertIn(field, captured_update, f"{field} must be persisted in on_submit")

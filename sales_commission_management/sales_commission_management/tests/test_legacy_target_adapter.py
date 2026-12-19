"""Stage 5: the read-only legacy target adapter and the ledger's additive fields.

The adapter exposes a legacy Commission Target in the performance contract
shape without writing, without creating progress events and without starting a
second measurement.
"""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    legacy_target_adapter as adapter,
)


def _legacy(**overrides):
    values = {
        "name": "CT-ROW-1",
        "parent": "CP-1",
        "beneficiary_type": "Sales Person",
        "sales_person": "SP-1",
        "sales_partner": None,
        "target_metric": "Net Sales",
        "target_value": 1000,
        "target_currency": "YER",
        "target_uom": None,
        "period_type": "Monthly",
        "fiscal_year": "2026",
        "monthly_distribution": None,
        "item_group": "Products",
        "item_code": None,
        "target_credit_method": "Allocated Share",
        "target_qualification_basis": "Target Scope (KPI)",
    }
    values.update(overrides)
    return frappe._dict(values)


class TestLegacyTargetAdapter(unittest.TestCase):
    def test_maps_sales_person_target(self):
        row = adapter.adapt_legacy_target(_legacy())
        self.assertEqual(row["owner_type"], "Sales Person")
        self.assertEqual(row["owner"], "SP-1")
        self.assertEqual(row["metric"], "Net Sales")
        self.assertEqual(row["target_value"], 1000.0)
        self.assertEqual(row["currency"], "YER")
        self.assertEqual(row["scope"], {"item_group": "Products", "item_code": None})
        self.assertEqual(row["target_credit_method"], "Allocated Share")

    def test_maps_sales_partner_target(self):
        row = adapter.adapt_legacy_target(
            _legacy(
                beneficiary_type="Sales Partner",
                sales_person=None,
                sales_partner="PARTNER-1",
            )
        )
        self.assertEqual(row["owner_type"], "Sales Partner")
        self.assertEqual(row["owner"], "PARTNER-1")

    def test_never_infers_a_measurement_basis(self):
        row = adapter.adapt_legacy_target(_legacy())
        self.assertIsNone(row["measurement_basis"])
        self.assertTrue(row["legacy_measurement_path"])

    def test_records_legacy_source_reference(self):
        row = adapter.adapt_legacy_target(
            _legacy(), plan=frappe._dict(name="CP-1"), plan_version="CPV-1"
        )
        self.assertEqual(row["legacy_source_type"], "Commission Target")
        self.assertEqual(row["legacy_source_id"], "CT-ROW-1")
        self.assertEqual(row["legacy_plan"], "CP-1")
        self.assertEqual(row["legacy_plan_version"], "CPV-1")

    def test_unknown_beneficiary_has_no_owner(self):
        row = adapter.adapt_legacy_target(_legacy(beneficiary_type="Team"))
        self.assertIsNone(row["owner"])


class TestLedgerAdditiveFields(unittest.TestCase):
    def test_progress_event_has_the_performance_fields(self):
        meta = frappe.get_meta("Commission Target Progress Event")
        for field in (
            "performance_target",
            "performance_plan_version",
            "owner_type",
            "credit_owner",
            "measurement_basis",
            "period_from",
            "period_to",
            "transaction_dimensions",
        ):
            self.assertTrue(meta.has_field(field), field)

    def test_owner_field_is_not_the_reserved_owner(self):
        # `owner` is Frappe's document owner. The credit recipient is separate.
        meta = frappe.get_meta("Commission Target Progress Event")
        self.assertEqual(meta.get_field("credit_owner").fieldtype, "Dynamic Link")
        owner_field = meta.get_field("owner")
        self.assertTrue(
            owner_field is None or owner_field.fieldtype == "Data",
            getattr(owner_field, "fieldtype", None),
        )

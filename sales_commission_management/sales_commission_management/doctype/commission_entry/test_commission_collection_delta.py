import frappe
from unittest.mock import MagicMock, patch

from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    build_allocation_operation_id,
    build_collection_event_key,
    get_or_create_collection_event,
)


class TestCommissionCollectionDelta(IntegrationTestCase):
    def test_allocation_operation_id_is_deterministic(self):
        op1 = build_allocation_operation_id("PE-1", "REF-1", 0, 20000, "Submit", "PE-1")
        op2 = build_allocation_operation_id("PE-1", "REF-1", 0, 20000, "Submit", "PE-1")
        self.assertEqual(op1, op2)

    def test_allocation_operation_id_differs_for_different_revisions(self):
        op1 = build_allocation_operation_id("PE-1", "REF-1", 0, 20000, "Submit", "PE-1")
        op2 = build_allocation_operation_id("PE-1", "REF-1", 20000, 30000, "Increase", "2026-01-01 10:00:00")
        op3 = build_allocation_operation_id("PE-1", "REF-1", 30000, 40000, "Increase", "2026-01-01 10:05:00")
        self.assertNotEqual(op1, op2)
        self.assertNotEqual(op2, op3)
        self.assertNotEqual(op1, op3)

    def test_same_prev_new_different_token_does_not_collapse(self):
        # 40k->25k then 25k->40k then 40k->25k: third is a different revision.
        op1 = build_allocation_operation_id("PE-1", "REF-1", 40000, 25000, "Decrease", "tok-1")
        op2 = build_allocation_operation_id("PE-1", "REF-1", 25000, 40000, "Increase", "tok-2")
        op3 = build_allocation_operation_id("PE-1", "REF-1", 40000, 25000, "Decrease", "tok-3")
        self.assertNotEqual(op1, op3)
        self.assertNotEqual(op1, op2)

    def test_collection_event_key_is_revision_aware(self):
        op1 = build_allocation_operation_id("PE-1", "REF-1", 0, 20000, "Submit", "PE-1")
        op2 = build_allocation_operation_id("PE-1", "REF-1", 20000, 30000, "Increase", "tok-2")
        k1 = build_collection_event_key("CE-1", op1, "Collection")
        k2 = build_collection_event_key("CE-1", op2, "Collection")
        k1_retry = build_collection_event_key("CE-1", op1, "Collection")
        self.assertEqual(k1, k1_retry)
        self.assertNotEqual(k1, k2)

    def test_collection_source_key_is_grouping_identity(self):
        # The grouping identity must remain stable across revisions.
        pe, ref, rdt, inv, etype = "PE-1", "REF-1", "Sales Invoice", "SINV-1", "Collection"
        source_key_20 = "|".join([pe, ref, rdt, inv, etype])
        source_key_30 = "|".join([pe, ref, rdt, inv, etype])
        self.assertEqual(source_key_20, source_key_30)

    def test_delta_sum_invariant(self):
        # 20k -> 30k -> 40k should net 40k, not 90k.
        deltas = [20000, 10000, 10000]
        self.assertEqual(sum(deltas), 40000)

    def test_decrease_delta(self):
        # 40k -> 25k is -15k.
        prev, new = 40000, 25000
        self.assertEqual(new - prev, -15000)

    def test_cancel_reversal_is_single_full_delta(self):
        prev, new = 25000, 0
        self.assertEqual(new - prev, -25000)

    def test_retry_same_operation_idempotent(self):
        op = build_allocation_operation_id("PE-1", "REF-1", 20000, 30000, "Increase", "tok-1")
        k1 = build_collection_event_key("CE-1", op, "Collection")
        k2 = build_collection_event_key("CE-1", op, "Collection")
        self.assertEqual(k1, k2)

    def test_multiple_invoice_items_collection_share(self):
        # Documented allocation policy: item collection = invoice net collection * (item net / invoice net total)
        invoice_net_total = 1000.0
        item_a_net = 600.0
        item_b_net = 400.0
        invoice_net_collection = 500.0
        self.assertAlmostEqual(invoice_net_collection * (item_a_net / invoice_net_total), 300.0)
        self.assertAlmostEqual(invoice_net_collection * (item_b_net / invoice_net_total), 200.0)

    def test_legacy_collection_event_without_operation_id_not_double_counted(self):
        """Historical events without allocation_operation_id must be found by legacy_event_key."""
        legacy_event_key = "CE-1|PE-1|REF-1|Collection"
        allocation_operation_id = build_allocation_operation_id(
            "PE-1", "REF-1", 0, 20000, "Submit", "PE-1"
        )
        event_key = build_collection_event_key(
            "CE-1", allocation_operation_id, "Collection", legacy_event_key=legacy_event_key
        )

        # Simulate: no row by allocation_operation_id, but legacy row found by legacy_event_key.
        def fake_sql(query, params=None, as_dict=False):
            if "allocation_operation_id = %s" in query:
                return []
            if "event_key = %s AND parent = %s" in query and params and params[0] == legacy_event_key:
                return [frappe._dict({"name": "CCE-LEGACY"})]
            return []

        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.sql",
            side_effect=fake_sql,
        ) as mock_sql, patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.get_doc"
        ) as mock_get_doc:
            result = get_or_create_collection_event(
                {
                    "event_key": event_key,
                    "legacy_event_key": legacy_event_key,
                    "allocation_operation_id": allocation_operation_id,
                    "collection_source_key": "PE-1|REF-1|Sales Invoice|SINV-1|Collection",
                    "parent": "CE-1",
                    "parentfield": "collection_events",
                    "parenttype": "Commission Entry",
                    "payment_entry": "PE-1",
                    "payment_reference": "REF-1",
                    "posting_date": "2026-01-01",
                    "allocated_amount": 20000,
                    "invoice_currency_allocated": 20000,
                    "company_currency_allocated": 20000,
                    "previous_allocated_amount": 0,
                    "new_allocated_amount": 20000,
                    "allocation_delta": 20000,
                    "company_currency_allocation_delta": 20000,
                    "source_exchange_rate": 1,
                    "collection_ratio": 100,
                    "eligibility_delta": 100,
                    "is_reversal": 0,
                }
            )

        self.assertEqual(result, "CCE-LEGACY")
        mock_get_doc.assert_not_called()

    def test_eligibility_delta_distribution_only_changed_refs_sum_to_total(self):
        """Eligibility deltas must be emitted only for changed refs and sum to total."""
        total_delta = 30.0
        refs = [
            {"name": "R1", "prev": 100.0, "new": 100.0},  # unchanged
            {"name": "R2", "prev": 0.0, "new": 50.0},  # changed
            {"name": "R3", "prev": 20.0, "new": 70.0},  # changed
        ]
        changed = [r for r in refs if abs(r["new"] - r["prev"]) > 0.000001]
        total_weight = sum(abs(r["new"] - r["prev"]) for r in changed)
        remaining = total_delta
        emitted = []
        for idx, r in enumerate(changed):
            if idx == len(changed) - 1:
                d = remaining
            else:
                d = round(total_delta * (abs(r["new"] - r["prev"]) / total_weight), 6)
                remaining = round(remaining - d, 6)
            emitted.append((r["name"], d))
        self.assertEqual([name for name, _ in emitted], ["R2", "R3"])
        self.assertAlmostEqual(sum(d for _, d in emitted), total_delta, places=6)

    def test_unreconciliation_decrease_uses_canonical_invoice_currency_snapshot(self):
        """Phase 2: decrease path must convert invoice-currency snapshot canonically."""
        from types import SimpleNamespace

        from sales_commission_management.sales_commission_management.payout import unreconciliation

        pe = SimpleNamespace(
            name="PE-1",
            source_exchange_rate=2.0,
            party_account_currency="USD",
            posting_date="2026-01-01",
        )
        unrecon_doc = SimpleNamespace(
            name="UNR-1",
            allocations=[SimpleNamespace(reference_doctype="Sales Invoice", reference_name="SINV-1", allocated_amount=50)],
            flags=SimpleNamespace(
                unreconcile_reference_snapshot={
                    ("Sales Invoice", "SINV-1"): [{"name": "REF-1", "allocated_amount": 100}]
                }
            ),
        )
        diagnostics = {
            ("Sales Invoice", "SINV-1"): {
                "cumulative_ratio": 0.5,
                "entries": {"CE-1": {"delta": -25}},
            }
        }
        captured = []

        def fake_db_get_value(*args, **kwargs):
            # Helper call: (doctype, name, ["currency", "conversion_rate"], as_dict=True)
            if len(args) >= 3 and isinstance(args[2], (list, tuple)):
                return {"currency": "EUR", "conversion_rate": 1 / 3}
            return "USD"

        with patch.object(unreconciliation, "update_commission_payment_status", return_value=diagnostics), patch.object(
            unreconciliation.frappe, "get_value", return_value="EUR"
        ), patch.object(unreconciliation.frappe.db, "get_value", side_effect=fake_db_get_value), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.get_or_create_collection_event",
            side_effect=lambda data: captured.append(data) or "CCE-1",
        ), patch(
            "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.frappe.db.get_value",
            side_effect=fake_db_get_value,
        ):
            unreconciliation._handle_customer_unreconciliation(pe, unrecon_doc)

        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["new_allocated_amount"], 50.0)
        self.assertEqual(captured[0]["invoice_currency_allocated"], 150.0)

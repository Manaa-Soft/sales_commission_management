import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.doctype.commission_period import (
    commission_period as cp,
)


def _inv_doc():
    return SimpleNamespace(
        doctype="Sales Invoice",
        name="SI-1",
        customer="CUST-1",
        customer_group=None,
        territory=None,
        company="C1",
        posting_date="2026-12-20",
    )


class TestResolvePeriodEarningEvent(unittest.TestCase):
    def _resolve(self, resolver_result, live_plans=None):
        patches = [
            patch.object(cp, "resolve_frozen_attribution", return_value=resolver_result),
            patch.object(cp, "get_applicable_commission_plans", return_value=live_plans or []),
        ]
        started = [p.start() for p in patches]
        try:
            return cp._resolve_period_earning_event(
                "Sales Invoice", "SI-1", "C1", eligibility_doc=_inv_doc()
            ), started[1]
        finally:
            for p in patches:
                p.stop()

    def test_valid_uses_frozen_earning_without_live_lookup(self):
        result = {
            "status": "VALID",
            "plan": "CP-A",
            "plan_version": "CPV-1",
            "snapshot": {"plan": "CP-A", "earning_event": "On Payment"},
            "message": "",
        }
        (earning, plan_name), live_patch = self._resolve(result)
        self.assertEqual((earning, plan_name), ("On Payment", "CP-A"))
        live_patch.assert_not_called()

    def test_legacy_snapshot_earning_preferred_over_live(self):
        result = {
            "status": "LEGACY_NO_SNAPSHOT",
            "plan": "CP-A",
            "plan_version": None,
            "snapshot": {
                "plan": "CP-A",
                "earning_event": "On Delivery",
                "contributor_source": "Sales Invoice Sales Team",
            },
            "message": "",
        }
        live = [SimpleNamespace(name="CP-LIVE", earning_event="On Invoice Submit")]
        (earning, plan_name), live_patch = self._resolve(result, live_plans=live)
        self.assertEqual((earning, plan_name), ("On Delivery", "CP-A"))
        live_patch.assert_not_called()

    def test_legacy_no_snapshot_falls_back_to_live_plan(self):
        result = {"status": "LEGACY_NO_SNAPSHOT", "plan": None, "plan_version": None, "snapshot": None, "message": ""}
        live = [SimpleNamespace(name="CP-LIVE", earning_event="On Invoice Submit")]
        (earning, plan_name), _ = self._resolve(result, live_plans=live)
        self.assertEqual((earning, plan_name), ("On Invoice Submit", "CP-LIVE"))

    def test_legacy_no_applicable_plan_returns_none(self):
        result = {"status": "LEGACY_NO_SNAPSHOT", "plan": None, "plan_version": None, "snapshot": None, "message": ""}
        (earning, plan_name), _ = self._resolve(result, live_plans=[])
        self.assertIsNone(earning)
        self.assertIsNone(plan_name)

    def test_blocking_status_throws(self):
        result = {
            "status": "CORRUPT", "plan": "CP-A", "plan_version": "CPV-1",
            "snapshot": {"plan": "CP-A"}, "message": "hash mismatch",
        }
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._resolve(result)
        self.assertIn("SI-1", str(ctx.exception))
        self.assertIn("CORRUPT", str(ctx.exception))

    def test_missing_required_throws(self):
        result = {"status": "MISSING_REQUIRED", "plan": None, "plan_version": None, "snapshot": None, "message": "missing"}
        with self.assertRaises(frappe.ValidationError):
            self._resolve(result)

    def test_legacy_ambiguous_contributor_source_throws(self):
        result = {
            "status": "LEGACY_NO_SNAPSHOT",
            "plan": "CP-A",
            "plan_version": None,
            "snapshot": {
                "plan": "CP-A",
                "earning_event": "On Delivery",
                "contributor_source": "Bogus Source",
            },
            "message": "",
        }
        with self.assertRaises(frappe.ValidationError):
            self._resolve(result)


class TestEnsureDNItemsLinked(unittest.TestCase):
    def _dn(self, items, posting_date="2026-12-20", is_return=0):
        return SimpleNamespace(
            doctype="Delivery Note", name="DN-1", posting_date=posting_date,
            is_return=is_return, items=items,
        )

    def _linked(self):
        return SimpleNamespace(name="DNR-1", against_sales_invoice="SI-1", si_detail="ROW-1")

    def _unlinked(self):
        return SimpleNamespace(name="DNR-2", against_sales_invoice=None, si_detail=None)

    def _ensure(self, dn, cutover):
        with patch.object(cp, "get_snapshot_required_from", return_value=cutover):
            return cp._ensure_dn_items_linked(dn)

    def test_post_cutover_unlinked_throws(self):
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._ensure(self._dn([self._linked(), self._unlinked()]), "2026-12-01")
        self.assertIn("DN-1", str(ctx.exception))

    def test_pre_cutover_unlinked_passes(self):
        self.assertIsNone(self._ensure(self._dn([self._unlinked()], posting_date="2026-11-15"), "2026-12-01"))

    def test_return_dn_unlinked_passes(self):
        self.assertIsNone(self._ensure(self._dn([self._unlinked()], is_return=1), "2026-12-01"))

    def test_all_linked_passes(self):
        self.assertIsNone(self._ensure(self._dn([self._linked()]), "2026-12-01"))

    def test_unset_cutover_unlinked_throws(self):
        with self.assertRaises(frappe.ValidationError):
            self._ensure(self._dn([self._unlinked()]), None)


class TestV7MissingComponentsDictRow(unittest.TestCase):
    def test_get_all_style_row_without_doctype_still_checked(self):
        row = {"name": "SI-1", "posting_date": "2026-12-14", "outstanding_amount": 0, "grand_total": 1000}
        snap = {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {"ROW-1": {"resolution_status": "Resolved", "components": [{"attribution_id": "A1", "earning_event": "On Invoice Submit"}]}},
        }
        full_invoice = SimpleNamespace(
            doctype="Sales Invoice", name="SI-1", posting_date="2026-12-14",
            items=[SimpleNamespace(name="ROW-1")],
        )
        with patch(
            "sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot",
            return_value=snap,
        ), patch.object(cp.frappe, "get_all", return_value=[]), patch.object(
            cp.frappe, "get_doc", return_value=full_invoice
        ):
            missing = cp._v7_missing_components(frappe._dict(row), source_doctype="Sales Invoice")
        self.assertEqual(missing, ["A1"])


class TestDNComponentReconciliation(unittest.TestCase):
    def _dn(self):
        return SimpleNamespace(
            name="DN-1",
            items=[SimpleNamespace(name="DNROW-1", against_sales_invoice="SI-1", si_detail="SIROW-1")],
        )

    def _si(self):
        return SimpleNamespace(doctype="Sales Invoice", name="SI-1", posting_date="2026-12-14")

    def _snap(self):
        return {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {
                "SIROW-1": {
                    "resolution_status": "Resolved",
                    "components": [
                        {"attribution_id": "A1", "earning_event": "On Delivery"},
                        {"attribution_id": "A2", "earning_event": "On Delivery"},
                        {"attribution_id": "A3", "earning_event": "On Payment"},
                    ],
                }
            },
        }

    def _run(self, ce_rows, snapshot=None):
        with patch(
            "sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot",
            return_value=self._snap() if snapshot is None else snapshot,
        ):
            return cp._dn_components_reconciled(self._dn(), self._si(), ce_rows)

    def test_missing_one_required_component_is_unreconciled(self):
        self.assertFalse(self._run([{"source_row": "DNROW-1", "attribution_id": "A1"}]))

    def test_all_required_components_present(self):
        rows = [
            {"source_row": "DNROW-1", "attribution_id": "A1"},
            {"source_row": "DNROW-1", "attribution_id": "A2"},
        ]
        self.assertTrue(self._run(rows))

    def test_on_payment_component_not_required_for_delivery(self):
        rows = [
            {"source_row": "DNROW-1", "attribution_id": "A1"},
            {"source_row": "DNROW-1", "attribution_id": "A2"},
        ]
        self.assertTrue(self._run(rows))

    def test_legacy_without_v7_returns_none(self):
        with patch(
            "sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot",
            return_value=None,
        ):
            self.assertIsNone(cp._dn_components_reconciled(self._dn(), self._si(), []))


class TestV7PeriodMarker(unittest.TestCase):
    def test_v7_snapshot_returns_item_level_marker(self):
        result = {
            "status": "VALID", "plan": None, "plan_version": "CPV-1",
            "snapshot": {"schema_version": 7, "items": {}}, "message": "",
        }
        with patch.object(cp, "resolve_frozen_attribution", return_value=result):
            earning_event, plan_name = cp._resolve_period_earning_event("Sales Invoice", "SI-1", "C1")
        self.assertEqual(earning_event, "ITEM_LEVEL")
        self.assertIsNone(plan_name)


class TestV7MissingComponents(unittest.TestCase):
    def _snap(self):
        return {
            "schema_version": 7,
            "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
            "items": {
                "ROW-1": {
                    "resolution_status": "Resolved",
                    "components": [
                        {"attribution_id": "A1", "earning_event": "On Invoice Submit"},
                        {"attribution_id": "A2", "earning_event": "On Payment"},
                        {"attribution_id": "A3", "earning_event": "On Delivery"},
                    ],
                },
                "ROW-2": {"resolution_status": "NO_MATCH", "components": []},
            },
        }

    def _run(self, ce_rows, inv=None, **kwargs):
        inv = inv or SimpleNamespace(
            doctype="Sales Invoice", name="SI-1", outstanding_amount=1000, grand_total=1000
        )
        with patch(
            "sales_commission_management.sales_commission_management.item_attribution.load_item_attribution_snapshot",
            return_value=self._snap(),
        ), patch.object(cp.frappe, "get_all", return_value=ce_rows):
            return cp._v7_missing_components(inv, **kwargs)

    def test_unpaid_invoice_requires_only_on_invoice_submit(self):
        self.assertEqual(self._run([]), ["A1"])

    def test_paid_invoice_also_requires_on_payment(self):
        inv = SimpleNamespace(doctype="Sales Invoice", name="SI-1", outstanding_amount=0, grand_total=1000)
        self.assertEqual(self._run([], inv=inv), ["A1", "A2"])

    def test_existing_entries_clear_requirements(self):
        inv = SimpleNamespace(doctype="Sales Invoice", name="SI-1", outstanding_amount=0, grand_total=1000)
        rows = [
            {"source_row": "ROW-1", "attribution_id": "A1"},
            {"source_row": "ROW-1", "attribution_id": "A2"},
        ]
        self.assertEqual(self._run(rows, inv=inv), [])

    def test_pos_requires_on_payment_immediately(self):
        inv = SimpleNamespace(doctype="POS Invoice", name="POS-1", outstanding_amount=1000, grand_total=1000)
        missing = self._run([], inv=inv, source_doctype="POS Invoice", on_payment_due=True)
        self.assertEqual(missing, ["A1", "A2"])

    def test_no_match_rows_are_ignored(self):
        self.assertEqual(self._run([]), ["A1"])

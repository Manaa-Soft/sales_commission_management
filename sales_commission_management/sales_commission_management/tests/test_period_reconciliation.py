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

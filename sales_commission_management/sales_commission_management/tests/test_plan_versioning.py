import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management import attribution
from sales_commission_management.sales_commission_management import plan_versioning
from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _load_invoice_attribution,
)
from sales_commission_management.sales_commission_management.doctype.commission_plan.commission_plan import (
    CommissionPlan,
)


def _fake_plan(**overrides):
    plan = {
        "name": "CP-1",
        "company": "C1",
        "valid_from": "2026-01-01",
        "valid_to": None,
        "applies_to": "All",
        "customer": None,
        "customer_group": None,
        "territory": None,
        "beneficiary_type": "Sales Person",
        "commission_period": "Per Invoice",
        "slab_calculation_method": "Progressive",
        "earning_event": "On Payment",
        "payout_basis": "Accrued",
        "hold_days": 0,
        "target_metric": "Net Sales",
        "stacking_policy": "No Stacking",
        "commission_currency_policy": "Company Currency",
        "rules": [
            {"name": "R-1", "idx": 1, "item_code": "ITEM-A", "rate_percentage": 2.5, "parent": "CP-1", "parenttype": "Commission Plan", "parentfield": "rules"},
            {"name": "R-2", "idx": 2, "item_code": "ITEM-B", "rate_percentage": 5.0, "parent": "CP-1", "parenttype": "Commission Plan", "parentfield": "rules"},
        ],
        "slabs": [
            {"name": "S-1", "idx": 1, "from_amount": 0, "to_amount": 1000, "rate_percentage": 2.5, "parent": "CP-1", "parenttype": "Commission Plan", "parentfield": "slabs"},
        ],
        "contributors": [],
    }
    plan.update(overrides)
    return plan


class TestPlanVersionDocType(unittest.TestCase):
    def test_plan_version_doctype_exists_and_is_submittable(self):
        self.assertTrue(frappe.db.exists("DocType", "Commission Plan Version"))
        meta = frappe.get_meta("Commission Plan Version")
        self.assertTrue(meta.is_submittable)


class TestConfigHashDeterminism(unittest.TestCase):
    def test_hash_stable_across_rule_row_order(self):
        plan = _fake_plan()
        cfg1 = plan_versioning.build_plan_config_snapshot(plan)
        reordered = _fake_plan(rules=list(reversed(_fake_plan()["rules"])))
        cfg2 = plan_versioning.build_plan_config_snapshot(reordered)
        self.assertEqual(
            plan_versioning.compute_plan_config_hash(cfg1),
            plan_versioning.compute_plan_config_hash(cfg2),
        )

    def test_hash_changes_when_rule_rate_changes(self):
        plan = _fake_plan()
        cfg1 = plan_versioning.build_plan_config_snapshot(plan)
        changed = _fake_plan()
        changed["rules"] = [dict(r) for r in plan["rules"]]
        changed["rules"][0]["rate_percentage"] = 9.9
        cfg2 = plan_versioning.build_plan_config_snapshot(changed)
        self.assertNotEqual(
            plan_versioning.compute_plan_config_hash(cfg1),
            plan_versioning.compute_plan_config_hash(cfg2),
        )

    def test_hash_changes_when_header_field_changes(self):
        cfg1 = plan_versioning.build_plan_config_snapshot(_fake_plan())
        cfg2 = plan_versioning.build_plan_config_snapshot(_fake_plan(earning_event="On Invoice Submit"))
        self.assertNotEqual(
            plan_versioning.compute_plan_config_hash(cfg1),
            plan_versioning.compute_plan_config_hash(cfg2),
        )

    def test_config_excludes_parent_link_fields(self):
        cfg = plan_versioning.build_plan_config_snapshot(_fake_plan())
        rule0 = cfg["rules"][0]
        for stray in ("parent", "parenttype", "parentfield"):
            self.assertNotIn(stray, rule0)


class TestFreezeIdempotency(unittest.TestCase):
    def test_freeze_returns_existing_version_when_hash_unchanged(self):
        plan = _fake_plan()
        cfg_hash = plan_versioning.compute_plan_config_hash(
            plan_versioning.build_plan_config_snapshot(plan)
        )
        plan_doc = SimpleNamespace(name="CP-1", valid_to=None, get=lambda f, d=None: plan.get(f, d))

        def fake_get_all(doctype, filters=None, fields=None, order_by=None, limit=None, pluck=None, **kw):
            if pluck == "name":
                return ["CPV-EXISTING"]
            return [{"name": "CPV-EXISTING", "config_hash": cfg_hash, "version_no": 3}]

        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(plan_versioning.frappe, "get_doc") as get_doc:
            name = plan_versioning.freeze_commission_plan_version(plan_doc)
        self.assertEqual(name, "CPV-EXISTING")
        get_doc.assert_not_called()

    def test_freeze_creates_next_version_when_hash_changed(self):
        plan = _fake_plan(valid_to="2027-12-31")
        plan_doc = SimpleNamespace(name="CP-1", valid_to="2027-12-31", get=lambda f, d=None: plan.get(f, d))
        created = {}

        class _FakeVersionDoc:
            def insert(self, **kw):
                created["inserted"] = True

            def submit(self):
                created["submitted"] = True

        fake_doc = _FakeVersionDoc()
        fake_doc.name = "CPV-NEW"

        def fake_get_all(doctype, filters=None, fields=None, order_by=None, limit=None, pluck=None, **kw):
            if pluck == "name":
                return []
            if pluck == "version_no":
                return [3]
            return [{"name": "CPV-OLD", "config_hash": "stale-hash", "version_no": 3}]

        def fake_get_doc(payload=None, *a, **kw):
            created["payload"] = payload
            return fake_doc

        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(plan_versioning.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-14"), \
             patch.object(plan_versioning, "now_datetime", return_value="2026-12-14 10:00:00"), \
             patch.object(plan_versioning.frappe, "session", SimpleNamespace(user="tester@example.com")):
            name = plan_versioning.freeze_commission_plan_version(plan_doc)
        self.assertEqual(name, "CPV-NEW")
        payload = created["payload"]
        self.assertEqual(payload["doctype"], "Commission Plan Version")
        self.assertEqual(payload["commission_plan"], "CP-1")
        self.assertEqual(payload["version_no"], 4)
        self.assertEqual(payload["effective_from"], "2026-12-14")
        self.assertEqual(payload["effective_to"], "2027-12-31")
        self.assertTrue(payload["config_hash"])
        self.assertEqual(json.loads(payload["config_snapshot"])["plan"], "CP-1")
        self.assertEqual(payload["approved_by"], "tester@example.com")
        self.assertTrue(created.get("inserted"))
        self.assertTrue(created.get("submitted"))


class TestValidatePlanVersionReference(unittest.TestCase):
    def _row(self, **kw):
        row = {
            "name": "CPV-1",
            "commission_plan": "CP-1",
            "docstatus": 1,
            "config_hash": "abc123",
            "effective_from": "2026-01-01",
            "effective_to": None,
            "version_no": 1,
        }
        row.update(kw)
        return row

    def _validate(self, row, **kw):
        args = dict(
            plan_name="CP-1",
            plan_version="CPV-1",
            plan_version_hash="abc123",
            on_date="2026-06-01",
        )
        args.update(kw)
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=row):
            return plan_versioning.validate_plan_version_reference(**args)

    def test_valid_reference_returns_version(self):
        out = self._validate(self._row())
        self.assertEqual(out["name"], "CPV-1")
        self.assertEqual(out["config_hash"], "abc123")

    def test_missing_version_is_corrupt(self):
        with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
            self._validate(None)
        self.assertEqual(ctx.exception.status, "CORRUPT")

    def test_wrong_plan_is_corrupt(self):
        with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
            self._validate(self._row(commission_plan="CP-OTHER"))
        self.assertEqual(ctx.exception.status, "CORRUPT")

    def test_draft_version_is_corrupt(self):
        with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
            self._validate(self._row(docstatus=0))
        self.assertEqual(ctx.exception.status, "CORRUPT")

    def test_hash_mismatch_is_corrupt(self):
        with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
            self._validate(self._row(config_hash="different"))
        self.assertEqual(ctx.exception.status, "CORRUPT")

    def test_not_yet_effective_is_corrupt(self):
        with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
            self._validate(self._row(), on_date="2025-12-31")
        self.assertEqual(ctx.exception.status, "CORRUPT")

    def test_read_error_is_unreadable(self):
        with patch.object(
            plan_versioning.frappe.db, "get_value", side_effect=RuntimeError("db down")
        ):
            with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
                plan_versioning.validate_plan_version_reference(
                    plan_name="CP-1",
                    plan_version="CPV-1",
                    plan_version_hash="abc123",
                    on_date="2026-06-01",
                )
        self.assertEqual(ctx.exception.status, "UNREADABLE")


class TestResolveSnapshotPlanVersion(unittest.TestCase):
    def test_post_cutover_without_version_throws(self):
        with patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
             patch.object(plan_versioning, "get_snapshot_required_from", return_value="2026-12-01"):
            with self.assertRaises(frappe.ValidationError):
                plan_versioning.resolve_snapshot_plan_version("CP-1", "2026-12-20")

    def test_pre_cutover_without_version_returns_none(self):
        with patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
             patch.object(plan_versioning, "get_snapshot_required_from", return_value="2026-12-01"):
            self.assertIsNone(plan_versioning.resolve_snapshot_plan_version("CP-1", "2026-11-20"))

    def test_effective_version_returned(self):
        version = {"name": "CPV-1", "config_hash": "abc123"}
        with patch.object(plan_versioning, "resolve_effective_plan_version", return_value=version), \
             patch.object(plan_versioning, "get_snapshot_required_from", return_value="2026-12-01"):
            self.assertEqual(
                plan_versioning.resolve_snapshot_plan_version("CP-1", "2026-12-20"), version
            )


class TestAutoFreezeHook(unittest.TestCase):
    def test_commission_plan_on_update_delegates_to_freeze(self):
        instance = CommissionPlan.__new__(CommissionPlan)
        with patch(
            "sales_commission_management.sales_commission_management.doctype.commission_plan.commission_plan.freeze_commission_plan_version"
        ) as freeze:
            instance.on_update()
        freeze.assert_called_once_with(instance)


class TestResolverHardening(unittest.TestCase):
    def _resolve_with(self, snapshot_raw, posting_date, cutover, validate_raises=None):
        def fake_get_value(doctype, name, fieldname, **kw):
            if fieldname == "posting_date":
                return posting_date
            return snapshot_raw

        def fake_validate(**kw):
            if validate_raises:
                raise validate_raises
            return {"name": kw["plan_version"], "config_hash": kw["plan_version_hash"]}

        with patch.object(attribution.frappe.db, "get_value", side_effect=fake_get_value), \
             patch.object(attribution, "get_snapshot_required_from", return_value=cutover), \
             patch.object(attribution, "validate_plan_version_reference", side_effect=fake_validate):
            return attribution.resolve_frozen_attribution("Sales Invoice", "SI-1")

    def test_missing_snapshot_pre_cutover_is_legacy(self):
        res = self._resolve_with(None, "2026-11-15", "2026-12-01")
        self.assertEqual(res["status"], attribution.STATUS_LEGACY_NO_SNAPSHOT)

    def test_missing_snapshot_post_cutover_is_missing_required(self):
        res = self._resolve_with(None, "2026-12-15", "2026-12-01")
        self.assertEqual(res["status"], attribution.STATUS_MISSING_REQUIRED)

    def test_missing_snapshot_without_cutover_is_missing_required(self):
        res = self._resolve_with(None, "2026-11-15", None)
        self.assertEqual(res["status"], attribution.STATUS_MISSING_REQUIRED)

    def test_no_version_post_cutover_is_corrupt(self):
        snap = json.dumps({"plan": "CP-1", "schema_version": 6})
        res = self._resolve_with(snap, "2026-12-15", "2026-12-01")
        self.assertEqual(res["status"], attribution.STATUS_CORRUPT)

    def test_no_version_pre_cutover_is_legacy(self):
        snap = json.dumps({"plan": "CP-1", "schema_version": 5})
        res = self._resolve_with(snap, "2026-11-15", "2026-12-01")
        self.assertEqual(res["status"], attribution.STATUS_LEGACY_NO_SNAPSHOT)

    def test_valid_version_reference_is_valid(self):
        snap = json.dumps(
            {"plan": "CP-1", "plan_version": "CPV-1", "plan_version_hash": "abc123", "schema_version": 6}
        )
        res = self._resolve_with(snap, "2026-12-15", "2026-12-01")
        self.assertEqual(res["status"], attribution.STATUS_VALID)
        self.assertEqual(res["plan_version"], "CPV-1")
        self.assertEqual(res["plan_version_hash"], "abc123")

    def test_hash_mismatch_maps_to_corrupt(self):
        snap = json.dumps(
            {"plan": "CP-1", "plan_version": "CPV-1", "plan_version_hash": "wrong", "schema_version": 6}
        )
        err = plan_versioning.PlanVersionValidationError("hash mismatch", status="CORRUPT")
        res = self._resolve_with(snap, "2026-12-15", "2026-12-01", validate_raises=err)
        self.assertEqual(res["status"], attribution.STATUS_CORRUPT)

    def test_unreadable_version_maps_to_unreadable(self):
        snap = json.dumps(
            {"plan": "CP-1", "plan_version": "CPV-1", "plan_version_hash": "abc123", "schema_version": 6}
        )
        err = plan_versioning.PlanVersionValidationError("db down", status="UNREADABLE")
        res = self._resolve_with(snap, "2026-12-15", "2026-12-01", validate_raises=err)
        self.assertEqual(res["status"], attribution.STATUS_UNREADABLE)


class TestLoaderMandatoryPlanVersion(unittest.TestCase):
    def _snapshot(self, **overrides):
        snap = {
            "schema_version": 6,
            "earning_event": "On Payment",
            "contributor_source": "Sales Invoice Sales Team",
            "contributors": [],
            "invoice_partner": None,
            "invoice_partner_rate": 0,
            "invoice_partner_rate_source": "Sales Invoice",
            "plan": "CP-1",
            "plan_version": "CPV-1",
            "plan_version_hash": "abc123",
            "cost_snapshots": {},
        }
        snap.update(overrides)
        return json.dumps(snap)

    def _doc(self, posting_date="2026-12-20"):
        return SimpleNamespace(doctype="Sales Invoice", name="SI-1", posting_date=posting_date)

    def _load(self, raw, validate_side_effect=None, cutover="2026-12-01"):
        def fake_get_value(doctype, name, fieldname=None, **kw):
            return raw

        patches = [
            patch.object(frappe.db, "has_column", return_value=True),
            patch.object(frappe.db, "get_value", side_effect=fake_get_value),
        ]
        if validate_side_effect is not None:
            patches.append(
                patch(
                    "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.validate_plan_version_reference",
                    side_effect=validate_side_effect,
                )
            )
        patches.append(
            patch(
                "sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry.get_snapshot_required_from",
                return_value=cutover,
            )
        )
        for p in patches:
            p.start()
        try:
            return _load_invoice_attribution(self._doc(), required=True)
        finally:
            for p in patches:
                p.stop()

    def test_loader_rejects_version_validation_failure_when_mandatory(self):
        def failing_validate(**kw):
            raise plan_versioning.PlanVersionValidationError("hash mismatch", status="CORRUPT")

        with self.assertRaises(frappe.ValidationError):
            self._load(self._snapshot(), validate_side_effect=failing_validate)

    def test_loader_accepts_valid_version_when_mandatory(self):
        def ok_validate(**kw):
            return {"name": "CPV-1", "config_hash": "abc123"}

        parsed = self._load(self._snapshot(), validate_side_effect=ok_validate)
        self.assertEqual(parsed["plan_version"], "CPV-1")
        self.assertEqual(parsed["schema_version"], 6)

    def test_loader_rejects_missing_version_post_cutover_when_mandatory(self):
        snap = json.loads(self._snapshot())
        snap.pop("plan_version")
        snap.pop("plan_version_hash")
        with self.assertRaises(frappe.ValidationError):
            self._load(json.dumps(snap), validate_side_effect=lambda **kw: {"name": "x"})

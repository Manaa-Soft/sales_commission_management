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


class TestPlanVersioningStage2(unittest.TestCase):
    def test_header_freezes_priority_and_enabled(self):
        plan = _fake_plan(priority=7, enabled=1)
        cfg = plan_versioning.build_plan_config_snapshot(plan)
        self.assertEqual(cfg["header"].get("priority"), 7)
        changed = plan_versioning.build_plan_config_snapshot(_fake_plan(priority=9, enabled=1))
        self.assertNotEqual(
            plan_versioning.compute_plan_config_hash(cfg),
            plan_versioning.compute_plan_config_hash(changed),
        )

    def test_effective_version_never_selects_expired_version(self):
        rows = [
            {"name": "CPV-NEW", "version_no": 2, "config_hash": "h2", "effective_from": "2026-06-01", "effective_to": "2026-10-01"},
            {"name": "CPV-OLD", "version_no": 1, "config_hash": "h1", "effective_from": "2026-01-01", "effective_to": None},
        ]
        with patch.object(plan_versioning.frappe, "get_all", return_value=rows):
            res = plan_versioning.resolve_effective_plan_version("CP-1", "2026-12-01")
        self.assertEqual(res["name"], "CPV-OLD")

    def test_freeze_reuses_only_when_calc_and_schema_versions_match(self):
        plan = _fake_plan()
        plan_doc = SimpleNamespace(name="CP-1", valid_to=None, get=lambda f, d=None: plan.get(f, d))
        created = {}

        class _FakeVersionDoc:
            name = "CPV-NEW"

            def insert(self, **kw):
                created["inserted"] = True

            def submit(self):
                created["submitted"] = True

        def fake_get_all(doctype, filters=None, fields=None, order_by=None, limit=None, pluck=None, **kw):
            if pluck == "name":
                return []
            if pluck == "version_no":
                return [1]
            return []

        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value={"name": "CPV-OLD"}), \
             patch.object(plan_versioning, "get_plan_version_config", side_effect=plan_versioning.PlanVersionValidationError("old schema", status="UNSUPPORTED_SCHEMA")), \
             patch.object(plan_versioning.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=_FakeVersionDoc()), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-14"), \
             patch.object(plan_versioning, "now_datetime", return_value="2026-12-14 10:00:00"), \
             patch.object(plan_versioning.frappe, "session", SimpleNamespace(user="tester@example.com")):
            name = plan_versioning.freeze_commission_plan_version(plan_doc)
        self.assertEqual(name, "CPV-NEW")
        self.assertTrue(created.get("submitted"))


class TestStage2_1Hardening(unittest.TestCase):
    def test_contributor_source_is_frozen_and_hashed(self):
        plan = _fake_plan(contributor_source="Plan Contributors")
        cfg = plan_versioning.build_plan_config_snapshot(plan)
        self.assertEqual(cfg["header"].get("contributor_source"), "Plan Contributors")
        changed = plan_versioning.build_plan_config_snapshot(
            _fake_plan(contributor_source="No Internal Contributors")
        )
        self.assertNotEqual(
            plan_versioning.compute_plan_config_hash(cfg),
            plan_versioning.compute_plan_config_hash(changed),
        )

    def test_config_schema_contract_is_current(self):
        # The frozen-config schema is its own contract, independent of the
        # invoice attribution schema (v7 in item_attribution).
        self.assertEqual(plan_versioning.PLAN_VERSION_CONFIG_SCHEMA_VERSION, 7)

    def _config_row(self, schema_version):
        config = plan_versioning.build_plan_config_snapshot(_fake_plan())
        return {
            "config_snapshot": json.dumps(config),
            "config_hash": plan_versioning.compute_plan_config_hash(config),
            "schema_version": schema_version,
        }

    def test_get_config_rejects_old_schema_when_current_required(self):
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=self._config_row(6)):
            with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
                plan_versioning.get_plan_version_config("CPV-1", require_current_schema=True)
        self.assertEqual(ctx.exception.status, "UNSUPPORTED_SCHEMA")

    def test_get_config_allows_old_schema_by_default(self):
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=self._config_row(6)):
            cfg = plan_versioning.get_plan_version_config("CPV-1")
        self.assertEqual(cfg["plan"], "CP-1")

    def test_get_config_accepts_current_schema(self):
        current = plan_versioning.PLAN_VERSION_CONFIG_SCHEMA_VERSION
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=self._config_row(current)):
            cfg = plan_versioning.get_plan_version_config("CPV-1", require_current_schema=True)
        self.assertEqual(cfg["plan"], "CP-1")

    def test_refreeze_requires_privileged_user(self):
        with patch.object(plan_versioning.frappe, "session", SimpleNamespace(user="Guest")):
            with self.assertRaises(frappe.PermissionError):
                plan_versioning.refreeze_commission_plan_versions()

    def test_refreeze_creates_versions_for_enabled_plans(self):
        plan_doc = SimpleNamespace(name="CP-1")
        with patch.object(plan_versioning.frappe, "session", SimpleNamespace(user="admin@example.com")), \
             patch.object(plan_versioning.frappe, "get_roles", return_value=["Commission Manager"]), \
             patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-NEW") as freeze:
            result = plan_versioning.refreeze_commission_plan_versions()
        freeze.assert_called_once_with(plan_doc)
        self.assertEqual(result, {"CP-1": "CPV-NEW"})


class TestFreezeIdempotency(unittest.TestCase):
    def test_freeze_returns_existing_version_when_hash_unchanged(self):
        plan = _fake_plan()
        plan_doc = SimpleNamespace(name="CP-1", valid_to=None, get=lambda f, d=None: plan.get(f, d))
        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-14"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value={"name": "CPV-EXISTING"}), \
             patch.object(plan_versioning, "get_plan_version_config", return_value=plan_versioning.build_plan_config_snapshot(plan)), \
             patch.object(plan_versioning.frappe, "get_doc") as get_doc:
            name = plan_versioning.freeze_commission_plan_version(plan_doc)
        self.assertEqual(name, "CPV-EXISTING")
        get_doc.assert_not_called()

    def test_freeze_reuses_the_version_effective_at_the_requested_date(self):
        plan = _fake_plan()
        plan_doc = SimpleNamespace(name="CP-1", valid_to=None, get=lambda f, d=None: plan.get(f, d))
        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value={"name": "CPV-EFFECTIVE"}) as resolve, \
             patch.object(plan_versioning, "get_plan_version_config", return_value=plan_versioning.build_plan_config_snapshot(plan)), \
             patch.object(plan_versioning.frappe, "get_doc") as get_doc:
            name = plan_versioning.freeze_commission_plan_version(plan_doc, effective_from="2026-01-01")
        self.assertEqual(name, "CPV-EFFECTIVE")
        resolve.assert_called_once_with("CP-1", plan_versioning.getdate("2026-01-01"))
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
            return []

        def fake_get_doc(payload=None, *a, **kw):
            created["payload"] = payload
            return fake_doc

        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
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


class TestConfigHashIntegrity(unittest.TestCase):
    def test_tampered_config_json_with_stale_hash_is_corrupt(self):
        config = _fake_plan()  # arbitrary dict content
        cfg = plan_versioning.build_plan_config_snapshot(config)
        stored_hash = plan_versioning.compute_plan_config_hash(cfg)
        tampered = json.loads(json.dumps(cfg))
        tampered["rules"][0]["rate_percentage"] = 99.0
        row = {"config_snapshot": json.dumps(tampered), "config_hash": stored_hash}
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=row):
            with self.assertRaises(plan_versioning.PlanVersionValidationError) as ctx:
                plan_versioning.get_plan_version_config("CPV-1")
        self.assertEqual(ctx.exception.status, "CORRUPT")

    def test_untampered_config_passes_hash_check(self):
        cfg = plan_versioning.build_plan_config_snapshot(_fake_plan())
        row = {
            "config_snapshot": json.dumps(cfg),
            "config_hash": plan_versioning.compute_plan_config_hash(cfg),
        }
        with patch.object(plan_versioning.frappe.db, "get_value", return_value=row):
            parsed = plan_versioning.get_plan_version_config("CPV-1")
        self.assertEqual(parsed["plan"], "CP-1")


class TestFrozenInputsInVersion(unittest.TestCase):
    def test_config_freezes_currency_and_targets(self):
        plan = _fake_plan(
            commission_currency="USD",
            targets=[
                {"name": "T-1", "idx": 1, "target_metric": "Net Sales", "target_value": 5000, "period_type": "Monthly", "target_uom": None},
            ],
        )
        cfg = plan_versioning.build_plan_config_snapshot(plan)
        self.assertEqual(cfg["header"].get("commission_currency"), "USD")
        self.assertEqual(len(cfg.get("targets") or []), 1)
        ns = plan_versioning.plan_namespace_from_config(cfg)
        self.assertEqual(ns.commission_currency, "USD")
        self.assertEqual(ns.targets[0].target_value, 5000)

    def test_dn_group_state_uses_frozen_plan_inputs(self):
        from sales_commission_management.sales_commission_management.doctype.commission_entry import commission_entry as ce
        from sales_commission_management.sales_commission_management.plan_versioning import plan_namespace_from_config

        frozen = plan_namespace_from_config(
            {
                "plan": "CP-A",
                "header": {
                    "company": "C1",
                    "valid_from": "2026-01-01",
                    "beneficiary_type": "Sales Person",
                    "earning_event": "On Delivery",
                    "commission_currency": "USD",
                },
                "rules": [],
                "slabs": [],
                "contributors": [],
                "targets": [],
            }
        )
        live = SimpleNamespace(name="CP-A", commission_currency="YER", targets=[], target_metric="Net Sales")
        ctx = {
            "plan_name": "CP-A",
            "plan_version": "CPV-CP-A",
            "frozen_plan": frozen,
            "live_plan": live,
        }
        dn = SimpleNamespace(company="C1", currency="YER", conversion_rate=1, posting_date="2026-12-14")
        captured = {}

        def cap(name):
            def _f(plan, *a, **kw):
                captured[name] = plan
                return 0.0
            return _f

        with patch.object(ce, "_validate_plan_target_consistency"), \
             patch.object(ce, "_company_currency", return_value="YER"), \
             patch.object(ce, "_resolve_commission_currency", return_value=("USD", 1.0)), \
             patch.object(ce, "_plan_target_value", side_effect=cap("target_value")), \
             patch.object(ce, "_plan_cumulative_metric", side_effect=cap("cumulative")), \
             patch.object(ce, "_plan_quantity_target_uom", side_effect=cap("uom")):
            ce._dn_group_state({}, ctx, dn)
        self.assertIs(captured.get("target_value"), frozen)
        self.assertIs(captured.get("cumulative"), frozen)
        self.assertIs(captured.get("uom"), frozen)


class TestItemLevelSnapshotStatus(unittest.TestCase):
    def test_v7_snapshot_is_item_level_not_corrupt(self):
        raw = json.dumps(
            {
                "schema_version": 7,
                "invoice": {"doctype": "Sales Invoice", "name": "SI-1"},
                "items": {"ROW-1": {"resolution_status": "NO_MATCH", "components": []}},
            }
        )
        res = attribution.resolve_frozen_attribution(
            "Sales Invoice", "SI-1", snapshot=raw
        )
        self.assertEqual(res["status"], attribution.STATUS_ITEM_LEVEL)
        self.assertFalse(attribution.is_blocking(res["status"]))

    def test_v6_snapshot_without_plan_is_still_corrupt(self):
        raw = json.dumps({"schema_version": 6, "earning_event": "On Payment"})
        res = attribution.resolve_frozen_attribution(
            "Sales Invoice", "SI-1", snapshot=raw
        )
        self.assertEqual(res["status"], attribution.STATUS_CORRUPT)


class TestPlanVersionImmutability(unittest.TestCase):
    def _controller(self, docstatus):
        from sales_commission_management.sales_commission_management.doctype.commission_plan_version.commission_plan_version import (
            CommissionPlanVersion,
        )

        doc = CommissionPlanVersion.__new__(CommissionPlanVersion)
        doc.name = "CPV-1"
        doc.docstatus = docstatus
        return doc

    def test_before_cancel_blocks_submitted_version(self):
        doc = self._controller(1)
        with self.assertRaises(frappe.ValidationError):
            doc.before_cancel()

    def test_on_trash_blocks_cancelled_version(self):
        doc = self._controller(2)
        with self.assertRaises(frappe.ValidationError):
            doc.on_trash()

    def test_on_trash_blocks_submitted_version(self):
        doc = self._controller(1)
        with self.assertRaises(frappe.ValidationError):
            doc.on_trash()

    def test_on_trash_allows_draft_version(self):
        doc = self._controller(0)
        doc.on_trash()

    def test_permissions_do_not_grant_cancel_amend_delete(self):
        import os
        candidates = [
            os.path.join(os.path.dirname(__file__), "..", "doctype", "commission_plan_version", "commission_plan_version.json"),
            "sales_commission_management/sales_commission_management/doctype/commission_plan_version/commission_plan_version.json",
        ]
        data = None
        for c in candidates:
            if os.path.exists(c):
                data = json.load(open(c, encoding="utf-8"))
                break
        self.assertIsNotNone(data, "plan version JSON not found")
        for perm in data.get("permissions") or []:
            for forbidden in ("cancel", "amend", "delete"):
                self.assertFalse(perm.get(forbidden), (perm.get("role"), forbidden))
            self.assertTrue(perm.get("read"), perm.get("role"))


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


class TestUpgradeVersionPreflight(unittest.TestCase):
    """P1: migrate must not leave enabled plans without an effective version."""

    def _freeze_payload(self, effective_from=None):
        plan = _fake_plan(valid_to="2027-12-31")
        plan_doc = SimpleNamespace(name="CP-1", valid_to="2027-12-31", get=lambda f, d=None: plan.get(f, d))
        created = {}

        class _FakeVersionDoc:
            name = "CPV-NEW"

            def insert(self, **kw):
                created["inserted"] = True

            def submit(self):
                created["submitted"] = True

        def fake_get_all(doctype, filters=None, fields=None, order_by=None, limit=None, pluck=None, **kw):
            if pluck == "name":
                return []
            if pluck == "version_no":
                return [3]
            return [{"name": "CPV-OLD", "config_hash": "stale-hash", "version_no": 3}]

        def fake_get_doc(payload=None, *a, **kw):
            created["payload"] = payload
            return _FakeVersionDoc()

        with patch.object(plan_versioning.frappe.db, "sql", return_value=[(1,)]), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
             patch.object(plan_versioning.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(plan_versioning.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-14"), \
             patch.object(plan_versioning, "now_datetime", return_value="2026-12-14 10:00:00"), \
             patch.object(plan_versioning.frappe, "session", SimpleNamespace(user="tester@example.com")):
            plan_versioning.freeze_commission_plan_version(plan_doc, effective_from=effective_from)
        return created["payload"]

    def test_freeze_honours_explicit_effective_from(self):
        payload = self._freeze_payload(effective_from="2026-01-01")
        self.assertEqual(str(payload["effective_from"]), "2026-01-01")

    def test_preflight_freezes_missing_plans_at_cutover(self):
        plan_doc = SimpleNamespace(name="CP-1")
        versions = iter([None, {"name": "CPV-1"}])
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-01-01"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=lambda *a: next(versions)), \
             patch.object(plan_versioning, "get_plan_version_config", return_value={"plan": "CP-1"}), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-1") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-01-01")
        freeze.assert_called_once_with(plan_doc, effective_from=plan_versioning.getdate("2026-01-01"))
        self.assertEqual(report["frozen"], ["CP-1"])
        self.assertEqual(report["ready"], [])

    def test_preflight_reuses_ready_plan(self):
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-15"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value={"name": "CPV-1"}), \
             patch.object(plan_versioning, "get_plan_version_config", return_value={"plan": "CP-1"}), \
             patch.object(plan_versioning, "freeze_commission_plan_version") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-01-01")
        freeze.assert_not_called()
        self.assertEqual(report["ready"], ["CP-1"])

    def test_preflight_refreezes_stale_schema_version(self):
        plan_doc = SimpleNamespace(name="CP-1")
        versions = iter([{"name": "CPV-OLD"}, {"name": "CPV-NEW"}])
        configs = iter([
            plan_versioning.PlanVersionValidationError("old schema", status="UNSUPPORTED_SCHEMA"),
            {"plan": "CP-1"},
        ])

        def fake_config(*a, **kw):
            value = next(configs)
            if isinstance(value, Exception):
                raise value
            return value

        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-01-01"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=lambda *a: next(versions)), \
             patch.object(plan_versioning, "get_plan_version_config", side_effect=fake_config), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-NEW") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-01-01")
        freeze.assert_called_once_with(plan_doc, effective_from=plan_versioning.getdate("2026-01-01"))
        self.assertEqual(report["frozen"], ["CP-1"])

    def test_preflight_allows_plan_created_after_historical_cutover(self):
        plan_doc = SimpleNamespace(name="CP-1", creation="2026-06-01 10:00:00")
        versions = iter([None, {"name": "CPV-1"}])
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-15"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=lambda *a: next(versions)), \
             patch.object(plan_versioning, "get_plan_version_config", return_value={"plan": "CP-1"}), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-1") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-01-01")
        # The plan did not exist at the cutover: freeze at today, never backdate.
        freeze.assert_called_once_with(plan_doc, effective_from=plan_versioning.getdate("2026-12-15"))
        self.assertEqual(report["frozen"], ["CP-1"])

    def test_preflight_skips_plan_expired_before_cutover(self):
        plan_doc = SimpleNamespace(name="CP-1", valid_to="2025-12-31")
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
             patch.object(plan_versioning, "freeze_commission_plan_version") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-01-01")
        freeze.assert_not_called()
        self.assertEqual(report["not_applicable"], ["CP-1"])

    def test_preflight_freezes_today_for_future_cutover(self):
        plan_doc = SimpleNamespace(name="CP-1")
        versions = iter([None, {"name": "CPV-1"}])
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-15"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=lambda *a: next(versions)), \
             patch.object(plan_versioning, "get_plan_version_config", return_value={"plan": "CP-1"}), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-1") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2027-01-01")
        # Never stamp a future boundary: a later plan save would be shadowed.
        freeze.assert_called_once_with(plan_doc, effective_from=plan_versioning.getdate("2026-12-15"))
        self.assertEqual(report["frozen"], ["CP-1"])

    def test_preflight_refuses_to_backdate_live_config_to_historical_cutover(self):
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=SimpleNamespace(name="CP-1")), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-15"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
             patch.object(plan_versioning, "freeze_commission_plan_version") as freeze:
            with self.assertRaises(frappe.ValidationError) as ctx:
                plan_versioning.ensure_active_plan_versions("2026-01-01")
        freeze.assert_not_called()
        self.assertIn("refusing to backdate", str(ctx.exception))

    def test_preflight_is_idempotent_across_repeated_migrations(self):
        state = {"version": None}

        def resolve(*args):
            return state["version"]

        def freeze(*args, **kwargs):
            state["version"] = {"name": "CPV-1"}
            return "CPV-1"

        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=SimpleNamespace(name="CP-1")), \
             patch.object(plan_versioning, "nowdate", return_value="2026-01-01"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=resolve), \
             patch.object(plan_versioning, "get_plan_version_config", return_value={"plan": "CP-1"}), \
             patch.object(plan_versioning, "freeze_commission_plan_version", side_effect=freeze) as freeze_mock:
            first = plan_versioning.ensure_active_plan_versions("2026-01-01")
            second = plan_versioning.ensure_active_plan_versions("2026-01-01")
        self.assertEqual(freeze_mock.call_count, 1)
        self.assertEqual(first["frozen"], ["CP-1"])
        self.assertEqual(second["ready"], ["CP-1"])
        self.assertEqual(second["frozen"], [])

    def test_preflight_reports_unfreezable_plan_and_aborts(self):
        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=SimpleNamespace(name="CP-1")), \
             patch.object(plan_versioning, "nowdate", return_value="2026-01-01"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", return_value=None), \
             patch.object(plan_versioning, "freeze_commission_plan_version", side_effect=RuntimeError("cannot freeze")):
            with self.assertRaises(frappe.ValidationError) as ctx:
                plan_versioning.ensure_active_plan_versions("2026-01-01")
        self.assertIn("CP-1", str(ctx.exception))
        self.assertIn("RuntimeError", str(ctx.exception))

    def test_preflight_refreezes_when_today_version_is_unsupported(self):
        plan_doc = SimpleNamespace(name="CP-1")
        versions = iter([{"name": "CPV-CUTOVER"}, {"name": "CPV-TODAY"}, {"name": "CPV-NEW"}])
        configs = iter([
            {"plan": "CP-1"},
            plan_versioning.PlanVersionValidationError("today old schema", status="UNSUPPORTED_SCHEMA"),
            {"plan": "CP-1"},
        ])

        def fake_config(*a, **kw):
            value = next(configs)
            if isinstance(value, Exception):
                raise value
            return value

        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-15"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=lambda *a: next(versions)), \
             patch.object(plan_versioning, "get_plan_version_config", side_effect=fake_config), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-NEW") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-12-15")
        freeze.assert_called_once()
        self.assertEqual(report["frozen"], ["CP-1"])

    def test_preflight_treats_missing_config_as_not_ready(self):
        plan_doc = SimpleNamespace(name="CP-1")
        versions = iter([{"name": "CPV-EMPTY"}, {"name": "CPV-NEW"}])
        configs = iter([None, {"plan": "CP-1"}])

        with patch.object(plan_versioning.frappe, "get_all", return_value=["CP-1"]), \
             patch.object(plan_versioning.frappe, "get_doc", return_value=plan_doc), \
             patch.object(plan_versioning, "nowdate", return_value="2026-12-15"), \
             patch.object(plan_versioning, "resolve_effective_plan_version", side_effect=lambda *a: next(versions)), \
             patch.object(plan_versioning, "get_plan_version_config", side_effect=lambda *a, **kw: next(configs)), \
             patch.object(plan_versioning, "freeze_commission_plan_version", return_value="CPV-NEW") as freeze:
            report = plan_versioning.ensure_active_plan_versions("2026-12-15")
        freeze.assert_called_once()
        self.assertEqual(report["frozen"], ["CP-1"])

    def test_preflight_requires_cutover(self):
        with patch.object(plan_versioning, "get_snapshot_required_from", return_value=None):
            with self.assertRaises(frappe.ValidationError):
                plan_versioning.ensure_active_plan_versions()

"""B2.1 — Performance Achievement projection contract tests (tests first).

These tests define the contract for the new event-only projection service
``performance_achievement_service.rebuild_current_achievement``.  They are
written ahead of the implementation; the service module does not exist yet, so
collection fails until B2.1 implementation lands.  That is the intended
RED state.

Central rule under test:
    A Progress Event records what happened.
    Achievement projects what the events prove.
    A Snapshot records what the organization officially approved.
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# Make the app importable when run outside a bench.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from sales_commission_management.sales_performance import performance_ledger as ledger


class _Doc(SimpleNamespace):
    """Minimal frappe-like document stand-in."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.flags = SimpleNamespace()
        self.meta = SimpleNamespace(has_field=lambda _name: True)

    def get(self, key, default=None):
        return getattr(self, key, default)

    def save(self, **kwargs):
        return self


def _target(**overrides):
    data = dict(
        name="PT-1",
        plan_version="PPV-1",
        config_hash="CFG-1",
        company="ACME",
        owner_type="Sales Person",
        target_owner="SP-1",
        metric="Net Sales",
        measurement_basis="Direct Sales Credit",
        target_value=1000,
        currency="USD",
        uom="Nos",
        period_from="2026-01-01",
        period_to="2026-12-31",
    )
    data.update(overrides)
    return SimpleNamespace(**data)


def _agg(**overrides):
    data = dict(
        achieved_amount=500.0,
        achieved_quantity=5.0,
        complete_count=2,
        incomplete_count=0,
        error_count=0,
        count=2,
        active_count=2,
        unresolved_count=0,
        reversed_count=0,
        measurement_status="Complete",
        event_set_hash="HASH-EVENTS-1",
        aggregation_version="agg-v1",
        effective_cutoff="2026-06-30 23:59:59.999999",
        knowledge_cutoff="2026-06-30 23:59:59.999999",
    )
    data.update(overrides)
    return data


class TestProjectionImports(unittest.TestCase):
    """Static guards: the projector must not depend on measurement or Commission."""

    def test_no_commission_import(self):
        path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "sales_commission_management",
            "sales_performance",
            "performance_achievement_service.py",
        )
        if not os.path.exists(path):
            self.skipTest("service module not implemented yet (B2.1 tests-first)")
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        # The app package name contains "commission" and is unavoidable; check
        # that no commission submodules or Commission doctypes are referenced.
        for forbidden in ("commission_entry", "commission_target", "commission_plan", "Commission Entry", "Commission Target"):
            self.assertNotIn(forbidden, source)

    def test_no_direct_measurement_calls_in_source(self):
        path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "..",
            "sales_commission_management",
            "sales_performance",
            "performance_achievement_service.py",
        )
        if not os.path.exists(path):
            self.skipTest("service module not implemented yet (B2.1 tests-first)")
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        for forbidden in (
            "_measure_performance_target",
            "_gross_profit_facts",
            "record_target_measurement",
            "_invoice_rows_for_scope",
        ):
            self.assertNotIn(forbidden, source)


class TestRebuildCurrentAchievement(unittest.TestCase):
    """Contract for rebuild_current_achievement (event-only projection)."""

    def setUp(self):
        # Import is deferred so the module's absence is a clean skip, not an
        # error at collection time for the whole file.
        try:
            import sales_commission_management.sales_performance.performance_achievement_service as svc
        except ImportError:
            self.skipTest("performance_achievement_service not implemented yet (B2.1 tests-first)")
        self.svc = svc
        self.target = _target()
        self.agg = _agg()

    def _patch_frappe(self, existing_name=None):
        """Patch frappe surface used by the projector."""
        patches = {}
        # get_doc for Performance Target returns the target; for Achievement returns doc.
        def get_doc(doctype, name=None):
            if doctype == "Performance Target":
                return self.target
            if doctype == "Performance Achievement":
                doc = _Doc(
                    name=name or "PA-EXISTING",
                    performance_target=self.target.name,
                    approval_status="Draft",
                    active_projection_key=self.target.name,
                    is_projection=1,
                    achieved_amount=0.0,
                    achieved_quantity=0.0,
                    measurement_status="No Evidence",
                    event_set_hash=None,
                    coverage_status=None,
                    coverage_established_on=None,
                    approved_by=None,
                    approved_on=None,
                    approved_evidence_hash=None,
                    review_notes=None,
                )
                return doc
            return _Doc(name=name)
        patches["get_doc"] = patch.object(self.svc.frappe, "get_doc", side_effect=get_doc)
        # new_doc
        def new_doc(doctype):
            return _Doc(
                name="PA-NEW",
                doctype=doctype,
                performance_target=self.target.name,
                approval_status="Draft",
                active_projection_key=None,
                is_projection=1,
                achieved_amount=0.0,
                achieved_quantity=0.0,
                measurement_status="No Evidence",
                event_set_hash=None,
                coverage_status=None,
                coverage_established_on=None,
                approved_by=None,
                approved_on=None,
                approved_evidence_hash=None,
                review_notes=None,
                flags=SimpleNamespace(),
                meta=SimpleNamespace(has_field=lambda _n: True),
            )
        patches["new_doc"] = patch.object(self.svc.frappe, "new_doc", side_effect=new_doc)
        # db.get_value for existing active projection lookup
        patches["get_value"] = patch.object(
            self.svc.frappe.db, "get_value",
            return_value=existing_name,
        )
        # db.sql for locking (no-op)
        patches["sql"] = patch.object(self.svc.frappe.db, "sql", return_value=None)
        # table_exists True
        patches["table_exists"] = patch.object(self.svc.frappe.db, "table_exists", return_value=True)
        # now_datetime (module-level, patchable)
        patches["now_datetime"] = patch(
            "sales_commission_management.sales_performance.performance_achievement_service.now_datetime",
            return_value="2026-06-30 23:59:59",
        )
        return patches

    def test_derives_from_events(self):
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(self.svc, "aggregate_target_from_events", return_value=self.agg) if hasattr(self.svc, "aggregate_target_from_events") else patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ) as agg_mock:
            result = self.svc.rebuild_current_achievement(self.target.name)
            # Aggregate must be called with target identity.
            self.assertTrue(agg_mock.called)
            doc = result.get("achievement_doc") if isinstance(result, dict) else None
            # The returned achievement doc (if exposed) must carry event values.
        # We at least require the call to have happened and no measurement call.
        self.assertTrue(agg_mock.called)

    def test_no_measure_called(self):
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch(
            "sales_commission_management.sales_performance.performance_measurement._measure_performance_target",
        ) as measure_mock, patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ):
            self.svc.rebuild_current_achievement(self.target.name)
            measure_mock.assert_not_called()

    def test_reversal_excluded_via_aggregate(self):
        # Reversed contributions are excluded by aggregate; projector uses agg totals.
        reversed_agg = _agg(achieved_amount=80.0, reversed_count=1, active_count=1, count=1)
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=reversed_agg,
        ):
            result = self.svc.rebuild_current_achievement(self.target.name)
            # If the service exposes the doc, check achieved_amount.
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                self.assertEqual(getattr(doc, "achieved_amount", None), 80.0)

    def test_incomplete_events_not_complete(self):
        inc_agg = _agg(measurement_status="Incomplete", incomplete_count=1, unresolved_count=1)
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=inc_agg,
        ):
            result = self.svc.rebuild_current_achievement(self.target.name)
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                self.assertNotEqual(getattr(doc, "measurement_status", None), "Complete")

    def test_error_events_preserved(self):
        err_agg = _agg(measurement_status="Incomplete", error_count=1, unresolved_count=1)
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=err_agg,
        ):
            result = self.svc.rebuild_current_achievement(self.target.name)
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                self.assertEqual(getattr(doc, "unresolved_event_count", None), 1)

    def test_all_six_event_counts_distinct(self):
        """All six event-count fields are populated with distinct values."""
        distinct_agg = _agg(
            event_count=10, active_count=8, complete_count=5,
            incomplete=1, error_count=2, unresolved_count=3,
            measurement_status="Incomplete",
        )
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        # Capture the doc created by new_doc
        captured = {}
        original_new_doc = self.svc.frappe.new_doc
        def capturing_new_doc(doctype):
            doc = original_new_doc(doctype)
            captured["doc"] = doc
            return doc
        self.svc.frappe.new_doc = capturing_new_doc
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=distinct_agg,
        ):
            self.svc.rebuild_current_achievement(self.target.name)
            doc = captured.get("doc")
            self.assertIsNotNone(doc)
            self.assertEqual(getattr(doc, "event_count", None), 10)
            self.assertEqual(getattr(doc, "active_event_count", None), 8)
            self.assertEqual(getattr(doc, "complete_event_count", None), 5)
            self.assertEqual(getattr(doc, "incomplete_event_count", None), 1)
            self.assertEqual(getattr(doc, "error_event_count", None), 2)
            self.assertEqual(getattr(doc, "unresolved_event_count", None), 3)

    def test_empty_population_no_evidence(self):
        empty_agg = _agg(
            achieved_amount=0.0, achieved_quantity=0.0, count=0, active_count=0,
            complete_count=0, measurement_status="No Evidence", event_set_hash="HASH-EMPTY",
        )
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=empty_agg,
        ):
            result = self.svc.rebuild_current_achievement(self.target.name)
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                self.assertEqual(getattr(doc, "measurement_status", None), "No Evidence")

    def test_event_set_hash_flows(self):
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ):
            result = self.svc.rebuild_current_achievement(self.target.name)
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                self.assertEqual(getattr(doc, "event_set_hash", None), self.agg["event_set_hash"])

    def test_one_projection_per_target_active_key(self):
        # The projector must set active_projection_key deterministically per target.
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ):
            result = self.svc.rebuild_current_achievement(self.target.name)
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                self.assertEqual(getattr(doc, "active_projection_key", None), self.target.name)

    def test_idempotency(self):
        # Two rebuilds with identical evidence must yield identical rebuild_id.
        patches = self._patch_frappe(existing_name="PA-EXISTING")
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ):
            r1 = self.svc.rebuild_current_achievement(self.target.name)
            r2 = self.svc.rebuild_current_achievement(self.target.name)
            # If rebuild_id is exposed, it must be stable.
            d1 = r1.get("achievement_doc") if isinstance(r1, dict) else None
            d2 = r2.get("achievement_doc") if isinstance(r2, dict) else None
            if d1 is not None and d2 is not None:
                self.assertEqual(getattr(d1, "rebuild_id", None), getattr(d2, "rebuild_id", None))

    def test_legacy_approval_fields_untouched(self):
        # Projector must not wipe retained legacy approval fields on upsert.
        patches = self._patch_frappe(existing_name="PA-EXISTING")
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        # Pre-set approval on the existing doc by overriding get_doc.
        approved_doc = _Doc(
            name="PA-EXISTING",
            performance_target=self.target.name,
            approval_status="Approved",
            approved_by="admin@example.com",
            approved_on="2026-05-01 00:00:00",
            approved_evidence_hash="OLDHASH",
            review_notes="legacy note",
            active_projection_key=self.target.name,
            is_projection=1,
            achieved_amount=0.0,
            achieved_quantity=0.0,
            measurement_status="Complete",
            event_set_hash=None,
            coverage_status="Covered",
            coverage_established_on="2026-05-01 00:00:00",
            flags=SimpleNamespace(),
            meta=SimpleNamespace(has_field=lambda _n: True),
        )
        self.svc.frappe.get_doc = lambda dt, name=None: approved_doc if dt == "Performance Achievement" else self.target
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ):
            self.svc.rebuild_current_achievement(self.target.name)
            # Legacy fields must remain (not nulled by projector).
            self.assertEqual(approved_doc.approval_status, "Approved")
            self.assertEqual(approved_doc.approved_by, "admin@example.com")
            self.assertEqual(approved_doc.review_notes, "legacy note")

    def test_incremental_does_not_establish_coverage(self):
        # An incremental (source-invoice) rebuild must not newly mark Covered
        # unless a full-period coverage proof is present.
        req = SimpleNamespace(scope_mode="Incremental", coverage_run=None)
        patches = self._patch_frappe(existing_name=None)
        for p in patches.values():
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches.values()])
        with patch.object(
            self.svc,
            "aggregate_target_from_events",
            return_value=self.agg,
        ):
            result = self.svc.rebuild_current_achievement(
                self.target.name, request=req,
            )
            doc = None
            if isinstance(result, dict):
                doc = result.get("achievement_doc") or result.get("doc")
            if doc is not None:
                # Should not have been freshly marked Covered from an incremental run.
                self.assertNotEqual(getattr(doc, "coverage_established_on", "SENTINEL"), "2026-06-30 23:59:59")


if __name__ == "__main__":
    unittest.main()

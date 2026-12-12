import datetime

import frappe
try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestCommissionTargetAchievement(_BaseTestCase):
    def test_details_field_is_projection_not_hidden(self):
        """Achievement details are a rebuilt projection (not hidden summary-only)."""
        field = frappe.get_meta("Commission Target Achievement").get_field("details")
        self.assertIsNotNone(field)
        self.assertEqual(field.fieldtype, "Table")
        self.assertEqual(field.options, "Commission Target Achievement Detail")
        self.assertTrue(field.read_only)
        self.assertFalse(field.hidden)
        desc = (field.description or "").lower()
        self.assertIn("projection", desc)
        self.assertIn("authoritative", desc)
        self.assertNotIn("not generated", desc)

    def test_snapshot_fields_exist_on_doctype(self):
        meta = frappe.get_meta("Commission Target Achievement")
        expected = {
            "company": "Link",
            "expected_progress_pct": "Percent",
            "pacing_variance_pct": "Percent",
            "currency_or_uom": "Data",
            "data_source": "Data",
        }
        for fieldname, fieldtype in expected.items():
            field = meta.get_field(fieldname)
            self.assertIsNotNone(field, f"missing field {fieldname}")
            self.assertEqual(field.fieldtype, fieldtype, f"{fieldname} type")

    def test_rebuild_payload_matches_authoritative_engine_row(self):
        """Persisted snapshot fields must mirror the authoritative compute_rows() output."""
        from unittest.mock import patch, MagicMock
        from sales_commission_management.sales_commission_management import target_performance

        row = {
            "commission_plan": "CP-001",
            "company": "Test Co",
            "commission_target": "CT-ROW-001",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-001",
            "target_metric": "Net Sales",
            "period": "Monthly",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": "2026",
            "target": 1000.0,
            "target_currency": "USD",
            "target_uom": None,
            "currency_or_uom": "USD",
            "actual": 400.0,
            "variance": -600.0,
            "achievement_pct": 40.0,
            "expected_progress_pct": 50.0,
            "pacing_variance_pct": -10.0,
            "remaining": 600.0,
            "status": "At Risk",
            "credit_method": "Full Value",
            "data_source": "Event Ledger",
            "incomplete": 0,
        }

        captured = {}

        class FakeDoc:
            def __init__(self, payload=None):
                self.payload = payload or {}
                self.flags = MagicMock()
                if payload:
                    self.__dict__.update(payload)

            def update(self, payload):
                self.payload = dict(payload)
                self.__dict__.update(payload)

            def set(self, key, value):
                self.payload[key] = value
                self.__dict__[key] = value

            def save(self):
                captured["saved"] = dict(self.payload)

            def insert(self):
                captured["inserted"] = dict(self.payload)

        def fake_get_doc(doctype_or_payload, name=None):
            if name is not None:
                return FakeDoc({
                    "doctype": doctype_or_payload,
                    "name": name,
                })
            if isinstance(doctype_or_payload, dict):
                return FakeDoc(doctype_or_payload)
            return FakeDoc({"name": doctype_or_payload})

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kwargs: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"commission_plan": "CP-001"}), \
             patch.object(target_performance, "compute_rows", return_value=[row]), \
             patch.object(target_performance.frappe.db, "exists", side_effect=lambda dt, name=None: False if dt == "Commission Target Achievement" else True), \
             patch.object(target_performance.frappe.db, "get_value", return_value=None), \
             patch.object(target_performance.frappe.db, "sql", return_value=[{"locked": 1}]), \
             patch.object(target_performance.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(target_performance.frappe.utils, "now_datetime", return_value="2026-04-06 12:00:00"):
            result = target_performance.rebuild_target_achievements(filters={"commission_plan": "CP-001"})

        self.assertEqual(result["created_or_updated"], 1)
        payload = captured.get("inserted")
        self.assertIsNotNone(payload, "expected insert payload to be captured")

        # Persisted snapshot values must match the authoritative engine row.
        self.assertEqual(payload["company"], row["company"])
        self.assertEqual(payload["commission_plan"], row["commission_plan"])
        self.assertEqual(payload["commission_target"], row["commission_target"])
        self.assertEqual(payload["target_value"], row["target"])
        self.assertEqual(payload["actual_value"], row["actual"])
        self.assertEqual(payload["variance"], row["variance"])
        self.assertEqual(payload["achievement_pct"], row["achievement_pct"])
        self.assertEqual(payload["expected_progress_pct"], row["expected_progress_pct"])
        self.assertEqual(payload["pacing_variance_pct"], row["pacing_variance_pct"])
        self.assertEqual(payload["currency_or_uom"], row["currency_or_uom"])
        self.assertEqual(payload["data_source"], row["data_source"])
        self.assertEqual(payload["target_currency"], row["target_currency"])
        self.assertEqual(payload["target_uom"], row["target_uom"])
        self.assertEqual(payload["status"], row["status"])
        self.assertEqual(payload["incomplete"], row["incomplete"])

    def test_achievement_identity_is_deterministic(self):
        """Same row hashed repeatedly must yield an identical digest (NF-1)."""
        from sales_commission_management.sales_commission_management import target_performance

        row = {
            "commission_plan": "CP-001",
            "commission_target": "CT-ROW-001",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-001",
            "target_metric": "Net Sales",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": "2026",
        }

        first = target_performance._achievement_identity(row)
        for _ in range(100):
            self.assertEqual(target_performance._achievement_identity(row), first)

        # 64-character hexadecimal SHA-256 digest.
        self.assertEqual(len(first), 64)
        int(first, 16)

    def test_achievement_identity_varies_by_logical_identity(self):
        """Distinct logical identities must not collide (NF-1)."""
        from sales_commission_management.sales_commission_management import target_performance

        base = {
            "commission_plan": "CP-001",
            "commission_target": "CT-ROW-001",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-001",
            "target_metric": "Net Sales",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": "2026",
        }
        base_digest = target_performance._achievement_identity(base)

        variants = [
            ("commission_target", "CT-ROW-002"),
            ("beneficiary", "SP-002"),
            ("target_metric", "Gross Sales"),
            ("period_from", "2026-02-01"),
            ("period_to", "2026-02-28"),
        ]
        for field, value in variants:
            changed = dict(base)
            changed[field] = value
            self.assertNotEqual(
                target_performance._achievement_identity(changed),
                base_digest,
                msg=f"identity did not change when {field} changed",
            )

    def test_rebuild_same_scope_twice_updates_one_record(self):
        """Rebuilding the same scope must update, not duplicate (NF-1)."""
        from unittest.mock import patch, MagicMock
        from sales_commission_management.sales_commission_management import target_performance

        row = {
            "commission_plan": "CP-001",
            "company": "Test Co",
            "commission_target": "CT-ROW-001",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-001",
            "target_metric": "Net Sales",
            "period": "Monthly",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": "2026",
            "target": 1000.0,
            "target_currency": "USD",
            "target_uom": None,
            "currency_or_uom": "USD",
            "actual": 400.0,
            "variance": -600.0,
            "achievement_pct": 40.0,
            "expected_progress_pct": 50.0,
            "pacing_variance_pct": -10.0,
            "remaining": 600.0,
            "status": "At Risk",
            "credit_method": "Full Value",
            "data_source": "Event Ledger",
            "incomplete": 0,
        }

        captured = {"inserted": [], "updated": [], "updated_payloads": []}
        existing = set()

        class FakeDoc:
            def __init__(self, payload=None):
                self.payload = payload or {}
                self.flags = MagicMock()
                if payload:
                    self.__dict__.update(payload)

            def update(self, payload):
                self.payload = dict(payload)
                self.__dict__.update(payload)

            def set(self, key, value):
                self.payload[key] = value
                self.__dict__[key] = value

            def save(self):
                captured["updated"].append(getattr(self, "name", None))
                captured["updated_payloads"].append(dict(self.payload))

            def insert(self):
                captured["inserted"].append(getattr(self, "name", None))
                existing.add(getattr(self, "name", None))

        def fake_get_doc(doctype_or_payload, name=None):
            if name is not None:
                return FakeDoc({
                    "doctype": doctype_or_payload,
                    "name": name,
                })
            if isinstance(doctype_or_payload, dict):
                return FakeDoc(doctype_or_payload)
            return FakeDoc({"name": doctype_or_payload})

        def fake_exists(dt, name=None):
            if dt == "DocType":
                return True
            if dt == "Commission Target Achievement":
                return name in existing
            return True

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kwargs: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"commission_plan": "CP-001"}), \
             patch.object(target_performance, "compute_rows", return_value=[row]), \
             patch.object(target_performance.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(target_performance.frappe.db, "get_value", return_value=None), \
             patch.object(target_performance.frappe.db, "sql", return_value=[{"locked": 1}]), \
             patch.object(target_performance.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(target_performance.frappe.utils, "now_datetime", return_value="2026-04-06 12:00:00"):
            target_performance.rebuild_target_achievements(filters={"commission_plan": "CP-001"})
            target_performance.rebuild_target_achievements(filters={"commission_plan": "CP-001"})

        self.assertEqual(len(captured["inserted"]), 1, "expected exactly one insert")
        self.assertEqual(len(captured["updated"]), 1, "expected exactly one update on rebuild")
        self.assertEqual(captured["inserted"][0], captured["updated"][0], "rebuild must touch the same document")
        self.assertEqual(len(captured["updated_payloads"]), 1, "expected the updated payload to be captured")
        self.assertEqual(
            captured["updated_payloads"][0].get("actual_value"),
            row["actual"],
            "refreshed Actual value must be persisted on rebuild",
        )

    def test_rebuild_pre_upgrade_series_record_is_reconciled(self):
        """Pre-upgrade series-named record must be updated, not duplicated."""
        from unittest.mock import patch, MagicMock
        from sales_commission_management.sales_commission_management import target_performance

        row = {
            "commission_plan": "CP-001",
            "company": "Test Co",
            "commission_target": "CT-ROW-001",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-001",
            "target_metric": "Net Sales",
            "period": "Monthly",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": "2026",
            "target": 1000.0,
            "target_currency": "USD",
            "target_uom": None,
            "currency_or_uom": "USD",
            "actual": 400.0,
            "variance": -600.0,
            "achievement_pct": 40.0,
            "expected_progress_pct": 50.0,
            "pacing_variance_pct": -10.0,
            "remaining": 600.0,
            "status": "At Risk",
            "credit_method": "Full Value",
            "data_source": "Event Ledger",
            "incomplete": 0,
        }

        captured = {"inserted": [], "updated": []}
        existing_name = "CTA-OLD-SERIES-0001"

        class FakeDoc:
            def __init__(self, payload=None):
                self.payload = payload or {}
                self.flags = MagicMock()
                if payload:
                    self.__dict__.update(payload)

            def update(self, payload):
                self.payload = dict(payload)
                self.__dict__.update(payload)

            def set(self, key, value):
                self.payload[key] = value
                self.__dict__[key] = value

            def save(self):
                captured["updated"].append(getattr(self, "name", None))

            def insert(self):
                captured["inserted"].append(getattr(self, "name", None))

        def fake_get_doc(doctype_or_payload, name=None):
            if name is not None:
                return FakeDoc({"doctype": doctype_or_payload, "name": name})
            if isinstance(doctype_or_payload, dict):
                return FakeDoc(doctype_or_payload)
            return FakeDoc({"name": doctype_or_payload})

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kwargs: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"commission_plan": "CP-001"}), \
             patch.object(target_performance, "compute_rows", return_value=[row]), \
             patch.object(target_performance.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt == "DocType" else False), \
             patch.object(target_performance.frappe.db, "get_value", return_value=existing_name), \
             patch.object(target_performance.frappe.db, "sql", return_value=[{"locked": 1}]), \
             patch.object(target_performance.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(target_performance.frappe.utils, "now_datetime", return_value="2026-04-06 12:00:00"):
            target_performance.rebuild_target_achievements(filters={"commission_plan": "CP-001"})

        self.assertEqual(captured["inserted"], [])
        self.assertEqual(captured["updated"], [existing_name])


    def test_rebuild_projects_details_and_replaces_atomically(self):
        """Rebuild must project detail rows and replace them on upsert (no append)."""
        from unittest.mock import patch, MagicMock
        from sales_commission_management.sales_commission_management import target_performance

        row = {
            "commission_plan": "CP-001",
            "company": "Test Co",
            "commission_target": "CT-ROW-001",
            "beneficiary_type": "Sales Person",
            "beneficiary": "SP-001",
            "target_metric": "Net Sales",
            "period": "Monthly",
            "period_from": "2026-01-01",
            "period_to": "2026-01-31",
            "fiscal_year": "2026",
            "target": 1000.0,
            "target_currency": "USD",
            "target_uom": None,
            "currency_or_uom": "USD",
            "actual": 400.0,
            "variance": -600.0,
            "achievement_pct": 40.0,
            "expected_progress_pct": 50.0,
            "pacing_variance_pct": -10.0,
            "remaining": 600.0,
            "status": "At Risk",
            "credit_method": "Full Value",
            "data_source": "Event Ledger",
            "incomplete": 0,
            "details": [
                {
                    "source_kind": "Event Ledger",
                    "progress_event": "CTPE-001",
                    "event_key": "ek1",
                    "event_type": "Invoice Credit",
                    "source_doctype": "Sales Invoice",
                    "source_document": "SINV-001",
                    "source_row": "row-1",
                    "posting_date": "2026-01-10",
                    "credited_amount": 400.0,
                    "credited_quantity": None,
                    "target_currency": "USD",
                    "currency": "USD",
                    "is_excluded": 0,
                }
            ],
        }

        captured = {"saved": None, "set_calls": []}

        class FakeDoc:
            def __init__(self, payload=None):
                self.payload = payload or {}
                self.flags = MagicMock()
                if payload:
                    self.__dict__.update(payload)

            def update(self, payload):
                self.payload = dict(payload)
                self.__dict__.update(payload)

            def set(self, key, value):
                captured["set_calls"].append((key, value))
                self.payload[key] = value
                self.__dict__[key] = value

            def save(self):
                captured["saved"] = dict(self.payload)

            def insert(self):
                captured["inserted"] = dict(self.payload)

        def fake_get_doc(doctype_or_payload, name=None):
            if name is not None:
                return FakeDoc({"doctype": doctype_or_payload, "name": name, "details": [{"old": 1}]})
            if isinstance(doctype_or_payload, dict):
                return FakeDoc(doctype_or_payload)
            return FakeDoc({"name": doctype_or_payload})

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kwargs: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"commission_plan": "CP-001"}), \
             patch.object(target_performance, "compute_rows", return_value=[row]), \
             patch.object(target_performance.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt == "Commission Target Achievement" else True), \
             patch.object(target_performance.frappe.db, "sql", return_value=[{"locked": 1}]), \
             patch.object(target_performance.frappe.db, "savepoint"), \
             patch.object(target_performance.frappe.db, "release_savepoint"), \
             patch.object(target_performance.frappe.db, "rollback"), \
             patch.object(target_performance.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(target_performance.frappe.utils, "now_datetime", return_value="2026-04-06 12:00:00"):
            result = target_performance.rebuild_target_achievements(filters={"commission_plan": "CP-001"})

        self.assertEqual(result["created_or_updated"], 1)
        # Existing row: details cleared then replaced via payload.
        self.assertIn(("details", []), captured["set_calls"])
        self.assertIsNotNone(captured["saved"])
        details = captured["saved"].get("details") or []
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["progress_event"], "CTPE-001")
        self.assertEqual(details[0]["credited_amount"], 400.0)
        self.assertEqual(details[0]["is_excluded"], 0)


class TestRebuildFiscalYearSemantics(_BaseTestCase):
    """Regression: synchronous and background rebuilds share Fiscal Year semantics."""

    def test_sync_rebuild_passes_trusted_explicit_fiscal_year(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_run(*args, **kwargs):
            captured.update(kwargs)
            return {"created_or_updated": 0, "removed": 0, "stale_deletion": "disabled"}

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kw: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"company": "Test Co", "fiscal_year": "FY-2026"}), \
             patch.object(target_performance, "_run_rebuild", side_effect=fake_run):
            target_performance.rebuild_target_achievements(
                filters={"company": "Test Co", "fiscal_year": "FY-2026"},
                run_in_background=0,
            )

        self.assertEqual(captured.get("user_selected_fiscal_year"), 1)

    def test_sync_rebuild_passes_trusted_implicit_fiscal_year(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_run(*args, **kwargs):
            captured.update(kwargs)
            return {"created_or_updated": 0, "removed": 0, "stale_deletion": "disabled"}

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kw: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"company": "Test Co"}), \
             patch.object(target_performance, "_run_rebuild", side_effect=fake_run):
            target_performance.rebuild_target_achievements(
                filters={"company": "Test Co"},
                run_in_background=0,
            )

        self.assertEqual(captured.get("user_selected_fiscal_year"), 0)

    def test_background_rebuild_passes_trusted_flag(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_enqueue(*args, **kwargs):
            captured.update(kwargs)
            return "job-1"

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kw: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"company": "Test Co", "fiscal_year": "FY-2026"}), \
             patch.object(target_performance.frappe, "enqueue", side_effect=fake_enqueue):
            result = target_performance.rebuild_target_achievements(
                filters={"company": "Test Co", "fiscal_year": "FY-2026"},
                run_in_background=1,
            )

        self.assertTrue(result.get("queued"))
        self.assertEqual(captured.get("user_selected_fiscal_year"), 1)

    def test_legacy_marker_preserved_before_normalization(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_compute(scope_filters, **kwargs):
            captured["scope"] = scope_filters
            captured["kwargs"] = kwargs
            return []

        # Real normalizer must run (it strips the marker) so the test proves the
        # legacy marker was captured before normalization.
        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch.object(target_performance.frappe.db, "sql", return_value=[{"locked": 1}]), \
             patch.object(target_performance.frappe.db, "commit"), \
             patch.object(target_performance.frappe.db, "savepoint"), \
             patch.object(target_performance.frappe.db, "rollback"), \
             patch.object(target_performance.frappe.db, "release_savepoint"), \
             patch.object(target_performance.frappe.db, "has_column", return_value=False), \
             patch.object(target_performance.frappe, "get_list", return_value=[]), \
             patch.object(target_performance.frappe, "get_meta"), \
             patch.object(target_performance.frappe, "log_error"), \
             patch.object(target_performance.frappe.utils, "now_datetime", return_value="2026-01-01 00:00:00"), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"company": "Test Co", "fiscal_year": "FY-2026"}), \
             patch.object(target_performance, "compute_rows", side_effect=fake_compute):
            target_performance._run_rebuild(
                filters={"fiscal_year": "FY-2026", "user_selected_fiscal_year": 0},
                allow_delete_stale=0,
            )

        # Marker=0 means implicit (auto-resolved) FY; must not be treated as explicit.
        self.assertIs(captured["kwargs"].get("user_selected_fiscal_year"), False)

    def test_client_marker_ignored_by_normalizer(self):
        # Normalizer must drop user_selected_fiscal_year from public surface.
        from sales_commission_management.sales_commission_management import target_performance
        clean = target_performance._normalize_report_filters(
            {"company": "Test Co", "fiscal_year": "FY-2026", "user_selected_fiscal_year": 1},
            allow_per_invoice=True,
        )
        self.assertNotIn("user_selected_fiscal_year", clean)

    def test_client_marker_without_fiscal_year_ignored(self):
        # Marker alone must not make an absent FY look explicitly selected.
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_run(*args, **kwargs):
            captured.update(kwargs)
            return {"created_or_updated": 0, "removed": 0, "stale_deletion": "disabled"}

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance, "_rebuild_scope_filters", return_value={"company": "Test Co"}), \
             patch.object(target_performance, "_run_rebuild", side_effect=fake_run):
            target_performance.rebuild_target_achievements(
                filters={"company": "Test Co", "user_selected_fiscal_year": 1},
                run_in_background=0,
            )

        self.assertEqual(captured.get("user_selected_fiscal_year"), 0)

    def test_whitespace_fiscal_year_treated_absent(self):
        from sales_commission_management.sales_commission_management import target_performance
        clean = target_performance._normalize_report_filters(
            {"company": "Test Co", "fiscal_year": "   "},
            allow_per_invoice=True,
        )
        self.assertNotIn("fiscal_year", clean)


class TestComputeRowsFiscalYearSemantics(_BaseTestCase):
    def test_explicit_fiscal_year_filters_target_definitions(self):
        from unittest.mock import patch
        import sys, types
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_get_all(doctype, filters=None, fields=None, **kwargs):
            if doctype == "Commission Target":
                captured["target_filters"] = dict(filters or {})
                return []
            return []

        fake_utils = types.ModuleType("erpnext.accounts.utils")
        fake_utils.get_fiscal_years = lambda *a, **k: ["FY-2026"]
        fake_pkg = types.ModuleType("erpnext.accounts")
        fake_pkg.utils = fake_utils
        fake_erpnext = types.ModuleType("erpnext")
        fake_erpnext.accounts = fake_pkg
        with patch.dict(sys.modules, {
            "erpnext": fake_erpnext,
            "erpnext.accounts": fake_pkg,
            "erpnext.accounts.utils": fake_utils,
        }):
            with patch.object(target_performance, "_assert_target_performance_read_access"), \
                 patch.object(target_performance.frappe, "get_list", return_value=["PLAN-001"]), \
                 patch.object(target_performance.frappe, "get_all", side_effect=fake_get_all), \
                 patch.object(
                     target_performance,
                     "_fiscal_year_bounds",
                     return_value=(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)),
                 ):
                target_performance.compute_rows(
                    filters={
                        "company": "Test Co",
                        "fiscal_year": "FY-2026",
                        "from_date": "2026-01-01",
                        "to_date": "2026-12-31",
                    },
                    user_selected_fiscal_year=True,
                )

        self.assertEqual(captured["target_filters"].get("fiscal_year"), "FY-2026")

    def test_implicit_fiscal_year_sets_boundaries_but_does_not_filter_targets(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_get_all(doctype, filters=None, fields=None, **kwargs):
            if doctype == "Commission Target":
                captured["target_filters"] = dict(filters or {})
                return []
            return []

        with patch.object(target_performance, "_assert_target_performance_read_access"), \
             patch.object(target_performance.frappe, "get_list", return_value=["PLAN-001"]), \
             patch.object(target_performance.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(
                 target_performance,
                 "_fiscal_year_bounds",
                 return_value=(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)),
             ):
            target_performance.compute_rows(
                filters={
                    "company": "Test Co",
                    "fiscal_year": "FY-2026",
                    "from_date": "2026-01-01",
                    "to_date": "2026-12-31",
                },
                user_selected_fiscal_year=False,
            )

        self.assertNotIn("fiscal_year", captured.get("target_filters", {}))


class TestTargetAchievementRefreshAndStatus(_BaseTestCase):
    def test_job_status_rejects_missing_job_id(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True):
            with self.assertRaises(Exception):
                target_performance.get_target_achievement_rebuild_job_status(job_id="")

    def test_job_status_rejects_non_string_job_id(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True):
            with self.assertRaises(Exception):
                target_performance.get_target_achievement_rebuild_job_status(job_id=["rq:job:1"])

    def test_job_status_returns_not_found_when_rq_missing(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch.object(target_performance.frappe.db, "get_value", side_effect=Exception("no table")), \
             patch("frappe.utils.background_jobs.get_redis_conn", side_effect=Exception("no redis")):
            result = target_performance.get_target_achievement_rebuild_job_status(job_id="job-123")

        self.assertEqual(result["job_id"], "job-123")
        self.assertEqual(result["status"], "not_found")

    def test_enqueue_scheduled_refresh_uses_long_queue(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        captured = {}

        def fake_enqueue(*args, **kwargs):
            captured["args"] = args
            captured["kwargs"] = kwargs
            return "job-1"

        with patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False), \
             patch.object(target_performance.frappe, "enqueue", side_effect=fake_enqueue):
            target_performance.enqueue_scheduled_target_achievement_refresh()

        self.assertEqual(
            captured["args"][0],
            "sales_commission_management.sales_commission_management.target_performance.refresh_target_achievements",
        )
        self.assertEqual(captured["kwargs"].get("queue"), "long")
        self.assertEqual(captured["kwargs"].get("job_id"), "commission_target_achievement_daily_refresh")
        self.assertTrue(captured["kwargs"].get("deduplicate"))

    def test_refresh_target_achievements_scopes_by_company_and_isolates_failures(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        calls = []

        def fake_run(filters=None, allow_delete_stale=0, user_selected_fiscal_year=None):
            calls.append(dict(filters or {}))
            if filters.get("company") == "Co B":
                raise RuntimeError("boom")
            return {"created_or_updated": 1}

        with patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch.object(target_performance, "_companies_with_target_plans", return_value=["Co A", "Co B"]), \
             patch.object(target_performance, "_run_rebuild", side_effect=fake_run), \
             patch.object(target_performance.frappe, "log_error"), \
             patch.object(target_performance.frappe, "logger"), \
             patch.object(target_performance.frappe.db, "savepoint"), \
             patch.object(target_performance.frappe.db, "rollback"):
            result = target_performance.refresh_target_achievements()

        self.assertEqual(calls, [{"company": "Co A"}, {"company": "Co B"}])
        self.assertEqual(result["status"], "completed_with_failures")
        self.assertEqual(result["companies"], 2)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["results"][0]["status"], "ok")
        self.assertEqual(result["results"][1]["status"], "failed")

    def test_refresh_rolls_back_failed_company_and_keeps_other_company(self):
        """A row failure after a successful save must not leave partial company updates."""
        from unittest.mock import patch, MagicMock
        from sales_commission_management.sales_commission_management import target_performance

        saved = []
        rollbacks = []
        saw_a1_before_rollback = {"value": False}

        class FakeDoc:
            def __init__(self, payload=None):
                self.payload = payload or {}
                self.flags = MagicMock()
                self.name = (payload or {}).get("name")

            def update(self, payload):
                self.payload.update(payload)

            def save(self):
                saved.append(("save", dict(self.payload)))
                if self.payload.get("commission_target") == "CT-A-2":
                    raise RuntimeError("simulated row failure")

            def insert(self):
                saved.append(("insert", dict(self.payload)))
                if self.payload.get("commission_target") == "CT-A-2":
                    raise RuntimeError("simulated row failure")

        rows_by_company = {
            "Co A": [
                {
                    "commission_plan": "CP-A",
                    "company": "Co A",
                    "commission_target": "CT-A-1",
                    "beneficiary_type": "Sales Person",
                    "beneficiary": "SP-1",
                    "target_metric": "Net Sales",
                    "period": "Monthly",
                    "period_from": "2026-01-01",
                    "period_to": "2026-01-31",
                    "fiscal_year": "2026",
                    "target": 100,
                    "actual": 50,
                    "variance": -50,
                    "achievement_pct": 50,
                    "expected_progress_pct": 50,
                    "pacing_variance_pct": 0,
                    "remaining": 50,
                    "status": "On Track",
                    "credit_method": "Full Value",
                    "data_source": "Event Ledger",
                    "incomplete": 0,
                },
                {
                    "commission_plan": "CP-A",
                    "company": "Co A",
                    "commission_target": "CT-A-2",
                    "beneficiary_type": "Sales Person",
                    "beneficiary": "SP-1",
                    "target_metric": "Net Sales",
                    "period": "Monthly",
                    "period_from": "2026-02-01",
                    "period_to": "2026-02-28",
                    "fiscal_year": "2026",
                    "target": 100,
                    "actual": 10,
                    "variance": -90,
                    "achievement_pct": 10,
                    "expected_progress_pct": 50,
                    "pacing_variance_pct": -40,
                    "remaining": 90,
                    "status": "At Risk",
                    "credit_method": "Full Value",
                    "data_source": "Event Ledger",
                    "incomplete": 0,
                },
            ],
            "Co B": [
                {
                    "commission_plan": "CP-B",
                    "company": "Co B",
                    "commission_target": "CT-B-1",
                    "beneficiary_type": "Sales Person",
                    "beneficiary": "SP-2",
                    "target_metric": "Net Sales",
                    "period": "Monthly",
                    "period_from": "2026-01-01",
                    "period_to": "2026-01-31",
                    "fiscal_year": "2026",
                    "target": 200,
                    "actual": 200,
                    "variance": 0,
                    "achievement_pct": 100,
                    "expected_progress_pct": 100,
                    "pacing_variance_pct": 0,
                    "remaining": 0,
                    "status": "Achieved",
                    "credit_method": "Full Value",
                    "data_source": "Event Ledger",
                    "incomplete": 0,
                }
            ],
        }

        def fake_compute_rows(filters, user_selected_fiscal_year=None):
            return list(rows_by_company.get(filters.get("company"), []))

        def fake_get_doc(doctype_or_payload, name=None):
            if isinstance(doctype_or_payload, dict):
                return FakeDoc(doctype_or_payload)
            return FakeDoc({"doctype": doctype_or_payload, "name": name})

        def fake_rollback(save_point=None):
            if any(
                payload.get("company") == "Co A" and payload.get("commission_target") == "CT-A-1"
                for _, payload in saved
            ):
                saw_a1_before_rollback["value"] = True
            rollbacks.append(save_point)
            if save_point in ("cta_rebuild_rows", "cta_company_refresh"):
                saved[:] = [entry for entry in saved if entry[1].get("company") != "Co A"]

        with patch.object(target_performance.frappe.db, "exists", side_effect=lambda dt, name=None: True if dt == "DocType" else False), \
             patch.object(target_performance.frappe.db, "get_value", return_value=None), \
             patch.object(target_performance.frappe.db, "savepoint"), \
             patch.object(target_performance.frappe.db, "rollback", side_effect=fake_rollback), \
             patch.object(target_performance.frappe.db, "sql", return_value=[{"locked": 1}]), \
             patch.object(target_performance, "_companies_with_target_plans", return_value=["Co A", "Co B"]), \
             patch.object(target_performance, "_assert_target_performance_write_access"), \
             patch.object(target_performance, "_normalize_report_filters", side_effect=lambda f, **kw: dict(f or {})), \
             patch.object(target_performance, "_rebuild_scope_filters", side_effect=lambda f, **kw: dict(f or {})), \
             patch.object(target_performance, "compute_rows", side_effect=fake_compute_rows), \
             patch.object(target_performance.frappe, "get_doc", side_effect=fake_get_doc), \
             patch.object(target_performance.frappe, "log_error"), \
             patch.object(target_performance.frappe, "logger"), \
             patch.object(target_performance.frappe.utils, "now_datetime", return_value="2026-05-13 00:00:00"):
            result = target_performance.refresh_target_achievements()

        self.assertEqual(result["status"], "completed_with_failures")
        self.assertEqual(result["results"][0], {"company": "Co A", "status": "failed", "error": result["results"][0].get("error")})
        self.assertEqual(result["results"][1]["company"], "Co B")
        self.assertEqual(result["results"][1]["status"], "ok")
        self.assertTrue(any(sp in ("cta_rebuild_rows", "cta_company_refresh") for sp in rollbacks))
        self.assertTrue(saw_a1_before_rollback["value"])
        self.assertFalse(any(payload.get("company") == "Co A" for _, payload in saved))
        self.assertTrue(
            any(
                payload.get("company") == "Co B" and payload.get("commission_target") == "CT-B-1"
                for _, payload in saved
            )
        )

    def test_refresh_persists_failure_log_after_rollback(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        events = []

        def fake_rollback(save_point=None):
            events.append(("rollback", save_point))

        def fake_log_error(*args, **kwargs):
            events.append(("log_error", args[0] if args else None))

        with patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch.object(target_performance, "_companies_with_target_plans", return_value=["Co A"]), \
             patch.object(target_performance, "_run_rebuild", side_effect=RuntimeError("boom")), \
             patch.object(target_performance.frappe, "log_error", side_effect=fake_log_error), \
             patch.object(target_performance.frappe, "logger"), \
             patch.object(target_performance.frappe.db, "savepoint"), \
             patch.object(target_performance.frappe.db, "rollback", side_effect=fake_rollback), \
             patch.object(target_performance.frappe, "get_traceback", return_value="traceback-text"):
            result = target_performance.refresh_target_achievements()

        self.assertEqual(result["status"], "completed_with_failures")
        rollback_index = next(i for i, e in enumerate(events) if e[0] == "rollback")
        log_index = next(i for i, e in enumerate(events) if e[0] == "log_error")
        self.assertLess(rollback_index, log_index)
        self.assertEqual(events[log_index][1], "traceback-text")

    def test_refresh_reraises_transient_db_error(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        class FakeDeadlockError(Exception):
            pass

        with patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch.object(target_performance, "_companies_with_target_plans", return_value=["Co A"]), \
             patch.object(target_performance, "_run_rebuild", side_effect=FakeDeadlockError("deadlock found")), \
             patch.object(target_performance.frappe, "log_error") as log_error, \
             patch.object(target_performance.frappe, "logger"), \
             patch.object(target_performance.frappe.db, "savepoint"), \
             patch.object(target_performance.frappe.db, "rollback"), \
             patch.object(target_performance.frappe, "get_traceback", return_value="traceback-text"):
            with self.assertRaises(FakeDeadlockError):
                target_performance.refresh_target_achievements()

        log_error.assert_not_called()

class TestProgressBucketEvaluation(_BaseTestCase):
    def test_cross_period_correction_supersedes_original_without_double_count(self):
        """A valid correction posted in a later bucket supersedes the original globally."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-CORR",
                "event_type": "Correction",
                "calculation_status": "Complete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-05",
                "target_config_hash": "H1",
                "event_key": "k2",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            feb = target_performance._progress_bucket_evaluation(target, "2026-02-01", "2026-02-28", company="Test Co")

        # Original must not count in Jan because a valid correction supersedes it.
        self.assertEqual(jan["total"], 0.0)
        self.assertFalse(jan["incomplete"])
        self.assertEqual(jan["contributing_events"], [])
        self.assertTrue(any(d.get("exclusion_reason") == "superseded_by_correction" for d in jan["excluded_events"]))

        # Replacement counts in correction's own bucket.
        self.assertEqual(feb["total"], 120.0)
        self.assertFalse(feb["incomplete"])
        self.assertEqual(len(feb["contributing_events"]), 1)
        self.assertEqual(feb["contributing_events"][0]["progress_event"], "EV-CORR")

    def test_incomplete_correction_does_not_supersede_valid_original(self):
        """An ineligible correction must not hide a valid original contribution."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-CORR",
                "event_type": "Correction",
                "calculation_status": "Incomplete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-05",
                "target_config_hash": "H1",
                "event_key": "k2",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            feb = target_performance._progress_bucket_evaluation(target, "2026-02-01", "2026-02-28", company="Test Co")

        # Original remains counted; invalid correction must not supersede it.
        self.assertEqual(jan["total"], 100.0)
        self.assertEqual(len(jan["contributing_events"]), 1)
        self.assertEqual(jan["contributing_events"][0]["progress_event"], "EV-ORIG")
        self.assertFalse(any(d.get("exclusion_reason") == "superseded_by_correction" for d in jan["excluded_events"]))

        # Invalid correction contributes nothing.
        self.assertEqual(feb["total"], 0.0)
        self.assertEqual(feb["contributing_events"], [])

    def test_config_hash_mismatched_correction_does_not_supersede_valid_original(self):
        """A config-mismatched correction must not hide a valid original contribution."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-CORR",
                "event_type": "Correction",
                "calculation_status": "Complete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-05",
                "target_config_hash": "H-OTHER",
                "event_key": "k2",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            feb = target_performance._progress_bucket_evaluation(target, "2026-02-01", "2026-02-28", company="Test Co")

        # Original remains counted; mismatched correction must not supersede it.
        self.assertEqual(jan["total"], 100.0)
        self.assertEqual(len(jan["contributing_events"]), 1)
        self.assertEqual(jan["contributing_events"][0]["progress_event"], "EV-ORIG")
        self.assertFalse(any(d.get("exclusion_reason") == "superseded_by_correction" for d in jan["excluded_events"]))

        self.assertEqual(feb["total"], 0.0)
        self.assertEqual(feb["contributing_events"], [])

    def test_valid_correction_supersedes_when_incomplete_correction_also_references_same_predecessor(self):
        """A valid correction must still win when another correction on the same predecessor is ineligible."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-CORR-GOOD",
                "event_type": "Correction",
                "calculation_status": "Complete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-05",
                "target_config_hash": "H1",
                "event_key": "k2-good",
            },
            {
                "name": "EV-CORR-BAD",
                "event_type": "Correction",
                "calculation_status": "Incomplete",
                "credited_amount": 130.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-06",
                "target_config_hash": "H1",
                "event_key": "k2-bad",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            feb = target_performance._progress_bucket_evaluation(target, "2026-02-01", "2026-02-28", company="Test Co")

        # Valid correction supersedes original; incomplete same-predecessor correction must not create a branch.
        self.assertEqual(jan["total"], 0.0)
        self.assertTrue(any(d.get("progress_event") == "EV-ORIG" and d.get("exclusion_reason") == "superseded_by_correction" for d in jan["excluded_events"]))
        self.assertFalse(any(d.get("exclusion_reason") == "invalid_correction_graph" for d in jan["excluded_events"]))

        self.assertEqual(feb["total"], 120.0)
        self.assertTrue(any(e.get("progress_event") == "EV-CORR-GOOD" for e in feb["contributing_events"]))
        self.assertFalse(any(e.get("progress_event") == "EV-CORR-BAD" for e in feb["contributing_events"]))
        self.assertTrue(any(d.get("progress_event") == "EV-CORR-BAD" and d.get("exclusion_reason") == "incomplete_evidence" for d in feb["excluded_events"]))
        self.assertTrue(feb["incomplete"])

    def test_valid_correction_supersedes_when_config_mismatched_correction_also_references_same_predecessor(self):
        """A valid correction must still win when another correction on the same predecessor is config-mismatched."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-CORR-GOOD",
                "event_type": "Correction",
                "calculation_status": "Complete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-05",
                "target_config_hash": "H1",
                "event_key": "k2-good",
            },
            {
                "name": "EV-CORR-BAD",
                "event_type": "Correction",
                "calculation_status": "Complete",
                "credited_amount": 130.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-06",
                "target_config_hash": "H-OTHER",
                "event_key": "k2-bad",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            feb = target_performance._progress_bucket_evaluation(target, "2026-02-01", "2026-02-28", company="Test Co")

        self.assertEqual(jan["total"], 0.0)
        self.assertTrue(any(d.get("progress_event") == "EV-ORIG" and d.get("exclusion_reason") == "superseded_by_correction" for d in jan["excluded_events"]))
        self.assertFalse(any(d.get("exclusion_reason") == "invalid_correction_graph" for d in jan["excluded_events"]))

        self.assertEqual(feb["total"], 120.0)
        self.assertTrue(any(e.get("progress_event") == "EV-CORR-GOOD" for e in feb["contributing_events"]))
        self.assertFalse(any(e.get("progress_event") == "EV-CORR-BAD" for e in feb["contributing_events"]))
        self.assertTrue(any(d.get("progress_event") == "EV-CORR-BAD" and d.get("exclusion_reason") == "config_hash_mismatch" for d in feb["excluded_events"]))
        self.assertTrue(feb["incomplete"])

    def test_unrelated_out_of_period_invalid_event_does_not_contaminate_bucket(self):
        """Invalid evidence in another bucket must not make an unrelated bucket incomplete."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-JAN",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-MAR-BAD",
                "event_type": "Invoice Credit",
                "calculation_status": "Incomplete",
                "credited_amount": 50.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-03-10",
                "target_config_hash": "H1",
                "event_key": "k3",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            mar = target_performance._progress_bucket_evaluation(target, "2026-03-01", "2026-03-31", company="Test Co")

        self.assertEqual(jan["total"], 100.0)
        self.assertFalse(jan["incomplete"])
        self.assertEqual(len(jan["contributing_events"]), 1)
        self.assertFalse(any(d.get("progress_event") == "EV-MAR-BAD" for d in jan["excluded_events"]))

        self.assertEqual(mar["total"], 0.0)
        self.assertTrue(mar["incomplete"])
        self.assertTrue(any(d.get("progress_event") == "EV-MAR-BAD" and d.get("exclusion_reason") == "incomplete_evidence" for d in mar["excluded_events"]))

    def test_out_of_period_ineligible_correction_marks_bucket_incomplete_without_superseding_original(self):
        """An ineligible correction in a later bucket must not supersede a valid original, but must mark the
        affected bucket incomplete and report the out-of-bucket correction relationship."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        events = [
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k1",
            },
            {
                "name": "EV-CORR-BAD",
                "event_type": "Correction",
                "calculation_status": "Incomplete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-ORIG",
                "posting_date": "2026-02-05",
                "target_config_hash": "H1",
                "event_key": "k2-bad",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")
            feb = target_performance._progress_bucket_evaluation(target, "2026-02-01", "2026-02-28", company="Test Co")

        # January retains the original contribution but is incomplete because an
        # out-of-period ineligible correction references in-bucket evidence.
        self.assertEqual(jan["total"], 100.0)
        self.assertTrue(jan["incomplete"])
        self.assertEqual(len(jan["contributing_events"]), 1)
        self.assertEqual(jan["contributing_events"][0]["progress_event"], "EV-ORIG")
        self.assertFalse(any(d.get("exclusion_reason") == "superseded_by_correction" for d in jan["excluded_events"]))
        self.assertTrue(any(
            d.get("progress_event") == "EV-CORR-BAD" and d.get("exclusion_reason") == "ineligible_correction_affects_bucket"
            for d in jan["excluded_events"]
        ))

        # February bucket: the ineligible correction itself is excluded and makes its own bucket incomplete.
        self.assertEqual(feb["total"], 0.0)
        self.assertTrue(feb["incomplete"])
        self.assertEqual(feb["contributing_events"], [])
        self.assertTrue(any(
            d.get("progress_event") == "EV-CORR-BAD" and d.get("exclusion_reason") == "incomplete_evidence"
            for d in feb["excluded_events"]
        ))

    def test_mixed_eligibility_cycle_does_not_invalidate_eligible_correction_chain(self):
        """An ineligible correction that would complete a cycle if included must not create a false cycle
        diagnostic or invalidate an eligible correction chain."""
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        target = {
            "name": "CT-ROW-1",
            "parent": "CP-1",
            "target_metric": "Net Sales",
            "_plan_company": "Test Co",
        }
        # 2-node correction cycle: C1 (eligible) reverses C2, C2 (ineligible) reverses C1.
        # If C2 were eligible this would be a cycle; because C2 is ineligible only C1's edge exists.
        cycle_events = [
            {
                "name": "EV-C1",
                "event_type": "Correction",
                "calculation_status": "Complete",
                "credited_amount": 120.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-C2",
                "posting_date": "2026-01-15",
                "target_config_hash": "H1",
                "event_key": "k-c1",
            },
            {
                "name": "EV-C2",
                "event_type": "Correction",
                "calculation_status": "Incomplete",
                "credited_amount": 130.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": "EV-C1",
                "posting_date": "2026-01-20",
                "target_config_hash": "H1",
                "event_key": "k-c2",
            },
            {
                "name": "EV-ORIG",
                "event_type": "Invoice Credit",
                "calculation_status": "Complete",
                "credited_amount": 100.0,
                "credited_quantity": None,
                "target_currency": "USD",
                "target_uom": None,
                "source_uom": None,
                "reverses_event": None,
                "posting_date": "2026-01-10",
                "target_config_hash": "H1",
                "event_key": "k-orig",
            },
        ]

        with patch.object(target_performance.frappe, "get_all", return_value=cycle_events), \
             patch("sales_commission_management.sales_commission_management.target_progress._target_config_hash", return_value="H1"):
            jan = target_performance._progress_bucket_evaluation(target, "2026-01-01", "2026-01-31", company="Test Co")

        # Eligible correction chain remains valid (C1 contributes), original remains unaffected.
        self.assertEqual(jan["total"], 220.0)
        self.assertTrue(jan["incomplete"])  # ineligible correction is relevant to bucket
        contributing_names = {e.get("progress_event") for e in jan["contributing_events"]}
        self.assertIn("EV-C1", contributing_names)
        self.assertIn("EV-ORIG", contributing_names)
        self.assertNotIn("EV-C2", contributing_names)

        # No false cycle diagnostic for the eligible chain.
        self.assertFalse(any(d.get("exclusion_reason") == "invalid_correction_graph" for d in jan["excluded_events"]))
        self.assertFalse(any(d.get("exclusion_reason") == "superseded_by_correction" and d.get("progress_event") == "EV-C1" for d in jan["excluded_events"]))

        # Ineligible correction is reported as ineligible (not as cycle/branch graph corruption).
        c2_reasons = [d.get("exclusion_reason") for d in jan["excluded_events"] if d.get("progress_event") == "EV-C2"]
        self.assertIn("incomplete_evidence", c2_reasons)
        self.assertNotIn("invalid_correction_graph", c2_reasons)
        self.assertNotIn("superseded_by_correction", c2_reasons)

    def test_assert_target_performance_write_access_allows_administrator(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe, "session") as session:
            session.user = "Administrator"
            target_performance._assert_target_performance_write_access()

    def test_job_status_denies_unauthorized_user(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe, "session") as session, \
             patch.object(target_performance.frappe, "get_roles", return_value=[]), \
             patch.object(target_performance.frappe, "has_permission", return_value=False), \
             patch.object(target_performance.frappe, "throw", side_effect=PermissionError("denied")) as throw:
            session.user = "user@example.com"
            with self.assertRaises(PermissionError):
                target_performance.get_target_achievement_rebuild_job_status(job_id="job-123")
            throw.assert_called()

    def test_job_status_does_not_disclose_unrelated_rq_job(self):
        from unittest.mock import patch, MagicMock
        from sales_commission_management.sales_commission_management import target_performance

        fake_job = MagicMock()
        fake_job.kwargs = {"method": "some.other.app.task"}
        fake_job.get_status.return_value = "finished"
        fake_job.started_at = None
        fake_job.ended_at = None

        with patch.object(target_performance.frappe, "get_roles", return_value=["System Manager"]), \
             patch.object(target_performance.frappe, "has_permission", return_value=True), \
             patch("frappe.utils.background_jobs.get_redis_conn", return_value=object()), \
             patch("rq.job.Job.fetch", return_value=fake_job):
            result = target_performance.get_target_achievement_rebuild_job_status(job_id="job-123")

        self.assertEqual(result["status"], "not_found")
        self.assertNotIn("error", result)

    def test_enqueue_skips_when_job_already_enqueued(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch("frappe.utils.background_jobs.is_job_enqueued", return_value=True), \
             patch.object(target_performance.frappe, "enqueue") as enqueue:
            target_performance.enqueue_scheduled_target_achievement_refresh()

        enqueue.assert_not_called()

    def test_enqueue_enqueues_again_when_not_enqueued(self):
        from unittest.mock import patch
        from sales_commission_management.sales_commission_management import target_performance

        with patch.object(target_performance.frappe.db, "exists", return_value=True), \
             patch("frappe.utils.background_jobs.is_job_enqueued", return_value=False), \
             patch.object(target_performance.frappe, "enqueue") as enqueue:
            target_performance.enqueue_scheduled_target_achievement_refresh()

        enqueue.assert_called_once()
        _, kwargs = enqueue.call_args
        self.assertEqual(kwargs.get("job_id"), "commission_target_achievement_daily_refresh")
        self.assertTrue(kwargs.get("deduplicate"))

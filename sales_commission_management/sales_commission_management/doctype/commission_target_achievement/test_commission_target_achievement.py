import frappe
try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestCommissionTargetAchievement(_BaseTestCase):
    def test_details_field_marked_summary_only(self):
        """Achievement details are deferred: no drill-down audit rows in this phase."""
        field = frappe.get_meta("Commission Target Achievement").get_field("details")
        self.assertIsNotNone(field)
        self.assertEqual(field.fieldtype, "Table")
        self.assertEqual(field.options, "Commission Target Achievement Detail")
        self.assertTrue(field.read_only)
        self.assertTrue(field.hidden)
        self.assertIn("Summary only", field.description or "")
        self.assertIn("not generated", (field.description or "").lower())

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
                self.payload = payload
                self.__dict__.update(payload)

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
                self.payload = payload
                self.__dict__.update(payload)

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
                 patch.object(target_performance, "_get_default_company", return_value="Test Co"), \
                 patch.object(target_performance.frappe, "get_list", return_value=["PLAN-001"]), \
                 patch.object(target_performance.frappe, "get_all", side_effect=fake_get_all), \
                 patch.object(target_performance, "_fiscal_year_bounds", return_value=("2026-01-01", "2026-12-31")):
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
             patch.object(target_performance, "_get_default_company", return_value="Test Co"), \
             patch.object(target_performance.frappe, "get_list", return_value=["PLAN-001"]), \
             patch.object(target_performance.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(target_performance, "_fiscal_year_bounds", return_value=("2026-01-01", "2026-12-31")):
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

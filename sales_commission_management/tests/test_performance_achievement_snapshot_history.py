"""Tests for Performance Achievement Snapshot History report."""

import frappe
from unittest.mock import patch

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestSnapshotHistoryReport(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.snapshots = frappe.get_all("Performance Achievement Snapshot", pluck="name", limit=5)
        self.targets = frappe.get_all("Performance Achievement Snapshot", pluck="performance_target", limit=5)
        self.unique_targets = list(set(self.targets))

    def test_execute_returns_correct_structure(self):
        """execute() returns 5-tuple with 59 columns and list report_summary."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import execute
        result = execute({})
        self.assertEqual(len(result), 5)
        cols, data, message, chart, summary = result
        self.assertIsInstance(cols, list)
        self.assertIsInstance(data, list)
        self.assertIsInstance(summary, list)
        for s in summary:
            self.assertIsInstance(s, dict)
        self.assertEqual(len(cols), 59)

    def test_get_data_empty_scope_returns_empty(self):
        """Empty authorized scope returns no rows."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        with patch(rpt_mod + ".authorized_targets", return_value=set()):
            rows, truncated = get_data({})
            self.assertEqual(rows, [])
            self.assertFalse(truncated)

    def test_get_data_unauthorized_target_returns_empty(self):
        """Existing but unauthorized target returns zero rows."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={"PT-UNAUTHORIZED-999"}):
            rows, truncated = get_data({"performance_target": target})
            self.assertEqual(rows, [])

    def test_get_data_authorized_target_returns_rows(self):
        """Existing authorized target returns rows."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target})
            self.assertGreater(len(rows), 0)
            for r in rows:
                self.assertEqual(r["performance_target"], target)

    def test_get_data_company_filter_outside_scope(self):
        """Company filter outside permitted scope returns no rows."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            rows, truncated = get_data({"performance_target": target, "company": "NONEXISTENT-COMPANY"})
            self.assertEqual(rows, [])

    def test_spm_scope_resolution(self):
        """SPM scope: exercise real authorized_targets with mocked _manager_scope."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance import performance_authorization
        in_scope = self.unique_targets[0]
        out_of_scope = "PT-OUT-OF-SCOPE"
        mock_scope = {("Test Company", in_scope)}
        with patch("sales_commission_management.sales_performance.performance_authorization._manager_scope", return_value=mock_scope):
            with patch("frappe.get_roles", return_value=["Sales Performance Manager"]):
                with patch("frappe.get_list", return_value=[
                    {"name": in_scope, "company": "Test Company", "target_owner": in_scope},
                    {"name": out_of_scope, "company": "Other Company", "target_owner": "OTHER-SP"},
                ]):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope, allowed)
                    self.assertNotIn(out_of_scope, allowed)
                    self.assertEqual(len(allowed), 1)

    def test_portfolio_scope_resolution(self):
        """CM/AM portfolio: exercise real authorized_targets with mocked companies."""
        from sales_commission_management.sales_performance import performance_authorization
        in_scope_target = "PT-COMPANY-A"
        out_of_scope_target = "PT-COMPANY-B"

        # Commission Manager
        captured_cm = {}
        def mock_get_list_cm(doctype, filters=None, pluck=None, **kwargs):
            captured_cm["filters"] = filters
            captured_cm["pluck"] = pluck
            # Simulate company filtering based on captured filters
            permitted = filters.get("company", [])
            if isinstance(permitted, (list, tuple)):
                permitted = permitted[1] if len(permitted) > 1 else permitted
            if isinstance(permitted, (list, tuple)):
                permitted = set(permitted)
            else:
                permitted = {permitted}
            result = []
            for t in [in_scope_target, out_of_scope_target]:
                # in_scope_target is in Company A, out_of_scope is in Company B
                comp = "Company A" if t == in_scope_target else "Company B"
                if comp in permitted:
                    result.append(t)
            return result
        with patch("sales_commission_management.sales_performance.performance_authorization._portfolio_companies", return_value={"Company A"}):
            with patch("frappe.get_roles", return_value=["Commission Manager"]):
                with patch("frappe.get_list", side_effect=mock_get_list_cm):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope_target, allowed)
                    self.assertNotIn(out_of_scope_target, allowed)
                    self.assertIn("company", captured_cm["filters"])
                    self.assertEqual(captured_cm["filters"]["company"], ["in", ["Company A"]])

        # Accounts Manager
        captured_am = {}
        def mock_get_list_am(doctype, filters=None, pluck=None, **kwargs):
            captured_am["filters"] = filters
            captured_am["pluck"] = pluck
            permitted = filters.get("company", [])
            if isinstance(permitted, (list, tuple)):
                permitted = permitted[1] if len(permitted) > 1 else permitted
            if isinstance(permitted, (list, tuple)):
                permitted = set(permitted)
            else:
                permitted = {permitted}
            result = []
            for t in [in_scope_target, out_of_scope_target]:
                comp = "Company A" if t == in_scope_target else "Company B"
                if comp in permitted:
                    result.append(t)
            return result
        with patch("sales_commission_management.sales_performance.performance_authorization._portfolio_companies", return_value={"Company A"}):
            with patch("frappe.get_roles", return_value=["Accounts Manager"]):
                with patch("frappe.get_list", side_effect=mock_get_list_am):
                    allowed = performance_authorization.authorized_targets(user="test@test.com")
                    self.assertIn(in_scope_target, allowed)
                    self.assertNotIn(out_of_scope_target, allowed)
                    self.assertIn("company", captured_am["filters"])
                    self.assertEqual(captured_am["filters"]["company"], ["in", ["Company A"]])
                    self.assertIn("company", captured_am["filters"])
                    self.assertEqual(captured_am["filters"]["company"], ["in", ["Company A"]])

    def test_cm_am_permission_regression(self):
        """CM/AM have report=1, read=0 on Snapshot DocType (config-level)."""
        for role in ["Commission Manager", "Accounts Manager"]:
            perms = frappe.get_all(
                "DocPerm",
                filters={"parent": "Performance Achievement Snapshot", "role": role},
                fields=["read", "report"],
            )
            self.assertTrue(len(perms) > 0, f"{role} has no DocPerm")
            self.assertEqual(perms[0]["read"], 0, f"{role} has read=1")
            self.assertEqual(perms[0]["report"], 1, f"{role} has report=0")

    def test_status_filter_native_docstatus(self):
        """Status filter maps to native docstatus integers (SQL params verified)."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["values"] = dict(values)
            captured["query"] = query
            return []
        _status_map = {"Draft": 0, "Submitted": 1, "Cancelled": 2}
        for status_label, expected_ds in _status_map.items():
            with patch(rpt_mod + ".authorized_targets", return_value={target}):
                with patch("frappe.db.sql", side_effect=mock_sql):
                    get_data({"performance_target": target, "status": status_label})
                    self.assertEqual(captured["values"].get("_docstatus"), expected_ds)

    def test_docstatus_display_mapping(self):
        """Native docstatus 0/1/2 maps to Draft/Submitted/Cancelled labels."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [
            {"name": "SNAP-1", "docstatus": 0, "performance_target": target},
            {"name": "SNAP-2", "docstatus": 1, "performance_target": target},
            {"name": "SNAP-3", "docstatus": 2, "performance_target": target},
        ]
        def mock_sql(query, values, as_dict=True):
            return [dict(r) for r in mock_rows]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"performance_target": target})
                labels = {r["docstatus"] for r in rows}
                self.assertIn("Draft", labels)
                self.assertIn("Submitted", labels)
                self.assertIn("Cancelled", labels)

    def test_pagination_bounds(self):
        """Limit and offset are bounded correctly."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["values"] = dict(values)
            return []
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                get_data({"limit": 0})
                self.assertEqual(captured["values"]["limit"], 2)
                get_data({"limit": 10000})
                self.assertEqual(captured["values"]["limit"], 5001)
                get_data({"limit": 5, "offset": -5})
                self.assertEqual(captured["values"]["offset"], 0)

    def test_truncation_both_sides(self):
        """Truncation correctly indicated on both sides of boundary."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [{"name": f"SNAP-{i}", "performance_target": target} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return [dict(r) for r in mock_rows[offset:offset + limit]]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"limit": 2})
                self.assertTrue(truncated)
                self.assertEqual(len(rows), 2)
                rows2, truncated2 = get_data({"limit": 10})
                self.assertFalse(truncated2)

    def test_consecutive_pages_no_overlap(self):
        """Consecutive pages return non-overlapping rows."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [{"name": f"SNAP-{i}", "performance_target": target} for i in range(5)]
        def mock_sql(query, values, as_dict=True):
            limit = values.get("limit", 1000)
            offset = values.get("offset", 0)
            return [dict(r) for r in mock_rows[offset:offset + limit]]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                page1, t1 = get_data({"limit": 2, "offset": 0})
                page2, t2 = get_data({"limit": 2, "offset": 2})
                self.assertEqual(len(page1), 2)
                self.assertEqual(len(page2), 2)
                p1_names = {r["name"] for r in page1}
                p2_names = {r["name"] for r in page2}
                self.assertTrue(p1_names.isdisjoint(p2_names))
                # Verify SQL ordering
                captured = {}
                def mock_sql2(query, values, as_dict=True):
                    captured["query"] = query
                    return []
                with patch("frappe.db.sql", side_effect=mock_sql2):
                    get_data({"limit": 5})
                    self.assertIn("order by creation desc, name desc", captured["query"])

    def test_historical_lineage_preserved(self):
        """Multiple revisions retain lineage and ordering (controlled records)."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        # Controlled: predecessor (rev 1) and successor (rev 2, supersedes predecessor)
        mock_rows = [
            {"name": "SNAP-REV2", "performance_target": target, "revision_no": 2, "supersedes_snapshot": "SNAP-REV1", "docstatus": 1},
            {"name": "SNAP-REV1", "performance_target": target, "revision_no": 1, "supersedes_snapshot": None, "docstatus": 1},
        ]
        def mock_sql(query, values, as_dict=True):
            return [dict(r) for r in mock_rows]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"performance_target": target})
                self.assertEqual(len(rows), 2)
                # Verify exact revision numbers
                revs = {r["name"]: r["revision_no"] for r in rows}
                self.assertEqual(revs["SNAP-REV1"], 1)
                self.assertEqual(revs["SNAP-REV2"], 2)
                # Verify successor references predecessor
                successor = [r for r in rows if r["name"] == "SNAP-REV2"][0]
                self.assertEqual(successor["supersedes_snapshot"], "SNAP-REV1")
                # Verify ordering (creation desc, name desc -> rev2 first)
                self.assertEqual(rows[0]["name"], "SNAP-REV2")

    def test_cancelled_snapshots_visible(self):
        """Cancelled snapshots remain visible in history (controlled record)."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        mock_rows = [
            {"name": "SNAP-CANCELLED", "performance_target": target, "docstatus": 2},
            {"name": "SNAP-SUBMITTED", "performance_target": target, "docstatus": 1},
        ]
        def mock_sql(query, values, as_dict=True):
            return [dict(r) for r in mock_rows]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"performance_target": target})
                # At least one Cancelled record returned
                cancelled = [r for r in rows if r["docstatus"] == "Cancelled"]
                self.assertGreater(len(cancelled), 0)
                self.assertEqual(cancelled[0]["name"], "SNAP-CANCELLED")

    def test_provenance_values(self):
        """Reviewer, approver, and legacy provenance values verified."""
        if not self.unique_targets:
            self.skipTest("No snapshots in DB")
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0]
        # Controlled row with distinct provenance values
        mock_row = {
            "name": "SNAP-PROV", "performance_target": target, "docstatus": 1,
            "reviewed_by": "reviewer@test.com", "approved_by": "approver@test.com",
            "cancelled_by": "canceller@test.com", "cancelled_on": "2026-03-01",
            "cancellation_reason": "Test cancellation", "reviewed_snapshot_hash": "HASH-REVIEWED",
            "approved_evidence_hash": "HASH-APPROVED", "legacy_achievement": "LA-1",
            "legacy_approval_status": "Approved", "legacy_approved_by": "legacy@test.com",
            "legacy_approved_on": "2026-01-01", "legacy_approved_evidence_hash": "HASH-LEGACY",
            "migration_status": "Migrated", "reversed_by": "REV-1",
            "reversed_on": "2026-02-01", "reversal_reason": "Correction",
            "migration_run": "MIG-RUN-1", "rollback_run": "ROLL-RUN-1",
            "company": "Test Co", "target_owner": "SP-1", "metric": "Net Sales",
            "period_from": "2026-01-01", "period_to": "2026-12-31",
            "target_value": 1000, "achieved_quantity": 10, "currency": "USD",
            "uom": "Nos", "effective_cutoff": "2026-06-30", "knowledge_cutoff": "2026-06-30",
            "config_hash": "CFG-1", "aggregation_version": "agg-v1",
            "coverage_run": "COV-1", "reviewed_on": "2026-07-01",
            "approved_on": "2026-07-02",
            "cancellation_reason": "Test cancellation",
        }
        def mock_sql(query, values, as_dict=True):
            return [dict(mock_row)]
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                rows, truncated = get_data({"performance_target": target})
                self.assertEqual(len(rows), 1)
                r = rows[0]
                # Assert actual values
                self.assertEqual(r["reviewed_by"], "reviewer@test.com")
                self.assertEqual(r["approved_by"], "approver@test.com")
                self.assertEqual(r["reviewed_snapshot_hash"], "HASH-REVIEWED")
                self.assertEqual(r["approved_evidence_hash"], "HASH-APPROVED")
                self.assertEqual(r["legacy_achievement"], "LA-1")
                self.assertEqual(r["legacy_approval_status"], "Approved")
                self.assertEqual(r["legacy_approved_by"], "legacy@test.com")
                self.assertEqual(r["legacy_approved_evidence_hash"], "HASH-LEGACY")
                self.assertEqual(r["migration_status"], "Migrated")
                self.assertEqual(r["reversed_by"], "REV-1")
                self.assertEqual(r["reversal_reason"], "Correction")
                self.assertEqual(r["migration_run"], "MIG-RUN-1")
                self.assertEqual(r["rollback_run"], "ROLL-RUN-1")
                # Cancellation and timestamp provenance
                self.assertEqual(r["cancelled_by"], "canceller@test.com")
                self.assertEqual(r["cancelled_on"], "2026-03-01")
                self.assertEqual(r["cancellation_reason"], "Test cancellation")
                self.assertEqual(r["reviewed_on"], "2026-07-01")
                self.assertEqual(r["approved_on"], "2026-07-02")
                self.assertEqual(r["legacy_approved_on"], "2026-01-01")
                self.assertEqual(r["reversed_on"], "2026-02-01")
                self.assertEqual(r["company"], "Test Co")
                self.assertEqual(r["target_owner"], "SP-1")
                self.assertEqual(r["metric"], "Net Sales")
                self.assertEqual(r["target_value"], 1000)
                self.assertEqual(r["achieved_quantity"], 10)
                self.assertEqual(r["currency"], "USD")
                self.assertEqual(r["uom"], "Nos")
                self.assertEqual(r["config_hash"], "CFG-1")
                self.assertEqual(r["aggregation_version"], "agg-v1")
                self.assertEqual(r["coverage_run"], "COV-1")

    def test_period_filter_uses_period_fields(self):
        """Period filters use period_from/period_to, not creation."""
        from sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history import get_data
        rpt_mod = "sales_commission_management.sales_performance.report.performance_achievement_snapshot_history.performance_achievement_snapshot_history"
        target = self.unique_targets[0] if self.unique_targets else "PT-TEST"
        captured = {}
        def mock_sql(query, values, as_dict=True):
            captured["query"] = query
            captured["values"] = dict(values)
            return []
        with patch(rpt_mod + ".authorized_targets", return_value={target}):
            with patch("frappe.db.sql", side_effect=mock_sql):
                get_data({"performance_target": target, "from_date": "2026-01-01", "to_date": "2026-12-31"})
                self.assertIn("period_from >=", captured["query"])
                self.assertIn("period_to <=", captured["query"])

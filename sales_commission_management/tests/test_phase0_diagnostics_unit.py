"""Unit tests for the Phase 0 diagnostics and the quota approval rule.

Frappe is stubbed (the pattern used by test_cost_resolver_unit.py) so the pure
classification helpers run on a plain Python host with no bench.
"""

import importlib
import os
import sys
import types
import unittest
from datetime import date, datetime


def _getdate(value=None):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def _flt(value=None, precision=None):
    number = float(value or 0)
    return round(number, precision) if precision is not None else number


def _install_frappe_stub():
    frappe = types.ModuleType("frappe")
    frappe._ = lambda text=None, *a, **k: text
    frappe.local = types.SimpleNamespace()

    class _Dict(dict):
        def __getattr__(self, key):
            try:
                return self[key]
            except KeyError:
                raise AttributeError(key)

        def __setattr__(self, key, value):
            self[key] = value

    def fdict(*a, **k):
        data = _Dict()
        if a and isinstance(a[0], dict):
            data.update(a[0])
        data.update(k)
        return data

    frappe._dict = fdict
    frappe.utils = types.ModuleType("frappe.utils")
    frappe.utils.flt = _flt
    frappe.utils.cint = lambda v=None: int(float(v or 0))
    frappe.utils.getdate = _getdate
    frappe.utils.today = lambda: "2026-12-20"
    frappe.utils.date_diff = lambda end, start: (_getdate(end) - _getdate(start)).days
    frappe.throw = lambda msg, *a, **k: (_ for _ in ()).throw(Exception(msg))
    frappe.get_all = lambda *a, **k: []
    frappe.get_list = lambda *a, **k: []
    frappe.has_permission = lambda *a, **k: True
    frappe.get_roles = lambda *a, **k: ["System Manager"]
    frappe.get_cached_value = lambda *a, **k: None
    frappe.session = types.SimpleNamespace(user="Administrator")  # nosemgrep - stub module, not the real proxy
    frappe.db = types.SimpleNamespace(  # nosemgrep - stub module, not the real proxy
        sql=lambda *a, **k: [],
        get_value=lambda *a, **k: None,
        get_single_value=lambda *a, **k: None,
    )
    frappe.model = types.ModuleType("frappe.model")
    frappe.model.document = types.ModuleType("frappe.model.document")
    frappe.model.document.Document = object
    return frappe


class TestPhase0DiagnosticsUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._original = {name: mod for name, mod in sys.modules.items() if name == "frappe" or name.startswith("frappe.")}
        # Registered before the stub is installed: a stub left in sys.modules
        # poisons every later test in this process, even when this class fails.
        cls.addClassCleanup(cls._restore_modules)
        cls.frappe = _install_frappe_stub()
        sys.modules["frappe"] = cls.frappe
        sys.modules["frappe.utils"] = cls.frappe.utils
        sys.modules["frappe.model"] = cls.frappe.model
        sys.modules["frappe.model.document"] = cls.frappe.model.document

        cls.root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        if cls.root not in sys.path:
            sys.path.insert(0, cls.root)

        cls.names = [
            "sales_commission_management.sales_organization.report.target_map.target_map",
            "sales_commission_management.sales_organization.report.assignment_coverage.assignment_coverage",
            "sales_commission_management.sales_performance.report.target_reconciliation.target_reconciliation",
            "sales_commission_management.sales_commission_management.performance_engine",
            "sales_commission_management.sales_commission_management.effective_dating",
        ]
        cls.saved = {name: sys.modules.get(name) for name in cls.names}
        for name in cls.names:
            sys.modules.pop(name, None)
        cls.target_map = importlib.import_module(cls.names[0])
        cls.coverage = importlib.import_module(cls.names[1])
        cls.reconciliation = importlib.import_module(cls.names[2])
        cls.engine = importlib.import_module(cls.names[3])
        cls.effective_dating = importlib.import_module(cls.names[4])

    @classmethod
    def _restore_modules(cls):
        for name in list(sys.modules):
            if name == "frappe" or name.startswith("frappe."):
                sys.modules.pop(name, None)
        sys.modules.update(cls._original)

    @classmethod
    def tearDownClass(cls):
        for name in getattr(cls, "names", []):
            if cls.saved.get(name) is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = cls.saved[name]
        cls._restore_modules()

    def _row(self, **kwargs):
        return self.frappe._dict(kwargs)

    # ------------------------------------------------------------ Report smoke
    def test_reports_execute_on_empty_data(self):
        columns, data = self.target_map.execute({"as_of_date": "2026-12-20"})
        self.assertTrue(columns)
        self.assertEqual(data, [])

        columns, data = self.coverage.execute({"from_date": "2026-12-20", "to_date": "2026-12-31"})
        self.assertTrue(columns)
        self.assertEqual(data, [])

        columns, data = self.reconciliation.execute({})
        self.assertTrue(columns)
        self.assertEqual(data, [])

    def test_target_map_reports_chain_issues(self):
        assignment = self._row(
            name="SPA-1", position="POS-1", participant_type="Sales Person",
            participant="SP-1", valid_from="2026-01-01", valid_to=None,
        )
        position = self._row(name="POS-1", position_name="Seat One", company="C", enabled=1)
        unit = self._row(name="U-1", unit_name="Unit One", company="C", enabled=1)
        member_a = self._row(name="M-1", organization_unit="U-1", position="POS-1", is_leader=1, valid_from="2026-01-01", valid_to=None)
        member_b = self._row(name="M-2", organization_unit="U-1", position="POS-1", is_leader=1, valid_from="2026-01-01", valid_to=None)
        alignment_a = self._row(name="AL-1", position=None, organization_unit="U-1", territory="North", item_group="A", customer_group=None, channel=None, valid_from="2026-01-01", valid_to=None)
        alignment_b = self._row(name="AL-2", position=None, organization_unit="U-1", territory="South", item_group="A", customer_group=None, channel=None, valid_from="2026-01-01", valid_to=None)
        catalog = {
            "Sales Position": [position],
            "Sales Organization Unit": [unit],
            "Sales Organization Unit Membership": [member_a, member_b],
            "Sales Territory Alignment": [alignment_a, alignment_b],
        }
        original_assignments, original_all = self.target_map._get_assignments, self.target_map._get_all
        self.target_map._get_assignments = lambda: [assignment]
        self.target_map._get_all = lambda doctype, fields, *a, **k: catalog.get(doctype, [])
        try:
            rows = self.target_map.get_data({}, _getdate("2026-12-20"))
        finally:
            self.target_map._get_assignments, self.target_map._get_all = original_assignments, original_all
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["organization_units"], "Unit One")
        self.assertIn("Multiple Unit Leaders", rows[0]["issue_type"])
        self.assertIn("Conflicting Territory Alignment", rows[0]["issue_type"])
        self.assertNotIn("No Organization Unit", rows[0]["issue_type"])
        self.assertNotIn("No Territory Alignment", rows[0]["issue_type"])

    def test_assignment_coverage_flags_overlap_and_unassigned_seat(self):
        first = self._row(name="SPA-1", position="POS-1", participant_type="Sales Person", participant="SP-1", valid_from="2026-01-01", valid_to="2026-03-31")
        second = self._row(name="SPA-2", position="POS-1", participant_type="Sales Person", participant="SP-2", valid_from="2026-03-01", valid_to="2026-06-30")
        catalog = {
            "Sales Position": [
                self._row(name="POS-1", position_name="Seat One", company="C", enabled=1),
                self._row(name="POS-2", position_name="Seat Two", company="C", enabled=1),
            ],
            "Sales Organization Unit": [],
            "Sales Organization Unit Membership": [],
        }
        original_assignments, original_all, original_list = self.coverage._get_assignments, self.coverage._get_all, self.frappe.get_list
        self.coverage._get_assignments = lambda: [first, second]
        self.coverage._get_all = lambda doctype, fields, *a, **k: catalog.get(doctype, [])
        self.frappe.get_list = lambda *a, **k: []
        try:
            rows, message = self.coverage.get_data({}, _getdate("2026-03-01"), _getdate("2026-03-31"))
        finally:
            self.coverage._get_assignments, self.coverage._get_all, self.frappe.get_list = original_assignments, original_all, original_list
        self.assertIsNone(message)
        assignment_rows = [row for row in rows if row.get("assignment")]
        self.assertEqual(len(assignment_rows), 2)
        for row in assignment_rows:
            self.assertIn("Overlapping Periods", row["issue_type"])
            self.assertIn("No Organization Unit", row["issue_type"])
        seat_gaps = [row for row in rows if row.get("position") == "POS-2"]
        self.assertEqual(len(seat_gaps), 1)
        self.assertEqual(seat_gaps[0]["issue_type"], "Unassigned Seat")

    def test_target_reconciliation_flags_duplicate_measurement(self):
        legacy = self._legacy()
        adapted = self._performance(name="PT-ADAPTED", legacy_source_type="Commission Target", legacy_source_id="CT-1")
        patches = {
            "_legacy_targets": lambda filters: [legacy],
            "_performance_targets": lambda filters: [adapted],
            "_plan_company": lambda: {},
            "_fiscal_year_cache": lambda targets, filters: {},
            "_target_progress_cutover_date": lambda: None,
            "_progress_event_counts": lambda company=None: ({"CT-1": 2}, {"PT-ADAPTED": 1}, {}),
            "_achievement_counts": lambda: {"PT-ADAPTED": 1},
        }
        originals = {name: getattr(self.reconciliation, name) for name in patches}
        for name, value in patches.items():
            setattr(self.reconciliation, name, value)
        try:
            rows = self.reconciliation.get_data({})
        finally:
            for name, value in originals.items():
                setattr(self.reconciliation, name, value)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["classification"], "Matched (Adapter)")
        self.assertIn("Duplicate measurement risk", rows[0]["flags"])

    # ------------------------------------------------------------ Target Map
    def test_target_map_flags_conflicting_territories_for_same_scope(self):
        rows = [
            self._row(position="POS-1", organization_unit=None, territory="North", item_group="A", customer_group=None, channel=None),
            self._row(position="POS-1", organization_unit=None, territory="South", item_group="A", customer_group=None, channel=None),
        ]
        conflicts = self.target_map._alignment_conflicts(rows)
        self.assertEqual(len(conflicts), 1)
        self.assertIn("North", conflicts[0])
        self.assertIn("South", conflicts[0])

    def test_target_map_allows_same_territory_across_different_scopes(self):
        rows = [
            self._row(position="POS-1", organization_unit=None, territory="North", item_group="A", customer_group=None, channel=None),
            self._row(position="POS-1", organization_unit=None, territory="North", item_group="B", customer_group=None, channel=None),
        ]
        self.assertEqual(self.target_map._alignment_conflicts(rows), [])

    # ----------------------------------------------------- Assignment Coverage
    def test_coverage_overlap_is_inclusive_and_open_ended(self):
        closed = self._row(valid_from="2026-01-01", valid_to="2026-01-31")
        open_ended = self._row(valid_from="2026-02-01", valid_to=None)
        self.assertTrue(self.coverage._overlaps(closed, _getdate("2026-01-15"), _getdate("2026-02-15")))
        self.assertFalse(self.coverage._overlaps(closed, _getdate("2026-02-01"), _getdate("2026-02-28")))
        self.assertTrue(self.coverage._overlaps(open_ended, _getdate("2026-06-01"), _getdate("2026-06-30")))

    def test_coverage_reports_overlapping_periods_per_position(self):
        first = self._row(name="A1", position="POS-1", valid_from="2026-01-01", valid_to="2026-03-31")
        second = self._row(name="A2", position="POS-1", valid_from="2026-03-01", valid_to="2026-06-30")
        adjacent = self._row(name="A3", position="POS-2", valid_from="2026-01-01", valid_to="2026-01-31")
        later = self._row(name="A4", position="POS-2", valid_from="2026-02-01", valid_to="2026-02-28")
        pairs = self.coverage._overlap_pairs([first, second, adjacent, later])
        self.assertEqual(pairs["A1"], ["A2"])
        self.assertEqual(pairs["A2"], ["A1"])
        self.assertNotIn("A3", pairs)
        self.assertNotIn("A4", pairs)

    # ------------------------------------------------------- Effective dating
    def test_effective_window_is_inclusive_and_open_ended(self):
        row = self._row(valid_from="2026-01-01", valid_to="2026-01-31")
        self.assertTrue(self.effective_dating.is_effective(row, _getdate("2026-01-01")))
        self.assertTrue(self.effective_dating.is_effective(row, _getdate("2026-01-31")))
        self.assertFalse(self.effective_dating.is_effective(row, _getdate("2026-02-01")))
        open_ended = self._row(valid_from="2026-01-01", valid_to=None)
        self.assertTrue(self.effective_dating.is_effective(open_ended, _getdate("2030-01-01")))

    def test_find_overlapping_uses_effective_window_and_excludes_self(self):
        calls = {}
        original = self.frappe.get_all

        def fake_get_all(doctype, filters=None, or_filters=None, fields=None, limit=None, **kwargs):
            calls.update(doctype=doctype, filters=filters, or_filters=or_filters, fields=fields, limit=limit)
            return [self.frappe._dict(name="SPA-1")]

        self.frappe.get_all = fake_get_all
        try:
            rows = self.effective_dating.find_overlapping(
                "Sales Position Assignment",
                {"position": "POS-1"},
                "2026-03-01",
                None,
                exclude_name="SPA-SELF",
            )
        finally:
            self.frappe.get_all = original
        self.assertEqual(rows[0].name, "SPA-1")
        self.assertEqual(calls["filters"]["position"], "POS-1")
        self.assertEqual(calls["filters"]["valid_from"], ["<=", _getdate("9999-12-31")])
        self.assertEqual(calls["filters"]["name"], ["!=", "SPA-SELF"])
        self.assertIn(["valid_to", ">=", _getdate("2026-03-01")], calls["or_filters"])
        self.assertIn(["valid_to", "is", "not set"], calls["or_filters"])

    # ---------------------------------------------------- Target Reconciliation    def test_reconciliation_value_match_requires_same_unit(self):
        legacy = self._row(target_value=1000, target_currency="USD", target_uom=None)
        self.assertTrue(self.reconciliation._values_equal(legacy, self._row(target_value=1000.005, currency="USD", uom=None)))
        self.assertFalse(self.reconciliation._values_equal(legacy, self._row(target_value=1000, currency="EUR", uom=None)))
        self.assertFalse(self.reconciliation._values_equal(legacy, self._row(target_value=900, currency="USD", uom=None)))

    def _legacy(self, **kwargs):
        base = dict(
            name="CT-1", parent="CP-1", beneficiary_type="Sales Person", sales_person="SP-1",
            sales_partner=None, target_metric="Net Sales", item_group=None,
            item_code=None, target_value=1000, target_currency="USD",
            target_uom=None, fiscal_year=None, period_type="Yearly",
        )
        base.update(kwargs)
        return self._row(**base)

    def _performance(self, **kwargs):
        base = dict(
            name="PT-1", owner_type="Sales Person", target_owner="SP-1",
            metric="Net Sales", item_group=None, item_code=None,
            customer_group=None, channel=None,
            period_from="2026-01-01", period_to="2026-12-31",
            target_value=1000, currency="USD", uom=None,
            legacy_source_type=None, legacy_source_id=None,
        )
        base.update(kwargs)
        return self._row(**base)

    def _by_key(self, targets):
        grouped = {}
        for target in targets:
            grouped.setdefault(self.reconciliation._target_key_from_performance(target), []).append(target)
        return grouped

    def test_reconciliation_prefers_explicit_legacy_identity(self):
        adapted = self._performance(name="PT-ADAPTED", legacy_source_type="Commission Target", legacy_source_id="CT-1", target_value=2000)
        match = self.reconciliation._match_legacy(self._legacy(), self._by_key([adapted]), {})
        self.assertEqual(match["classification"], "Matched (Adapter)")
        self.assertEqual(match["performance"].name, "PT-ADAPTED")

    def test_reconciliation_reports_conflicting_definition(self):
        target = self._performance(target_value=900)
        match = self.reconciliation._match_legacy(self._legacy(), self._by_key([target]), {})
        self.assertEqual(match["classification"], "Conflicting Definition")
        self.assertIn("differs", match["detail"])

    def test_reconciliation_reports_legacy_only(self):
        match = self.reconciliation._match_legacy(self._legacy(), {}, {})
        self.assertEqual(match["classification"], "Legacy-only")
        self.assertIsNone(match["performance"])

    def test_reconciliation_period_overlap_respects_fiscal_year(self):
        target = self._performance(period_from="2025-01-01", period_to="2025-12-31")
        bounds = (_getdate("2026-01-01"), _getdate("2026-12-31"))
        self.assertFalse(self.reconciliation._period_matches(target, bounds))
        self.assertTrue(self.reconciliation._period_matches(self._performance(), bounds))

    # ------------------------------------------------------- Quota approval rule
    def _parent(self):
        return {"name": "P", "metric": "Net Sales", "currency": "USD", "scope": {}}

    def test_incomplete_distribution_cannot_be_approved(self):
        children = [{"child": "T1", "distribution_pct": 60}, {"child": "T2"}]
        with self.assertRaises(Exception):
            self.engine.validate_quota_distribution_for_approval(self._parent(), children, precision=2)
        # The draft validation still accepts it.
        self.assertTrue(self.engine.validate_quota_distribution(self._parent(), children, precision=2))

    def test_complete_distribution_must_total_100(self):
        self.assertTrue(
            self.engine.validate_quota_distribution_for_approval(
                self._parent(), [{"child": "T1", "distribution_pct": 60}, {"child": "T2", "distribution_pct": 40}], precision=2
            )
        )
        with self.assertRaises(Exception):
            self.engine.validate_quota_distribution_for_approval(
                self._parent(), [{"child": "T1", "distribution_pct": 60}, {"child": "T2", "distribution_pct": 30}], precision=2
            )


if __name__ == "__main__":
    unittest.main()

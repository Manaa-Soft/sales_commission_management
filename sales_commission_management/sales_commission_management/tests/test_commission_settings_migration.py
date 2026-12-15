"""Regression tests for the legacy Commission Settings data migration.

The DocType is Single, so a fresh site has no ``tabCommission Settings`` table.
The migration must complete there without querying the missing legacy table,
while still migrating and verifying a genuinely table-backed legacy site.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sales_commission_management.patches import migrate_commission_settings_legacy_data as migrate


class _FakeSingle:
    def __init__(self, db):
        self.db = db
        # Mirror frappe.get_single: existing singleton child rows are loaded.
        self.account_mappings = [dict(m) for m in db.singleton_mappings]

    def set(self, field, value):
        self.db.singleton[field] = value

    def append(self, field, payload):
        self.account_mappings.append(dict(payload))
        self.db.singleton_mappings.append(dict(payload))

    def save(self, **kwargs):
        self.db.saves += 1


class _FakeCommissionSettingsDB:
    """Minimal stateful stand-in for the tables the migration touches."""

    def __init__(self, legacy_rows=None, legacy_mappings=None):
        self.legacy_rows = [dict(r) for r in (legacy_rows or [])]
        self.legacy_mappings = [dict(m) for m in (legacy_mappings or [])]
        self.singleton = {}
        self.singleton_mappings = []
        self.table_present = bool(self.legacy_rows or self.legacy_mappings)
        self.saves = 0

    def table_exists(self, name):
        if name == "Commission Settings":
            return self.table_present
        if name == "Commission Account Mapping":
            return self.table_present or bool(self.singleton_mappings)
        return False

    def sql(self, query, params=None, as_dict=False):
        q = " ".join(query.split())
        if q.startswith("SELECT * FROM `tabCommission Settings`"):
            return [dict(r) for r in self.legacy_rows]
        if q.startswith("SELECT * FROM `tabCommission Account Mapping`"):
            if params and params[0] == migrate.SINGLE_NAME:
                return [dict(m) for m in self.singleton_mappings]
            return [dict(m) for m in self.legacy_mappings if m.get("parent") == params[0]]
        if q.startswith("DELETE FROM `tabCommission Settings`"):
            self.legacy_rows = [r for r in self.legacy_rows if r.get("name") != params[0]]
            return []
        if q.startswith("DELETE FROM `tabCommission Account Mapping`"):
            self.legacy_mappings = [m for m in self.legacy_mappings if m.get("parent") != params[0]]
            return []
        if q.startswith("SELECT COUNT(*) AS c FROM `tabCommission Settings`"):
            if not self.table_present:
                raise AssertionError("migration queried a legacy table that never existed")
            return [(len(self.legacy_rows),)]
        raise AssertionError("unexpected SQL: " + q)

    def get_singles_dict(self, doctype, cast=False):
        return dict(self.singleton)


class TestCommissionSettingsMigration(unittest.TestCase):
    def _run(self, db):
        single = _FakeSingle(db)
        with patch.object(migrate.frappe.db, "exists", return_value=True), \
             patch.object(migrate.frappe.db, "table_exists", side_effect=db.table_exists), \
             patch.object(migrate.frappe.db, "sql", side_effect=db.sql), \
             patch.object(migrate.frappe.db, "get_singles_dict", side_effect=db.get_singles_dict), \
             patch.object(migrate.frappe.db, "set_value"), \
             patch.object(migrate.frappe, "clear_cache"), \
             patch.object(migrate.frappe, "get_single", return_value=single), \
             patch.object(migrate.frappe, "get_doc", return_value=SimpleNamespace(insert=lambda **kw: None)):
            migrate.ensure()

    def test_fresh_site_without_legacy_table_completes(self):
        db = _FakeCommissionSettingsDB()
        self._run(db)
        self.assertEqual(db.saves, 1)

    def test_existing_table_backed_settings_migrate_and_rows_removed(self):
        db = _FakeCommissionSettingsDB(
            legacy_rows=[{"name": "OLD-ROW", "modified": "2026-01-01", "enabled": 1}],
            legacy_mappings=[
                {"parent": "OLD-ROW", "company": "C1", "commission_expense_account": "EXP-1"}
            ],
        )
        self._run(db)
        self.assertEqual(db.legacy_rows, [])
        self.assertEqual(db.singleton.get("enabled"), 1)
        self.assertEqual(len(db.singleton_mappings), 1)
        self.assertEqual(db.singleton_mappings[0]["company"], "C1")

    def test_running_the_migration_twice_is_stable(self):
        db = _FakeCommissionSettingsDB(
            legacy_rows=[{"name": "OLD-ROW", "modified": "2026-01-01", "enabled": 1}],
            legacy_mappings=[
                {"parent": "OLD-ROW", "company": "C1", "commission_expense_account": "EXP-1"}
            ],
        )
        self._run(db)
        first = dict(db.singleton)
        first_mappings = [dict(m) for m in db.singleton_mappings]
        self._run(db)
        self.assertEqual(db.singleton, first)
        self.assertEqual(db.singleton_mappings, first_mappings)
        self.assertEqual(db.saves, 2)

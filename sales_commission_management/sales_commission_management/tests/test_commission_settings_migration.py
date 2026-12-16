"""Regression tests for the legacy Commission Settings data migration.

The DocType is Single, so a fresh site has no ``tabCommission Settings`` table.
The migration must complete there without querying the missing legacy table,
while still migrating and verifying a genuinely table-backed legacy site.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except Exception:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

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


class TestCommissionSettingsMigrationDatabase(_BaseTestCase):
    """Round-trip the legacy table-backed route against the real database.

    A TEMPORARY table under the legacy name lets the migration's real SQL read
    and delete rows without touching the site's permanent schema (temporary
    DDL does not implicitly commit).
    """

    def setUp(self):
        super().setUp()
        self.legacy_name = "_Legacy Commission Settings " + frappe.generate_hash(length=6)
        # Raw cursor: temporary DDL must not trip the implicit-commit guard,
        # and it is session-scoped so it can shadow the legacy name safely.
        self._cursor = frappe.db._cursor
        self._sqlite = frappe.db.db_type == "sqlite"
        if self._sqlite:
            if frappe.db.table_exists("Commission Settings"):
                self.skipTest("legacy table exists; refusing to shadow it on sqlite")
            self._cursor.execute(
                "CREATE TEMP TABLE `tabCommission Settings` ("
                "`name` varchar(140) NOT NULL PRIMARY KEY, "
                "`modified` timestamp, `enabled` int DEFAULT 0)"
            )
        else:
            self._cursor.execute("DROP TEMPORARY TABLE IF EXISTS `tabCommission Settings`")
            self._cursor.execute(
                "CREATE TEMPORARY TABLE `tabCommission Settings` ("
                "`name` varchar(140) NOT NULL PRIMARY KEY, "
                "`modified` datetime(6), `enabled` int(1) DEFAULT 0"
                ") ENGINE=InnoDB"
            )

    def tearDown(self):
        try:
            if self._sqlite:
                self._cursor.execute("DROP TABLE IF EXISTS `tabCommission Settings`")
            else:
                self._cursor.execute("DROP TEMPORARY TABLE IF EXISTS `tabCommission Settings`")
        finally:
            super().tearDown()

    def _company_and_account(self):
        company = frappe.get_all("Company", limit=1, pluck="name")
        if company:
            company = company[0]
        else:
            company = frappe.get_doc({
                "doctype": "Company",
                "company_name": "Migration Test Company",
                "abbr": "MTC",
                "default_currency": "USD",
                "country": "United States",
                "chart_of_accounts": "Standard",
            }).insert(ignore_permissions=True).name
        account = (
            frappe.db.get_value(
                "Account", {"company": company, "is_group": 0, "account_type": "Expense Account"}, "name"
            )
            or frappe.db.get_value("Account", {"company": company, "is_group": 0}, "name")
        )
        return company, account

    def test_legacy_row_is_migrated_and_removed_in_the_database(self):
        company, account = self._company_and_account()
        frappe.db.sql(
            "INSERT INTO `tabCommission Settings` (name, modified, enabled) "
            "VALUES (%s, %s, 1)",
            (self.legacy_name, frappe.utils.now()),
        )
        mapping_name = frappe.generate_hash(length=10)
        frappe.db.sql(
            "INSERT INTO `tabCommission Account Mapping` "
            "(name, parent, parenttype, parentfield, company, "
            "commission_expense_account, modified) "
            "VALUES (%s, %s, 'Commission Settings', 'account_mappings', %s, %s, %s)",
            (mapping_name, self.legacy_name, company, account, frappe.utils.now()),
        )

        real_table_exists = frappe.db.table_exists

        def table_exists(name):
            if name == "Commission Settings":
                return True
            return real_table_exists(name)

        with patch.object(frappe.db, "table_exists", side_effect=table_exists):
            migrate.ensure()

        self.assertFalse(
            frappe.db.sql(
                "SELECT name FROM `tabCommission Settings` WHERE name = %s",
                (self.legacy_name,),
            )
        )
        self.assertFalse(
            frappe.db.exists("Commission Account Mapping", mapping_name)
        )
        self.assertTrue(
            frappe.db.exists(
                "Commission Account Mapping",
                {
                    "parent": migrate.SINGLE_NAME,
                    "company": company,
                    "commission_expense_account": account,
                },
            )
        )

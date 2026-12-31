"""Stage 5: Quota Distribution contract.

An approved allocation is immutable and auditable. Complete groups total 100%,
roll-up targets are never distributed, and resulting values are allocated by
largest remainder so children sum exactly to the parent.
"""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestQuotaDistribution(_BaseTestCase):
    def setUp(self):
        super().setUp()
        company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Quota Plan " + frappe.generate_hash(length=6),
                "company": company,
            }
        ).insert(ignore_permissions=True)
        version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": "[{\"metric\": \"Net Sales\"}, {\"metric\": \"Quantity\"}, {\"metric\": \"Gross Profit\"}]",
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        version.submit()
        self.version = version
        sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not sales_person:
            sales_person = [
                frappe.get_doc(
                    {"doctype": "Sales Person", "sales_person_name": "Quota Test SP"}
                )
                .insert(ignore_permissions=True)
                .name
            ]
        self.sales_person = sales_person[0]
        self.parent = self._target(target_value=1000)
        self.child_a = self._target()
        self.child_b = self._target()

    def _target(self, **overrides):
        values = {
            "doctype": "Performance Target",
            "performance_plan": self.plan.name,
            "plan_version": self.version.name,
            "owner_type": "Sales Person",
            "target_owner": self.sales_person,
            "metric": "Net Sales",
            "measurement_basis": "Direct Sales Credit",
            "target_value": 100,
            "currency": "USD",
            "period_from": "2026-01-01",
            "period_to": "2026-12-31",
        }
        values.update(overrides)
        return frappe.get_doc(values).insert(ignore_permissions=True)

    def _distribution(self, rows, **overrides):
        values = {
            "doctype": "Quota Distribution",
            "parent_target": self.parent.name,
            "method": "Manual",
            "items": [
                {"child_target": child, "distribution_pct": pct}
                for child, pct in rows
            ],
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_complete_distribution_resolves_values(self):
        dist = self._distribution(
            [(self.child_a.name, 60), (self.child_b.name, 40)]
        ).insert(ignore_permissions=True)
        self.assertEqual(dist.total_distribution_pct, 100)
        values = {row.child_target: row.resulting_value for row in dist.items}
        self.assertEqual(values[self.child_a.name], 600.0)
        self.assertEqual(values[self.child_b.name], 400.0)

    def test_incomplete_distribution_allowed(self):
        dist = self._distribution(
            [(self.child_a.name, 60), (self.child_b.name, None)]
        ).insert(ignore_permissions=True)
        self.assertEqual(dist.items[0].resulting_value, 600.0)

    def test_complete_but_not_100_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._distribution(
                [(self.child_a.name, 60), (self.child_b.name, 30)]
            ).insert(ignore_permissions=True)

    def test_duplicate_child_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._distribution(
                [(self.child_a.name, 60), (self.child_a.name, 40)]
            ).insert(ignore_permissions=True)

    def test_rollup_child_rejected(self):
        rollup = self._target(is_rollup=1)
        with self.assertRaises(frappe.ValidationError):
            self._distribution([(rollup.name, 100)]).insert(ignore_permissions=True)

    def test_incompatible_metric_rejected(self):
        other = self._target(metric="Gross Profit", measurement_basis="Gross Profit")
        with self.assertRaises(frappe.ValidationError):
            self._distribution([(other.name, 100)]).insert(ignore_permissions=True)

    def test_child_period_outside_parent_rejected(self):
        other = self._target(period_from="2027-01-01", period_to="2027-12-31")
        with self.assertRaises(frappe.ValidationError):
            self._distribution([(other.name, 100)]).insert(ignore_permissions=True)

    def test_scope_mismatch_rejected(self):
        other = self._target(region="Some Region")
        with self.assertRaises(frappe.ValidationError):
            self._distribution([(other.name, 100)]).insert(ignore_permissions=True)

    def test_child_from_another_plan_rejected(self):
        other_plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Quota Other " + frappe.generate_hash(length=6),
                "company": frappe.get_all("Company", pluck="name", limit=1)[0],
            }
        ).insert(ignore_permissions=True)
        other_version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": other_plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": "[{\"metric\": \"Net Sales\"}, {\"metric\": \"Quantity\"}, {\"metric\": \"Gross Profit\"}]",
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        other_version.submit()
        other = self._target(
            performance_plan=other_plan.name, plan_version=other_version.name
        )
        with self.assertRaises(frappe.ValidationError):
            self._distribution([(other.name, 100)]).insert(ignore_permissions=True)

    def test_even_method_distributes(self):
        third = self._target()
        dist = self._distribution(
            [(self.child_a.name, None), (self.child_b.name, None), (third.name, None)],
            method="Even",
        ).insert(ignore_permissions=True)
        self.assertEqual(
            [row.distribution_pct for row in dist.items], [33.33, 33.33, 33.34]
        )
        self.assertEqual(
            sum(row.resulting_value for row in dist.items), 1000.0
        )

    def test_invalid_method_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._distribution(
                [(self.child_a.name, 100)], method="Vibes"
            ).insert(ignore_permissions=True)

    def test_version_numbers_sequential_and_previous_superseded(self):
        first = self._distribution(
            [(self.child_a.name, 60), (self.child_b.name, 40)]
        ).insert(ignore_permissions=True)
        first.prepared_by = "Guest"
        first.save(ignore_permissions=True)
        first.submit()
        second = self._distribution(
            [(self.child_a.name, 50), (self.child_b.name, 50)]
        ).insert(ignore_permissions=True)
        second.prepared_by = "Guest"
        second.save(ignore_permissions=True)
        second.submit()
        self.assertEqual(first.version_no, 1)
        self.assertEqual(second.version_no, 2)
        first.reload()
        self.assertEqual(first.status, "Superseded")

    def test_approved_distribution_is_immutable(self):
        dist = self._distribution(
            [(self.child_a.name, 60), (self.child_b.name, 40)], prepared_by="Guest"
        ).insert(ignore_permissions=True)
        print("AFTER INSERT prepared_by=", dist.prepared_by)
        print("DB prepared_by=", frappe.db.get_value("Quota Distribution", dist.name, "prepared_by"))
        dist.reload()
        print("AFTER RELOAD prepared_by=", dist.prepared_by)
        dist.submit()
        dist.reload()
        dist.notes = "changed"
        with self.assertRaises(frappe.ValidationError):
            dist.save(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            dist.cancel()

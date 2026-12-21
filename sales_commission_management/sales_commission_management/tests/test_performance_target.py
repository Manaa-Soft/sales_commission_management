"""Stage 5: Performance Target contract.

The target is first-class and independent of Commission Plan. Its owner type is
not hard-coded: the plan version policy decides which types are approved.
"""

import frappe

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase


class TestPerformanceTarget(_BaseTestCase):
    def setUp(self):
        super().setUp()
        self.company = frappe.get_all("Company", pluck="name", limit=1)[0]
        self.plan = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Target Plan " + frappe.generate_hash(length=6),
                "company": self.company,
            }
        ).insert(ignore_permissions=True)
        self.version = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2026-01-01",
                "metrics_policy": '[{"metric": "Net Sales"}, {"metric": "Quantity"}]',
                "owner_types": '["Sales Person", "Territory"]',
                "scope_policy": '{"dimensions": ["region"]}',
                "source_adapter_versions": '{"invoice": "1"}',
            }
        ).insert(ignore_permissions=True)
        self.version.submit()
        self.sales_person = frappe.get_all("Sales Person", pluck="name", limit=1)
        if not self.sales_person:
            self.sales_person = [
                frappe.get_doc(
                    {"doctype": "Sales Person", "sales_person_name": "Target Test SP"}
                )
                .insert(ignore_permissions=True)
                .name
            ]
        self.sales_person = self.sales_person[0]

    def _target(self, **overrides):
        values = {
            "doctype": "Performance Target",
            "performance_plan": self.plan.name,
            "plan_version": self.version.name,
            "owner_type": "Sales Person",
            "target_owner": self.sales_person,
            "metric": "Net Sales",
            "measurement_basis": "Direct Sales Credit",
            "target_value": 1000,
            "currency": "USD",
            "period_from": "2026-01-01",
            "period_to": "2026-03-31",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_valid_target_created(self):
        target = self._target().insert(ignore_permissions=True)
        self.assertTrue(target.name)
        self.assertEqual(target.company, self.company)

    def test_plan_version_from_another_plan_rejected(self):
        other = frappe.get_doc(
            {
                "doctype": "Performance Plan",
                "plan_name": "Other Plan " + frappe.generate_hash(length=6),
                "company": self.company,
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            self._target(performance_plan=other.name).insert(ignore_permissions=True)

    def test_unapproved_version_rejected(self):
        draft = frappe.get_doc(
            {
                "doctype": "Performance Plan Version",
                "plan": self.plan.name,
                "effective_from": "2027-01-01",
                "metrics_policy": "[{\"metric\": \"Net Sales\"}, {\"metric\": \"Quantity\"}]",
                "owner_types": '["Sales Person"]',
                "scope_policy": "{}",
            }
        ).insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            self._target(plan_version=draft.name).insert(ignore_permissions=True)

    def test_quantity_requires_uom(self):
        with self.assertRaises(frappe.ValidationError):
            self._target(metric="Quantity", currency=None).insert(ignore_permissions=True)
        uom = frappe.get_all("UOM", pluck="name", limit=1)
        if not uom:
            uom = [
                frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"})
                .insert(ignore_permissions=True)
                .name
            ]
        target = self._target(metric="Quantity", currency=None, uom=uom[0]).insert(
            ignore_permissions=True
        )
        self.assertEqual(target.metric, "Quantity")

    def test_monetary_rejects_uom(self):
        uom = frappe.get_all("UOM", pluck="name", limit=1)
        if not uom:
            uom = [
                frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"})
                .insert(ignore_permissions=True)
                .name
            ]
        with self.assertRaises(frappe.ValidationError):
            self._target(uom=uom[0]).insert(ignore_permissions=True)

    def test_actual_transaction_rejected_for_owner_scoped_target(self):
        with self.assertRaises(frappe.ValidationError):
            self._target(measurement_basis="Actual Transaction").insert(
                ignore_permissions=True
            )

    def test_metric_outside_version_policy_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._target(metric="Gross Profit", measurement_basis="Gross Profit").insert(
                ignore_permissions=True
            )

    def test_scope_outside_version_policy_rejected(self):
        item = frappe.get_all("Item", pluck="name", limit=1)
        if not item:
            self.skipTest("No Item on the site")
        with self.assertRaises(frappe.ValidationError):
            self._target(item_code=item[0]).insert(ignore_permissions=True)

    def test_monetary_requires_currency(self):
        # A configured site may fill a default currency on insert, so the
        # rule itself is checked directly.
        doc = self._target(currency=None)
        doc.currency = None
        with self.assertRaises(frappe.ValidationError):
            doc.validate_measurement()

    def test_invalid_period_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._target(period_from="2026-06-01", period_to="2026-01-01").insert(
                ignore_permissions=True
            )

    def test_unsupported_measurement_basis_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._target(measurement_basis="Vibes").insert(ignore_permissions=True)

    def test_zero_target_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            self._target(target_value=0).insert(ignore_permissions=True)

    def test_owner_type_is_not_hard_coded(self):
        territory = frappe.get_all("Territory", pluck="name", limit=1)[0]
        target = self._target(owner_type="Territory", target_owner=territory).insert(
            ignore_permissions=True
        )
        self.assertEqual(target.owner_type, "Territory")

    def test_rollup_target_allowed(self):
        target = self._target(is_rollup=1).insert(ignore_permissions=True)
        self.assertEqual(target.is_rollup, 1)

    def test_target_can_be_approved(self):
        target = self._target().insert(ignore_permissions=True)
        target.submit()
        self.assertEqual(target.docstatus, 1)
        self.assertEqual(target.status, "Approved")
        self.assertEqual(target.approved_by, frappe.session.user)
        self.assertTrue(target.approved_on)
        self.assertEqual(len(target.config_hash), 64)

    def test_config_hash_is_stable_and_sensitive(self):
        first = self._target()
        second = self._target()
        self.assertEqual(first._compute_config_hash(), second._compute_config_hash())
        self.assertNotEqual(
            first._compute_config_hash(), self._target(target_value=2000)._compute_config_hash()
        )

    def test_approved_target_cannot_be_cancelled(self):
        target = self._target().insert(ignore_permissions=True)
        target.submit()
        with self.assertRaises(frappe.ValidationError):
            target.cancel()

    def test_approved_target_cannot_be_deleted(self):
        target = self._target().insert(ignore_permissions=True)
        target.submit()
        with self.assertRaises(frappe.ValidationError):
            frappe.delete_doc(
                "Performance Target", target.name, ignore_permissions=True
            )

    def test_approved_target_is_immutable(self):
        target = self._target().insert(ignore_permissions=True)
        target.submit()
        target.target_value = 5
        target.flags.ignore_validate_update_after_submit = True
        with self.assertRaises(frappe.ValidationError):
            target.save()

    def test_successor_requires_effective_from(self):
        original = self._target().insert(ignore_permissions=True)
        original.submit()
        with self.assertRaises(frappe.ValidationError):
            self._target(supersedes=original.name).insert(ignore_permissions=True)

    def test_overlapping_approved_target_is_rejected(self):
        first = self._target().insert(ignore_permissions=True)
        first.submit()
        second = self._target(effective_from="2026-01-01")
        second.insert(ignore_permissions=True)
        with self.assertRaises(frappe.ValidationError):
            second.submit()

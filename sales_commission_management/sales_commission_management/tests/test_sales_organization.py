"""Organization model (Stage 2): effective-dated organization doctypes.

Covers Sales Position, Sales Position Assignment, Sales Organization Unit,
Membership, Sales Position Relationship and Sales Territory Alignment.
"""

import itertools

import frappe
from frappe.tests import IntegrationTestCase

_SEQ = itertools.count(1)


def _unique(prefix):
    return f"{prefix}-{next(_SEQ)}"


def _get_company():
    company = frappe.db.get_value("Company", {}, "name")
    if not company:
        company = (
            frappe.get_doc(
                {
                    "doctype": "Company",
                    "company_name": "_Test Company",
                    "default_currency": "USD",
                    "country": "United States",
                }
            )
            .insert()
            .name
        )
    return company


class _OrganizationTestCase(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = _get_company()

    def _position(self, name=None, **overrides):
        values = {
            "doctype": "Sales Position",
            "position_name": name or _unique("POS"),
            "company": self.company,
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def _sales_person(self, name="Org Test Seller"):
        existing = frappe.db.get_value(
            "Sales Person", {"sales_person_name": name}, "name"
        )
        if existing:
            return existing
        return (
            frappe.get_doc({"doctype": "Sales Person", "sales_person_name": name})
            .insert()
            .name
        )


class TestSalesPosition(_OrganizationTestCase):
    def test_position_is_named_by_position_name(self):
        name = _unique("Western Region Sales Manager")
        doc = self._position(name).insert()
        self.assertEqual(doc.name, name)

    def test_position_name_is_unique(self):
        name = _unique("POS-DUP")
        self._position(name).insert()
        with self.assertRaises(frappe.DuplicateEntryError):
            self._position(name).insert()

    def test_company_is_required(self):
        with self.assertRaises(frappe.MandatoryError):
            frappe.get_doc(
                {
                    "doctype": "Sales Position",
                    "position_name": "POS-NOCO",
                    "company": "",
                }
            ).insert()


class TestSalesPositionAssignment(_OrganizationTestCase):
    def setUp(self):
        super().setUp()
        self.position = self._position().insert().name
        self.seller = self._sales_person()

    def _assignment(self, **overrides):
        values = {
            "doctype": "Sales Position Assignment",
            "position": self.position,
            "participant_type": "Sales Person",
            "participant": self.seller,
            "valid_from": "2026-01-01",
            "valid_to": "2026-06-30",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_assigns_participant_to_seat(self):
        doc = self._assignment().insert()
        self.assertEqual(doc.position, self.position)
        self.assertEqual(doc.participant, self.seller)

    def test_valid_to_cannot_precede_valid_from(self):
        with self.assertRaises(frappe.ValidationError):
            self._assignment(valid_from="2026-06-30", valid_to="2026-01-01").insert()

    def test_rejects_overlapping_assignment_for_same_position(self):
        self._assignment().insert()
        with self.assertRaises(frappe.ValidationError):
            self._assignment(valid_from="2026-06-01", valid_to="2026-12-31").insert()

    def test_allows_back_to_back_assignment(self):
        self._assignment().insert()
        doc = self._assignment(valid_from="2026-07-01", valid_to="2026-12-31")
        doc.insert()
        self.assertEqual(doc.valid_from, "2026-07-01")

    def test_open_ended_assignment_overlaps_later_one(self):
        self._assignment(valid_to=None).insert()
        with self.assertRaises(frappe.ValidationError):
            self._assignment(valid_from="2027-01-01", valid_to=None).insert()

    def test_same_participant_may_hold_two_positions_concurrently(self):
        self._assignment().insert()
        other = self._position().insert().name
        doc = self._assignment(position=other).insert()
        self.assertEqual(doc.position, other)

    def test_participant_must_match_participant_type(self):
        with self.assertRaises(frappe.ValidationError):
            self._assignment(participant_type="Sales Partner").insert()

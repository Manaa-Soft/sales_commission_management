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

    def _unit(self, name=None, **overrides):
        values = {
            "doctype": "Sales Organization Unit",
            "unit_name": name or _unique("UNIT"),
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

    def _other_company(self):
        name = "Org Other Company"
        if not frappe.db.exists("Company", name):
            frappe.get_doc(
                {
                    "doctype": "Company",
                    "company_name": name,
                    "abbr": "OOC",
                    "default_currency": "USD",
                    "country": "United States",
                }
            ).insert(ignore_permissions=True)
        return name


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


class TestSalesOrganizationUnit(_OrganizationTestCase):
    def test_unit_is_named_by_unit_name(self):
        name = _unique("Western Sales Team")
        doc = self._unit(name).insert()
        self.assertEqual(doc.name, name)

    def test_unit_name_is_unique(self):
        name = _unique("UNIT-DUP")
        self._unit(name).insert()
        with self.assertRaises(frappe.DuplicateEntryError):
            self._unit(name).insert()

    def test_default_unit_type_is_team(self):
        doc = self._unit().insert()
        self.assertEqual(doc.unit_type, "Team")

    def test_company_is_required(self):
        with self.assertRaises(frappe.MandatoryError):
            self._unit(company="").insert()


class TestSalesOrganizationUnitMembership(_OrganizationTestCase):
    def setUp(self):
        super().setUp()
        self.unit = self._unit().insert().name
        self.position = self._position().insert().name

    def _membership(self, **overrides):
        values = {
            "doctype": "Sales Organization Unit Membership",
            "organization_unit": self.unit,
            "position": self.position,
            "valid_from": "2026-01-01",
            "valid_to": "2026-06-30",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_member_added_to_unit(self):
        doc = self._membership().insert()
        self.assertEqual(doc.organization_unit, self.unit)
        self.assertEqual(doc.position, self.position)

    def test_rejects_overlapping_membership_for_same_position(self):
        self._membership().insert()
        with self.assertRaises(frappe.ValidationError):
            self._membership(valid_from="2026-06-01", valid_to="2026-12-31").insert()

    def test_same_position_allowed_in_different_units(self):
        self._membership().insert()
        other_unit = self._unit().insert().name
        doc = self._membership(organization_unit=other_unit).insert()
        self.assertEqual(doc.organization_unit, other_unit)

    def test_valid_to_cannot_precede_valid_from(self):
        with self.assertRaises(frappe.ValidationError):
            self._membership(valid_from="2026-06-30", valid_to="2026-01-01").insert()

    def test_one_leader_at_a_time_per_unit(self):
        self._membership(is_leader=1).insert()
        other = self._position().insert().name
        with self.assertRaises(frappe.ValidationError):
            self._membership(position=other, is_leader=1).insert()

    def test_non_leader_may_overlap_the_leader(self):
        self._membership(is_leader=1).insert()
        other = self._position().insert().name
        doc = self._membership(position=other, is_leader=0).insert()
        self.assertEqual(doc.is_leader, 0)

    def test_membership_requires_same_company_as_position(self):
        other_unit = self._unit(company=self._other_company()).insert().name
        with self.assertRaises(frappe.ValidationError):
            self._membership(organization_unit=other_unit).insert()


class TestSalesPositionRelationship(_OrganizationTestCase):
    def setUp(self):
        super().setUp()
        self.parent = self._position().insert().name
        self.child = self._position().insert().name

    def _relationship(self, **overrides):
        values = {
            "doctype": "Sales Position Relationship",
            "parent_position": self.parent,
            "child_position": self.child,
            "relationship_type": "Reporting",
            "valid_from": "2026-01-01",
            "valid_to": "2026-06-30",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_relationship_records_edge(self):
        doc = self._relationship().insert()
        self.assertEqual((doc.parent_position, doc.child_position), (self.parent, self.child))

    def test_position_cannot_relate_to_itself(self):
        with self.assertRaises(frappe.ValidationError):
            self._relationship(child_position=self.parent).insert()

    def test_rejects_overlapping_duplicate_edge(self):
        self._relationship().insert()
        with self.assertRaises(frappe.ValidationError):
            self._relationship(valid_from="2026-06-01").insert()

    def test_same_pair_may_carry_different_types(self):
        self._relationship().insert()
        doc = self._relationship(relationship_type="Quota Roll-up").insert()
        self.assertEqual(doc.relationship_type, "Quota Roll-up")

    def test_rejects_direct_cycle(self):
        self._relationship().insert()
        with self.assertRaises(frappe.ValidationError):
            self._relationship(
                parent_position=self.child, child_position=self.parent
            ).insert()

    def test_rejects_indirect_cycle(self):
        third = self._position().insert().name
        self._relationship().insert()
        self._relationship(parent_position=third, child_position=self.parent).insert()
        with self.assertRaises(frappe.ValidationError):
            self._relationship(parent_position=self.child, child_position=third).insert()

    def test_allows_reversed_edge_after_expiry(self):
        self._relationship().insert()
        doc = self._relationship(
            parent_position=self.child,
            child_position=self.parent,
            valid_from="2026-07-01",
            valid_to="2026-12-31",
        ).insert()
        self.assertEqual(doc.parent_position, self.child)

    def test_valid_to_cannot_precede_valid_from(self):
        with self.assertRaises(frappe.ValidationError):
            self._relationship(valid_from="2026-06-30", valid_to="2026-01-01").insert()

    def test_relationship_requires_same_company(self):
        foreign = self._position(company=self._other_company()).insert().name
        with self.assertRaises(frappe.ValidationError):
            self._relationship(parent_position=foreign).insert()

    def test_rejects_cycle_formed_mid_window(self):
        a, b, c = (self._position().insert().name for _ in range(3))
        self._relationship(
            parent_position=b, child_position=c,
            valid_from="2026-07-01", valid_to="2026-12-31",
        ).insert()
        self._relationship(
            parent_position=c, child_position=a,
            valid_from="2026-07-01", valid_to="2026-12-31",
        ).insert()
        with self.assertRaises(frappe.ValidationError):
            self._relationship(
                parent_position=a, child_position=b,
                valid_from="2026-01-01", valid_to="2026-12-31",
            ).insert()


class TestSalesTerritoryAlignment(_OrganizationTestCase):
    def setUp(self):
        super().setUp()
        self.position = self._position().insert().name
        self.unit = self._unit().insert().name
        self.territory = self._territory()

    def _territory(self, name="Org Test Region"):
        existing = frappe.db.get_value("Territory", {"territory_name": name}, "name")
        if existing:
            return existing
        return (
            frappe.get_doc({"doctype": "Territory", "territory_name": name})
            .insert()
            .name
        )

    def _alignment(self, **overrides):
        values = {
            "doctype": "Sales Territory Alignment",
            "position": self.position,
            "territory": self.territory,
            "valid_from": "2026-01-01",
            "valid_to": "2026-06-30",
        }
        values.update(overrides)
        return frappe.get_doc(values)

    def test_position_alignment_records_scope(self):
        doc = self._alignment().insert()
        self.assertEqual(doc.position, self.position)
        self.assertEqual(doc.territory, self.territory)

    def test_unit_alignment_records_scope(self):
        doc = self._alignment(position=None, organization_unit=self.unit).insert()
        self.assertEqual(doc.organization_unit, self.unit)

    def test_requires_exactly_one_owner(self):
        with self.assertRaises(frappe.ValidationError):
            self._alignment(organization_unit=self.unit).insert()
        with self.assertRaises(frappe.ValidationError):
            self._alignment(position=None).insert()

    def test_territory_is_required(self):
        with self.assertRaises(frappe.MandatoryError):
            self._alignment(territory="").insert()

    def test_rejects_overlapping_duplicate_scope(self):
        self._alignment().insert()
        with self.assertRaises(frappe.ValidationError):
            self._alignment(valid_from="2026-06-01", valid_to="2026-12-31").insert()

    def test_allows_overlap_with_narrower_scope(self):
        self._alignment().insert()
        doc = self._alignment(item_group="All Item Groups").insert()
        self.assertEqual(doc.item_group, "All Item Groups")

    def test_allows_same_scope_after_expiry(self):
        self._alignment().insert()
        doc = self._alignment(valid_from="2026-07-01", valid_to="2026-12-31").insert()
        self.assertEqual(str(doc.valid_from), "2026-07-01")

    def test_valid_to_cannot_precede_valid_from(self):
        with self.assertRaises(frappe.ValidationError):
            self._alignment(valid_from="2026-06-30", valid_to="2026-01-01").insert()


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

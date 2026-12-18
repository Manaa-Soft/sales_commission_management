"""Effective-dated organization resolution service (Stage 2).

Historical questions are answered as of a date: who held a seat, which seats
a unit contained, how seats rolled up, and what scope a seat or unit covered.
"""

import itertools

import frappe
from frappe.tests import IntegrationTestCase

from sales_commission_management.sales_commission_management import organization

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


class _OrganizationResolutionTestCase(IntegrationTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = _get_company()

    def _make(self, doctype, **values):
        return frappe.get_doc({"doctype": doctype, **values}).insert()

    def _position(self, **overrides):
        values = {"position_name": _unique("POS"), "company": self.company}
        values.update(overrides)
        return self._make("Sales Position", **values).name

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

    def _unit(self):
        return self._make(
            "Sales Organization Unit", unit_name=_unique("UNIT"), company=self.company
        ).name

    def _territory(self, name="Org Service Region"):
        existing = frappe.db.get_value("Territory", {"territory_name": name}, "name")
        if existing:
            return existing
        return (
            frappe.get_doc({"doctype": "Territory", "territory_name": name})
            .insert()
            .name
        )

    def _seller(self, name="Org Service Seller"):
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

    def _assign(self, position, participant, valid_from, valid_to=None):
        return self._make(
            "Sales Position Assignment",
            position=position,
            participant_type="Sales Person",
            participant=participant,
            valid_from=valid_from,
            valid_to=valid_to,
        )

    def _member(self, unit, position, valid_from, valid_to=None, is_leader=0):
        return self._make(
            "Sales Organization Unit Membership",
            organization_unit=unit,
            position=position,
            is_leader=is_leader,
            valid_from=valid_from,
            valid_to=valid_to,
        )

    def _relate(self, parent, child, relationship_type, valid_from, valid_to=None):
        return self._make(
            "Sales Position Relationship",
            parent_position=parent,
            child_position=child,
            relationship_type=relationship_type,
            valid_from=valid_from,
            valid_to=valid_to,
        )

    def _align(self, owner, territory, valid_from, valid_to=None, **scope):
        values = {
            "territory": territory,
            "valid_from": valid_from,
            "valid_to": valid_to,
            **scope,
        }
        if owner[0] == "position":
            values["position"] = owner[1]
        else:
            values["organization_unit"] = owner[1]
        return self._make("Sales Territory Alignment", **values)


class TestPositionHolder(_OrganizationResolutionTestCase):
    def test_holder_resolved_by_date(self):
        position = self._position()
        first = self._seller("Org Seller A")
        second = self._seller("Org Seller B")
        self._assign(position, first, "2026-01-01", "2026-06-30")
        self._assign(position, second, "2026-07-01")

        self.assertIsNone(organization.get_position_holder(position, "2025-12-31"))
        self.assertEqual(
            organization.get_position_holder(position, "2026-03-01"),
            ("Sales Person", first),
        )
        self.assertEqual(
            organization.get_position_holder(position, "2026-07-01"),
            ("Sales Person", second),
        )
        self.assertEqual(
            organization.get_position_holder(position, "2027-01-01"),
            ("Sales Person", second),
        )

    def test_holder_identity_includes_participant_type(self):
        position = self._position()
        seller = self._seller()
        self._assign(position, seller, "2026-01-01")

        self.assertEqual(
            organization.get_position_holder(position, "2026-03-01"),
            ("Sales Person", seller),
        )

    def test_overlapping_assignments_fail_explicitly(self):
        position = self._position()
        seller = self._seller()
        self._assign(position, seller, "2026-01-01", "2026-06-30")
        corrupt = frappe.get_doc(
            {
                "doctype": "Sales Position Assignment",
                "position": position,
                "participant_type": "Sales Person",
                "participant": seller,
                "valid_from": "2026-06-01",
                "valid_to": "2026-12-31",
            }
        )
        corrupt.flags.ignore_validate = True
        corrupt.insert()

        with self.assertRaises(frappe.ValidationError):
            organization.get_active_assignment(position, "2026-06-15")


class TestUnitStructure(_OrganizationResolutionTestCase):
    def test_unit_members_at_date(self):
        unit = self._unit()
        first, second = self._position(), self._position()
        self._member(unit, first, "2026-01-01", "2026-06-30")
        self._member(unit, second, "2026-07-01")

        self.assertEqual(
            [m.position for m in organization.get_unit_members(unit, "2026-03-01")],
            [first],
        )
        self.assertEqual(
            [m.position for m in organization.get_unit_members(unit, "2026-08-01")],
            [second],
        )

    def test_unit_leader_at_date(self):
        unit = self._unit()
        leader, member = self._position(), self._position()
        self._member(unit, leader, "2026-01-01", "2026-06-30", is_leader=1)
        self._member(unit, member, "2026-01-01")

        self.assertEqual(
            organization.get_unit_leader(unit, "2026-03-01"), leader
        )
        self.assertIsNone(organization.get_unit_leader(unit, "2026-08-01"))


class TestPositionRelationships(_OrganizationResolutionTestCase):
    def test_parent_and_child_positions_by_type_and_date(self):
        parent, child = self._position(), self._position()
        self._relate(parent, child, "Quota Roll-up", "2026-01-01")

        self.assertEqual(
            organization.get_parent_positions(child, "2026-06-01", "Quota Roll-up"),
            [parent],
        )
        self.assertEqual(
            organization.get_child_positions(parent, "2026-06-01", "Quota Roll-up"),
            [child],
        )
        self.assertEqual(
            organization.get_parent_positions(child, "2026-06-01", "Reporting"), []
        )
        self.assertEqual(
            organization.get_parent_positions(child, "2025-12-31", "Quota Roll-up"),
            [],
        )


class TestPositionLookups(_OrganizationResolutionTestCase):
    def test_positions_held_by_participant(self):
        seller = self._seller("Org Lookup Seller")
        first, second = self._position(), self._position()
        self._assign(first, seller, "2026-01-01", "2026-06-30")
        self._assign(second, seller, "2026-01-01")

        self.assertEqual(
            sorted(organization.get_active_positions(seller, "2026-03-01")),
            sorted([first, second]),
        )
        self.assertEqual(
            organization.get_active_positions(seller, "2026-08-01"), [second]
        )

    def test_position_units_at_date(self):
        position = self._position()
        first, second = self._unit(), self._unit()
        self._member(first, position, "2026-01-01", "2026-06-30")
        self._member(second, position, "2026-07-01")

        self.assertEqual(
            organization.get_position_units(position, "2026-03-01"), [first]
        )
        self.assertEqual(
            organization.get_position_units(position, "2026-08-01"), [second]
        )


class TestTerritoryScope(_OrganizationResolutionTestCase):
    def test_alignments_effective_by_date(self):
        position = self._position()
        first = self._territory("Org Region One")
        second = self._territory("Org Region Two")
        self._align(("position", position), first, "2026-01-01", "2026-06-30")
        self._align(("position", position), second, "2026-07-01")

        self.assertEqual(
            [a.territory for a in organization.get_alignments("2026-03-01", position=position)],
            [first],
        )
        self.assertEqual(
            [a.territory for a in organization.get_alignments("2026-08-01", position=position)],
            [second],
        )

    def test_alignments_require_explicit_owner(self):
        with self.assertRaises(frappe.ValidationError):
            organization.get_alignments("2026-03-01")
        with self.assertRaises(frappe.ValidationError):
            organization.get_alignments(
                "2026-03-01", position="P", organization_unit="U"
            )

    def test_find_aligned_owners_matches_scope_by_specificity(self):
        territory = self._territory("Org Scope Region")
        generic = self._position()
        specific = self._position()
        self._align(("position", generic), territory, "2026-01-01")
        self._align(
            ("position", specific),
            territory,
            "2026-01-01",
            item_group="All Item Groups",
        )

        owners = organization.find_aligned_owners(
            territory, "2026-03-01", item_group="All Item Groups"
        )
        self.assertEqual([o.owner for o in owners], [specific, generic])

        narrow = organization.find_aligned_owners(
            territory, "2026-03-01", item_group="Products"
        )
        self.assertEqual([o.owner for o in narrow], [generic])

    def test_find_aligned_owners_returns_one_row_per_owner(self):
        territory = self._territory("Org Dedupe Region")
        position = self._position()
        self._align(("position", position), territory, "2026-01-01")
        self._align(
            ("position", position),
            territory,
            "2026-01-01",
            item_group="All Item Groups",
        )

        owners = organization.find_aligned_owners(
            territory, "2026-03-01", item_group="All Item Groups"
        )
        self.assertEqual(len(owners), 1)
        self.assertEqual(owners[0].owner, position)
        self.assertEqual(owners[0].specificity, 1)

    def test_find_aligned_owners_filters_by_company(self):
        territory = self._territory("Org Multi Company Region")
        here = self._position()
        there = self._position(company=self._other_company())
        self._align(("position", here), territory, "2026-01-01")
        self._align(("position", there), territory, "2026-01-01")

        owners = organization.find_aligned_owners(
            territory, "2026-03-01", company=self.company
        )
        self.assertEqual([o.owner for o in owners], [here])


class TestEffectiveDateBoundaries(_OrganizationResolutionTestCase):
    """Windows are inclusive on both ends, and an empty Valid To is open-ended.

    Organization fields are Date (no time), so no timezone conversion is
    involved in these comparisons.
    """

    def test_is_effective_is_inclusive_on_both_ends(self):
        row = frappe._dict(valid_from="2026-01-01", valid_to="2026-01-31")
        self.assertTrue(organization.is_effective(row, "2026-01-01"))
        self.assertTrue(organization.is_effective(row, "2026-01-31"))
        self.assertFalse(organization.is_effective(row, "2025-12-31"))
        self.assertFalse(organization.is_effective(row, "2026-02-01"))

    def test_open_ended_window_has_no_end(self):
        row = frappe._dict(valid_from="2026-01-01", valid_to=None)
        self.assertTrue(organization.is_effective(row, "2030-12-31"))
        self.assertFalse(organization.is_effective(row, "2025-12-31"))

    def test_active_assignment_resolves_on_boundary_dates(self):
        position = self._position()
        assignment = self._assign(position, self._seller(), "2026-01-01", "2026-01-31")
        self.assertEqual(
            organization.get_active_assignment(position, "2026-01-01").get("name"),
            assignment.name,
        )
        self.assertEqual(
            organization.get_active_assignment(position, "2026-01-31").get("name"),
            assignment.name,
        )
        self.assertIsNone(organization.get_active_assignment(position, "2025-12-31"))
        self.assertIsNone(organization.get_active_assignment(position, "2026-02-01"))

    def test_back_to_back_assignments_resolve_per_day(self):
        position = self._position()
        first = self._assign(
            position, self._seller("Org Boundary Seller One"), "2026-01-01", "2026-01-31"
        )
        second = self._assign(
            position, self._seller("Org Boundary Seller Two"), "2026-02-01"
        )
        self.assertEqual(
            organization.get_active_assignment(position, "2026-01-31").get("name"),
            first.name,
        )
        self.assertEqual(
            organization.get_active_assignment(position, "2026-02-01").get("name"),
            second.name,
        )

    def test_membership_boundary_is_inclusive(self):
        unit = self._unit()
        position = self._position()
        membership = self._member(unit, position, "2026-01-01", "2026-01-31")
        self.assertIn(
            membership.name,
            [row.get("name") for row in organization.get_unit_members(unit, "2026-01-31")],
        )
        self.assertEqual(organization.get_unit_members(unit, "2026-02-01"), [])

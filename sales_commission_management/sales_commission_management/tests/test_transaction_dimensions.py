"""Stage 3: effective-dated transaction dimensions frozen per item line."""

import unittest

import frappe

from sales_commission_management.sales_commission_management import (
    transaction_dimensions as td,
)


class TestResolveTransactionDimensions(unittest.TestCase):
    def _doc(self, **overrides):
        values = {
            "doctype": "Sales Invoice",
            "name": "SI-1",
            "posting_date": "2026-03-01",
            "territory": "T-CUST",
            "customer_group": "CG-1",
            "sales_team": [frappe._dict(sales_person="SP-1")],
        }
        values.update(overrides)
        return frappe._dict(values)

    def _item(self, **overrides):
        values = {"item_code": "I-1", "item_group": "IG-1"}
        values.update(overrides)
        return frappe._dict(values)

    def _resolve(self, alignments, doc=None, item=None, covers=None):
        def alignment_resolver(owner_type, owner, on_date):
            return alignments.get((owner_type, owner), [])

        return td.resolve_transaction_dimensions(
            doc or self._doc(),
            item or self._item(),
            on_date="2026-03-01",
            assignment_resolver=lambda sp, d: {"SP-1": ["P-1"]}.get(sp, []),
            membership_resolver=lambda p, d: {"P-1": ["U-1"]}.get(p, []),
            alignment_resolver=alignment_resolver,
            territory_covers=covers or (
                lambda ancestor, descendant: ancestor == descendant
            ),
            item_group_resolver=lambda it: it.get("item_group"),
            customer_group_resolver=lambda d: d.get("customer_group"),
            assignment_row_resolver=lambda p, d: frappe._dict(
                name="SPA-" + p,
                participant_type="Sales Person",
                participant="SP-1",
                valid_from="2026-01-01",
                valid_to=None,
            ),
        )

    def _alignment(self, name, territory, owner_type="position", owner="P-1", **scope):
        row = frappe._dict(
            name=name,
            territory=territory,
            position=owner if owner_type == "position" else None,
            organization_unit=owner if owner_type == "unit" else None,
            item_group=scope.get("item_group"),
            customer_group=scope.get("customer_group"),
            channel=scope.get("channel"),
        )
        return row

    def test_region_from_most_specific_alignment(self):
        generic = self._alignment("STA-1", "T-WEST")
        specific = self._alignment("STA-2", "T-WEST-TOMATO", item_group="IG-1")
        result = self._resolve(
            {("position", "P-1"): [generic, specific]}, covers=lambda a, d: True
        )
        self.assertEqual(result["region"], "T-WEST-TOMATO")
        self.assertEqual(result["region_alignment"], "STA-2")
        self.assertEqual(result["region_source"], "Sales Territory Alignment")
        self.assertEqual(result["region_ambiguous"], 0)

    def test_region_falls_back_to_customer_territory(self):
        result = self._resolve({})
        self.assertEqual(result["region"], "T-CUST")
        self.assertEqual(result["region_source"], "Customer Territory")
        self.assertIsNone(result["region_alignment"])
        self.assertEqual(result["region_candidates"], [])

    def test_ancestor_alignment_covers_child_territory(self):
        alignment = self._alignment("STA-1", "T-ROOT")
        result = self._resolve(
            {("position", "P-1"): [alignment]},
            doc=self._doc(territory="T-CUST-CHILD"),
            covers=lambda ancestor, descendant: (
                ancestor == "T-ROOT" and descendant == "T-CUST-CHILD"
            ),
        )
        self.assertEqual(result["region"], "T-ROOT")

    def test_alignment_rejected_when_item_group_differs(self):
        alignment = self._alignment("STA-1", "T-WEST", item_group="IG-OTHER")
        result = self._resolve(
            {("position", "P-1"): [alignment]}, covers=lambda a, d: True
        )
        self.assertEqual(result["region"], "T-CUST")

    def test_alignment_rejected_when_channel_set_but_line_has_none(self):
        alignment = self._alignment("STA-1", "T-WEST", channel="Retail")
        result = self._resolve(
            {("position", "P-1"): [alignment]}, covers=lambda a, d: True
        )
        self.assertEqual(result["region"], "T-CUST")

    def test_tie_at_top_fails_closed(self):
        first = self._alignment("STA-1", "T-WEST")
        second = self._alignment("STA-2", "T-EAST")
        with self.assertRaises(frappe.ValidationError):
            self._resolve(
                {("position", "P-1"): [first, second]}, covers=lambda a, d: True
            )

    def test_tie_within_same_region_is_not_ambiguous(self):
        first = self._alignment("STA-1", "T-WEST")
        second = self._alignment("STA-2", "T-WEST")
        result = self._resolve(
            {("position", "P-1"): [first, second]}, covers=lambda a, d: True
        )
        self.assertEqual(result["region"], "T-WEST")
        self.assertEqual(result["region_ambiguous"], 0)

    def test_seller_positions_expand_to_units(self):
        alignment = self._alignment("STA-1", "T-WEST", owner_type="unit", owner="U-1")
        result = self._resolve(
            {("unit", "U-1"): [alignment]}, covers=lambda a, d: True
        )
        self.assertEqual(result["seller_positions"], ["P-1"])
        self.assertEqual(result["region"], "T-WEST")

    def test_no_sellers_falls_back(self):
        result = self._resolve({}, doc=self._doc(sales_team=[]))
        self.assertEqual(result["seller_positions"], [])
        self.assertEqual(result["region"], "T-CUST")

    def test_positions_from_another_company_ignored(self):
        # A seller can hold seats in two companies; only the invoice's count.
        alignment = self._alignment("STA-1", "T-WEST")
        result = td.resolve_transaction_dimensions(
            self._doc(company="C1"),
            self._item(),
            on_date="2026-03-01",
            assignment_resolver=lambda sp, d: ["P-A", "P-B"],
            membership_resolver=lambda p, d: [],
            alignment_resolver=lambda owner_type, owner, d: (
                [alignment] if owner == "P-B" else []
            ),
            territory_covers=lambda a, d: True,
            item_group_resolver=lambda it: it.get("item_group"),
            customer_group_resolver=lambda d: d.get("customer_group"),
            position_company_resolver=lambda p: {"P-A": "C1", "P-B": "C2"}.get(p),
            assignment_row_resolver=lambda p, d: frappe._dict(
                name="SPA-" + p,
                participant_type="Sales Person",
                participant="SP-1",
                valid_from="2026-01-01",
            ),
        )
        self.assertEqual(result["seller_positions"], ["P-A"])
        self.assertEqual(result["region"], "T-CUST")

    def test_units_from_another_company_ignored(self):
        alignment = self._alignment("STA-1", "T-WEST", owner_type="unit", owner="U-1")
        result = td.resolve_transaction_dimensions(
            self._doc(company="C1"),
            self._item(),
            on_date="2026-03-01",
            assignment_resolver=lambda sp, d: ["P-1"],
            membership_resolver=lambda p, d: ["U-1"],
            alignment_resolver=lambda owner_type, owner, d: (
                [alignment] if owner == "U-1" else []
            ),
            territory_covers=lambda a, d: True,
            item_group_resolver=lambda it: it.get("item_group"),
            customer_group_resolver=lambda d: d.get("customer_group"),
            position_company_resolver=lambda p: "C1",
            unit_company_resolver=lambda u: "C2",
            assignment_row_resolver=lambda p, d: frappe._dict(name="SPA-" + p, participant_type="Sales Person", participant="SP-1", valid_from="2026-01-01", valid_to=None),
        )
        self.assertEqual(result["region"], "T-CUST")

    def test_seller_position_assignment_frozen(self):
        alignment = self._alignment("STA-1", "T-WEST")
        companies = {"P-1": "C1", "P-2": "C2"}
        result = td.resolve_transaction_dimensions(
            self._doc(company="C1"),
            self._item(),
            on_date="2026-03-01",
            assignment_resolver=lambda sp, d: ["P-1", "P-2"],
            membership_resolver=lambda p, d: [],
            alignment_resolver=lambda owner_type, owner, d: [alignment],
            territory_covers=lambda a, d: True,
            item_group_resolver=lambda it: it.get("item_group"),
            customer_group_resolver=lambda d: d.get("customer_group"),
            position_company_resolver=lambda p: companies.get(p),
            unit_company_resolver=lambda u: None,
            assignment_row_resolver=lambda p, d: frappe._dict(
                name="SPA-" + p,
                participant_type="Sales Person",
                participant="SP-1",
                valid_from="2026-01-01",
                valid_to=None,
            ),
        )
        seats = result["seller_position_assignments"]
        # The company boundary applies to seats too.
        self.assertEqual(len(seats), 1)
        self.assertEqual(seats[0]["participant"], "SP-1")
        self.assertEqual(seats[0]["position"], "P-1")
        self.assertEqual(seats[0]["position_assignment"], "SPA-P-1")
        self.assertEqual(seats[0]["company"], "C1")
        self.assertEqual(
            result["organization_policy_version"], td.ORGANIZATION_RESOLVER_VERSION
        )

    def test_output_is_deterministic(self):
        alignment = self._alignment("STA-1", "T-WEST")
        first = self._resolve({("position", "P-1"): [alignment]})
        second = self._resolve({("position", "P-1"): [alignment]})
        self.assertEqual(first, second)

    def test_assignment_of_another_participant_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            td.resolve_transaction_dimensions(
                self._doc(company="C1"),
                self._item(),
                on_date="2026-03-01",
                assignment_resolver=lambda sp, d: ["P-1"],
                membership_resolver=lambda p, d: [],
                alignment_resolver=lambda o, n, d: [],
                territory_covers=lambda a, d: True,
                item_group_resolver=lambda it: it.get("item_group"),
                customer_group_resolver=lambda d: d.get("customer_group"),
                position_company_resolver=lambda p: "C1",
                unit_company_resolver=lambda u: None,
                assignment_row_resolver=lambda p, d: frappe._dict(
                    name="SPA-1",
                    participant_type="Sales Person",
                    participant="SP-OTHER",
                    valid_from="2026-01-01",
                ),
            )

    def test_assignment_of_another_participant_type_rejected(self):
        # The participant is a dynamic link: the same name as a Sales Partner
        # is a different identity.
        with self.assertRaises(frappe.ValidationError):
            td.resolve_transaction_dimensions(
                self._doc(company="C1"),
                self._item(),
                on_date="2026-03-01",
                assignment_resolver=lambda sp, d: ["P-1"],
                membership_resolver=lambda p, d: [],
                alignment_resolver=lambda o, n, d: [],
                territory_covers=lambda a, d: True,
                item_group_resolver=lambda it: it.get("item_group"),
                customer_group_resolver=lambda d: d.get("customer_group"),
                position_company_resolver=lambda p: "C1",
                unit_company_resolver=lambda u: None,
                assignment_row_resolver=lambda p, d: frappe._dict(
                    name="SPA-1",
                    participant_type="Sales Partner",
                    participant="SP-1",
                    valid_from="2026-01-01",
                ),
            )

    def test_missing_assignment_row_rejected(self):
        with self.assertRaises(frappe.ValidationError):
            td.resolve_transaction_dimensions(
                self._doc(company="C1"),
                self._item(),
                on_date="2026-03-01",
                assignment_resolver=lambda sp, d: ["P-1"],
                membership_resolver=lambda p, d: [],
                alignment_resolver=lambda o, n, d: [],
                territory_covers=lambda a, d: True,
                item_group_resolver=lambda it: it.get("item_group"),
                customer_group_resolver=lambda d: d.get("customer_group"),
                position_company_resolver=lambda p: "C1",
                unit_company_resolver=lambda u: None,
                assignment_row_resolver=lambda p, d: None,
            )


class TestValidateDimensionsBlock(unittest.TestCase):
    def _valid(self, **overrides):
        block = {
            "customer_territory": "T-CUST",
            "item_group": "IG-1",
            "customer_group": "CG-1",
            "channel": None,
            "seller_positions": ["P-1"],
            "region": "T-WEST",
            "region_source": "Sales Territory Alignment",
            "region_alignment": "STA-1",
            "region_candidates": ["T-WEST", "T-EAST"],
            "region_ambiguous": 1,
        }
        block.update(overrides)
        return block

    def test_valid_block_passes(self):
        self.assertTrue(td.validate_dimensions_block(self._valid()))

    def test_fallback_block_passes(self):
        block = self._valid(
            region="T-CUST",
            region_source="Customer Territory",
            region_alignment=None,
            region_candidates=[],
            region_ambiguous=0,
        )
        self.assertTrue(td.validate_dimensions_block(block))

    def test_missing_key_fails(self):
        block = self._valid()
        del block["region_source"]
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(block)

    def test_invalid_source_fails(self):
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(self._valid(region_source="Guessed"))

    def test_source_contradicting_candidates_fails(self):
        # Alignment source with no candidates (and vice versa) is corrupt.
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(
                self._valid(region_source="Customer Territory")
            )
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(
                self._valid(
                    region_source="Sales Territory Alignment",
                    region_candidates=[],
                )
            )

    def test_region_not_top_candidate_fails(self):
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(self._valid(region="T-EAST"))

    def test_candidates_must_be_a_list(self):
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(self._valid(region_candidates="T-WEST"))

    def test_v8_requires_the_position_mapping(self):
        block = self._valid()
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(block, schema_version=8)
        block["seller_position_assignments"] = []
        block["organization_policy_version"] = "1"
        self.assertTrue(td.validate_dimensions_block(block, schema_version=8))

    def test_v8_rejects_incomplete_seat_rows(self):
        block = self._valid(
            seller_position_assignments=[{"participant": "SP-1"}],
            organization_policy_version="1",
        )
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(block, schema_version=8)

    def test_v8_seat_requires_complete_evidence(self):
        seat = {
            "participant_type": "Sales Person",
            "participant": "SP-1",
            "position": "P-1",
            "valid_from": "2026-01-01",
            "valid_to": None,
            "company": "C1",
        }
        block = self._valid(
            seller_position_assignments=[seat], organization_policy_version="1"
        )
        with self.assertRaises(frappe.ValidationError):
            td.validate_dimensions_block(block, schema_version=8)
        seat["position_assignment"] = "SPA-1"
        self.assertTrue(td.validate_dimensions_block(block, schema_version=8))

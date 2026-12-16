import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sales_commission_management.sales_commission_management.effective_dating import (
    effective_filters,
    find_overlapping,
    normalize_window,
)


class SalesPositionRelationship(Document):
    def validate(self):
        if self.parent_position == self.child_position:
            frappe.throw(_("A Sales Position cannot relate to itself."))
        normalize_window(
            self.valid_from, self.valid_to, "Sales Position Relationship", self.name
        )
        self._validate_no_duplicate()
        self._validate_no_cycle()

    def _validate_no_duplicate(self):
        if not (self.parent_position and self.child_position):
            return
        conflict = find_overlapping(
            "Sales Position Relationship",
            {
                "parent_position": self.parent_position,
                "child_position": self.child_position,
                "relationship_type": self.relationship_type,
            },
            self.valid_from,
            self.valid_to,
            exclude_name=self.name,
        )
        if conflict:
            frappe.throw(
                _(
                    "Relationship {0} ({1} to {2}) overlaps existing {3} edge {4} "
                    "from {5} to {6}."
                ).format(
                    self.name or _("new"),
                    self.valid_from,
                    self.valid_to or _("open-ended"),
                    self.relationship_type,
                    conflict[0],
                    self.child_position,
                    self.parent_position,
                )
            )

    def _validate_no_cycle(self):
        """A roll-up graph must stay acyclic within one relationship type.

        The graph is evaluated on Valid From, and an overlapping reciprocal
        edge is rejected outright, so a reversed edge can never slip in
        behind a later start date.
        """
        if not (self.parent_position and self.child_position and self.valid_from):
            return
        reciprocal = find_overlapping(
            "Sales Position Relationship",
            {
                "parent_position": self.child_position,
                "child_position": self.parent_position,
                "relationship_type": self.relationship_type,
            },
            self.valid_from,
            self.valid_to,
            exclude_name=self.name,
        )
        if reciprocal:
            frappe.throw(
                _(
                    "Relationship {0} from {1} to {2} reverses existing edge {3}: "
                    "a {4} cycle is not allowed."
                ).format(
                    self.name or _("new"),
                    self.child_position,
                    self.parent_position,
                    reciprocal[0],
                    self.relationship_type,
                )
            )
        on_date = getdate(self.valid_from)
        seen = set()
        frontier = [self.parent_position]
        while frontier:
            node = frontier.pop()
            if node == self.child_position:
                frappe.throw(
                    _(
                        "Relationship {0} from {1} to {2} closes a {3} cycle "
                        "through {4}."
                    ).format(
                        self.name or _("new"),
                        self.child_position,
                        self.parent_position,
                        self.relationship_type,
                        node,
                    )
                )
            if node in seen:
                continue
            seen.add(node)
            frontier.extend(self._parents_of(node, on_date))

    def _parents_of(self, position, on_date):
        filters, or_filters = effective_filters(
            on_date,
            {
                "child_position": position,
                "relationship_type": self.relationship_type,
            },
        )
        if self.name:
            filters["name"] = ["!=", self.name]
        return frappe.get_all(
            "Sales Position Relationship",
            filters=filters,
            or_filters=or_filters,
            pluck="parent_position",
        )

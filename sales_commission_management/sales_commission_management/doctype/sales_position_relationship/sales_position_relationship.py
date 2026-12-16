import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate

from sales_commission_management.sales_commission_management.effective_dating import (
    OPEN_END_DATE,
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
        self._validate_company()
        self._validate_no_cycle()

    def _validate_company(self):
        if not (self.parent_position and self.child_position):
            return
        parent_company = frappe.db.get_value(
            "Sales Position", self.parent_position, "company"
        )
        child_company = frappe.db.get_value(
            "Sales Position", self.child_position, "company"
        )
        if parent_company and child_company and parent_company != child_company:
            frappe.throw(
                _(
                    "Relationship {0}: position {1} belongs to {2} but position {3} "
                    "belongs to {4}. Organization links never cross companies."
                ).format(
                    self.name or _("new"),
                    self.parent_position,
                    parent_company,
                    self.child_position,
                    child_company,
                )
            )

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

        Every edge of the type is loaded once and the search carries the
        running window intersection, so a cycle formed only mid-window (one
        edge starting later than another) is still rejected.
        """
        if not (self.parent_position and self.child_position and self.valid_from):
            return
        window_lo = getdate(self.valid_from)
        window_hi = (
            getdate(self.valid_to) if self.valid_to else getdate(OPEN_END_DATE)
        )
        edges = frappe.get_all(
            "Sales Position Relationship",
            filters={
                "relationship_type": self.relationship_type,
                "name": ["!=", self.name or ""],
            },
            fields=["parent_position", "child_position", "valid_from", "valid_to"],
        )
        parents = {}
        for edge in edges:
            parents.setdefault(edge.get("child_position"), []).append(edge)
        seen = set()
        frontier = [(self.parent_position, window_lo, window_hi)]
        while frontier:
            node, lo, hi = frontier.pop()
            if node == self.child_position:
                frappe.throw(
                    _(
                        "Relationship {0} from {1} to {2} closes a {3} cycle "
                        "effective {4} to {5}. A roll-up graph must stay acyclic."
                    ).format(
                        self.name or _("new"),
                        self.child_position,
                        self.parent_position,
                        self.relationship_type,
                        lo,
                        hi,
                    )
                )
            if (node, lo, hi) in seen:
                continue
            seen.add((node, lo, hi))
            for edge in parents.get(node, []):
                edge_lo = max(lo, getdate(edge.get("valid_from")))
                edge_hi = min(
                    hi,
                    getdate(edge.get("valid_to"))
                    if edge.get("valid_to")
                    else getdate(OPEN_END_DATE),
                )
                if edge_lo <= edge_hi:
                    frontier.append((edge.get("parent_position"), edge_lo, edge_hi))

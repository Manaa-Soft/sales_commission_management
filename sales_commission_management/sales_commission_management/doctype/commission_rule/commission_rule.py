import frappe
from frappe import _
from frappe.model.document import Document

# Mapping between the two Commission Rule basis fields so they can never
# disagree. ``basis`` is the authoritative field used by the calculation
# engine; ``calculation_basis`` is a legacy/parallel selector that must stay
# in sync with it.
_BASIS_TO_CALCULATION_BASIS = {
    "Net Total": "Net Sales",
    "Gross Profit": "Gross Profit",
    "Net Profit": "Net Profit",
    "Fixed Amount": "Fixed",
}
_CALCULATION_BASIS_TO_BASIS = {
    "Net Sales": "Net Total",
    "Gross Profit": "Gross Profit",
    "Net Profit": "Net Profit",
    "Fixed": "Fixed Amount",
}


def synchronise_rule_basis_fields(rule):
    """Synchronise ``basis`` and ``calculation_basis`` on a single Commission
    Rule row. ``basis`` is authoritative for monetary bases.

    Net Profit is explicitly rejected until item-level direct expense and
    overhead allocation is implemented with auditable allocation snapshots.
    """
    basis = getattr(rule, "basis", None)
    calc = getattr(rule, "calculation_basis", None)

    if basis == "Net Profit" or calc == "Net Profit":
        frappe.throw(
            _(
                "Net Profit commission basis is not supported until item-level direct "
                "expense and overhead allocation is implemented. Use Gross Profit or Net Total."
            )
        )

    if basis in _BASIS_TO_CALCULATION_BASIS:
        # basis authoritative: mirror to calculation_basis, unless the row
        # deliberately keeps the legacy Quantity selector.
        if calc != "Quantity":
            try:
                setattr(rule, "calculation_basis", _BASIS_TO_CALCULATION_BASIS[basis])
            except Exception:
                pass
        return

    if calc in _CALCULATION_BASIS_TO_BASIS:
        try:
            setattr(rule, "basis", _CALCULATION_BASIS_TO_BASIS[calc])
        except Exception:
            pass
        return

    if calc == "Quantity":
        # Legacy quantity-only configuration: keep calculation_basis as
        # Quantity and default basis to Net Total for the monetary commission
        # amount. Explicit compatibility policy (Phase A.1.1).
        if not basis:
            try:
                setattr(rule, "basis", "Net Total")
            except Exception:
                pass
        return

    # Defaults for fully unspecified rows.
    if not basis:
        try:
            setattr(rule, "basis", "Net Total")
        except Exception:
            pass
    if not calc:
        try:
            setattr(rule, "calculation_basis", "Net Sales")
        except Exception:
            pass


def synchronise_plan_rule_basis_fields(plan):
    """Synchronise basis fields for every rule in a Commission Plan."""
    for rule in getattr(plan, "rules", None) or []:
        synchronise_rule_basis_fields(rule)


class CommissionRule(Document):
    def validate(self):
        # Kept for direct child validation; the authoritative sync runs in
        # CommissionPlan.validate() because Frappe does not invoke child
        # controllers' validate() during the normal parent save lifecycle.
        synchronise_rule_basis_fields(self)

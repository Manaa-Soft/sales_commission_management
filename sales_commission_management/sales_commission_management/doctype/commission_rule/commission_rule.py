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


class CommissionRule(Document):
    def validate(self):
        self._synchronise_basis_fields()

    def _synchronise_basis_fields(self):
        basis = getattr(self, "basis", None)
        calc = getattr(self, "calculation_basis", None)

        if basis and calc:
            expected_calc = _BASIS_TO_CALCULATION_BASIS.get(basis)
            # Quantity is a calculation_basis-only concept; do not force it.
            if expected_calc is not None and calc != expected_calc and calc != "Quantity":
                # Prefer the authoritative ``basis`` field and mirror it.
                self.calculation_basis = expected_calc
                return
            # If calculation_basis implies a different basis, mirror it back.
            expected_basis = _CALCULATION_BASIS_TO_BASIS.get(calc)
            if expected_basis is not None and expected_basis != basis and calc != "Quantity":
                self.basis = expected_basis
                return
        if basis and not calc:
            mapped = _BASIS_TO_CALCULATION_BASIS.get(basis)
            if mapped is not None:
                self.calculation_basis = mapped
        elif calc and not basis:
            mapped = _CALCULATION_BASIS_TO_BASIS.get(calc)
            if mapped is not None:
                self.basis = mapped
        # Defaults.
        if not getattr(self, "basis", None):
            self.basis = "Net Total"
        if not getattr(self, "calculation_basis", None):
            self.calculation_basis = "Net Sales"

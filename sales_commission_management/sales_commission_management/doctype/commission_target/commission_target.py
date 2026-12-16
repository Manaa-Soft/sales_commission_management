import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


QUALIFICATION_BASIS_KPI = "Target Scope (KPI)"
QUALIFICATION_BASIS_MATCHED = "Matched Commission Component"
_ALLOWED_QUALIFICATION_BASES = (QUALIFICATION_BASIS_KPI, QUALIFICATION_BASIS_MATCHED)


class CommissionTarget(Document):
    def validate(self):
        self._validate_qualification_basis()
        self._validate_beneficiary()
        self._validate_metric_unit()
        self._validate_item_scope()
        self._validate_uniqueness()
        self._validate_immutable_after_progress_events()

    def _validate_qualification_basis(self):
        # Empty means the pre-upgrade default, not an error.
        if not self.target_qualification_basis:
            self.target_qualification_basis = QUALIFICATION_BASIS_KPI
            return
        if self.target_qualification_basis not in _ALLOWED_QUALIFICATION_BASES:
            frappe.throw(
                _("Invalid Target Qualification Basis: {0}.").format(
                    self.target_qualification_basis
                )
            )

    def _validate_beneficiary(self):
        bt = self.beneficiary_type
        if bt == "Sales Person":
            if not self.sales_person:
                frappe.throw(_("Sales Person is required for Sales Person target."))
            if self.sales_partner:
                frappe.throw(_("Sales Partner must be empty for Sales Person target."))
        elif bt == "Sales Partner":
            if not self.sales_partner:
                frappe.throw(_("Sales Partner is required for Sales Partner target."))
            if self.sales_person:
                frappe.throw(_("Sales Person must be empty for Sales Partner target."))
        else:
            frappe.throw(_("Invalid beneficiary type."))

    def _validate_metric_unit(self):
        metric = self.target_metric
        if metric in ("Net Sales", "Gross Profit", "Net Profit", "Collected Net Sales"):
            if not self.target_currency:
                frappe.throw(_("Target currency is required for monetary targets."))
        elif metric == "Quantity" and not self.target_uom:
            frappe.throw(_("Target UOM is required for quantity targets."))

    def _validate_item_scope(self):
        """Require unambiguous scope: All Items, one Item Group, or one Item Code."""
        has_group = bool(self.item_group)
        has_code = bool(self.item_code)
        if has_group and has_code:
            frappe.throw(
                _("Target item scope is ambiguous. Set either Item Group or Item Code, or leave both blank for All Items.")
            )

    def _validate_uniqueness(self):
        identity = self._target_identity_filters()
        candidates = self._get_overlapping_candidates(identity)
        for candidate in candidates:
            # Same identity => duplicate/conflicting config (identical scopes overlap by definition).
            # Different scopes are allowed for independent KPI crediting.
            if not self._is_same_target_identity(candidate):
                continue
            if self._has_conflicting_configuration(candidate):
                frappe.throw(
                    _(
                        "Conflicting configuration attributes for the same target identity already exist in {0} (row {1})."
                    ).format(candidate.get("parent") or _("another target"), candidate.get("name"))
                )
            frappe.throw(
                _(
                    "A target with the same identity already exists in {0} (row {1})."
                ).format(candidate.get("parent") or _("another target"), candidate.get("name"))
            )

    def _validate_immutable_after_progress_events(self):
        """Block credit-affecting target changes after progress events exist (Stage 2.5)."""
        if not self.name or self.is_new():
            return
        credit_fields = [
            "beneficiary_type", "sales_person", "sales_partner", "target_metric", "period_type", "fiscal_year",
            "item_group", "item_code", "target_value", "target_currency", "target_uom",
            "target_credit_method", "monthly_distribution", "target_qualification_basis",
        ]
        old_doc = self.get_doc_before_save()
        if not old_doc:
            try:
                old_doc = frappe.db.get_value("Commission Target", self.name, credit_fields, as_dict=True)
            except Exception:
                old_doc = None
        if not old_doc:
            # Fail closed for persisted rows: cannot prove no credit-affecting change.
            try:
                has_events = frappe.db.exists("Commission Target Progress Event", {
                    "commission_target_row_id": self.name,
                    "commission_plan": self.parent,
                })
            except Exception:
                frappe.throw(_("Cannot verify target progress event history; credit-affecting target changes are blocked."))
            if has_events:
                frappe.throw(_("Cannot verify previous target configuration for {0}; credit-affecting changes are blocked because progress events exist.").format(self.name))
            return

        changed = []
        for f in credit_fields:
            old_v = old_doc.get(f)
            new_v = self.get(f)
            if f == "target_value":
                if abs(flt(old_v) - flt(new_v)) > 1e-9:
                    changed.append(f)
            elif f == "target_qualification_basis":
                # Empty and the KPI default are the same policy: normalize both
                # sides so a pre-upgrade blank row does not block unrelated saves.
                if (old_v or QUALIFICATION_BASIS_KPI).strip() != (
                    new_v or QUALIFICATION_BASIS_KPI
                ).strip():
                    changed.append(f)
            elif (old_v or "") != (new_v or ""):
                changed.append(f)
        if not changed:
            return
        # Fail closed: if we cannot determine, block credit-affecting changes.
        try:
            has_events = frappe.db.exists("Commission Target Progress Event", {
                "commission_target_row_id": self.name,
                "commission_plan": self.parent,
            })
        except Exception:
            frappe.throw(_("Cannot verify target progress event history; credit-affecting target changes are blocked."))
        if has_events:
            frappe.throw(
                _("Cannot change credit-affecting target fields ({0}) after Commission Target Progress Events exist. Create a new target row.")
                .format(", ".join(changed))
            )

    def _target_identity_filters(self):
        filters = {
            "beneficiary_type": self.beneficiary_type,
            "target_metric": self.target_metric,
            "period_type": self.period_type,
            "fiscal_year": self.fiscal_year or "",
            "docstatus": ["!=", 2],
        }
        if self.beneficiary_type == "Sales Person":
            filters["sales_person"] = self.sales_person or ""
        else:
            filters["sales_partner"] = self.sales_partner or ""
        return filters

    def _get_overlapping_candidates(self, identity_filters):
        """Return candidate rows in the same identity bucket.

        When validating inside a parent Commission Plan save, the in-memory
        target list is the authoritative final state (DB rows may be stale,
        removed, or edited). In that case skip DB rows entirely.
        """
        fields = [
            "name",
            "parent",
            "parenttype",
            "item_group",
            "item_code",
            "target_value",
            "target_currency",
            "target_uom",
            "target_credit_method",
            "monthly_distribution",
            "fiscal_year",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "target_metric",
            "period_type",
        ]
        candidates = []
        seen = set()

        parent_targets = self._get_plan_targets()
        for sibling in self._iter_in_memory_siblings(parent_targets):
            key = sibling.get("name") or id(sibling)
            if key in seen:
                continue
            if self._is_same_row(sibling):
                continue
            if not self._same_identity_bucket(sibling):
                continue
            seen.add(key)
            candidates.append(sibling)

        # Parent-save context: in-memory list is complete; DB rows are stale/removed/updated.
        if parent_targets is not None:
            return candidates

        db_filters = dict(identity_filters)
        # Filter fiscal year in Python to normalize NULL/empty across DB backends.
        db_filters.pop("fiscal_year", None)
        if self.parent:
            db_filters["parent"] = self.parent
            db_filters["parenttype"] = self.parenttype or "Commission Plan"
        if self.name:
            db_filters["name"] = ["!=", self.name]

        rows = frappe.get_all("Commission Target", filters=db_filters, fields=fields)
        rows = [r for r in rows if (r.get("fiscal_year") or "") == (self.fiscal_year or "")]

        for row in rows:
            row_name = row.get("name")
            key = row_name or frappe.as_json(row)
            if key in seen:
                continue
            # Skip self when name is not yet stable.
            if self.name and row_name == self.name:
                continue
            seen.add(key)
            candidates.append(row)

        return candidates

    def _get_plan_targets(self):
        parent_targets = getattr(self, "_plan_targets", None)
        if parent_targets is None:
            parent_doc = getattr(self, "parent_doc", None)
            if parent_doc is not None:
                parent_targets = parent_doc.get("targets") or []
        return parent_targets

    def _iter_in_memory_siblings(self, parent_targets=None):
        if parent_targets is None:
            parent_targets = self._get_plan_targets()
        if not parent_targets:
            return []

        siblings = []
        for row in parent_targets:
            if row is self:
                continue
            if hasattr(row, "as_dict"):
                data = row.as_dict()
            elif isinstance(row, dict):
                data = dict(row)
            else:
                data = {
                    "name": getattr(row, "name", None),
                    "parent": getattr(row, "parent", None),
                    "item_group": getattr(row, "item_group", None),
                    "item_code": getattr(row, "item_code", None),
                    "target_value": getattr(row, "target_value", None),
                    "target_currency": getattr(row, "target_currency", None),
                    "target_uom": getattr(row, "target_uom", None),
                    "target_credit_method": getattr(row, "target_credit_method", None),
                    "monthly_distribution": getattr(row, "monthly_distribution", None),
                    "fiscal_year": getattr(row, "fiscal_year", None),
                    "beneficiary_type": getattr(row, "beneficiary_type", None),
                    "sales_person": getattr(row, "sales_person", None),
                    "sales_partner": getattr(row, "sales_partner", None),
                    "target_metric": getattr(row, "target_metric", None),
                    "period_type": getattr(row, "period_type", None),
                }
            siblings.append(data)
        return siblings

    def _is_same_row(self, candidate):
        if self.name and candidate.get("name") and self.name == candidate.get("name"):
            return True
        # For unsaved in-memory rows, compare object identity via common attrs reference when possible.
        return False

    def _same_identity_bucket(self, candidate):
        self_parent = self.parent or ""
        candidate_parent = (candidate.get("parent") or "") if isinstance(candidate, dict) else (getattr(candidate, "parent", None) or "")
        if self_parent and candidate_parent and self_parent != candidate_parent:
            return False

        self_parenttype = self.parenttype or "Commission Plan"
        candidate_parenttype = (
            (candidate.get("parenttype") or "Commission Plan")
            if isinstance(candidate, dict)
            else (getattr(candidate, "parenttype", None) or "Commission Plan")
        )
        if self_parent and candidate_parent and self_parenttype != candidate_parenttype:
            return False

        if (candidate.get("beneficiary_type") or "") != (self.beneficiary_type or ""):
            return False
        if (candidate.get("target_metric") or "") != (self.target_metric or ""):
            return False
        if (candidate.get("period_type") or "") != (self.period_type or ""):
            return False
        if (candidate.get("fiscal_year") or "") != (self.fiscal_year or ""):
            return False
        if self.beneficiary_type == "Sales Person":
            return (candidate.get("sales_person") or "") == (self.sales_person or "")
        return (candidate.get("sales_partner") or "") == (self.sales_partner or "")

    def _normalized_scope(self, row=None):
        row = row or self
        item_code = (row.get("item_code") if isinstance(row, dict) else getattr(row, "item_code", None)) or ""
        item_group = (row.get("item_group") if isinstance(row, dict) else getattr(row, "item_group", None)) or ""
        if item_code:
            return ("item", item_code)
        if item_group:
            return ("group", item_group)
        return ("all",)

    def _scopes_overlap(self, candidate):
        self_scope = self._normalized_scope(self)
        other_scope = self._normalized_scope(candidate)

        if self_scope[0] == "all" or other_scope[0] == "all":
            return True

        if self_scope[0] == "item" and other_scope[0] == "item":
            return self_scope[1] == other_scope[1]

        if self_scope[0] == "group" and other_scope[0] == "group":
            return self._item_groups_overlap(self_scope[1], other_scope[1])

        # item vs group
        if self_scope[0] == "item":
            return self._item_in_group_scope(self_scope[1], other_scope[1])
        return self._item_in_group_scope(other_scope[1], self_scope[1])

    def _item_groups_overlap(self, group_a, group_b):
        if not group_a or not group_b:
            return group_a == group_b
        if group_a == group_b:
            return True
        bounds_a = self._get_item_group_bounds(group_a)
        bounds_b = self._get_item_group_bounds(group_b)
        if not bounds_a or not bounds_b:
            # Fallback: only exact match known.
            return group_a == group_b
        # Overlap if one is ancestor/descendant of other.
        a_ancestor_of_b = bounds_a["lft"] <= bounds_b["lft"] and bounds_a["rgt"] >= bounds_b["rgt"]
        b_ancestor_of_a = bounds_b["lft"] <= bounds_a["lft"] and bounds_b["rgt"] >= bounds_a["rgt"]
        return a_ancestor_of_b or b_ancestor_of_a

    def _item_in_group_scope(self, item_code, item_group):
        if not item_code or not item_group:
            return False
        item_group_of_item = frappe.db.get_value("Item", item_code, "item_group")
        if not item_group_of_item:
            return False
        if item_group == item_group_of_item:
            return True
        group_bounds = self._get_item_group_bounds(item_group)
        item_group_bounds = self._get_item_group_bounds(item_group_of_item)
        if not group_bounds or not item_group_bounds:
            return item_group == item_group_of_item
        # Overlaps if the scope group is the same as or an ancestor of the item's group.
        return group_bounds["lft"] <= item_group_bounds["lft"] and group_bounds["rgt"] >= item_group_bounds["rgt"]

    def _get_item_group_bounds(self, item_group):
        cache = frappe.flags.setdefault("_scm_item_group_bounds", {})
        if item_group in cache:
            return cache[item_group]
        try:
            row = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"], as_dict=True)
        except Exception:
            row = None
        cache[item_group] = row
        return row

    def _is_same_target_identity(self, candidate):
        return self._same_identity_bucket(candidate) and self._normalized_scope(self) == self._normalized_scope(candidate)

    def _has_conflicting_configuration(self, candidate):
        config_fields = [
            "target_value",
            "target_currency",
            "target_uom",
            "target_credit_method",
            "monthly_distribution",
        ]
        for fieldname in config_fields:
            left = self.get(fieldname)
            right = candidate.get(fieldname) if isinstance(candidate, dict) else getattr(candidate, fieldname, None)
            if fieldname == "target_value":
                if abs(flt(left) - flt(right)) > 1e-9:
                    return True
                continue
            if (left or "") != (right or ""):
                return True
        return False

import math

import frappe
from frappe import _
from sales_commission_management.sales_commission_management.utils import currency_precision as _cp
from sales_commission_management.sales_commission_management.attribution import (
    resolve_frozen_attribution,
)
from sales_commission_management.sales_commission_management.item_attribution import (
    load_item_attribution_snapshot,
)
from sales_commission_management.sales_commission_management.plan_versioning import (
    PlanVersionValidationError,
    get_plan_version_config,
    get_snapshot_required_from,
    plan_namespace_from_config,
    resolve_snapshot_plan_version,
    validate_plan_version_reference,
)
from frappe.model.document import Document
from frappe.utils import cint, flt, getdate


class CommissionEntry(Document):
    def validate(self):
        if self.is_new():
            self._validate_entry_authority()
        # Submitted entries are immutable except for payment-allocation fields,
        # which are written via frappe.db.set_value (see update_commission_payment_status).
        if self.docstatus == 1 and self.is_new():
            return
        if self.docstatus == 1:
            before = self.get_doc_before_save()
            if not before:
                return
            # Allow only payment-tracking field updates performed by the engine.
            immutable_fields = {
                "earned_commission",
                "commission_basis_amount",
                "collection_events",
                "transaction_basis_amount",
                "company_basis_amount",
                "commission_rate",
                "commission_to_company_rate",
                "fixed_amount_snapshot",
                "commission_currency",
                "transaction_currency",
                "company_currency",
                "conversion_rate_snapshot",
                "exchange_rate",
                "earned_delta",
                "basis_name",
                "item_code",
                "item_group",
                "source_qty",
                "sales_invoice",
                "posting_date",
                "company",
                "sales_person",
                "sales_partner",
                "plan",
                "rule",
                "pool_code",
                "beneficiary_type",
                "event_type",
                "event_key",
                "original_entry",
                "return_invoice",
                "reverses_entry",
                "source_row",
                "original_invoice",
                "source_name",
                "source_doctype",
                "calculation_snapshot",
                "commission_basis",
                "target_net_sales_company_amount",
                "target_cogs_company_amount",
                "target_gross_profit_company_amount",
                "beneficiary_allocation_pct",
            }
            for f in immutable_fields:
                if not self.has_value_changed(f):
                    continue
                old = before.get(f)
                new = self.get(f)
                field = self.meta.get_field(f)
                fieldtype = field.fieldtype if field else None
                if fieldtype in ("Currency", "Float", "Percent"):
                    if flt(old) == flt(new):
                        continue
                elif fieldtype in ("Int", "Check"):
                    if cint(old) == cint(new):
                        continue
                elif old == new:
                    continue
                frappe.throw(
                    _(
                        "Submitted Commission Entry field '{0}' cannot be modified."
                    ).format(f)
                )

    def on_submit(self):
        pass

    def on_cancel(self):
        if frappe.flags.in_test:
            return
        frappe.throw(
            _(
                "Commission Entries are a financial ledger and are never cancelled "
                "directly. Create a compensating entry from the source transaction "
                "or the Manual Adjustment path."
            )
        )

    def on_trash(self):
        if frappe.flags.in_test:
            return
        frappe.throw(
            _("Commission Entries are a financial ledger and cannot be deleted.")
        )

    def _validate_entry_authority(self):
        """Only trusted services and the approved adjustment path may create.

        The engine builds entries with source identity and calculation
        evidence; a person typing into the form must either be doing an
        approved Manual Adjustment or provide a real source reference.
        """
        if frappe.flags.in_test and not getattr(
            frappe.flags, "enforce_commission_entry_authority", False
        ):
            return
        if (self.get("event_type") or "") == "Manual Adjustment":
            settings = (
                frappe.get_single("Commission Settings")
                if frappe.db.exists("DocType", "Commission Settings")
                else None
            )
            if not settings or not cint(
                getattr(settings, "allow_manual_adjustments", 0)
            ):
                frappe.throw(
                    _(
                        "Manual Adjustment entries require 'Allow Manual Adjustments' "
                        "in Commission Settings."
                    )
                )
            if not (
                {"System Manager", "Commission Manager"} & set(frappe.get_roles())
            ):
                frappe.throw(
                    _("Only commission managers can create Manual Adjustment entries."),
                    frappe.PermissionError,
                )
            return
        if not getattr(frappe.flags, "in_commission_generation", False):
            frappe.throw(
                _(
                    "Commission Entries can only be created by the commission engine "
                    "or through the Manual Adjustment path."
                )
            )
        required = (
            "source_doctype", "source_name", "event_key", "plan", "beneficiary_type",
        )
        missing = [
            field for field in required if not (self.get(field) or "").strip()
        ]
        if missing:
            frappe.throw(
                _(
                    "Commission Entry cannot be created directly: missing {0}. "
                    "Use the source transaction or the Manual Adjustment path."
                ).format(", ".join(missing))
            )
        if not frappe.db.exists(self.source_doctype, self.source_name):
            frappe.throw(
                _("Source document {0} {1} does not exist.").format(
                    self.source_doctype, self.source_name
                )
            )
        if not frappe.db.exists("Commission Plan", self.plan):
            frappe.throw(_("Commission Plan {0} does not exist.").format(self.plan))
        if self.get("plan_version") and not frappe.db.exists(
            "Commission Plan Version", self.plan_version
        ):
            frappe.throw(
                _("Commission Plan Version {0} does not exist.").format(
                    self.plan_version
                )
            )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _company_currency(company):
    return (
        frappe.get_cached_value("Company", company, "default_currency")
        if company
        else None
    )


def _resolve_commission_currency(plan, doc, company_currency, txn_currency, exchange_rate):
    """Resolve commission currency and its rate to company currency.

    Returns (commission_currency, commission_to_company_rate).
    """
    policy = getattr(plan, "commission_currency_policy", None) or "Company Currency"
    if policy == "Transaction Currency":
        commission_currency = txn_currency or company_currency
    elif policy == "Fixed Currency":
        commission_currency = getattr(plan, "commission_currency", None) or company_currency
    else:
        commission_currency = company_currency

    if commission_currency == company_currency:
        rate = 1.0
    elif commission_currency == txn_currency:
        if not exchange_rate or flt(exchange_rate) <= 0:
            frappe.throw(
                _("Cannot resolve exchange rate from {0} to {1}.").format(
                    txn_currency, company_currency
                )
            )
        rate = flt(exchange_rate)
    else:
        # Fixed (third) currency: resolve actual exchange rate.
        try:
            from erpnext.setup.utils import get_exchange_rate
            r = get_exchange_rate(
                commission_currency, company_currency, getattr(doc, "posting_date", None)
            )
            if not r or flt(r) <= 0:
                raise ValueError("no rate")
            rate = flt(r)
        except Exception:
            frappe.throw(
                _("Cannot resolve exchange rate from {0} to {1}.").format(
                    commission_currency, company_currency
                )
            )
    return commission_currency, (rate or 1.0)


def _expand_sales_person(sales_person):
    """Return list of sales person names.

    If sales_person is a group (is_group=1), expand to all descendants
    using the nested-set lft/rgt tree. Otherwise return [sales_person].
    """
    if not sales_person:
        return []
    try:
        is_group = frappe.get_cached_value("Sales Person", sales_person, "is_group")
    except Exception:
        is_group = 0
    if not is_group:
        return [sales_person]
    try:
        lft, rgt = frappe.get_cached_value("Sales Person", sales_person, ["lft", "rgt"])
    except Exception:
        return [sales_person]
    if not lft or not rgt:
        return [sales_person]
    try:
        descendants = frappe.get_all(
            "Sales Person",
            filters={"lft": [">=", lft], "rgt": ["<=", rgt]},
            pluck="name",
        )
    except Exception:
        return [sales_person]
    return descendants or [sales_person]


def _is_sales_person_group(name):
    """Return True if the given Sales Person is a group (is_group == 1)."""
    if not name:
        return False
    try:
        return bool(frappe.get_cached_value("Sales Person", name, "is_group"))
    except Exception:
        return False


def _resolve_posted_cost(item, company, company_currency, doc=None):
    """Resolve actual posted COGS using the canonical shared resolver.

    Returns positive outgoing cost in company currency, or None when no
    resolvable posted/valuation source exists. Callers must treat None as
    incomplete/pending cost - never invent a cost.
    """
    from sales_commission_management.sales_commission_management.target_performance import (
        resolve_posted_cost,
    )

    return resolve_posted_cost(item, company, company_currency, doc=doc)


def _resolve_posted_cost_result(item, company, company_currency, doc=None):
    """Structured resolver wrapper (status/source/reason/inputs)."""
    from sales_commission_management.sales_commission_management.target_performance import (
        resolve_posted_cost_result,
    )

    return resolve_posted_cost_result(item, company, company_currency, doc=doc)


def _normalize_cost_snapshot(cost_snapshot, expected_currency=None):
    """Normalize a frozen/live cost snapshot to a structured contract.

    Accepted shapes:
    - v3/v4 dict with resolution_status + amount_company
    - legacy dict with amount_company only and no explicit status (treated as
      resolved, provenance unknown)

    Malformed snapshots are rejected (None) so callers can fail closed.
    """
    if not isinstance(cost_snapshot, dict):
        return None

    raw_status = cost_snapshot.get("resolution_status")
    if raw_status is None or (isinstance(raw_status, str) and not raw_status.strip()):
        status = None
    elif isinstance(raw_status, str):
        status = raw_status.strip()
    else:
        return None

    allowed_statuses = {"Resolved", "Unresolved", "Error"}
    if status is not None and status not in allowed_statuses:
        return None

    amount = cost_snapshot.get("amount_company")
    has_amount = amount is not None
    numeric_amount = None
    if has_amount:
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            # Allow numeric strings from legacy/serialized shapes only when strict.
            try:
                if isinstance(amount, str) and amount.strip():
                    numeric_amount = float(amount)
                else:
                    return None
            except Exception:
                return None
        else:
            numeric_amount = float(amount)
        if not math.isfinite(numeric_amount):
            return None

    currency = cost_snapshot.get("currency")
    if currency is not None and not isinstance(currency, str):
        return None
    currency = currency.strip() if isinstance(currency, str) else currency
    if currency == "":
        currency = None
    if expected_currency and currency and currency != expected_currency:
        return None
    if status in ("Resolved", "Unresolved", "Error") and not currency:
        # Structured snapshots must declare currency.
        return None

    source = cost_snapshot.get("source") or "legacy_unknown"
    if not isinstance(source, str):
        return None
    reason_code = cost_snapshot.get("reason_code")
    if reason_code is not None and not isinstance(reason_code, str):
        return None
    posting_date = cost_snapshot.get("posting_date")
    if posting_date is not None and not isinstance(posting_date, (str,)):
        posting_date = str(posting_date)
    inputs = cost_snapshot.get("inputs")
    if inputs is not None and not isinstance(inputs, dict):
        return None

    if status == "Resolved":
        if numeric_amount is None:
            return None
        if not currency and expected_currency:
            return None
        if not currency and not expected_currency:
            # No currency evidence at all is not a safe structured snapshot.
            # Legacy no-status snapshots may still be accepted below.
            pass
        return {
            "amount_company": flt(numeric_amount, 6),
            "currency": currency or expected_currency,
            "source": source,
            "resolution_status": "Resolved",
            "reason_code": reason_code,
            "posting_date": posting_date,
            "inputs": inputs,
        }

    if status in ("Unresolved", "Error"):
        return {
            "amount_company": (flt(numeric_amount, 6) if numeric_amount is not None else None),
            "currency": currency or expected_currency,
            "source": source,
            "resolution_status": status,
            "reason_code": reason_code or ("unresolved" if status == "Unresolved" else "error"),
            "posting_date": posting_date,
            "inputs": inputs,
        }

    # Legacy shape: amount present but no explicit status.
    if numeric_amount is not None:
        if expected_currency and currency and currency != expected_currency:
            return None
        return {
            "amount_company": flt(numeric_amount, 6),
            "currency": currency or expected_currency,
            "source": source,
            "resolution_status": "Resolved",
            "reason_code": reason_code,
            "posting_date": posting_date,
            "inputs": inputs,
        }
    return None


def _resolve_cost_for_item(item, doc, company_currency, cost_snapshot=None, require_frozen=False, allow_live=True):
    """Resolve COGS as a structured result.

    - Frozen snapshot wins when usable.
    - require_frozen=True: never fall back to live lookup.
    - allow_live=False: never fall back to live lookup.
    """
    normalized = _normalize_cost_snapshot(cost_snapshot, expected_currency=company_currency)
    if normalized and normalized.get("resolution_status") == "Resolved":
        return normalized
    if normalized and normalized.get("resolution_status") in ("Unresolved", "Error"):
        return normalized
    if require_frozen or not allow_live:
        if cost_snapshot is not None and normalized is None:
            return {
                "amount_company": None,
                "currency": company_currency,
                "source": "frozen_snapshot",
                "resolution_status": "Error",
                "reason_code": "invalid_frozen_cost_snapshot",
                "posting_date": str(getattr(doc, "posting_date", None) or ""),
                "inputs": {"row": getattr(item, "name", None), "item_code": getattr(item, "item_code", None)},
            }
        return {
            "amount_company": None,
            "currency": company_currency,
            "source": "frozen_snapshot",
            "resolution_status": "Unresolved",
            "reason_code": "missing_frozen_cost_snapshot",
            "posting_date": str(getattr(doc, "posting_date", None) or ""),
            "inputs": {"row": getattr(item, "name", None), "item_code": getattr(item, "item_code", None)},
        }
    try:
        structured = _resolve_posted_cost_result(item, getattr(doc, "company", None), company_currency, doc=doc)
        if isinstance(structured, dict) and structured.get("resolution_status") in ("Resolved", "Unresolved", "Error"):
            out = {
                "amount_company": (flt(structured.get("amount_company"), 6) if structured.get("amount_company") is not None else None),
                "currency": structured.get("currency") or company_currency,
                "source": structured.get("source") or "ERPNext-compatible resolver",
                "resolution_status": structured.get("resolution_status"),
                "reason_code": structured.get("reason_code"),
                "posting_date": str(getattr(doc, "posting_date", None) or ""),
                "inputs": structured.get("inputs") if isinstance(structured.get("inputs"), dict) else {"row": getattr(item, "name", None), "item_code": getattr(item, "item_code", None)},
            }
            # normalize missing amount on resolved
            if out["resolution_status"] == "Resolved" and out["amount_company"] is None:
                out["resolution_status"] = "Unresolved"
                out["reason_code"] = out["reason_code"] or "resolved_missing_amount"
            return out
        amount = _resolve_posted_cost(item, getattr(doc, "company", None), company_currency, doc=doc)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Commission Cost Resolution Error")
        return {
            "amount_company": None,
            "currency": company_currency,
            "source": "ERPNext-compatible resolver",
            "resolution_status": "Error",
            "reason_code": "resolver_error",
            "posting_date": str(getattr(doc, "posting_date", None) or ""),
            "inputs": {"row": getattr(item, "name", None), "item_code": getattr(item, "item_code", None)},
        }
    if amount is None:
        return {
            "amount_company": None,
            "currency": company_currency,
            "source": "ERPNext-compatible resolver",
            "resolution_status": "Unresolved",
            "reason_code": "not_found",
            "posting_date": str(getattr(doc, "posting_date", None) or ""),
            "inputs": {"row": getattr(item, "name", None), "item_code": getattr(item, "item_code", None)},
        }
    return {
        "amount_company": flt(amount, 6),
        "currency": company_currency,
        "source": "ERPNext-compatible resolver",
        "resolution_status": "Resolved",
        "reason_code": None,
        "posting_date": str(getattr(doc, "posting_date", None) or ""),
        "inputs": {"row": getattr(item, "name", None), "item_code": getattr(item, "item_code", None)},
    }


def _sum_outgoing_sle_cost(filters):
    """Sum outgoing SLE stock value for an exact voucher detail row."""
    from sales_commission_management.sales_commission_management.target_performance import (
        sum_outgoing_sle_cost,
    )

    return sum_outgoing_sle_cost(filters)


def _is_return(doc):
    return bool(getattr(doc, "is_return", 0))


def _event_key(
    source_doctype,
    source_name,
    source_row,
    plan_name,
    pool_code,
    beneficiary_type,
    beneficiary,
    event_type,
    component_identity=None,
):
    parts = [
        source_doctype or "",
        source_name or "",
        source_row or "",
        plan_name or "",
        pool_code or "",
        beneficiary_type or "",
        beneficiary or "",
        event_type or "",
    ]
    # Event Key is capped at 140 chars. Short keys are returned unchanged
    # (legacy keys stay byte-identical). Long keys are compacted to a
    # truncated base plus a hash of the full identity: deterministic and
    # collision-resistant, never silently truncated by the database.
    base = "|".join(parts)
    if component_identity:
        # Only item-attribution entries append the component identity; the
        # full attribution_id is also stored on the entry.
        segment = "C:" + str(component_identity)[:12]
        candidate = base + "|" + segment
        if len(candidate) <= 140:
            return candidate
        # Hash the FULL identity, never the shortened segment: two ids that
        # share their first 12 characters must not collide.
        import hashlib

        full_identity = base + "|C:" + str(component_identity)
        suffix = "|H:" + hashlib.sha256(full_identity.encode("utf-8")).hexdigest()[:16]
        return base[: 140 - len(suffix)] + suffix
    if len(base) <= 140:
        return base
    import hashlib

    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    suffix = "|H:" + digest
    return base[: 140 - len(suffix)] + suffix


def _item_group_path(item_group):
    """Return list of ancestor item groups from root to leaf (deepest last)."""
    path = []
    current = item_group
    seen = set()
    while current and current not in seen:
        seen.add(current)
        path.append(current)
        try:
            parent = frappe.get_cached_value("Item Group", current, "parent_item_group")
        except Exception:
            parent = None
        if not parent or parent == current:
            break
        current = parent
    path.reverse()
    return path


def get_applicable_commission_plans(customer, customer_group, territory, company, posting_date):
    """Return applicable Commission Plans matching scope/date/company, sorted by precedence.

    Shared eligibility resolver used by both commission generation and target-progress
    ledger. Precedence: Specific Customer > Customer Group > Territory > All, then
    higher priority first. This does not create a second interpretation of plan
    eligibility.
    """
    if not company:
        return []
    candidates = frappe.get_all(
        "Commission Plan",
        filters={"enabled": 1, "company": company},
        fields=[
            "name",
            "applies_to",
            "customer",
            "customer_group",
            "territory",
            "priority",
            "valid_from",
            "valid_to",
        ],
    )
    valid = []
    for p in candidates:
        vf = p.get("valid_from")
        vt = p.get("valid_to")
        if vf and posting_date and getdate(posting_date) < getdate(vf):
            continue
        if vt and posting_date and getdate(posting_date) > getdate(vt):
            continue
        # scope match
        scope = p.get("applies_to")
        if scope == "Specific Customer":
            if p.get("customer") != customer:
                continue
        elif scope == "Customer Group":
            if p.get("customer_group") != customer_group:
                continue
        elif scope == "Territory":
            if p.get("territory") != territory:
                continue
        elif scope == "All":
            pass
        else:
            continue
        valid.append(p)

    # scope precedence: Specific Customer > Customer Group > Territory > All
    scope_rank = {"Specific Customer": 0, "Customer Group": 1, "Territory": 2, "All": 3}
    valid.sort(
        key=lambda p: (
            scope_rank.get(p.get("applies_to"), 9),
            -flt(p.get("priority") or 0),
        )
    )
    return valid


def _resolve_plan(customer, customer_group, territory, company, posting_date):
    """Resolve applicable Commission Plan using scope precedence and priority."""
    valid = get_applicable_commission_plans(
        customer, customer_group, territory, company, posting_date
    )
    if not valid:
        return None
    return frappe.get_doc("Commission Plan", valid[0]["name"])


def _match_rule(plan, item_code, item_group):
    """Match most specific rule: Item > deepest Item Group > All Items.

    Within same specificity, higher priority wins. Ambiguous ties raise.
    """
    rules = [r for r in (getattr(plan, "rules", None) or []) if cint(getattr(r, "enabled", 1))]
    if not rules:
        return None

    # Group 1: exact item
    item_rules = [
        r for r in rules if r.match_type == "Item" and r.item_code == item_code
    ]
    if item_rules:
        if len(item_rules) > 1:
            priorities = {flt(r.priority or 0) for r in item_rules}
            if len(priorities) == 1:
                frappe.throw(
                    _(
                        "Ambiguous commission rules: multiple Item rules with equal priority for {0}"
                    ).format(item_code)
                )
        item_rules.sort(key=lambda r: -flt(r.priority or 0))
        return item_rules[0]

    # Group 2: item group (deepest path)
    if item_group:
        path = _item_group_path(item_group)
        # try from deepest to shallowest
        for group in reversed(path):
            grp_rules = [
                r
                for r in rules
                if r.match_type == "Item Group" and r.item_group == group
            ]
            if grp_rules:
                if len(grp_rules) > 1:
                    priorities = {flt(r.priority or 0) for r in grp_rules}
                    if len(priorities) == 1:
                        frappe.throw(
                            _(
                                "Ambiguous commission rules: multiple Item Group rules with equal priority for {0}"
                            ).format(group)
                        )
                grp_rules.sort(key=lambda r: -flt(r.priority or 0))
                return grp_rules[0]

    # Group 3: all items
    all_rules = [r for r in rules if r.match_type == "All Items"]
    if all_rules:
        if len(all_rules) > 1:
            priorities = {flt(r.priority or 0) for r in all_rules}
            if len(priorities) == 1:
                frappe.throw(
                    _(
                        "Ambiguous commission rules: multiple All Items rules with equal priority"
                    )
                )
        all_rules.sort(key=lambda r: -flt(r.priority or 0))
        return all_rules[0]

    return None


def _conversion_factor_item_to_uom(item_code, from_uom, to_uom):
    """Return the factor to convert a quantity from ``from_uom`` to ``to_uom``.

    Prefers the item's own UOM Conversion Detail rows (ERPNext item-specific
    factors) and falls back to the global UOM Conversion Factor table. Returns
    1.0 when no conversion can be resolved (best-effort, never throws).
    """
    from_uom = (from_uom or "").strip() if isinstance(from_uom, str) else from_uom
    to_uom = (to_uom or "").strip() if isinstance(to_uom, str) else to_uom
    if not from_uom or not to_uom or from_uom == to_uom:
        return 1.0
    # Item-specific conversion (from_uom -> stock_uom and to_uom -> stock_uom).
    try:
        from erpnext.stock.get_item_details import get_conversion_factor

        _from_raw = (get_conversion_factor(item_code, from_uom) or {}).get("conversion_factor")
        _to_raw = (get_conversion_factor(item_code, to_uom) or {}).get("conversion_factor")
        f_from = flt(_from_raw or 0)
        f_to = flt(_to_raw or 0)
        # A real conversion requires at least one resolved factor. If both
        # lookups missed, do not assume a factor of one.
        if not (f_from or f_to):
            raise ValueError("no item conversion factor")
        if not f_from:
            f_from = 1.0
        if not f_to:
            f_to = 1.0
        if f_from and f_to:
            return flt(f_from / f_to, 6) or None
    except Exception:
        pass
    # Global UOM conversion factor table.
    try:
        from erpnext.stock.doctype.item.item import get_uom_conv_factor

        val = get_uom_conv_factor(from_uom, to_uom)
        if val:
            return flt(val, 6) or None
    except Exception:
        pass
    # Unresolved: return None so callers can fail closed instead of silently
    # assuming a factor of one.
    frappe.log_error(
        "Unresolved UOM conversion {0} -> {1} for item {2}".format(
            from_uom, to_uom, item_code
        ),
        "Commission UOM Conversion",
    )
    return None


def _target_matches_item(target, item):
    """True when the target's item/item-group scope covers the item."""
    target_item = getattr(target, "item_code", None)
    target_group = getattr(target, "item_group", None)
    if target_item:
        return target_item == getattr(item, "item_code", None)
    if target_group:
        item_group = getattr(item, "item_group", None)
        path = _item_group_path(item_group) if item_group else []
        return target_group in (path or [])
    return True


def _target_scope_rank(target, item=None):
    """Sort key: lower is more specific (item > deeper item group > unscoped)."""
    if getattr(target, "item_code", None):
        return (0, 0)
    target_group = getattr(target, "item_group", None)
    if target_group:
        depth = 0
        if item is not None:
            item_group = getattr(item, "item_group", None)
            path = _item_group_path(item_group) if item_group else []
            if target_group in (path or []):
                # Deeper groups are more specific than their ancestors.
                depth = path.index(target_group)
        return (1, -depth)
    return (2, 0)


def _resolve_target_for_item(plan, item):
    """Most specific target row matching the item and the plan's metric.

    Returns None when no target applies. Never guesses across metrics: rows
    with a different metric than the plan-level one are skipped (legacy
    aggregation behaviour).
    """
    if not plan or item is None:
        return None
    plan_metric = getattr(plan, "target_metric", None)
    best = None
    best_rank = None
    for target in getattr(plan, "targets", None) or []:
        target_metric = getattr(target, "target_metric", None)
        if plan_metric and target_metric and target_metric != plan_metric:
            continue
        if not _target_matches_item(target, item):
            continue
        rank = _target_scope_rank(target, item)
        if best_rank is None or rank < best_rank:
            best, best_rank = target, rank
    return best


def _plan_quantity_target_uom(plan, item=None):
    """Return the target UOM used by a Quantity plan.

    Returns None for non-Quantity plans. With an item, the most specific
    matching target supplies its own UOM (target independence). Without an
    item, all Quantity targets must share one UOM (legacy plan-wide policy).
    """
    if not plan or getattr(plan, "target_metric", None) != "Quantity":
        return None
    if item is not None:
        target = _resolve_target_for_item(plan, item)
        if target is not None:
            # The matched row is authoritative: a row without a UOM must not
            # borrow another scoped target's UOM. None means "no conversion".
            return getattr(target, "target_uom", None) or None
    uoms = set()
    unscoped_with_uom = False
    for t in getattr(plan, "targets", None) or []:
        u = getattr(t, "target_uom", None)
        if u:
            uoms.add(u)
            if not (getattr(t, "item_code", None) or getattr(t, "item_group", None)):
                unscoped_with_uom = True
    if len(uoms) > 1:
        if not unscoped_with_uom:
            # Every target carrying a UOM is item/item-group scoped: each item
            # resolves its own target UOM, so no plan-wide value is defined.
            return None
        frappe.throw(
            _(
                "Commission Plan {0} has Quantity targets with mixed target UOMs "
                "({1}). Scope the targets by item or item group, or use a single "
                "target UOM."
            ).format(getattr(plan, "name", None), ", ".join(sorted(uoms)))
        )
    if len(uoms) == 1:
        return next(iter(uoms))
    return None


def _validate_plan_target_consistency(plan):
    """Validate Commission Plan target rows.

    Targets are independent performance objectives: they do NOT have to share
    a single target metric, and a target row's metric does NOT have to match
    the plan-level ``target_metric`` (which drives slab attainment, if used).
    Only plan-wide policies that the current engine still aggregates on a
    single dimension are enforced here (period type, and a single target UOM
    for Quantity targets). See the commission target redesign notes.
    """
    if not plan:
        return

    if getattr(plan, "target_metric", None) == "Net Profit":
        frappe.throw(
            _(
                "Commission Plan {0} uses Net Profit target metric, which is not supported. "
                "Net Profit is a period-level P&L metric (Income minus Expenses); "
                "per-invoice-item allocation is not supported. Use Net Sales, Gross Profit, Collected Net Sales, or Quantity."
            ).format(getattr(plan, "name", None) or _("(unsaved)"))
        )

    targets = getattr(plan, "targets", None) or []
    if not targets:
        return

    net_profit_targets = [
        getattr(t, "name", None) or _("(row)")
        for t in targets
        if getattr(t, "target_metric", None) == "Net Profit"
    ]
    if net_profit_targets:
        frappe.throw(
            _(
                "Commission Plan {0} has Net Profit targets ({1}). Net Profit is not supported. "
                "Net Profit is a period-level P&L metric (Income minus Expenses); "
                "per-invoice-item allocation is not supported. Use Gross Profit or Net Total instead."
            ).format(getattr(plan, "name", None) or _("(unsaved)"), ", ".join(net_profit_targets))
        )

    periods = {getattr(t, "period_type", None) for t in targets}
    periods.discard(None)
    if len(periods) > 1:
        frappe.throw(
            _(
                "Commission Plan {0} has targets with mixed period types "
                "({1})."
            ).format(getattr(plan, "name", None), ", ".join(sorted(periods)))
        )
    metrics = {getattr(t, "target_metric", None) for t in targets}
    metrics.discard(None)
    # Quantity targets sharing a plan must still agree on a target UOM so the
    # (legacy) plan-wide quantity aggregation remains well-defined. Per-target
    # UOM conversion is tracked as a follow-up.
    if metrics == {"Quantity"}:
        _plan_quantity_target_uom(plan)


def _calculate_basis(item, rule, doc, target_uom=None, cost_snapshot=None, require_frozen_cost=False, allow_live_cost=True, cost_result=None):
    """Return (basis_name, basis_company, basis_txn, source_qty, source_uom, cost_result).

    When ``target_uom`` is given, ``source_qty``/``source_uom`` are normalised
    into that UOM so quantity attainment is consistent across items whose
    native UOM differs from the target UOM.

    If ``cost_result`` is supplied, it is treated as the row's single resolved
    cost result and is not resolved again.
    """
    company = doc.company
    company_currency = _company_currency(company)
    net_company = flt(getattr(item, "base_net_amount", None))
    if not net_company:
        net_company = flt(item.net_amount)
    net_txn = flt(item.net_amount)

    valuation_rate = flt(getattr(item, "valuation_rate", 0))
    cost_result = _normalize_cost_snapshot(cost_result, expected_currency=company_currency)
    if cost_result is None and cost_snapshot is not None:
        # Keep normalized snapshot available for callers that pass only snapshot.
        cost_result = _normalize_cost_snapshot(cost_snapshot, expected_currency=company_currency)

    basis = (
        getattr(rule, "basis", None)
        or getattr(rule, "calculation_basis", None)
        or "Net Total"
    )
    if basis == "Net Profit":
        frappe.throw(
            _(
                "Commission Rule {0} uses Net Profit basis, which is not supported. "
                "Net Profit is a period-level P&L metric (Income minus Expenses); "
                "per-invoice-item allocation is not supported. Use Gross Profit or Net Total instead."
            ).format(getattr(rule, "name", "") or getattr(rule, "commission_rule", ""))
        )
    if basis == "Gross Profit":
        if cost_result is None or cost_result.get("resolution_status") not in ("Resolved", "Unresolved", "Error"):
            cost_result = _resolve_cost_for_item(
                item,
                doc,
                company_currency,
                cost_snapshot=cost_snapshot,
                require_frozen=require_frozen_cost,
                allow_live=allow_live_cost,
            )
        cost_result = _normalize_cost_snapshot(cost_result, expected_currency=company_currency) or cost_result
        cogs_company = None
        if (cost_result or {}).get("resolution_status") == "Resolved" and (cost_result or {}).get("amount_company") is not None:
            cogs_company = flt(cost_result.get("amount_company"), 6)
        if cogs_company is None:
            reason = (cost_result or {}).get("reason_code") or "unresolved"
            frappe.throw(
                _(
                    "Cannot calculate Gross Profit commission for item {0} on {1}: "
                    "no resolvable/frozen COGS was found ({2}). "
                    "Commission accrual is blocked until posted cost is resolved."
                ).format(
                    getattr(item, "item_code", "") or getattr(item, "name", ""),
                    getattr(doc, "name", ""),
                    reason,
                )
            )
        exchange_rate = flt(getattr(doc, "conversion_rate", 1)) or 1.0
        cogs_txn = cogs_company / exchange_rate if exchange_rate else cogs_company
        basis_company = net_company - flt(cogs_company)
        basis_txn = net_txn - cogs_txn
        basis_name = "Gross Profit"
    elif basis in ("Fixed Amount", "Fixed"):
        basis_company = flt(item.qty) * flt(getattr(rule, "fixed_amount", 0))
        basis_txn = flt(item.qty) * flt(getattr(rule, "fixed_amount", 0))
        basis_name = "Fixed Amount"
    else:
        basis_company = net_company
        basis_txn = net_txn
        basis_name = "Net Total"

    # Normalise the quantity snapshot into the target UOM when requested.
    _src_qty = flt(item.qty)
    _src_uom = getattr(item, "uom", None)
    if target_uom and _src_uom and _src_uom != target_uom:
        _factor = _conversion_factor_item_to_uom(
            getattr(item, "item_code", None), _src_uom, target_uom
        )
        if _factor is None:
            frappe.log_error(
                "Unresolved UOM conversion {0} -> {1} for item {2}; quantity left unconverted.".format(
                    _src_uom, target_uom, getattr(item, "item_code", None)
                ),
                "Commission UOM Conversion",
            )
        else:
            _src_qty = flt(_src_qty * _factor, 6)
            _src_uom = target_uom

    if basis_company < 0 and not getattr(rule, "allow_negative_basis", 0):
        return basis_name, 0.0, 0.0, _src_qty, _src_uom, cost_result
    if basis_company == 0:
        return basis_name, 0.0, 0.0, _src_qty, _src_uom, cost_result

    return (
        basis_name,
        flt(basis_company, 6),
        flt(basis_txn, 6),
        _src_qty,
        _src_uom,
        cost_result,
    )


def _apply_floor_cap(amount, rule):
    min_c = flt(getattr(rule, "min_commission", 0))
    max_c = flt(getattr(rule, "max_commission", 0))
    if min_c and amount < min_c:
        amount = min_c
    if max_c and amount > max_c:
        amount = max_c
    return amount


def _entries_exist(source_name, source_doctype=None, event_type=None):
    # Use the generic source reference so both Sales Invoice and POS Invoice
    # entries are detected (F-17). Fall back to sales_invoice for legacy rows.
    filters = {"docstatus": ["!=", 2]}
    if source_doctype:
        filters["source_doctype"] = source_doctype
        filters["source_name"] = source_name
    else:
        filters["source_name"] = source_name
    if event_type:
        filters["event_type"] = event_type
    if frappe.db.exists("Commission Entry", filters):
        return True
    # Legacy rows may only carry sales_invoice.
    legacy_filters = {"sales_invoice": source_name, "docstatus": ["!=", 2]}
    if event_type:
        legacy_filters["event_type"] = event_type
    return bool(frappe.db.exists("Commission Entry", legacy_filters))


def _insert_entry(
    doc,
    plan,
    rule,
    item,
    beneficiary_type,
    beneficiary,
    pool_code,
    basis_name,
    basis_company,
    basis_txn,
    source_qty,
    source_uom,
    item_commission,
    split_share,
    company_currency,
    txn_currency,
    exchange_rate,
    commission_currency=None,
    commission_to_company_rate=None,
    selected_slab_rate=0.0,
    attainment_before_pct=0.0,
    attainment_after_pct=0.0,
    event_type="Invoice Earned",
    commission_rate_override=None,
    commission_rate_source=None,
    employee_override=None,
    supplier_override=None,
    employee_override_present=False,
    supplier_override_present=False,
    cost_snapshot=None,
    cost_result=None,
    event_identity=None,
    original_invoice_override=None,
    attribution_id=None,
    plan_version=None,
    plan_version_hash=None,
    stack_group=None,
):
    """Persist a Commission Entry with idempotency key."""
    item_code = getattr(item, "item_code", None)
    item_group = getattr(item, "item_group", None)
    source_row = getattr(item, "name", None)

    # resolve employee/supplier snapshot (prefer frozen mapping, F-21)
    employee = None
    supplier = None
    if beneficiary_type == "Sales Person":
        if employee_override_present:
            employee = employee_override
        else:
            try:
                employee = frappe.get_cached_value("Sales Person", beneficiary, "employee")
            except Exception:
                employee = None
    elif beneficiary_type == "Sales Partner":
        if supplier_override_present:
            supplier = supplier_override
        else:
            try:
                supplier = frappe.get_cached_value("Sales Partner", beneficiary, "supplier")
            except Exception:
                supplier = None

    # Resolve commission currency and rate (passed from caller or fallback).
    if commission_currency is None:
        policy = getattr(plan, "commission_currency_policy", None) or "Company Currency"
        if policy == "Transaction Currency":
            commission_currency = txn_currency or company_currency
        elif policy == "Fixed Currency":
            commission_currency = getattr(plan, "commission_currency", None) or company_currency
        else:
            commission_currency = company_currency
    if commission_to_company_rate is None:
        if commission_currency == company_currency:
            commission_to_company_rate = 1.0
        elif commission_currency == txn_currency:
            commission_to_company_rate = exchange_rate
        else:
            try:
                from erpnext.setup.utils import get_exchange_rate
                rate = get_exchange_rate(
                    commission_currency, company_currency, getattr(doc, "posting_date", None)
                )
                if not rate or flt(rate) <= 0:
                    raise ValueError("no rate")
                commission_to_company_rate = flt(rate)
            except Exception:
                frappe.throw(
                    _("Cannot resolve exchange rate from {0} to {1}.").format(
                        commission_currency, company_currency
                    )
                )

    if commission_rate_override is not None:
        commission_rate = flt(commission_rate_override)
    else:
        commission_rate = flt(getattr(rule, "rate_percentage", 0))
    if commission_rate_source is None:
        commission_rate_source = (
            "Sales Invoice" if commission_rate_override is not None else "Commission Rule"
        )
    fixed_amount = flt(getattr(rule, "fixed_amount", 0))
    # Store the calculation method from the actual Commission Rule.
    calculation_method = getattr(rule, "calculation_method", None) or "Percentage"

    # Commission-to-company conversion rate snapshot.
    if commission_currency == company_currency:
        commission_to_company_rate = 1.0
    elif commission_currency == txn_currency:
        commission_to_company_rate = exchange_rate
    else:
        # Fixed (third) currency: resolve actual exchange rate.
        try:
            from erpnext.setup.utils import get_exchange_rate
            rate = get_exchange_rate(
                commission_currency, company_currency, getattr(doc, "posting_date", None)
            )
            if not rate or flt(rate) <= 0:
                raise ValueError("no rate")
            commission_to_company_rate = flt(rate)
        except Exception:
            frappe.throw(
                _("Cannot resolve exchange rate from {0} to {1}.").format(
                    commission_currency, company_currency
                )
            )

    _source_doctype = getattr(doc, "doctype", "Sales Invoice")
    if event_identity:
        # Caller-supplied earning identity (P0 Step 5 DN Fixed-Per-Invoice):
        # the event key follows the originating invoice, not the DN row, so
        # partial deliveries cannot re-earn the same fixed amount. The
        # Commission Entry's own source fields still trace to the DN.
        ev_key = _event_key(
            event_identity.get("doctype"),
            event_identity.get("name"),
            event_identity.get("row"),
            plan.name,
            pool_code,
            beneficiary_type,
            beneficiary,
            event_type,
            component_identity=attribution_id,
        )
    else:
        ev_key = _event_key(
            _source_doctype,
            doc.name,
            source_row,
            plan.name,
            pool_code,
            beneficiary_type,
            beneficiary,
            event_type,
            component_identity=attribution_id,
        )

    # idempotency: return existing (non-cancelled) entry name if already present
    existing = frappe.db.get_value(
        "Commission Entry", {"event_key": ev_key, "docstatus": ["!=", 2]}, "name"
    )
    if existing:
        return existing

    net_sales_company = flt(getattr(item, "base_net_amount", None))
    if not net_sales_company:
        net_sales_company = flt(getattr(item, "net_amount", 0))
    # Phase 0: never recompute COGS live here. Use the resolved/frozen result.
    _cost = _normalize_cost_snapshot(cost_result, expected_currency=company_currency) or _normalize_cost_snapshot(cost_snapshot, expected_currency=company_currency)
    posted_cogs_company = None
    if _cost and _cost.get("resolution_status") == "Resolved" and _cost.get("amount_company") is not None:
        posted_cogs_company = flt(_cost.get("amount_company"), 6)
    target_cogs_company_amount = (
        flt(posted_cogs_company, 6) if posted_cogs_company is not None else None
    )
    target_gross_profit_company_amount = (
        flt(net_sales_company - posted_cogs_company, 6)
        if posted_cogs_company is not None
        else None
    )
    beneficiary_allocation_pct = flt(split_share) * 100.0

    entry = frappe.get_doc(
        {
            "doctype": "Commission Entry",
            "event_key": ev_key,
            "event_type": event_type,
            "company": doc.company,
            "posting_date": doc.posting_date,
            "source_doctype": _source_doctype,
            "source_name": doc.name,
            "source_row": source_row,
            "original_invoice": original_invoice_override or (doc.name if _source_doctype == "Sales Invoice" else None),
            "plan": plan.name,
            "plan_version": plan_version,
            "plan_version_hash": plan_version_hash,
            "stack_group": stack_group,
            "attribution_id": attribution_id,
            "rule": getattr(rule, "name", None),
            "pool_code": pool_code,
            "beneficiary_type": beneficiary_type,
            "sales_person": beneficiary if beneficiary_type == "Sales Person" else None,
            "sales_partner": beneficiary
            if beneficiary_type == "Sales Partner"
            else None,
            "employee": employee,
            "supplier": supplier,
            "item_code": item_code,
            "item_name": getattr(item, "item_name", None),
            "item_group": item_group,
            "source_qty": flt(source_qty),
            "source_uom": source_uom,
            "commission_qty": flt(source_qty),
            "commission_uom": getattr(rule, "commission_uom", None) or source_uom,
            "transaction_currency": txn_currency,
            "transaction_basis_amount": flt(basis_txn, 6),
            "company_currency": company_currency,
            "company_basis_amount": flt(basis_company, 6),
            "conversion_rate_snapshot": flt(exchange_rate),
            "commission_currency": commission_currency,
            "commission_rate": commission_rate,
            "commission_to_company_rate": commission_to_company_rate,
            "fixed_amount_snapshot": fixed_amount,
            "earned_delta": flt(item_commission, 6),
            "payable_eligible_delta": 0,
            "reserved_delta": 0,
            "paid_delta": 0,
            "sales_invoice": doc.name if _source_doctype == "Sales Invoice" else None,
            "commission_basis": basis_name,
            "commission_basis_amount": flt(basis_company * split_share, 6),
            "target_net_sales_company_amount": flt(net_sales_company, 6),
            "target_cogs_company_amount": target_cogs_company_amount,
            "target_gross_profit_company_amount": target_gross_profit_company_amount,
            "beneficiary_allocation_pct": flt(beneficiary_allocation_pct, 6),
            "exchange_rate": exchange_rate,
            "earned_commission": flt(item_commission, _cp(commission_currency)),
            "payable_amount": 0,
            "collection_eligible_amount": 0,
            "settled_amount": 0,
            "paid_amount": 0,
            "outstanding_amount": 0,
            "status": "Earned",
            "accrual_status": "Not Accrued",
            "collection_status": "Not Eligible",
            "settlement_status": "Not Reserved",
            "remarks": "",
            "calculation_snapshot": frappe.as_json(
                {
                    "plan": plan.name,
                    "rule": getattr(rule, "name", None),
                    "calculation_method": calculation_method,
                    "rate_percentage": flt(getattr(rule, "rate_percentage", 0)),
                    "commission_rate_applied": flt(commission_rate),
                    "commission_rate_source": commission_rate_source,
                    "commission_policy": (
                        "External Sales Partner"
                        if commission_rate_override is not None
                        else "Internal"
                    ),
                    "internal_rule_rate": flt(getattr(rule, "rate_percentage", 0)),
                    "fixed_amount": flt(getattr(rule, "fixed_amount", 0)),
                    "basis_name": basis_name,
                    "basis_company": basis_company,
                    "basis_txn": basis_txn,
                    "split_share": split_share,
                    "item_commission": item_commission,
                    "conversion_rate": exchange_rate,
                    "commission_currency": commission_currency,
                    "effective_rate_percentage": (
                        (flt(item_commission) / flt(basis_company) * 100.0)
                        if flt(basis_company)
                        else 0.0
                    ),
                    "selected_slab_rate": flt(selected_slab_rate),
                    "contributor_split_percentage": flt(split_share * 100.0),
                    "effective_rate_after_split": (
                        (flt(item_commission) / flt(basis_company) * 100.0)
                        if flt(basis_company)
                        else 0.0
                    ),
                    "attainment_before_pct": flt(attainment_before_pct, 6),
                    "attainment_after_pct": flt(attainment_after_pct, 6),
                    "slab_calculation_method": getattr(
                        plan, "slab_calculation_method", None
                    ),
                    "cost_resolution": {
                        "resolution_status": (_cost or {}).get("resolution_status"),
                        "amount_company": (_cost or {}).get("amount_company"),
                        "currency": (_cost or {}).get("currency"),
                        "source": (_cost or {}).get("source"),
                        "reason_code": (_cost or {}).get("reason_code"),
                        "posting_date": (_cost or {}).get("posting_date"),
                        "inputs": (_cost or {}).get("inputs"),
                    },
                }
            ),
        }
    )
    _previous_generation = getattr(frappe.flags, "in_commission_generation", False)
    frappe.flags.in_commission_generation = True
    try:
        try:
            entry.insert(ignore_permissions=True)
        except frappe.DuplicateEntryError:
            existing = frappe.db.get_value(
                "Commission Entry", {"event_key": ev_key, "docstatus": ["!=", 2]}, "name"
            )
            if existing:
                return existing
            raise
    finally:
        frappe.flags.in_commission_generation = _previous_generation
    entry.submit()
    return entry.name


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def _native_overlap_guard(doc):
    """Warn when native ERPNext commission rates are set on the invoice's sales team
    while the custom engine is configured to block native overlap."""
    if not frappe.db.exists("DocType", "Commission Settings"):
        return
    settings = frappe.get_single("Commission Settings")
    if not cint(getattr(settings, "block_native_hrms_overlap", 0)):
        return
    native_found = False
    for row in getattr(doc, "sales_team", None) or []:
        if (
            flt(getattr(row, "commission_rate", 0)) > 0
            or flt(getattr(row, "incentives", 0)) > 0
        ):
            native_found = True
    if (
        getattr(doc, "sales_partner", None)
        and flt(getattr(doc, "total_commission", 0)) > 0
    ):
        native_found = True
    if native_found:
        frappe.log_error(
            "Native commission fields detected on Sales Invoice {}; "
            "before_submit neutralization should have cleared them.".format(
                getattr(doc, "name", "")
            ),
            "Commission Native Overlap Guard",
        )


def neutralize_native_commission(doc, method=None):
    """Mutate the (not-yet-submitted) Sales Invoice in memory so native ERPNext
    commission fields are not persisted when block_native_hrms_overlap is set.
    Runs as before_submit; Frappe persists the modified values."""
    if not frappe.db.exists("DocType", "Commission Settings"):
        return
    settings = frappe.get_single("Commission Settings")
    if not cint(getattr(settings, "block_native_hrms_overlap", 0)):
        return
    for row in getattr(doc, "sales_team", None) or []:
        try:
            row.commission_rate = 0
            row.incentives = 0
        except Exception:
            pass
    if getattr(doc, "sales_partner", None):
        try:
            doc.total_commission = 0
        except Exception:
            pass


def neutralize_native_commission_on_update(doc, method=None):
    """Mutate an already-submitted Sales Invoice in memory so native ERPNext
    commission fields are not recalculated when the Sales Team is edited after
    submission. Runs as before_update_after_submit."""
    if not frappe.db.exists("DocType", "Commission Settings"):
        return
    settings = frappe.get_single("Commission Settings")
    if not cint(getattr(settings, "block_native_hrms_overlap", 0)):
        return
    for row in getattr(doc, "sales_team", None) or []:
        try:
            row.commission_rate = 0
            row.incentives = 0
        except Exception:
            pass
    if getattr(doc, "sales_partner", None):
        try:
            doc.total_commission = 0
        except Exception:
            pass


def _source_enabled(doc):
    """Check if commission generation is enabled for the given source document."""
    if not frappe.db.exists("DocType", "Commission Settings"):
        return True
    settings = frappe.get_single("Commission Settings")
    if not cint(getattr(settings, "enabled", 1)):
        return False
    dt = getattr(doc, "doctype", None)
    if dt == "Sales Invoice" and not cint(getattr(settings, "enable_sales_invoice", 1)):
        return False
    if dt == "POS Invoice" and not cint(getattr(settings, "enable_pos_invoice", 1)):
        return False
    return True


def _freeze_invoice_attribution(doc, plan, contributor_source):
    """Persist the frozen contributor allocation on the Sales Invoice.

    Used for On Payment plans so payment-time generation honours the
    original invoice agreement even if the Sales Team is later edited.
    """
    _allowed_cs = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")
    if contributor_source not in _allowed_cs:
        frappe.throw(
            _("Invalid contributor_source {0!r} on Commission Plan {1}. "
              "Set an explicit contributor source.").format(
                contributor_source, getattr(plan, "name", None)
            )
        )
    # Fail closed: the snapshot column must exist for On Payment plans.
    try:
        _dt = getattr(doc, "doctype", "Sales Invoice")
        has_col = frappe.db.has_column(_dt, "commission_attribution_snapshot")
    except Exception:
        has_col = False
    if not has_col:
        frappe.throw(
            _("Commission attribution snapshot field is missing on Sales Invoice. "
              "Run bench migrate before submitting On Payment plans.")
        )
    contributors = []
    if contributor_source == "Plan Contributors":
        for pc in (getattr(plan, "contributors", None) or []):
            _pc_type = getattr(pc, "contributor_type", "Sales Person") or "Sales Person"
            _sp = getattr(pc, "sales_person", None)
            _emp = None
            if _sp:
                try:
                    _emp = frappe.get_cached_value("Sales Person", _sp, "employee")
                except Exception as ex:
                    frappe.log_error(
                        "Failed to freeze employee mapping for {0}: {1}".format(_sp, str(ex)),
                        "Commission Attribution",
                    )
                    frappe.throw(
                        _("Could not resolve employee mapping for Sales Person {0}: {1}").format(_sp, str(ex))
                    )
            _partner = getattr(pc, "sales_partner", None)
            _supplier = None
            if _partner:
                try:
                    _supplier = frappe.get_cached_value("Sales Partner", _partner, "supplier")
                except Exception as ex:
                    frappe.log_error(
                        "Failed to freeze supplier mapping for {0}: {1}".format(_partner, str(ex)),
                        "Commission Attribution",
                    )
                    frappe.throw(
                        _("Could not resolve supplier mapping for Sales Partner {0}: {1}").format(_partner, str(ex))
                    )
            contributors.append(
                {
                    "sales_person": _sp,
                    "sales_partner": _partner,
                    "contributor_type": _pc_type,
                    "allocated_percentage": flt(getattr(pc, "split_percentage", 100.0)),
                    "pool_code": (
                        "EXTERNAL_PARTNER"
                        if _pc_type == "Sales Partner"
                        and (getattr(pc, "pool_code", None) or "INTERNAL_SALES") == "INTERNAL_SALES"
                        else getattr(pc, "pool_code", None) or "INTERNAL_SALES"
                    ),
                    "commission_rate": flt(getattr(pc, "commission_rate", 0)),
                    "employee": _emp,
                    "employee_mapping_frozen": 1,
                    "supplier": _supplier,
                    "supplier_mapping_frozen": 1 if _partner else 0,
                }
            )
    elif contributor_source == "Sales Invoice Sales Team":
        for st in doc.get("sales_team") or []:
            _sp = getattr(st, "sales_person", None)
            _emp = None
            if _sp:
                try:
                    _emp = frappe.get_cached_value("Sales Person", _sp, "employee")
                except Exception as ex:
                    frappe.log_error(
                        "Failed to freeze employee mapping for {0}: {1}".format(_sp, str(ex)),
                        "Commission Attribution",
                    )
                    frappe.throw(
                        _("Could not resolve employee mapping for Sales Person {0}: {1}").format(_sp, str(ex))
                    )
            contributors.append(
                {
                    "sales_person": _sp,
                    "sales_partner": None,
                    "contributor_type": "Sales Person",
                    "allocated_percentage": flt(getattr(st, "allocated_percentage", 0)),
                    "pool_code": "INTERNAL_SALES",
                    "employee": _emp,
                    "employee_mapping_frozen": 1,
                    "supplier": None,
                    "supplier_mapping_frozen": 0,
                }
            )
    invoice_partner = getattr(doc, "sales_partner", None)
    # Freeze the Sales Partner -> Supplier mapping (F-21).
    _invoice_partner_supplier = None
    if invoice_partner:
        try:
            _invoice_partner_supplier = frappe.get_cached_value("Sales Partner", invoice_partner, "supplier")
        except Exception as ex:
            frappe.log_error(
                "Failed to freeze supplier mapping for {0}: {1}".format(invoice_partner, str(ex)),
                "Commission Attribution",
            )
            frappe.throw(
                _("Could not resolve supplier mapping for Sales Partner {0}: {1}").format(invoice_partner, str(ex))
            )
    # Resolve the partner commission rate and record its SOURCE so the
    # snapshot (and later audit) can distinguish Sales Invoice vs Sales
    # Partner Master vs Commission Rule (F-15).
    invoice_partner_rate = getattr(doc, "commission_rate", None)
    invoice_partner_rate_source = None
    if invoice_partner_rate is not None:
        # ERPNext can auto-populate commission_rate from the Sales Partner
        # master. Distinguish a genuine master default from an explicit
        # invoice override instead of assuming any populated value is manual
        # (F-19).
        _master_rate = None
        if invoice_partner:
            try:
                _master_rate = frappe.get_cached_value("Sales Partner", invoice_partner, "commission_rate")
            except Exception:
                _master_rate = None
        if _master_rate is not None and flt(invoice_partner_rate) == flt(_master_rate):
            invoice_partner_rate_source = "Sales Partner Master"
        else:
            invoice_partner_rate_source = "Sales Invoice"
    elif invoice_partner:
        try:
            invoice_partner_rate = flt(
                frappe.get_cached_value("Sales Partner", invoice_partner, "commission_rate")
            )
            invoice_partner_rate_source = "Sales Partner Master"
        except Exception as ex:
            # Do NOT silently convert a failed master lookup into 0%.
            # Report it so finance can intervene (F-15).
            frappe.log_error(
                "Failed to resolve Sales Partner commission_rate for {0}: {1}".format(
                    invoice_partner, str(ex)
                ),
                "Commission Attribution",
            )
            frappe.throw(
                _("Could not resolve commission rate for Sales Partner {0}: {1}").format(
                    invoice_partner, str(ex)
                )
            )
    if invoice_partner_rate is None:
        invoice_partner_rate = 0.0
        if invoice_partner:
            # Partner exists but no rate anywhere: keep 0 but record the source
            # as Sales Partner Master (master default of 0), never Sales Invoice.
            if invoice_partner_rate_source is None:
                invoice_partner_rate_source = "Sales Partner Master"
    invoice_partner_rate = flt(invoice_partner_rate)
    if invoice_partner and invoice_partner_rate_source is None:
        invoice_partner_rate_source = "Sales Partner Master"
    # Resolve and freeze row-level COGS snapshots so On Payment generation
    # reuses invoice-time cost instead of re-resolving historical valuation
    # later (which could change after a stock repost).
    cost_snapshots = {}
    try:
        company_currency = _company_currency(getattr(doc, "company", None))
        for _item in (getattr(doc, "items", None) or []):
            _row_name = getattr(_item, "name", None)
            if not _row_name:
                continue
            try:
                _cost_result = _resolve_cost_for_item(
                    _item,
                    doc,
                    company_currency,
                    cost_snapshot=None,
                    require_frozen=False,
                    allow_live=True,
                )
            except Exception as _ex:
                frappe.log_error(
                    frappe.get_traceback(),
                    "Commission Attribution: COGS freeze failed for {0} row {1}: {2}".format(
                        getattr(doc, "name", None), _row_name, str(_ex)
                    ),
                )
                _cost_result = {
                    "amount_company": None,
                    "currency": company_currency,
                    "source": "ERPNext-compatible resolver",
                    "resolution_status": "Error",
                    "reason_code": "resolver_exception",
                    "posting_date": str(getattr(doc, "posting_date", None) or ""),
                    "inputs": {"row": _row_name, "item_code": getattr(_item, "item_code", None)},
                }
            _cost_result = _normalize_cost_snapshot(_cost_result) or {
                "amount_company": None,
                "currency": company_currency,
                "source": "ERPNext-compatible resolver",
                "resolution_status": "Error",
                "reason_code": "invalid_cost_result",
                "posting_date": str(getattr(doc, "posting_date", None) or ""),
                "inputs": {"row": _row_name, "item_code": getattr(_item, "item_code", None)},
            }
            cost_snapshots[_row_name] = {
                "amount_company": (flt(_cost_result.get("amount_company"), 6) if _cost_result.get("amount_company") is not None else None),
                "currency": _cost_result.get("currency") or company_currency,
                "source": _cost_result.get("source") or "ERPNext-compatible resolver",
                "resolution_status": _cost_result.get("resolution_status") or "Unresolved",
                "reason_code": _cost_result.get("reason_code"),
                "posting_date": _cost_result.get("posting_date") or str(getattr(doc, "posting_date", None) or ""),
                "inputs": _cost_result.get("inputs") if isinstance(_cost_result.get("inputs"), dict) else {"row": _row_name, "item_code": getattr(_item, "item_code", None)},
            }
    except Exception as _ex:
        frappe.log_error(
            "Failed to build frozen COGS snapshots for {0}: {1}".format(getattr(doc, "name", ""), str(_ex)),
            "Commission Attribution",
        )
    # P0 Step 4: stamp the immutable plan version effective at invoice time.
    # Post-cutover this fails closed when no effective version exists; the
    # live plan is never silently substituted for a frozen agreement.
    _plan_version_info = None
    if plan is not None and getattr(plan, "name", None):
        _plan_version_info = resolve_snapshot_plan_version(
            plan.name, getattr(doc, "posting_date", None)
        )
    snapshot = frappe.as_json(
        {
            "schema_version": 6,
            "contributor_source": contributor_source,
            "contributors": contributors,
            "invoice_partner": invoice_partner,
            "invoice_partner_rate": invoice_partner_rate,
            "invoice_partner_rate_source": invoice_partner_rate_source,
            "invoice_partner_supplier": _invoice_partner_supplier,
            "invoice_partner_supplier_mapping_frozen": 1 if invoice_partner else 0,
            "plan": getattr(plan, "name", None),
            "plan_version": _plan_version_info.get("name") if _plan_version_info else None,
            "plan_version_hash": _plan_version_info.get("config_hash") if _plan_version_info else None,
            "earning_event": getattr(plan, "earning_event", None) or "On Invoice Submit",
            "cost_snapshots": cost_snapshots,
        }
    )
    try:
        frappe.db.set_value(
            getattr(doc, "doctype", "Sales Invoice"),
            doc.name,
            "commission_attribution_snapshot",
            snapshot,
            update_modified=False,
        )
    except Exception as ex:
        frappe.log_error(
            "Failed to freeze commission attribution for {0}: {1}".format(getattr(doc, "name", ""), str(ex)),
            "Commission Attribution",
        )
        frappe.throw(
            _("Failed to freeze commission attribution for {0}: {1}").format(getattr(doc, "name", ""), str(ex))
        )


def _load_invoice_attribution(doc, required=False):
    """Return the frozen attribution snapshot dict, or None.

    When ``required`` is True (On Payment plans at payment time), a missing,
    empty, malformed, or unreadable snapshot is a hard error: generation must
    abort and never fall back to the live Sales Team / invoice partner. This
    is the fail-closed contract for On Payment commission generation.
    """
    has_col = False
    try:
        _dt = getattr(doc, "doctype", "Sales Invoice")
        has_col = bool(frappe.db.has_column(_dt, "commission_attribution_snapshot"))
    except Exception as ex:
        if required:
            frappe.throw(
                _("Cannot verify commission attribution snapshot column: {0}").format(str(ex))
            )
        return None
    if not has_col:
        if required:
            frappe.throw(
                _("Commission attribution snapshot field is missing on Sales Invoice. "
                  "Run bench migrate before submitting On Payment plans.")
            )
        return None
    try:
        raw = frappe.db.get_value(
            getattr(doc, "doctype", "Sales Invoice"), getattr(doc, "name", None), "commission_attribution_snapshot"
        )
    except Exception as ex:
        if required:
            frappe.throw(
                _("Failed to read commission attribution snapshot for {0}: {1}").format(
                    getattr(doc, "name", None), str(ex)
                )
            )
        return None
    if not raw:
        if required:
            frappe.throw(
                _("Commission attribution snapshot is missing for {0}. "
                  "Cannot generate On Payment commission without the frozen "
                  "attribution.").format(getattr(doc, "name", None))
            )
        return None
    try:
        parsed = frappe.parse_json(raw)
    except Exception as ex:
        if required:
            frappe.throw(
                _("Commission attribution snapshot for {0} is malformed: {1}").format(
                    getattr(doc, "name", None), str(ex)
                )
            )
        return None
    if not isinstance(parsed, dict):
        if required:
            frappe.throw(
                _("Commission attribution snapshot for {0} is not a valid object.").format(
                    getattr(doc, "name", None)
                )
            )
        return None
    # Item-level (v7+) snapshots are a different contract: their earning event
    # lives per component and there is no root-level plan. Never interpret one
    # as legacy data, regardless of the ``required`` argument, and never let a
    # disabled feature flag route an already-v7 invoice back into the
    # single-plan resolver.
    _snapshot_schema = cint(parsed.get("schema_version"))
    if _snapshot_schema >= 7:
        frappe.throw(
            _(
                "Sales Invoice {0} uses an item-level attribution snapshot "
                "(schema {1}); the legacy single-plan trigger is not supported "
                "for it. Use the item-level engine."
            ).format(getattr(doc, "name", None), _snapshot_schema)
        )
    # Strict snapshot validation (F-20). Two-stage: inspect version/earning
    # event first, then run complete mandatory validation whenever the snapshot
    # is required or represents an On Payment agreement.
    _allowed_contributor_sources = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")
    _allowed_earning_events = ("On Invoice Submit", "On Payment", "On Delivery")
    _run_mandatory = required or (parsed.get("earning_event") == "On Payment")
    # schema_version
    _sv = parsed.get("schema_version", None)
    if _sv is None:
        if _run_mandatory:
            frappe.throw(_("Commission attribution snapshot for {0} is missing schema_version.").format(getattr(doc, "name", None)))
    elif _sv not in (2, 3, 4, 5, 6):
        if _run_mandatory:
            frappe.throw(_("Unsupported commission attribution snapshot schema_version {0} for {1}.").format(_sv, getattr(doc, "name", None)))
    # earning_event
    if "earning_event" in parsed and parsed.get("earning_event") is not None:
        if parsed.get("earning_event") not in _allowed_earning_events:
            if _run_mandatory:
                frappe.throw(_("Invalid earning_event in snapshot for {0}.").format(getattr(doc, "name", None)))
            return None
    elif _run_mandatory:
        frappe.throw(_("Commission attribution snapshot for {0} is missing earning_event.").format(getattr(doc, "name", None)))
    # contributor_source (F-20). Normalize legacy/invalid values instead of
    # rejecting the whole snapshot. Existing snapshots may carry a missing,
    # empty, or legacy contributor_source (e.g. from an older schema). Default
    # to Sales Invoice Sales Team (do not infer from the frozen contributor
    # list) so downstream generation and target-progress reconciliation can
    # proceed. This keeps the fail-closed contract for genuinely corrupt
    # payloads while not blocking invoices whose only defect is a stale
    # contributor_source.
    if "contributor_source" not in parsed or parsed.get("contributor_source") is None:
        parsed.setdefault("contributor_source", None)
    _cs = parsed.get("contributor_source")
    if _cs not in _allowed_contributor_sources:
        # Default to Sales Invoice Sales Team; do not infer Plan Contributors
        # from the mere presence of contributor rows. Flag the record as
        # ambiguous/legacy so downstream engines do not silently reuse its old
        # contributor list as an authoritative invoice Sales Team allocation.
        _inferred = "Sales Invoice Sales Team"
        # Preserve the original invalid/missing contributor_source value so
        # audits and migration review can see what was replaced.
        parsed["_original_contributor_source"] = _cs
        frappe.logger().debug(
            "Normalizing invalid/missing contributor_source {0!r} to {1!r} in snapshot for {2}; "
            "record flagged as ambiguous legacy (contributors not reused).".format(
                _cs, _inferred, getattr(doc, "name", None)
            )
        )
        parsed["contributor_source"] = _inferred
        parsed["_ambiguous_legacy"] = True
        _cs = _inferred
    # plan
    if "plan" in parsed:
        _pl = parsed.get("plan")
        if _pl is None:
            if _run_mandatory:
                frappe.throw(_("Commission attribution snapshot for {0} is missing plan.").format(getattr(doc, "name", None)))
            return None
    # invoice_partner_rate
    if "invoice_partner_rate" in parsed:
        _r = parsed.get("invoice_partner_rate")
        if _r is None:
            if _run_mandatory:
                frappe.throw(_("Commission attribution snapshot for {0} is missing invoice_partner_rate.").format(getattr(doc, "name", None)))
    # invoice_partner_rate_source
    if "invoice_partner_rate_source" in parsed and parsed.get("invoice_partner_rate_source") is not None:
        if parsed.get("invoice_partner_rate_source") not in ("Sales Invoice", "Sales Partner Master", "Commission Rule"):
            if _run_mandatory:
                frappe.throw(_("Invalid invoice_partner_rate_source in snapshot for {0}.").format(getattr(doc, "name", None)))
            return None
    # invoice_partner_rate_source must be valid when a partner exists
    if parsed.get("invoice_partner") and parsed.get("invoice_partner_rate_source") is None:
        if _run_mandatory:
            frappe.throw(_("Missing invoice_partner_rate_source for partner in snapshot for {0}.").format(getattr(doc, "name", None)))
    # contributors must be a list of dicts
    if "contributors" in parsed:
        _contribs = parsed.get("contributors")
        if _contribs is None:
            _contribs = []
            parsed["contributors"] = _contribs
        if not isinstance(_contribs, list):
            if _run_mandatory:
                frappe.throw(_("contributors in snapshot for {0} must be a list.").format(getattr(doc, "name", None)))
            return None
        for _c in _contribs:
            if not isinstance(_c, dict):
                if _run_mandatory:
                    frappe.throw(_("Each contributor in snapshot for {0} must be an object.").format(getattr(doc, "name", None)))
                return None
    # invoice_partner_rate numeric 0..100
    if "invoice_partner_rate" in parsed and parsed.get("invoice_partner_rate") is not None:
        try:
            _rate = flt(parsed.get("invoice_partner_rate"))
        except Exception:
            _rate = None
        if _rate is None or _rate < 0 or _rate > 100:
            if _run_mandatory:
                frappe.throw(_("Invalid invoice_partner_rate in snapshot for {0}.").format(getattr(doc, "name", None)))
            return None
    # beneficiary mapping presence indicators (F-24)
    for _c in (parsed.get("contributors") or []):
        if isinstance(_c, dict) and "employee" in _c:
            _c.setdefault("employee_mapping_frozen", 1)
        if isinstance(_c, dict) and "supplier" in _c:
            _c.setdefault("supplier_mapping_frozen", 1)
    if "invoice_partner_supplier" in parsed:
        parsed.setdefault("invoice_partner_supplier_mapping_frozen", 1)
    # cost_snapshots (v3/v4). Legacy v2/v3 may be missing or partial; do not fake provenance.
    _csn = parsed.get("cost_snapshots")
    if _csn is None:
        parsed["cost_snapshots"] = {}
    elif not isinstance(_csn, dict):
        if _run_mandatory:
            frappe.throw(_("cost_snapshots in snapshot for {0} must be an object.").format(getattr(doc, "name", None)))
        parsed["cost_snapshots"] = {}
    else:
        _norm = {}
        for _k, _v in _csn.items():
            if not isinstance(_v, dict):
                if _run_mandatory:
                    frappe.throw(
                        _("Cost snapshot for row {0} on {1} is malformed.").format(
                            _k, getattr(doc, "name", None)
                        )
                    )
                continue
            _n = _normalize_cost_snapshot(_v)
            if _n:
                _norm[_k] = _n
            else:
                # Never coerce malformed financial data into a resolved zero.
                # Preserve as invalid so frozen-cost resolution fails closed.
                if _run_mandatory:
                    frappe.throw(
                        _("Cost snapshot for row {0} on {1} is invalid or malformed.").format(
                            _k, getattr(doc, "name", None)
                        )
                    )
                _norm[_k] = {
                    "amount_company": None,
                    "currency": _v.get("currency") if isinstance(_v.get("currency"), str) else None,
                    "source": _v.get("source") if isinstance(_v.get("source"), str) else "frozen_snapshot",
                    "resolution_status": "Error",
                    "reason_code": "invalid_frozen_cost_snapshot",
                    "posting_date": str(_v.get("posting_date")) if _v.get("posting_date") is not None else None,
                    "inputs": _v.get("inputs") if isinstance(_v.get("inputs"), dict) else {"row": _k},
                }
        parsed["cost_snapshots"] = _norm
    # Required payload fields. ``invoice_partner`` is legitimately ``None``
    # when an invoice has no external Sales Partner, so only its key presence
    # is required; the other fields must also carry a non-null value.
    if _run_mandatory:
        for _field in ("schema_version", "earning_event", "contributor_source", "contributors", "invoice_partner", "invoice_partner_rate", "plan"):
            if _field not in parsed:
                frappe.throw(
                    _("Commission attribution snapshot for {0} is incomplete "
                      "(missing {1}).").format(getattr(doc, "name", None), _field)
                )
            if _field != "invoice_partner" and parsed.get(_field) is None:
                frappe.throw(
                    _("Commission attribution snapshot for {0} is incomplete "
                      "(missing {1}).").format(getattr(doc, "name", None), _field)
                )
        # Validate types / consistency.
        if not isinstance(parsed.get("contributors"), list):
            frappe.throw(_("contributors in snapshot for {0} must be a list.").format(getattr(doc, "name", None)))
        if parsed.get("contributor_source") not in _allowed_contributor_sources:
            frappe.throw(_("Invalid contributor_source in snapshot for {0}.").format(getattr(doc, "name", None)))
        if parsed.get("earning_event") not in _allowed_earning_events:
            frappe.throw(_("Invalid earning_event in snapshot for {0}.").format(getattr(doc, "name", None)))
        try:
            _rate = flt(parsed.get("invoice_partner_rate"))
        except Exception:
            _rate = None
        if _rate is None or _rate < 0 or _rate > 100:
            frappe.throw(_("Invalid invoice_partner_rate in snapshot for {0}.").format(getattr(doc, "name", None)))
        # invoice_partner, when present, must reference an existing Sales Partner.
        _ip = parsed.get("invoice_partner")
        if _ip not in (None, ""):
            if not frappe.db.exists("Sales Partner", _ip):
                frappe.throw(
                    _("Invalid Sales Partner in commission attribution snapshot "
                      "for {0}.").format(getattr(doc, "name", None))
                )
        if not parsed.get("plan"):
            frappe.throw(_("Commission attribution snapshot for {0} is missing plan.").format(getattr(doc, "name", None)))
        # P0 Step 4: validate the frozen plan-version reference. A present
        # reference must exist, belong to the snapshot plan, be submitted,
        # match the stamped hash, and be effective at invoice posting;
        # anything else fails closed instead of using the live plan.
        _plan_version_ref = parsed.get("plan_version")
        if _plan_version_ref:
            try:
                validate_plan_version_reference(
                    plan_name=parsed.get("plan"),
                    plan_version=_plan_version_ref,
                    plan_version_hash=parsed.get("plan_version_hash"),
                    on_date=getattr(doc, "posting_date", None),
                )
            except Exception as ex:
                frappe.throw(
                    _("Commission attribution snapshot plan version is invalid for {0}: {1}").format(
                        getattr(doc, "name", None), str(ex)
                    )
                )
        else:
            # Missing reference is only acceptable for pre-cutover legacy
            # documents (posted before the explicit snapshot cutover).
            _cutover = get_snapshot_required_from()
            _doc_date = getattr(doc, "posting_date", None)
            _is_post_cutover = (
                _cutover is None
                or _doc_date is None
                or getdate(_doc_date) >= getdate(_cutover)
            )
            if _is_post_cutover:
                frappe.throw(
                    _("Commission attribution snapshot for {0} is missing plan_version.").format(
                        getattr(doc, "name", None)
                    )
                )
    return parsed


def _resolve_dn_item_origin(dn_item):
    """Return (sales_invoice, si_detail) for a Delivery Note item.

    P0 Step 5: DN commission is generated only from a linked invoice row.
    Items delivered before invoicing (SO-before-SI) have no frozen invoice
    agreement to earn from, so they fail closed instead of falling back to
    the Delivery Note's current customer/plan.
    """
    si_name = getattr(dn_item, "against_sales_invoice", None)
    si_detail = getattr(dn_item, "si_detail", None)
    if not si_name or not si_detail:
        frappe.throw(
            _(
                "Delivery Note item {0} is not linked to a Sales Invoice row "
                "(against_sales_invoice/si_detail missing); commission cannot "
                "be generated without frozen invoice attribution. Split the "
                "Delivery Note or link the item to its invoice."
            ).format(getattr(dn_item, "name", None) or getattr(dn_item, "parent", ""))
        )
    return si_name, si_detail


def _prorate_frozen_cost(cost_snapshot, dn_item, si_detail, company_currency=None):
    """Prorate a frozen SI-row cost snapshot to a DN item's delivered qty.

    The frozen amount covers the full invoiced row quantity; DN items may
    deliver part of that row, across one or several Delivery Notes. Missing
    or malformed snapshots fail closed (never live COGS). Unresolved/Error
    snapshots pass through unchanged so the caller's require_frozen path
    fails closed with its standard message.
    """
    normalized = _normalize_cost_snapshot(cost_snapshot, expected_currency=company_currency)
    if normalized is None:
        frappe.throw(
            _(
                "Delivery Note {0}: missing or malformed frozen cost snapshot "
                "for Sales Invoice row {1}; Gross Profit commission cannot "
                "be generated from live cost."
            ).format(
                getattr(dn_item, "parent", None) or getattr(dn_item, "name", None),
                si_detail,
            )
        )
    if normalized.get("resolution_status") != "Resolved":
        return normalized
    si_row = frappe.db.get_value(
        "Sales Invoice Item", si_detail, ["qty", "stock_qty"], as_dict=True
    )
    if not si_row:
        frappe.throw(
            _("Sales Invoice row {0} not found; cannot prorate frozen cost.").format(si_detail)
        )
    si_qty = flt(si_row.get("stock_qty")) or flt(si_row.get("qty"))
    dn_qty = flt(getattr(dn_item, "stock_qty", None)) or flt(getattr(dn_item, "qty", 0))
    if si_qty <= 0:
        frappe.throw(
            _(
                "Cannot prorate frozen cost for Sales Invoice row {0}: "
                "invoiced quantity is not positive."
            ).format(si_detail)
        )
    ratio = dn_qty / si_qty
    prorated = dict(normalized)
    prorated["amount_company"] = flt(normalized.get("amount_company") * ratio, 6)
    inputs = dict(normalized.get("inputs") or {})
    inputs["dn_proration"] = {"dn_qty": dn_qty, "si_qty": si_qty, "ratio": flt(ratio, 6)}
    prorated["inputs"] = inputs
    return prorated


def _build_dn_item_context(si_name, delivery_note):
    """Load the frozen attribution/plan context for one originating invoice.

    VALID snapshots execute the frozen Plan Version config. Pre-cutover
    LEGACY snapshots with a plan use the live plan named in the snapshot;
    LEGACY documents without any snapshot use the live invoice attribution
    (pre-existing legacy behavior, pre-cutover only).
    """
    # Item-level (v7) invoices are executed from their frozen per-item
    # components; the legacy loader rejects them by design. A corrupt v7
    # snapshot propagates and never falls back to live attribution.
    _si_doc_for_v7 = frappe.get_doc("Sales Invoice", si_name)
    _v7_snapshot = load_item_attribution_snapshot(_si_doc_for_v7)
    if _v7_snapshot:
        return {"si_name": si_name, "v7_snapshot": _v7_snapshot}

    res = resolve_frozen_attribution("Sales Invoice", si_name)
    status = res.get("status")
    if status not in ("VALID", "LEGACY_NO_SNAPSHOT"):
        frappe.throw(
            _(
                "Delivery Note {0}: frozen attribution for Sales Invoice {1} "
                "is {2} ({3})."
            ).format(
                getattr(delivery_note, "name", None),
                si_name,
                status,
                res.get("message") or "",
            )
        )
    snapshot = res.get("snapshot") if isinstance(res.get("snapshot"), dict) else {}
    if snapshot.get("_ambiguous_legacy"):
        frappe.throw(
            _(
                "Commission attribution snapshot for {0} is ambiguous. "
                "Review and resolve the historical attribution before "
                "generating commission entries."
            ).format(si_name)
        )

    plan_version = res.get("plan_version")
    frozen_plan = None
    live_plan = None
    si_doc = None
    if status == "VALID":
        try:
            config = get_plan_version_config(plan_version)
        except PlanVersionValidationError as ex:
            frappe.throw(
                _(
                    "Delivery Note {0}: frozen plan version for Sales Invoice "
                    "{1} is invalid: {2}"
                ).format(getattr(delivery_note, "name", None), si_name, str(ex))
            )
        if not config:
            frappe.throw(
                _(
                    "Delivery Note {0}: frozen plan version {1} config is "
                    "missing for Sales Invoice {2}."
                ).format(getattr(delivery_note, "name", None), plan_version, si_name)
            )
        # The frozen config carries every calculation input, including the
        # fixed commission currency and target rows; never read them live.
        frozen_plan = plan_namespace_from_config(config)
        live_plan = None
    elif snapshot.get("plan"):
        try:
            frozen_plan = frappe.get_doc("Commission Plan", snapshot["plan"])
        except Exception as ex:
            frappe.throw(
                _(
                    "Frozen Commission Plan {0} could not be loaded for {1}: {2}"
                ).format(snapshot["plan"], si_name, str(ex))
            )
        live_plan = frozen_plan
    else:
        si_doc = frappe.get_doc("Sales Invoice", si_name)
        if cint(getattr(si_doc, "docstatus", 0)) != 1:
            frappe.throw(
                _(
                    "Delivery Note {0}: originating Sales Invoice {1} is not "
                    "submitted."
                ).format(getattr(delivery_note, "name", None), si_name)
            )
        frozen_plan = _resolve_plan(
            getattr(si_doc, "customer", None),
            getattr(si_doc, "customer_group", None),
            getattr(si_doc, "territory", None),
            getattr(si_doc, "company", None),
            getattr(si_doc, "posting_date", None),
        )
        if not frozen_plan:
            frappe.throw(
                _(
                    "Delivery Note {0}: could not resolve Commission Plan for "
                    "Sales Invoice {1}."
                ).format(getattr(delivery_note, "name", None), si_name)
            )
        live_plan = frozen_plan

    earning_event = (
        snapshot.get("earning_event")
        or getattr(frozen_plan, "earning_event", None)
        or "On Invoice Submit"
    )
    _plan_bt = getattr(frozen_plan, "beneficiary_type", "Sales Person") or "Sales Person"
    allow_internal = _plan_bt in ("Sales Person", "Both")
    allow_external = _plan_bt in ("Sales Partner", "Both")

    contributor_source = (
        snapshot.get("contributor_source")
        or getattr(frozen_plan, "contributor_source", None)
        or ""
    )
    if contributor_source not in (
        "Plan Contributors",
        "Sales Invoice Sales Team",
        "No Internal Contributors",
    ):
        contributor_source = "Sales Invoice Sales Team"

    reps_raw = []
    if snapshot.get("contributors") is not None:
        reps_raw = list(snapshot.get("contributors") or [])
    elif contributor_source == "Plan Contributors":
        for pc in (getattr(frozen_plan, "contributors", None) or []):
            _pc_type = getattr(pc, "contributor_type", "Sales Person") or "Sales Person"
            _pool = getattr(pc, "pool_code", None) or "INTERNAL_SALES"
            if _pc_type == "Sales Partner" and _pool == "INTERNAL_SALES":
                _pool = "EXTERNAL_PARTNER"
            reps_raw.append(
                {
                    "sales_person": getattr(pc, "sales_person", None),
                    "sales_partner": getattr(pc, "sales_partner", None),
                    "contributor_type": _pc_type,
                    "allocated_percentage": flt(getattr(pc, "split_percentage", 100.0)),
                    "commission_rate": flt(getattr(pc, "commission_rate", 0)),
                    "pool_code": _pool,
                    "employee": None,
                    "_from_plan": True,
                }
            )
    elif contributor_source == "Sales Invoice Sales Team":
        if si_doc is None:
            si_doc = frappe.get_doc("Sales Invoice", si_name)
        _team = si_doc.get("sales_team") if hasattr(si_doc, "get") else getattr(si_doc, "sales_team", None)
        for st in (_team or []):
            reps_raw.append(
                {
                    "sales_person": getattr(st, "sales_person", None),
                    "sales_partner": None,
                    "contributor_type": "Sales Person",
                    "allocated_percentage": flt(getattr(st, "allocated_percentage", 0)),
                    "commission_rate": flt(getattr(st, "commission_rate", 0)),
                    "pool_code": "INTERNAL_SALES",
                    "_from_plan": False,
                }
            )

    def _rep_value(rep, fieldname):
        if isinstance(rep, dict):
            return rep.get(fieldname)
        return getattr(rep, fieldname, None)

    plan_partner_beneficiaries = set()
    for _rep in reps_raw:
        if (_rep_value(_rep, "contributor_type") or "Sales Person") == "Sales Partner":
            _partner_name = _rep_value(_rep, "sales_partner")
            if _partner_name:
                plan_partner_beneficiaries.add(_partner_name)

    contributors = []
    for _rep in reps_raw:
        _ctype = _rep_value(_rep, "contributor_type") or "Sales Person"
        if _ctype == "Sales Partner":
            if not allow_external or not _rep_value(_rep, "sales_partner"):
                continue
            contributors.append(_rep)
            continue
        if _ctype != "Sales Person":
            continue
        if not allow_internal:
            continue
        if _is_sales_person_group(_rep_value(_rep, "sales_person")):
            frappe.logger("sales_commission_management").warning(
                "Excluded group sales person '%s' from commission generation for %s",
                _rep_value(_rep, "sales_person"),
                si_name,
            )
            continue
        contributors.append(_rep)

    external_partner = None
    partner_rate = None
    partner_rate_source = None
    partner_supplier = None
    partner_supplier_present = False
    if "invoice_partner" in snapshot:
        external_partner = snapshot.get("invoice_partner")
        if "invoice_partner_rate" in snapshot:
            partner_rate = flt(snapshot.get("invoice_partner_rate"))
            partner_rate_source = snapshot.get("invoice_partner_rate_source")
        if "invoice_partner_supplier" in snapshot:
            partner_supplier = snapshot.get("invoice_partner_supplier")
            partner_supplier_present = True
    elif not snapshot:
        if si_doc is None:
            si_doc = frappe.get_doc("Sales Invoice", si_name)
        external_partner = getattr(si_doc, "sales_partner", None)
        partner_rate = getattr(si_doc, "commission_rate", None)
        if partner_rate is not None:
            partner_rate_source = "Sales Invoice"
            if external_partner:
                try:
                    _master_rate = frappe.get_cached_value(
                        "Sales Partner", external_partner, "commission_rate"
                    )
                except Exception:
                    _master_rate = None
                if _master_rate is not None and flt(partner_rate) == flt(_master_rate):
                    partner_rate_source = "Sales Partner Master"
        elif external_partner:
            partner_rate = flt(
                frappe.get_cached_value("Sales Partner", external_partner, "commission_rate") or 0
            )
            partner_rate_source = "Sales Partner Master"
    if partner_rate is None:
        partner_rate = 0.0
    partner_rate = flt(partner_rate)
    if partner_rate_source is None and external_partner and partner_rate:
        partner_rate_source = "Sales Partner Master"

    return {
        "si_name": si_name,
        "status": status,
        "snapshot": snapshot,
        "plan_version": plan_version,
        "plan_name": getattr(frozen_plan, "name", None) or snapshot.get("plan"),
        "frozen_plan": frozen_plan,
        "live_plan": live_plan,
        "earning_event": earning_event,
        "contributor_source": contributor_source,
        "contributors": contributors,
        "allow_internal": allow_internal,
        "allow_external": allow_external,
        "external_partner": external_partner,
        "partner_rate": partner_rate,
        "partner_rate_source": partner_rate_source,
        "partner_supplier": partner_supplier,
        "partner_supplier_present": partner_supplier_present,
        "plan_partner_beneficiaries": plan_partner_beneficiaries,
    }


def _dn_group_state(states, ctx, delivery_note):
    """Per-(plan, version) slab/target/currency state for DN generation."""
    key = (ctx.get("plan_name"), ctx.get("plan_version"))
    if key in states:
        return states[key]
    plan = ctx["frozen_plan"]
    _validate_plan_target_consistency(plan)
    company_currency = _company_currency(delivery_note.company)
    txn_currency = getattr(delivery_note, "currency", None) or company_currency
    exchange_rate = flt(getattr(delivery_note, "conversion_rate", 1)) or 1.0
    commission_currency, commission_to_company_rate = _resolve_commission_currency(
        plan, delivery_note, company_currency, txn_currency, exchange_rate
    )
    state = {
        "plan": plan,
        "slabs": getattr(plan, "slabs", None) or [],
        "slab_method": getattr(plan, "slab_calculation_method", None) or "Progressive",
        # All plan inputs (targets, UOM, currency) come from the frozen
        # version; the live plan is never consulted in this path.
        "target_value": _plan_target_value(plan),
        "db_cumulative": _plan_cumulative_metric(
            plan, delivery_note.company, getattr(delivery_note, "posting_date", None)
        ),
        "running": [0.0],
        "fixed_applied": set(),
        "company_currency": company_currency,
        "txn_currency": txn_currency,
        "exchange_rate": exchange_rate,
        "commission_currency": commission_currency,
        "commission_to_company_rate": commission_to_company_rate,
        "quantity_uom": _plan_quantity_target_uom(plan),
    }
    states[key] = state
    return state


def _plans_matching_item_other_than(doc, winning_plan, item):
    """Applicable plans (other than the winner) that have a rule for the item.

    The legacy engine resolves one plan per document; an item that belongs to
    another applicable plan would otherwise earn nothing silently.
    """
    plans = get_applicable_commission_plans(
        getattr(doc, "customer", None),
        getattr(doc, "customer_group", None),
        getattr(doc, "territory", None),
        getattr(doc, "company", None),
        getattr(doc, "posting_date", None),
    )
    winning_name = getattr(winning_plan, "name", None)
    others = []
    for candidate in plans or []:
        name = (
            candidate.get("name")
            if isinstance(candidate, dict)
            else getattr(candidate, "name", None)
        )
        if not name or name == winning_name:
            continue
        # Always load the full plan: frappe._dict rows from get_all return
        # None for missing attributes, so hasattr() cannot tell a full plan
        # payload from a name-only row.
        plan_doc = frappe.get_doc("Commission Plan", name)
        if _match_rule(
            plan_doc, getattr(item, "item_code", None), getattr(item, "item_group", None)
        ):
            others.append(name)
    return others


def _assert_item_not_owned_by_other_plan(doc, winning_plan, item):
    """Fail closed instead of silently skipping a cross-plan item."""
    other_plans = _plans_matching_item_other_than(doc, winning_plan, item)
    if not other_plans:
        return
    frappe.throw(
        _(
            "{0} {1}: item {2} matches Commission Plan(s) {3}, but the document "
            "resolved to {4}. Split the document or enable item-level "
            "attribution; no commission was generated for this item."
        ).format(
            getattr(doc, "doctype", ""),
            getattr(doc, "name", ""),
            getattr(item, "item_code", None),
            ", ".join(sorted(other_plans)),
            getattr(winning_plan, "name", None),
        )
    )


def _resolve_eligible_commission_rule(plan, item):
    """Rule matching + item-level eligibility for a live plan.

    One definition of eligibility (grant_commission exclusion, free-item
    inclusion, ...) shared by legacy generation paths and target
    qualification. The v7 executor deliberately does NOT use this: it takes
    the rule from the frozen Plan Version component instead of re-resolving
    against the live plan.
    """
    rule = _match_rule(
        plan, getattr(item, "item_code", None), getattr(item, "item_group", None)
    )
    if not rule:
        return None
    if _should_skip_item_for_rule(item, rule):
        return None
    return rule


def _should_skip_item_for_rule(item, rule):
    """Shared per-item rule eligibility (invoice, DN and item-level paths).

    Mirrors the legacy generator: an item excluded from commission by the
    rule's grant_commission policy, or a free item when the rule does not
    include free items, never earns.
    """
    # frappe._dict yields None for missing keys, so getattr defaults are not
    # applied; normalize explicitly to the DocType defaults.
    _exclude_zero = getattr(rule, "exclude_if_grant_commission_zero", None)
    if _exclude_zero is None:
        _exclude_zero = 1
    if _exclude_zero and not getattr(item, "grant_commission", 1):
        return True
    _include_free = getattr(rule, "include_free_items", None) or 0
    if (
        not _include_free
        and flt(getattr(item, "rate", None) or getattr(item, "price_list_rate", None) or 0) == 0
    ):
        if flt(getattr(item, "net_amount", 0)) == 0:
            return True
    return False


def _compute_component_amounts(
    doc,
    item,
    plan,
    rule,
    state,
    *,
    cost_snapshot=None,
    cost_result=None,
    require_frozen_cost=False,
    fixed_key=None,
    payment_entry=None,
):
    """Shared per-item component calculation (invoice, DN and v7 paths).

    ``state`` carries the plan-group calculation context (slabs, target
    value, cumulative metric, running metric, fixed-per-invoice set,
    quantity UOM, commission conversion rate). The item's own matching target
    row overrides the plan-wide target value/UOM when one exists. Returns
    None when the component earns nothing.
    """
    # Target independence: an item matching a specific target row uses that
    # row's own denominator and UOM instead of the plan-wide aggregate.
    _item_target_uom = _plan_quantity_target_uom(plan, item=item) or state.get("quantity_uom")
    _item_target_value = _plan_target_value(plan, item=item)

    basis_name, basis_company, basis_txn, source_qty, source_uom, cost_result = _calculate_basis(
        item,
        rule,
        doc,
        target_uom=_item_target_uom,
        cost_snapshot=cost_snapshot,
        require_frozen_cost=require_frozen_cost,
        allow_live_cost=not require_frozen_cost,
        cost_result=cost_result,
    )
    if basis_company <= 0:
        return None

    target_delta = _target_metric_current_delta(
        plan,
        item,
        doc,
        source_qty,
        target_uom=_item_target_uom,
        cost_snapshot=cost_snapshot,
        require_frozen_cost=require_frozen_cost,
        allow_live_cost=not require_frozen_cost,
        cost_result=cost_result,
        payment_entry=payment_entry,
    )
    # Cumulative progress is kept per resolved target identity: two items of
    # the same plan but different targets must never share a numerator (their
    # target values and UOMs can differ). Falls back to the plan-group state
    # when the item has no matching target row.
    _target_row = _resolve_target_for_item(plan, item)
    if _target_row is not None:
        _target_state_key = getattr(_target_row, "name", None) or "__target__"
        _per_target = state.setdefault("target_progress", {})
        if _target_state_key not in _per_target:
            _per_target[_target_state_key] = {
                "running": [0.0],
                "db_cumulative": _plan_cumulative_metric(
                    plan,
                    getattr(doc, "company", None),
                    getattr(doc, "posting_date", None),
                    payment_entry=payment_entry,
                    target=_target_row,
                ),
            }
        _running_metric = _per_target[_target_state_key]["running"]
        _target_db_cumulative = _per_target[_target_state_key]["db_cumulative"]
    else:
        _running_metric = state["running"]
        _target_db_cumulative = state["db_cumulative"]

    # Target attainment advances once per originating item and plan-group
    # state, even when several stack groups of the same plan/version match the
    # same item. Otherwise slab attainment would count the item twice.
    _target_key = (
        getattr(doc, "doctype", None),
        getattr(doc, "name", None),
        getattr(item, "name", None),
    )
    _contributed = state.setdefault("target_contributed", set())
    if _target_key in _contributed:
        target_delta = 0.0
    else:
        _contributed.add(_target_key)

    calc_method = getattr(rule, "calculation_method", None) or "Percentage"
    item_commission = 0.0
    selected_slab_rate = 0.0
    prev_att = 0.0
    after_att = 0.0

    if calc_method == "Fixed Per Unit":
        item_commission = flt(getattr(rule, "fixed_amount", 0)) * flt(item.qty)
    elif calc_method == "Fixed Per Line":
        item_commission = flt(getattr(rule, "fixed_amount", 0))
    elif calc_method == "Fixed Per Invoice":
        if fixed_key not in state["fixed_applied"]:
            item_commission = flt(getattr(rule, "fixed_amount", 0))
            state["fixed_applied"].add(fixed_key)
    elif getattr(rule, "use_slabs", 0) and state["slabs"]:
        _target_basis = _METRIC_TO_BASIS.get(getattr(plan, "target_metric", None))
        _rule_basis = (
            getattr(rule, "basis", None)
            or getattr(rule, "calculation_basis", None)
            or "Net Total"
        )
        if _target_basis and _rule_basis != _target_basis:
            frappe.log_error(
                "Commission Rule {0} uses basis '{1}' but Commission Plan "
                "target metric '{2}' maps to basis '{3}'. Slab attainment "
                "uses the target metric independently.".format(
                    getattr(rule, "name", None) or getattr(rule, "rule_code", None),
                    _rule_basis,
                    getattr(plan, "target_metric", None),
                    _target_basis,
                ),
                "Commission Slab Basis Mismatch",
            )
        if _item_target_value and _item_target_value > 0:
            prev_att = (
                (_target_db_cumulative + _running_metric[0]) / _item_target_value * 100.0
            )
            after_att = (
                (_target_db_cumulative + _running_metric[0] + target_delta)
                / _item_target_value
                * 100.0
            )
        selected_slab_rate = _selected_slab_rate(state["slabs"], state["slab_method"], after_att)
        item_commission = _calculate_slab_amount(
            basis_company,
            state["slabs"],
            state["slab_method"],
            attainment_pct=after_att,
            prev_attainment_pct=prev_att,
            target_value=_item_target_value,
        )
    else:
        rate = flt(getattr(rule, "rate_percentage", 0))
        if rate == 0 and not flt(getattr(rule, "fixed_amount", 0)):
            if getattr(rule, "basis", None) in ("Net Total", "Gross Profit", "Net Profit"):
                return None
        item_commission = basis_company * (rate / 100.0)
        if flt(getattr(rule, "fixed_amount", 0)):
            item_commission += flt(getattr(rule, "fixed_amount", 0)) * flt(item.qty)

    is_quantity_target = getattr(plan, "target_metric", None) == "Quantity"
    if item_commission <= 0 and not getattr(rule, "allow_negative_basis", 0):
        if not is_quantity_target:
            return None
    if not (item_commission <= 0 and is_quantity_target):
        item_commission = _apply_floor_cap(item_commission, rule)
    commission_to_company_rate = state.get("commission_to_company_rate")
    if commission_to_company_rate and commission_to_company_rate != 1.0:
        item_commission = flt(item_commission) / commission_to_company_rate

    _running_metric[0] += flt(target_delta)

    return {
        "basis_name": basis_name,
        "basis_company": basis_company,
        "basis_txn": basis_txn,
        "source_qty": source_qty,
        "source_uom": source_uom,
        "cost_result": cost_result,
        "item_commission": item_commission,
        "selected_slab_rate": selected_slab_rate,
        "prev_att": prev_att,
        "after_att": after_att,
    }


def _merge_contributor_allocations(contributors):
    """Merge contributors that would produce the same Commission Entry.

    Entry identity is (component, beneficiary type, beneficiary, pool). Two
    rows for one beneficiary (for example a partner as Hunter and as Account
    Manager) would otherwise insert once: ``_insert_entry`` returns the
    existing entry for the second row and its share is silently lost. Splits
    are added; the commission rate is weighted by split so legacy rate-based
    amounts are preserved.
    """
    def _value(rep, fieldname):
        return rep.get(fieldname) if isinstance(rep, dict) else getattr(rep, fieldname, None)

    merged = {}
    order = []
    for rep in contributors or []:
        ctype = _value(rep, "contributor_type") or "Sales Person"
        beneficiary_type = "Sales Partner" if ctype == "Sales Partner" else "Sales Person"
        beneficiary = (
            _value(rep, "sales_partner")
            if beneficiary_type == "Sales Partner"
            else _value(rep, "sales_person")
        )
        if not beneficiary:
            continue
        pool = _value(rep, "pool_code") or (
            "EXTERNAL_PARTNER" if beneficiary_type == "Sales Partner" else "INTERNAL_SALES"
        )
        key = (beneficiary_type, beneficiary, pool)
        if key not in merged:
            merged[key] = {
                "sales_person": _value(rep, "sales_person")
                if beneficiary_type == "Sales Person"
                else None,
                "sales_partner": _value(rep, "sales_partner")
                if beneficiary_type == "Sales Partner"
                else None,
                "contributor_type": ctype,
                "allocated_percentage": 0.0,
                "pool_code": pool,
                "employee": _value(rep, "employee"),
                "_rate_weight": 0.0,
            }
            order.append(key)
        row = merged[key]
        pct = flt(_value(rep, "allocated_percentage"))
        row["allocated_percentage"] += pct
        row["_rate_weight"] += flt(_value(rep, "commission_rate")) * pct
    out = []
    for key in order:
        row = merged[key]
        total = flt(row["allocated_percentage"])
        rate_weight = row.pop("_rate_weight")
        row["commission_rate"] = (rate_weight / total) if total else 0.0
        out.append(row)
    return out


def process_delivery_note_item(
    delivery_note,
    dn_item,
    originating_sales_invoice,
    frozen_attribution,
    frozen_plan,
    _state=None,
):
    """Generate commission for one DN item from its invoice's frozen agreement.

    ``frozen_attribution`` is the context built by ``_build_dn_item_context``
    for the originating invoice; ``frozen_plan`` is its plan (Plan Version
    namespace for VALID snapshots, live plan doc for LEGACY). Items whose
    frozen earning event is not On Delivery earn nothing here.
    """
    ctx = frozen_attribution
    _origin_si, si_detail = _resolve_dn_item_origin(dn_item)
    if _origin_si != originating_sales_invoice:
        frappe.throw(
            _(
                "Delivery Note item {0} links to Sales Invoice {1}, not {2}."
            ).format(getattr(dn_item, "name", None), _origin_si, originating_sales_invoice)
        )
    if ctx.get("v7_snapshot"):
        # Execute this invoice row's frozen On Delivery components. The
        # invoice row is identified by si_detail, never by item_code/qty.
        _snap = ctx["v7_snapshot"]
        _row = (_snap.get("items") or {}).get(si_detail)
        if _row is None:
            frappe.throw(
                _(
                    "Delivery Note item {0}: originating Sales Invoice {1} row "
                    "{2} has no frozen item attribution."
                ).format(getattr(dn_item, "name", None), originating_sales_invoice, si_detail)
            )
        if _row.get("resolution_status") != "Resolved":
            return
        _cost_snapshot = _row.get("cost_snapshot")
        if _cost_snapshot is not None:
            # The frozen cost covers the full invoice row; a partial delivery
            # must only carry its share (basis AND recorded COGS).
            _cost_snapshot = _prorate_frozen_cost(
                _cost_snapshot,
                dn_item,
                si_detail,
                _company_currency(getattr(delivery_note, "company", None)),
            )
        _states = _state if _state is not None else {}
        _config_cache = _states.setdefault("__config_cache__", {})
        for _component in _row.get("components") or []:
            if _component.get("earning_event") != "On Delivery":
                continue
            _execute_frozen_component(
                delivery_note,
                dn_item,
                _component,
                _states,
                _config_cache,
                _cost_snapshot,
                fixed_key_base=originating_sales_invoice,
                fixed_identity_doctype="Sales Invoice",
                original_invoice_override=originating_sales_invoice,
            )
        return
    if ctx.get("earning_event") != "On Delivery":
        return

    states = _state if _state is not None else {}
    state = _dn_group_state(states, ctx, delivery_note)
    plan = frozen_plan
    company_currency = state["company_currency"]
    txn_currency = state["txn_currency"]
    exchange_rate = state["exchange_rate"]
    commission_currency = state["commission_currency"]
    commission_to_company_rate = state["commission_to_company_rate"]
    slabs = state["slabs"]
    slab_method = state["slab_method"]

    rule = _match_rule(plan, dn_item.item_code, dn_item.item_group)
    if not rule:
        return
    if _should_skip_item_for_rule(dn_item, rule):
        return

    _basis_static = (
        getattr(rule, "basis", None)
        or getattr(rule, "calculation_basis", None)
        or "Net Total"
    )
    _needs_gp_cost = (_basis_static == "Gross Profit") or (
        getattr(plan, "target_metric", None) == "Gross Profit"
    )
    _prorated_cost = None
    _cost_result = None
    if _needs_gp_cost:
        _raw_cost = (ctx["snapshot"].get("cost_snapshots") or {}).get(si_detail)
        _prorated_cost = _prorate_frozen_cost(
            _raw_cost, dn_item, si_detail, company_currency
        )
        _cost_result = _resolve_cost_for_item(
            dn_item,
            delivery_note,
            company_currency,
            cost_snapshot=_prorated_cost,
            require_frozen=True,
            allow_live=False,
        )

    calc_method = getattr(rule, "calculation_method", None) or "Percentage"
    # Guard per originating invoice + rule: two invoices sharing one plan
    # version and rule must each earn their own fixed amount.
    _fixed_key = (
        (originating_sales_invoice, getattr(rule, "name", None))
        if calc_method == "Fixed Per Invoice"
        else None
    )
    _calc = _compute_component_amounts(
        delivery_note,
        dn_item,
        plan,
        rule,
        state,
        cost_snapshot=_prorated_cost,
        cost_result=_cost_result,
        require_frozen_cost=_needs_gp_cost,
        fixed_key=_fixed_key,
    )
    if not _calc:
        return
    basis_name = _calc["basis_name"]
    basis_company = _calc["basis_company"]
    basis_txn = _calc["basis_txn"]
    source_qty = _calc["source_qty"]
    source_uom = _calc["source_uom"]
    _cost_result = _calc["cost_result"]
    item_commission = _calc["item_commission"]
    _selected_slab_rate_val = _calc["selected_slab_rate"]
    _prev_att_item = _calc["prev_att"]
    _after_att_item = _calc["after_att"]
    _fixed_identity = None
    if _fixed_key is not None:
        _fixed_identity = {
            "doctype": "Sales Invoice",
            "name": originating_sales_invoice,
            "row": "FixedPerInvoice|{0}".format(getattr(rule, "name", None) or ""),
        }

    _is_quantity_target = getattr(plan, "target_metric", None) == "Quantity"
    _effective_external = ctx["external_partner"] if ctx["allow_external"] else None
    if not ctx["contributors"] and not _effective_external:
        return

    for rep in _merge_contributor_allocations(ctx["contributors"]):
        def _rep_get(fieldname, _rep=rep):
            return _rep.get(fieldname) if isinstance(_rep, dict) else getattr(_rep, fieldname, None)

        _ctype = _rep_get("contributor_type") or "Sales Person"
        if _ctype == "Sales Partner":
            if not ctx["allow_external"]:
                continue
            beneficiary_type = "Sales Partner"
            beneficiary = _rep_get("sales_partner")
        else:
            if not ctx["allow_internal"]:
                continue
            beneficiary_type = "Sales Person"
            beneficiary = _rep_get("sales_person")
        split_share = (flt(_rep_get("allocated_percentage") or 0)) / 100.0
        if split_share <= 0:
            continue
        _rate_override = None
        if _ctype == "Sales Partner":
            # Mirror the legacy Sales Invoice partner branch: a partner earns
            # from its own frozen rate, not from the internal rule rate.
            _rate_override = flt(_rep_get("commission_rate"))
            if _rate_override <= 0 and not flt(getattr(rule, "fixed_amount", 0)):
                _rate_override = flt(
                    getattr(rule, "rate_percentage", 0) or getattr(rule, "rate", 0)
                )
            rep_commission = basis_company * (_rate_override / 100.0) * split_share
            if flt(getattr(rule, "fixed_amount", 0)):
                rep_commission += (
                    flt(getattr(rule, "fixed_amount", 0)) * flt(dn_item.qty) * split_share
                )
            if commission_to_company_rate and commission_to_company_rate != 1.0:
                rep_commission = flt(rep_commission) / commission_to_company_rate
            rep_commission = _apply_floor_cap(rep_commission, rule)
            if (
                rep_commission <= 0
                and not flt(getattr(rule, "fixed_amount", 0))
                and not _is_quantity_target
            ):
                continue
        else:
            rep_commission = item_commission * split_share
            if rep_commission <= 0 and not _is_quantity_target:
                continue
        if not beneficiary:
            continue
        _insert_entry(
            delivery_note,
            plan,
            rule,
            dn_item,
            beneficiary_type,
            beneficiary,
            _rep_get("pool_code")
            or ("EXTERNAL_PARTNER" if _ctype == "Sales Partner" else "INTERNAL_SALES"),
            basis_name,
            basis_company,
            basis_txn,
            source_qty,
            source_uom,
            rep_commission,
            split_share,
            company_currency,
            txn_currency,
            exchange_rate,
            commission_currency=commission_currency,
            commission_to_company_rate=commission_to_company_rate,
            selected_slab_rate=_selected_slab_rate_val,
            attainment_before_pct=_prev_att_item,
            attainment_after_pct=_after_att_item,
            commission_rate_override=_rate_override,
            commission_rate_source="Plan Contributor" if _rate_override is not None else None,
            employee_override=_rep_get("employee"),
            employee_override_present=_ctype == "Sales Person",
            cost_snapshot=_prorated_cost,
            cost_result=_cost_result,
            event_identity=_fixed_identity,
            original_invoice_override=originating_sales_invoice,
        )

    # Independent external Sales Partner pass for this item (per-invoice
    # frozen partner/rate from the originating SI snapshot).
    if (
        ctx["allow_external"]
        and ctx["external_partner"]
        and ctx["external_partner"] not in ctx["plan_partner_beneficiaries"]
        and flt(ctx["partner_rate"]) > 0
    ):
        partner_commission = basis_company * (flt(ctx["partner_rate"]) / 100.0)
        if commission_to_company_rate and commission_to_company_rate != 1.0:
            partner_commission = flt(partner_commission) / commission_to_company_rate
        partner_commission = _apply_floor_cap(partner_commission, rule)
        if partner_commission > 0:
            _insert_entry(
                delivery_note,
                plan,
                rule,
                dn_item,
                "Sales Partner",
                ctx["external_partner"],
                "EXTERNAL_PARTNER",
                basis_name,
                basis_company,
                basis_txn,
                source_qty,
                source_uom,
                partner_commission,
                1.0,
                company_currency,
                txn_currency,
                exchange_rate,
                commission_currency=commission_currency,
                commission_to_company_rate=commission_to_company_rate,
                selected_slab_rate=0.0,
                attainment_before_pct=0.0,
                attainment_after_pct=0.0,
                commission_rate_override=flt(ctx["partner_rate"]),
                commission_rate_source=ctx["partner_rate_source"] or "Sales Partner Master",
                supplier_override=ctx["partner_supplier"],
                supplier_override_present=ctx["partner_supplier_present"],
                cost_snapshot=_prorated_cost,
                cost_result=_cost_result,
                event_identity=_fixed_identity,
                original_invoice_override=originating_sales_invoice,
            )


def process_delivery_note(doc):
    """P0 Step 5: per-item DN generation from originating SI frozen agreements."""
    items = getattr(doc, "items", None) or []
    if not items:
        return
    contexts = {}
    states = {}
    for dn_item in items:
        si_name, _si_detail = _resolve_dn_item_origin(dn_item)
        if si_name not in contexts:
            contexts[si_name] = _build_dn_item_context(si_name, doc)
        ctx = contexts[si_name]
        process_delivery_note_item(
            doc, dn_item, si_name, ctx, ctx.get("frozen_plan"), _state=states
        )


def handle_delivery_note_return(doc, method=None):
    """Proportional clawback for Delivery Note returns (P0 Step 5).

    Mirrors the Sales Invoice return clawback shape but matches DN-sourced
    entries by ``dn_detail`` row and quantities in stock UOM. Fixed-Per-
    Invoice DN entries reverse once, only when the original DN is fully
    returned (cumulatively, across submitted return DNs).
    """
    original_name = getattr(doc, "return_against", None)
    if not original_name:
        return
    if _entries_exist(doc.name, "Delivery Note"):
        return

    frappe.db.sql(
        "SELECT name FROM `tabDelivery Note` WHERE name = %s FOR UPDATE",
        (original_name,),
    )
    original_doc = frappe.get_doc("Delivery Note", original_name)
    if original_doc.docstatus != 1:
        frappe.throw(_("Original Delivery Note must be submitted."))
    if original_doc.company != doc.company:
        frappe.throw(_("Return and original Delivery Note must have the same company."))
    if getattr(original_doc, "customer", None) != getattr(doc, "customer", None):
        frappe.throw(_("Return and original Delivery Note must have the same customer."))

    original_items = {row.name: row for row in (original_doc.items or [])}

    returned_by_row = {}
    for item in (doc.items or []):
        orig_row = getattr(item, "dn_detail", None)
        if not orig_row:
            frappe.throw(
                _(
                    "Delivery Note return {0} item {1} is missing its dn_detail "
                    "link; commission clawback cannot be matched."
                ).format(doc.name, getattr(item, "name", ""))
            )
        if orig_row not in original_items:
            frappe.throw(
                _(
                    "Delivery Note return {0} item {1} references unknown "
                    "original row {2}."
                ).format(doc.name, getattr(item, "name", ""), orig_row)
            )
        rq = abs(flt(getattr(item, "stock_qty", None)) or flt(getattr(item, "qty", 0)))
        returned_by_row[orig_row] = returned_by_row.get(orig_row, 0) + rq

    prior_by_row = {}
    if original_items:
        _prior_rows = frappe.db.sql(
            """
            SELECT dni.dn_detail AS dn_detail, SUM(dni.stock_qty) AS qty
            FROM `tabDelivery Note Item` dni
            INNER JOIN `tabDelivery Note` dn ON dn.name = dni.parent
            WHERE dn.is_return = 1 AND dn.docstatus = 1 AND dn.name != %s
              AND dni.dn_detail IN %s
            GROUP BY dni.dn_detail
            """,
            (doc.name, tuple(original_items.keys())),
            as_dict=True,
        )
        for _r in (_prior_rows or []):
            prior_by_row[_r.get("dn_detail")] = abs(flt(_r.get("qty")))

    def _orig_stock_qty(row):
        return abs(flt(getattr(row, "stock_qty", None)) or flt(getattr(row, "qty", 0)))

    cumulative_by_row = {
        name: prior_by_row.get(name, 0.0) + returned_by_row.get(name, 0.0)
        for name in original_items
    }
    fully_returned = bool(original_items) and all(
        cumulative_by_row.get(name, 0.0) >= _orig_stock_qty(row) - 1e-6
        for name, row in original_items.items()
        if _orig_stock_qty(row) > 0
    )

    original_entries = frappe.get_all(
        "Commission Entry",
        filters={"source_doctype": "Delivery Note", "source_name": original_name, "docstatus": 1},
        fields=[
            "earned_commission",
            "commission_basis_amount",
            "company_basis_amount",
            "plan",
            "pool_code",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "item_code",
            "source_row",
            "source_qty",
            "paid_amount",
            "settled_amount",
            "calculation_snapshot",
            "commission_basis",
            "fixed_amount_snapshot",
            "transaction_currency",
            "company_currency",
            "commission_currency",
            "conversion_rate_snapshot",
            "commission_to_company_rate",
            "target_net_sales_company_amount",
            "target_cogs_company_amount",
            "target_gross_profit_company_amount",
            "beneficiary_allocation_pct",
            "original_invoice",
            "accrued_amount",
        ],
    )
    if not original_entries:
        return

    from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import (
        _accrued_for_entry,
    )

    for orig in original_entries:
        snapshot = frappe.parse_json(orig.calculation_snapshot or "{}") or {}
        calc_method = snapshot.get("calculation_method") or "Percentage"
        history = _active_return_financial_totals(orig.name)

        if calc_method == "Fixed Per Invoice":
            if not fully_returned:
                continue
            if history.get("commission", 0.0) > 0:
                continue
            _orig_item = original_items.get(orig.source_row)
            effective_qty = (
                _orig_stock_qty(_orig_item)
                if _orig_item
                else abs(flt(orig.source_qty))
            )
            ratio = 1.0
        else:
            orig_item = original_items.get(orig.source_row)
            if not orig_item:
                frappe.throw(
                    _("Missing original Delivery Note row for entry {0}.").format(orig.name)
                )
            original_qty = _orig_stock_qty(orig_item)
            if original_qty <= 0:
                frappe.throw(
                    _("Cannot determine original quantity for entry {0}.").format(orig.name)
                )
            this_returned = returned_by_row.get(orig.source_row, 0.0)
            if this_returned <= 0:
                continue
            already_returned = history.get("qty", 0.0)
            remaining_qty = max(0.0, original_qty - already_returned)
            if remaining_qty <= 0:
                continue
            if this_returned > remaining_qty + 0.0001:
                frappe.throw(
                    _(
                        "Return quantity {0} exceeds remaining returnable quantity {1} "
                        "for item {2} in entry {3}."
                    ).format(this_returned, remaining_qty, orig.item_code, orig.name)
                )
            effective_qty = min(this_returned, remaining_qty)
            if calc_method == "Fixed Per Line":
                if cumulative_by_row.get(orig.source_row, 0.0) < original_qty - 0.0001:
                    continue
                _remaining_comm = max(
                    0.0, abs(flt(orig.earned_commission)) - history.get("commission", 0.0)
                )
                if _remaining_comm <= 0.005:
                    continue
                ratio = (
                    _remaining_comm / abs(flt(orig.earned_commission))
                    if flt(orig.earned_commission)
                    else 0.0
                )
            else:
                # DN entries are linear in delivered quantity (including the
                # prorated frozen-cost GP basis), so a quantity ratio is the
                # exact proportional clawback.
                ratio = effective_qty / original_qty if original_qty else 0.0

        # Cumulative caps against prior clawbacks (mirror SI handler).
        _orig_comm_abs = abs(flt(orig.earned_commission))
        _remaining_comm_limit = max(
            0.0, _orig_comm_abs - history.get("commission", 0.0)
        )
        if _orig_comm_abs and abs(flt(orig.earned_commission) * ratio) > _remaining_comm_limit + 0.0001:
            ratio = _remaining_comm_limit / _orig_comm_abs if _orig_comm_abs else 0.0
        ratio = min(1.0, max(0.0, ratio))
        if ratio <= 0:
            continue

        clawback_commission = -1 * flt(orig.earned_commission) * ratio
        clawback_basis = -1 * flt(orig.commission_basis_amount) * ratio
        clawback_company_basis = -1 * flt(orig.company_basis_amount) * ratio
        _orig_accrued = _accrued_for_entry(orig.name)
        _remaining_accrued = max(
            0.0, abs(_orig_accrued) - history.get("accrued", 0.0)
        )
        clawback_accrued = -1 * min(abs(_orig_accrued) * ratio, _remaining_accrued)

        ev_key = _event_key(
            "Delivery Note",
            doc.name,
            orig.get("name"),
            orig.get("plan"),
            orig.get("pool_code"),
            orig.beneficiary_type,
            orig.sales_person or orig.sales_partner,
            "Return Adjustment",
        )
        existing = frappe.db.get_value(
            "Commission Entry", {"event_key": ev_key, "docstatus": ["!=", 2]}, "name"
        )
        if existing:
            continue
        _validate_commission_fx_snapshot(orig)

        alloc_pct = flt(_get_original_split_share(orig, snapshot) * 100.0, 6)
        if not alloc_pct:
            _cb = abs(flt(getattr(orig, "company_basis_amount", 0)))
            _cba = abs(flt(getattr(orig, "commission_basis_amount", 0)))
            alloc_pct = flt((_cba / _cb * 100.0) if _cb else 100.0, 6)

        def _neg_scaled(value):
            return flt(-abs(flt(value)) * ratio, 6) if value is not None else None

        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "event_key": ev_key,
                "event_type": "Return Adjustment",
                "company": doc.company,
                "posting_date": doc.posting_date,
                "source_doctype": "Delivery Note",
                "source_name": doc.name,
                "original_invoice": getattr(orig, "original_invoice", None),
                # CE.return_invoice links Sales Invoice; DN returns leave it
                # unset and trace via source_doctype/source_name + remarks.
                "return_invoice": None,
                "plan": orig.plan,
                "pool_code": orig.pool_code,
                "beneficiary_type": orig.beneficiary_type,
                "sales_person": orig.sales_person,
                "sales_partner": orig.sales_partner,
                "source_row": getattr(orig, "source_row", None),
                "source_qty": flt(-abs(effective_qty), 6),
                "original_entry": orig.name,
                "item_code": orig.item_code,
                "commission_basis": orig.commission_basis,
                "company_basis_amount": flt(clawback_company_basis, _cp(getattr(orig, "company_currency", None))),
                "commission_basis_amount": flt(clawback_basis, _cp(getattr(orig, "company_currency", None))),
                "target_net_sales_company_amount": _neg_scaled(
                    getattr(orig, "target_net_sales_company_amount", None)
                ),
                "target_cogs_company_amount": _neg_scaled(
                    getattr(orig, "target_cogs_company_amount", None)
                ),
                "target_gross_profit_company_amount": _neg_scaled(
                    getattr(orig, "target_gross_profit_company_amount", None)
                ),
                "beneficiary_allocation_pct": alloc_pct,
                "transaction_currency": orig.transaction_currency,
                "company_currency": orig.company_currency,
                "conversion_rate_snapshot": orig.conversion_rate_snapshot,
                "commission_currency": orig.get("commission_currency"),
                "commission_to_company_rate": flt(orig.commission_to_company_rate),
                "earned_delta": flt(clawback_commission, 6),
                "sales_invoice": None,
                "exchange_rate": orig.conversion_rate_snapshot,
                "earned_commission": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "collection_eligible_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "payable_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "accrued_amount": flt(clawback_accrued, _cp(getattr(orig, "commission_currency", None))),
                "paid_amount": 0,
                "settled_amount": 0,
                "outstanding_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "status": "Reversed",
                "remarks": "Clawback for Delivery Note return {0} against {1}".format(
                    doc.name, original_name
                ),
            }
        )
        _previous_generation = getattr(frappe.flags, "in_commission_generation", False)
        frappe.flags.in_commission_generation = True
        try:
            entry.insert(ignore_permissions=True)
        except frappe.DuplicateEntryError:
            continue
        finally:
            frappe.flags.in_commission_generation = _previous_generation
        entry.submit()


def _item_attribution_enabled():
    """v7 is the engine for new documents (the feature flag was removed)."""
    return True


def _item_attribution_applies(doc):
    """True when the v7 generation cutover applies to this document."""
    if getattr(doc, "doctype", "") not in ("Sales Invoice", "POS Invoice"):
        return False
    cutover = get_snapshot_required_from()
    if cutover is None:
        frappe.throw(
            _(
                "Item-level attribution is enabled but the attribution snapshot "
                "cutover date is not configured; refusing to generate."
            )
        )
    posting_date = getattr(doc, "posting_date", None)
    if posting_date is None:
        frappe.throw(_("Sales Invoice {0} has no posting date.").format(getattr(doc, "name", None)))
    return getdate(posting_date) >= getdate(cutover)


def generate_item_attribution_entries(doc, earning_events=None):
    """Persist the v7 snapshot and execute frozen components.

    ``earning_events`` selects which frozen earning events create entries:
    On Invoice Submit for Sales Invoices, and both On Invoice Submit and
    On Payment for POS Invoices (POS settles at submission). On Delivery
    components run from the Delivery Note path. Non-selected events are
    executed by their own triggers in later stages (their legacy paths fail
    closed on a v7 snapshot rather than mis-earning).
    """
    earning_events = set(earning_events or {"On Invoice Submit"})
    from sales_commission_management.sales_commission_management.item_attribution import (
        build_item_attribution_snapshot,
        load_item_attribution_snapshot,
        validate_item_attribution_snapshot,
    )
    def _read_raw_snapshot():
        return frappe.db.get_value(
            doc.doctype, doc.name, "commission_attribution_snapshot"
        )

    def _resolve_existing_snapshot():
        """Return an existing valid v7 snapshot, or fail closed."""
        existing = load_item_attribution_snapshot(doc)  # corrupt v7 raises
        if existing:
            return existing
        raw = _read_raw_snapshot()
        if raw:
            # A v6 (or otherwise non-v7) snapshot on a v7 invoice is never
            # silently replaced or interpreted as legacy.
            frappe.throw(
                _(
                    "Sales Invoice {0} already has a non-item-level attribution "
                    "snapshot; item-level generation requires controlled "
                    "resolution of the existing agreement."
                ).format(doc.name)
            )
        return None

    snapshot = _resolve_existing_snapshot()
    if snapshot is None:
        # Serialize first-time creation: a retry must never replace a frozen
        # agreement written by a concurrent transaction.
        frappe.db.sql(
            "SELECT name FROM `tab{0}` WHERE name = %s FOR UPDATE".format(doc.doctype),
            (doc.name,),
        )
        snapshot = _resolve_existing_snapshot()
    if snapshot is None:
        snapshot = build_item_attribution_snapshot(doc)
        validate_item_attribution_snapshot(snapshot, doc=doc)
        frappe.db.set_value(
            doc.doctype,
            doc.name,
            "commission_attribution_snapshot",
            frappe.as_json(snapshot),
            update_modified=False,
        )

    _execute_frozen_components(doc, snapshot, earning_events)


def _execute_frozen_components(doc, snapshot, earning_events, payment_entry=None):
    """Execute frozen item-attribution components for the given events.

    Shared by invoice submission (On Invoice Submit) and Payment Entry
    processing (On Payment). On Delivery components run from the Delivery
    Note path. Every entry keeps the frozen component identity.
    """
    from sales_commission_management.sales_commission_management.plan_versioning import (
        get_plan_version_config,
        plan_namespace_from_config,
    )

    if isinstance(earning_events, str):
        earning_events = {earning_events}

    config_cache = {}
    states = {}
    for item in (doc.items or []):
        row = snapshot["items"].get(item.name) or {}
        if row.get("resolution_status") != "Resolved":
            continue
        cost_snapshot = row.get("cost_snapshot")
        for component in row.get("components") or []:
            if component.get("earning_event") not in earning_events:
                continue
            _execute_frozen_component(
                doc,
                item,
                component,
                states,
                config_cache,
                cost_snapshot,
                payment_entry=payment_entry,
            )


def _execute_frozen_component(
    doc,
    item,
    component,
    states,
    config_cache,
    cost_snapshot=None,
    fixed_key_base=None,
    fixed_identity_doctype=None,
    original_invoice_override=None,
    payment_entry=None,
):
    """Execute one frozen component (invoice, payment and DN paths)."""
    from sales_commission_management.sales_commission_management.plan_versioning import (
        get_plan_version_config,
        plan_namespace_from_config,
    )

    version_name = component.get("plan_version")
    if not version_name:
        frappe.throw(
            _("Item attribution component {0} has no Plan Version.").format(
                component.get("attribution_id")
            )
        )
    if version_name not in config_cache:
        config = get_plan_version_config(version_name, require_current_schema=True)
        if not config:
            frappe.throw(
                _("Commission Plan Version {0} configuration is missing.").format(
                    version_name
                )
            )
        config_cache[version_name] = plan_namespace_from_config(config)
    plan = config_cache[version_name]
    rule = None
    for candidate in (plan.rules or []):
        if getattr(candidate, "name", None) == component.get("rule"):
            rule = candidate
            break
    if rule is None:
        frappe.throw(
            _("Rule {0} not found in frozen Commission Plan Version {1}.").format(
                component.get("rule"), version_name
            )
        )
    state = _dn_group_state(
        states,
        {
            "plan_name": component.get("plan"),
            "plan_version": version_name,
            "frozen_plan": plan,
        },
        doc,
    )
    _needs_gp_cost = (
        (
            getattr(rule, "basis", None)
            or getattr(rule, "calculation_basis", None)
            or "Net Total"
        )
        == "Gross Profit"
    ) or (getattr(plan, "target_metric", None) == "Gross Profit")

    if (
        (component.get("beneficiary_type") or "Sales Person") == "Sales Partner"
        and component.get("stack_group") == "EXTERNAL_PARTNER"
    ):
        # External partner pool: invoice-level partner with its own frozen
        # rate, mirroring the legacy external pass (grant_commission only).
        if not getattr(item, "grant_commission", 1):
            return
        partner = component.get("partner")
        partner_rate = flt(component.get("partner_rate"))
        if not partner or partner_rate <= 0:
            return
        basis_name, basis_company, basis_txn, source_qty, source_uom, cost_result = _calculate_basis(
            item,
            rule,
            doc,
            target_uom=state.get("quantity_uom"),
            cost_snapshot=cost_snapshot,
            require_frozen_cost=_needs_gp_cost,
            allow_live_cost=not _needs_gp_cost,
        )
        if basis_company <= 0:
            return
        partner_commission = basis_company * (partner_rate / 100.0)
        partner_commission = _apply_floor_cap(partner_commission, rule)
        if partner_commission <= 0:
            return
        if state.get("commission_to_company_rate") and state["commission_to_company_rate"] != 1.0:
            partner_commission = flt(partner_commission) / state["commission_to_company_rate"]
        _insert_entry(
            doc,
            plan,
            rule,
            item,
            "Sales Partner",
            partner,
            "EXTERNAL_PARTNER",
            basis_name,
            basis_company,
            basis_txn,
            source_qty,
            source_uom,
            partner_commission,
            1.0,
            _company_currency(doc.company),
            getattr(doc, "currency", None) or _company_currency(doc.company),
            flt(getattr(doc, "conversion_rate", 1)) or 1.0,
            commission_currency=state["commission_currency"],
            commission_to_company_rate=state["commission_to_company_rate"],
            commission_rate_override=partner_rate,
            commission_rate_source=component.get("partner_rate_source") or "Sales Partner Master",
            supplier_override=component.get("partner_supplier"),
            supplier_override_present=True,
            cost_snapshot=cost_snapshot,
            cost_result=cost_result,
            original_invoice_override=original_invoice_override,
            attribution_id=component.get("attribution_id"),
            plan_version=version_name,
            plan_version_hash=component.get("plan_version_hash"),
            stack_group=component.get("stack_group"),
        )
        return

    if _should_skip_item_for_rule(item, rule):
        return
    calc_method = getattr(rule, "calculation_method", None) or "Percentage"
    # Fixed Per Invoice is invoice-level even when executed from a Delivery
    # Note: key and event identity follow the originating Sales Invoice.
    _fixed_source_name = fixed_key_base or doc.name
    _fixed_source_doctype = fixed_identity_doctype or doc.doctype
    fixed_key = (
        (_fixed_source_name, version_name, getattr(rule, "name", None))
        if calc_method == "Fixed Per Invoice"
        else None
    )
    calc = _compute_component_amounts(
        doc,
        item,
        plan,
        rule,
        state,
        cost_snapshot=cost_snapshot,
        require_frozen_cost=_needs_gp_cost,
        fixed_key=fixed_key,
        payment_entry=payment_entry,
    )
    if not calc:
        return
    is_quantity_target = getattr(plan, "target_metric", None) == "Quantity"
    _plan_beneficiary_type = getattr(plan, "beneficiary_type", "Sales Person") or "Sales Person"
    _allow_internal = _plan_beneficiary_type in ("Sales Person", "Both")
    _allow_external = _plan_beneficiary_type in ("Sales Partner", "Both")
    for rep in _merge_contributor_allocations(component.get("contributors")):
        def _rep_get(fieldname, _rep=rep):
            return _rep.get(fieldname) if isinstance(_rep, dict) else getattr(_rep, fieldname, None)

        _ctype = _rep_get("contributor_type") or "Sales Person"
        if _ctype == "Sales Partner":
            if not _allow_external:
                continue
            beneficiary_type = "Sales Partner"
            beneficiary = _rep_get("sales_partner")
        elif _ctype == "Sales Person":
            if not _allow_internal:
                continue
            beneficiary_type = "Sales Person"
            beneficiary = _rep_get("sales_person")
        else:
            frappe.throw(
                _("Frozen contributor in component {0} has invalid Contributor Type {1}.").format(
                    component.get("attribution_id"), _ctype
                )
            )
        split_share = flt(_rep_get("allocated_percentage") or 0) / 100.0
        if split_share <= 0:
            continue
        rep_commission = flt(calc["item_commission"]) * split_share
        if rep_commission <= 0 and not is_quantity_target:
            continue
        if not beneficiary:
            continue
        _fixed_identity = None
        if fixed_key is not None:
            _fixed_identity = {
                "doctype": _fixed_source_doctype,
                "name": _fixed_source_name,
                "row": "FixedPerInvoice|{0}|{1}".format(version_name, getattr(rule, "name", None) or ""),
            }
        _insert_entry(
            doc,
            plan,
            rule,
            item,
            beneficiary_type,
            beneficiary,
            _rep_get("pool_code")
            or ("EXTERNAL_PARTNER" if _ctype == "Sales Partner" else "INTERNAL_SALES"),
            calc["basis_name"],
            calc["basis_company"],
            calc["basis_txn"],
            calc["source_qty"],
            calc["source_uom"],
            rep_commission,
            split_share,
            _company_currency(doc.company),
            getattr(doc, "currency", None) or _company_currency(doc.company),
            flt(getattr(doc, "conversion_rate", 1)) or 1.0,
            commission_currency=state["commission_currency"],
            commission_to_company_rate=state["commission_to_company_rate"],
            selected_slab_rate=calc["selected_slab_rate"],
            attainment_before_pct=calc["prev_att"],
            attainment_after_pct=calc["after_att"],
            employee_override=_rep_get("employee"),
            employee_override_present=_ctype == "Sales Person",
            cost_snapshot=cost_snapshot,
            cost_result=calc.get("cost_result"),
            event_identity=_fixed_identity,
            original_invoice_override=original_invoice_override,
            attribution_id=component.get("attribution_id"),
            plan_version=version_name,
            plan_version_hash=component.get("plan_version_hash"),
            stack_group=component.get("stack_group"),
        )


def generate_commission_entries(doc, method=None, force=False, payment_entry=None, on_payment_generation=False):
    """Triggered on Sales Invoice / POS Invoice on_submit. Creates Commission Entry records."""
    on_payment_generation = bool(on_payment_generation or payment_entry is not None)
    if not _source_enabled(doc):
        return
    if _is_return(doc):
        if getattr(doc, "doctype", "") == "Delivery Note":
            handle_delivery_note_return(doc, method)
        else:
            handle_return_invoice(doc, method)
        return

    # Entry-level idempotency (F-31): do NOT abort the whole document when
    # some entries already exist. Calculate the expected entries and create
    # only the missing ones; _insert_entry() event_key protection prevents
    # duplicates.
    # native commission overlap guard
    _native_overlap_guard(doc)

    # P0 Step 5: Delivery Notes generate per item from each originating
    # invoice's frozen attribution/version (mixed invoices/plans allowed).
    if getattr(doc, "doctype", "") == "Delivery Note":
        process_delivery_note(doc)
        return

    # Multi-plan stacking: separately controlled v7 cutover. When it is off,
    # the legacy single-plan path below is used unchanged.
    if _item_attribution_applies(doc):
        if getattr(doc, "doctype", "") == "POS Invoice":
            # POS settles payment at submission: execute both earning events
            # in one pass (legacy POS forced generation the same way).
            generate_item_attribution_entries(
                doc, earning_events={"On Invoice Submit", "On Payment"}
            )
            _update_pos_collection_eligibility(doc)
        else:
            generate_item_attribution_entries(doc)
        return

    plan = _resolve_plan(
        getattr(doc, "customer", None),
        getattr(doc, "customer_group", None),
        getattr(doc, "territory", None),
        getattr(doc, "company", None),
        getattr(doc, "posting_date", None),
    )
    # If the current resolver found nothing, try the frozen snapshot plan
    # before giving up, so a later plan deletion cannot orphan an invoice
    # whose attribution was already frozen (F-18).
    if not plan:
        try:
            _snap = _load_invoice_attribution(doc, required=False)
        except Exception:
            _snap = None
        if _snap and _snap.get("plan"):
            try:
                plan = frappe.get_doc("Commission Plan", _snap.get("plan"))
            except Exception:
                plan = None
    # For Delivery Notes, resolve the plan from the linked Sales Invoice(s)
    # (frozen agreement) rather than from the DN's current customer/territory.
    # P0-2: handle mixed-invoice Delivery Notes by resolving the plan for every
    # distinct linked Sales Invoice and requiring them to agree; silently
    # picking the first invoice's plan is unsafe when items originate from
    # different invoices.
    if getattr(doc, "doctype", "") == "Delivery Note":
        _linked_sis = []
        for _item in (getattr(doc, "items", None) or []):
            _si = getattr(_item, "against_sales_invoice", None)
            if _si and _si not in _linked_sis:
                _linked_sis.append(_si)
        _resolved_plans = []
        _unresolved = []
        for _linked_si in _linked_sis:
            try:
                _si_doc = frappe.get_doc("Sales Invoice", _linked_si)
                _si_plan = _resolve_plan(
                    getattr(_si_doc, "customer", None),
                    getattr(_si_doc, "customer_group", None),
                    getattr(_si_doc, "territory", None),
                    getattr(_si_doc, "company", None),
                    getattr(_si_doc, "posting_date", None),
                )
                if _si_plan:
                    _resolved_plans.append((_linked_si, _si_plan))
                else:
                    _unresolved.append(_linked_si)
            except Exception:
                _unresolved.append(_linked_si)
        if _unresolved:
            frappe.throw(
                _("Delivery Note {0}: could not resolve Commission Plan for "
                  "Sales Invoice(s): {1}.").format(
                    getattr(doc, "name", None), ", ".join(_unresolved)
                )
            )
        if _resolved_plans:
            # Require all linked invoices to resolve to the same plan; otherwise
            # fail closed rather than silently using the first invoice's plan.
            _plan_names = set(getattr(p, "name", None) for (_, p) in _resolved_plans)
            if len(_plan_names) > 1:
                frappe.throw(
                    _("Delivery Note {0} contains items from Sales Invoices that "
                      "resolve to different Commission Plans ({1}). Split the "
                      "Delivery Note or reconcile the plans before generating "
                      "commission.").format(
                        getattr(doc, "name", None), ", ".join(sorted(_plan_names))
                    )
                )
            plan = _resolved_plans[0][1]

    if not plan:
        return

    # Honor the plan's earning_event unless forced (e.g. by Payment Entry
    # for "On Payment" plans).
    earning_event = getattr(plan, "earning_event", None) or "On Invoice Submit"

    # Resolve contributor source up-front so the invoice's actual attribution
    # (Sales Team + partner rate) can be frozen at submission time, even when
    # commission is only earned later on payment.
    _allowed_cs = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")
    contributor_source = getattr(plan, "contributor_source", None) or ""
    if contributor_source not in _allowed_cs:
        # Infer from existing contributor rows, mirroring the F-11 migration,
        # so un-migrated/legacy plans do not block invoice submission.
        # Default to Sales Invoice Sales Team; Plan Contributors is an explicit,
        # exceptional choice and must not be inferred from contributor rows.
        contributor_source = "Sales Invoice Sales Team"
        frappe.logger().debug(
            "Inferred contributor_source {0!r} for Commission Plan {1} (original {2!r}).".format(
                contributor_source, getattr(plan, "name", None), getattr(plan, "contributor_source", None)
            )
        )

    _is_pos_invoice = getattr(doc, "doctype", "") == "POS Invoice"
    _is_delivery_note = getattr(doc, "doctype", "") == "Delivery Note"

    # Delivery Notes only generate commission for On Delivery plans.
    # On Invoice Submit and On Payment plans are handled by their own triggers.
    if _is_delivery_note and earning_event != "On Delivery":
        return

    if earning_event != "On Invoice Submit" and not force and not _is_delivery_note:
        # Freeze the invoice attribution snapshot so payment-time generation
        # uses the original agreement even if the Sales Team is later edited.
        _freeze_invoice_attribution(doc, plan, contributor_source)
        if not _is_pos_invoice:
            return
        # POS Invoices settle payment at submission time, so commission can
        # be generated immediately rather than waiting for a Payment Entry.
        force = True
    # Delivery Notes trigger On Delivery commission generation immediately.
    if _is_delivery_note:
        force = True

    # F-31/F-8: resolve the frozen agreement BEFORE contributor resolution.
    # Prefer the frozen plan recorded in the invoice attribution snapshot when
    # present, so a later change to the plan's beneficiary type cannot alter
    # the original invoice agreement.
    # For Delivery Notes, load attribution from the originating Sales Invoice
    # rather than from the Delivery Note itself.
    _snapshot_doc = doc
    if getattr(doc, "doctype", "") == "Delivery Note":
        _linked_sis_for_snap = []
        for _item in (getattr(doc, "items", None) or []):
            _si = getattr(_item, "against_sales_invoice", None)
            if _si and _si not in _linked_sis_for_snap:
                _linked_sis_for_snap.append(_si)
        # P0-2: load snapshot from each distinct linked invoice and require
        # their frozen plans to agree; otherwise fail closed.
        _snap_plans = set()
        _first_snap_si = None
        _snap_failures = []
        _snapshots = {}
        _any_snapshot = False
        _ATTR_FIELDS = (
            "plan", "contributor_source", "contributors",
            "invoice_partner", "invoice_partner_rate",
            "invoice_partner_rate_source", "earning_event",
        )
        for _si_name in _linked_sis_for_snap:
            _s = None
            try:
                _si_doc = frappe.get_doc("Sales Invoice", _si_name)
                _s = _load_invoice_attribution(_si_doc, required=False)
            except Exception:
                _snap_failures.append(_si_name)
            if not (isinstance(_s, dict) and _s.get("plan")):
                # Missing / incomplete snapshot is a failure when any linked
                # invoice carries a snapshot (mixed-invoice case).
                _snapshots[_si_name] = None
            else:
                _snapshots[_si_name] = _s
                _any_snapshot = True
                _snap_plans.add(_s.get("plan"))
            # Prefer an invoice that actually carries a snapshot for the
            # representative snapshot document.
            if _first_snap_si is None or (
                _snapshots.get(_si_name) is not None
                and _snapshots.get(_first_snap_si) is None
            ):
                _first_snap_si = _si_name
        if _snap_failures:
            frappe.throw(
                _("Delivery Note {0}: could not load frozen attribution for "
                  "Sales Invoice(s): {1}.").format(
                    getattr(doc, "name", None), ", ".join(_snap_failures)
                )
            )
        # Fail closed when snapshots are present for some linked invoices but
        # missing for others, OR when a mixed-invoice Delivery Note has no
        # frozen attribution at all (all linked invoices missing snapshots).
        # The previous guard only rejected partial absence, allowing an
        # entirely snapshot-less mixed-invoice DN to bypass frozen attribution.
        _all_missing_snapshots = (
            (not _any_snapshot) and len(_linked_sis_for_snap) > 1
        )
        if (_any_snapshot or _all_missing_snapshots) and any(
            v is None for v in _snapshots.values()
        ):
            _missing = [k for k, v in _snapshots.items() if v is None]
            frappe.throw(
                _("Delivery Note {0}: frozen commission attribution snapshot is "
                  "missing for Sales Invoice(s): {1}.").format(
                    getattr(doc, "name", None), ", ".join(_missing)
                )
            )
        # Compare all attribution fields relevant to commission, not just plan.
        if _any_snapshot:
            import json as _json
            _fingerprints = set()
            for _s in _snapshots.values():
                if not isinstance(_s, dict):
                    continue
                _fp = _json.dumps(
                    {f: _s.get(f) for f in _ATTR_FIELDS}, sort_keys=True, default=str
                )
                _fingerprints.add(_fp)
            if len(_fingerprints) > 1:
                frappe.throw(
                    _("Delivery Note {0} contains items from Sales Invoices whose "
                      "frozen commission attribution snapshots disagree on "
                      "attribution ({1}). Reconcile before generating "
                      "commission.").format(
                        getattr(doc, "name", None),
                        ", ".join(sorted(_snap_plans)) if _snap_plans else "attribution",
                    )
                )
        if _first_snap_si:
            try:
                _snapshot_doc = frappe.get_doc("Sales Invoice", _first_snap_si)
            except Exception:
                _snapshot_doc = doc
    _snapshot = _load_invoice_attribution(_snapshot_doc, required=False)
    _requires_snapshot = (earning_event == "On Payment") or bool(
        _snapshot and _snapshot.get("earning_event") == "On Payment"
    )
    if _requires_snapshot and not _snapshot:
        frappe.throw(
            _("Commission attribution snapshot is missing for {0}. "
              "Cannot generate On Payment commission without the frozen "
              "attribution.").format(getattr(doc, "name", None))
        )
    # Fail closed on ambiguous legacy snapshots: an ambiguous historical
    # attribution must be reviewed and resolved before commission generation,
    # regardless of earning event, so commission entries and target progress
    # cannot silently use different attribution sources.
    if isinstance(_snapshot, dict) and _snapshot.get("_ambiguous_legacy"):
        frappe.throw(
            _("Commission attribution snapshot for {0} is ambiguous. "
              "Review and resolve the historical attribution before "
              "generating commission entries.").format(getattr(doc, "name", None))
        )
    _effective_plan = plan
    if _snapshot and _snapshot.get("plan"):
        try:
            _effective_plan = frappe.get_doc("Commission Plan", _snapshot.get("plan"))
        except Exception as ex:
            frappe.throw(
                _("Frozen Commission Plan {0} could not be loaded for {1}: {2}").format(
                    _snapshot.get("plan"), getattr(doc, "name", None), str(ex)
                )
            )
    # Enforce the plan's Beneficiary Type as a mandatory switch: it decides
    # which commission pools may be generated, regardless of what attribution
    # the invoice carries (F-beneficiary).
    _plan_bt = getattr(_effective_plan, "beneficiary_type", "Sales Person") or "Sales Person"
    _allow_internal = _plan_bt in ("Sales Person", "Both")
    _allow_external = _plan_bt in ("Sales Partner", "Both")
    if _snapshot and _snapshot.get("contributor_source"):
        contributor_source = _snapshot.get("contributor_source") or contributor_source

    contributors = []
    if contributor_source == "Plan Contributors":
        for pc in (getattr(plan, "contributors", None) or []):
            _pc_type = getattr(pc, "contributor_type", "Sales Person") or "Sales Person"
            # Respect Beneficiary Type: drop contributors of excluded pools.
            if _pc_type == "Sales Partner":
                if not _allow_external:
                    continue
            elif _pc_type == "Sales Person":
                if not _allow_internal:
                    continue
            else:
                continue
            _pool = getattr(pc, "pool_code", None) or "INTERNAL_SALES"
            if _pc_type == "Sales Partner" and _pool == "INTERNAL_SALES":
                _pool = "EXTERNAL_PARTNER"
            contributors.append(
                {
                    "sales_person": getattr(pc, "sales_person", None) if _pc_type == "Sales Person" else None,
                    "sales_partner": getattr(pc, "sales_partner", None) if _pc_type == "Sales Partner" else None,
                    "contributor_type": _pc_type,
                    "allocated_percentage": flt(getattr(pc, "split_percentage", 100.0)),
                    "commission_rate": flt(getattr(pc, "commission_rate", 0)),
                    "pool_code": _pool,
                    "_from_plan": True,
                }
            )
    elif contributor_source == "Sales Invoice Sales Team" and _allow_internal:
        # The Sales Invoice is the source of truth for who participated in
        # this particular sale and their contribution percentages.
        for st in doc.get("sales_team") or []:
            contributors.append(
                {
                    "sales_person": getattr(st, "sales_person", None),
                    "sales_partner": None,
                    "contributor_type": "Sales Person",
                    "allocated_percentage": flt(getattr(st, "allocated_percentage", 0)),
                    "commission_rate": flt(getattr(st, "commission_rate", 0)),
                    "pool_code": "INTERNAL_SALES",
                    "_from_plan": False,
                }
            )
    # contributor_source == "No Internal Contributors": leave contributors empty.
    # contributor_source == "No Internal Contributors": leave contributors empty.

    # Prefer a frozen invoice attribution snapshot when present (payment-time
    # generation), so later edits to the Sales Team cannot change the result.
    # For On Payment plans, generation only happens at payment time and the
    # snapshot is mandatory: a missing/malformed/unreadable snapshot must
    # abort generation rather than silently fall back to live fields (F-12).
    # Snapshot already loaded earlier (F-31); reuse it. Recompute the
    # required-check is already done above.
    _snapshot_partner_rate = None
    _snapshot_partner_rate_present = False
    _snapshot_partner_rate_source = None
    _snapshot_partner_present = False
    _snapshot_partner = None
    _snapshot_partner_supplier = None
    _snapshot_partner_supplier_present = False
    # Legacy/ambiguous snapshot handling: if the snapshot contributor_source was
    # normalized (missing/invalid), mark it so we do not silently reuse its
    # frozen contributor list as if it were an authoritative invoice Sales Team
    # allocation. Such records are flagged for review.
    _ambiguous_legacy = bool(_snapshot and _snapshot.get("_ambiguous_legacy"))
    if _snapshot:
        contributor_source = _snapshot.get("contributor_source") or contributor_source
        if _snapshot.get("contributors") is not None and not _ambiguous_legacy:
            contributors = list(_snapshot.get("contributors") or [])
        # F-31/F-8: apply the frozen beneficiary-type gating to snapshot
        # contributors as well, so a frozen plan that only allows partners
        # does not generate internal entries (and vice versa).
        _filtered = []
        for _rep in contributors:
            _ct = _rep.get("contributor_type") or "Sales Person" if isinstance(_rep, dict) else (getattr(_rep, "contributor_type", "Sales Person") or "Sales Person")
            if _ct == "Sales Person" and not _allow_internal:
                continue
            if _ct == "Sales Partner" and not _allow_external:
                continue
            _filtered.append(_rep)
        contributors = _filtered
        # F-31: do NOT rebuild missing historical attribution from live
        # invoice Sales Team rows during normal generation. An empty frozen
        # snapshot is not proof the original allocation was lost; it may
        # mean no eligible contributors existed at submission.
        if "invoice_partner_rate" in _snapshot:
            _snapshot_partner_rate = flt(_snapshot.get("invoice_partner_rate"))
            _snapshot_partner_rate_present = True
        if "invoice_partner_rate_source" in _snapshot:
            _snapshot_partner_rate_source = _snapshot.get("invoice_partner_rate_source")
        else:
            _snapshot_partner_rate_source = None
        if "invoice_partner" in _snapshot:
            _snapshot_partner = _snapshot.get("invoice_partner")
            _snapshot_partner_present = True
        if "invoice_partner_supplier" in _snapshot:
            _snapshot_partner_supplier = _snapshot.get("invoice_partner_supplier")
            _snapshot_partner_supplier_present = True

    # Exclude group sales persons: a group is a non-earning container, not a
    # beneficiary. Only leaf (individual) sales persons earn commission entries.
    filtered_contributors = []
    for _rep in contributors:
        if (
            _rep.get("contributor_type") or "Sales Person"
        ) == "Sales Person" and _is_sales_person_group(_rep.get("sales_person")):
            frappe.logger("sales_commission_management").warning(
                "Excluded group sales person '%s' from commission generation for %s",
                _rep.get("sales_person"),
                getattr(doc, "name", None),
            )
            continue
        filtered_contributors.append(_rep)
    contributors = filtered_contributors

    if _snapshot_partner_present:
        external_partner = _snapshot_partner  # may be None (explicitly no partner)
    else:
        external_partner = getattr(doc, "sales_partner", None)
    # Resolve the partner commission rate (%). Prefer the frozen invoice-level
    # rate when the snapshot recorded one; otherwise fall back to live invoice
    # rate / Sales Partner master. Preserve an explicit 0% (F-15).
    if _snapshot_partner_rate_present:
        invoice_partner_rate = _snapshot_partner_rate
        invoice_partner_rate_source = _snapshot_partner_rate_source
        if invoice_partner_rate_source is None and external_partner:
            invoice_partner_rate_source = "Sales Partner Master"
    else:
        invoice_partner_rate = getattr(doc, "commission_rate", None)
        if invoice_partner_rate is not None:
            # Distinguish master default from explicit override (F-19).
            _master_rate = None
            if external_partner:
                try:
                    _master_rate = frappe.get_cached_value("Sales Partner", external_partner, "commission_rate")
                except Exception:
                    _master_rate = None
            if _master_rate is not None and flt(invoice_partner_rate) == flt(_master_rate):
                invoice_partner_rate_source = "Sales Partner Master"
            else:
                invoice_partner_rate_source = "Sales Invoice"
        elif external_partner:
            try:
                invoice_partner_rate = flt(
                    frappe.get_cached_value("Sales Partner", external_partner, "commission_rate")
                )
                invoice_partner_rate_source = "Sales Partner Master"
            except Exception as ex:
                frappe.log_error(
                    "Failed to resolve Sales Partner commission_rate for {0}: {1}".format(
                        external_partner, str(ex)
                    ),
                    "Commission Attribution",
                )
                frappe.throw(
                    _("Could not resolve commission rate for Sales Partner {0}: {1}").format(
                        external_partner, str(ex)
                    )
                )
        if invoice_partner_rate is None:
            invoice_partner_rate = 0.0
            if external_partner and invoice_partner_rate_source is None:
                invoice_partner_rate_source = "Sales Partner Master"
        invoice_partner_rate = flt(invoice_partner_rate)
    if invoice_partner_rate_source is None:
        invoice_partner_rate_source = "Sales Partner Master" if external_partner else "Commission Rule"


    # Respect Beneficiary Type: an external partner on the invoice does not
    # generate commission for a Sales Person-only plan, and vice versa.
    _effective_external = external_partner if _allow_external else None
    if not contributors and not _effective_external:
        return

    # Prefer the frozen plan referenced by the invoice snapshot when present
    # so later plan edits cannot change an earlier invoice's agreement (F-18).
    if _snapshot and _snapshot.get("plan"):
        try:
            _frozen_plan = frappe.get_doc("Commission Plan", _snapshot.get("plan"))
        except Exception as ex:
            frappe.log_error(
                "Failed to load frozen Commission Plan {0}: {1}".format(_snapshot.get("plan"), str(ex)),
                "Commission Attribution",
            )
            frappe.throw(
                _("Could not load frozen Commission Plan {0}: {1}").format(_snapshot.get("plan"), str(ex))
            )
        if not _frozen_plan:
            frappe.throw(
                _("Frozen Commission Plan {0} could not be loaded.").format(_snapshot.get("plan"))
            )
        plan = _frozen_plan
        earning_event = getattr(plan, "earning_event", None) or earning_event
        # Recompute Beneficiary Type flags from the (possibly frozen) plan.
        _plan_bt = getattr(plan, "beneficiary_type", "Sales Person") or "Sales Person"
        _allow_internal = _plan_bt in ("Sales Person", "Both")
        _allow_external = _plan_bt in ("Sales Partner", "Both")

    company_currency = _company_currency(doc.company)
    txn_currency = getattr(doc, "currency", None) or company_currency
    exchange_rate = flt(getattr(doc, "conversion_rate", 1)) or 1.0

    # Resolve commission currency and conversion rate once for this invoice.
    commission_currency, commission_to_company_rate = _resolve_commission_currency(
        plan, doc, company_currency, txn_currency, exchange_rate
    )

    slabs = getattr(plan, "slabs", None) or []
    slab_method = getattr(plan, "slab_calculation_method", None) or "Progressive"

    # Quantity target UOM (plan-wide). Enforce consistency at generation time.
    _validate_plan_target_consistency(plan)
    _quantity_target_uom = _plan_quantity_target_uom(plan)

    fixed_invoice_rules_applied = set()

    # Plan-level target value and cumulative target metric for the period.
    _target_value = _plan_target_value(plan)
    _db_cumulative_metric = _plan_cumulative_metric(
        plan, doc.company, getattr(doc, "posting_date", None), payment_entry=payment_entry
    )
    _running_current_metric = [0.0]
    # Shared calculation state for the component helper (slabs, target
    # attainment, fixed-per-invoice guard, UOM and commission conversion).
    _calc_state = {
        "slabs": slabs,
        "slab_method": slab_method,
        "target_value": _target_value,
        "db_cumulative": _db_cumulative_metric,
        "running": _running_current_metric,
        "fixed_applied": fixed_invoice_rules_applied,
        "quantity_uom": _quantity_target_uom,
        "commission_to_company_rate": commission_to_company_rate,
    }

    # Pre-compute plan-level Sales Partner beneficiaries (used by the
    # independent external-partner pass below) so duplicate detection is
    # based on the resolved contributors, not stale plan rows (F-13).
    plan_partner_beneficiaries = set()
    if contributor_source == "Plan Contributors":
        for _rep in (contributors or []):
            if isinstance(_rep, dict):
                _ctype = _rep.get("contributor_type") or "Sales Person"
                _partner = _rep.get("sales_partner")
            else:
                _ctype = getattr(_rep, "contributor_type", "Sales Person") or "Sales Person"
                _partner = getattr(_rep, "sales_partner", None)
            if _ctype == "Sales Partner" and _partner:
                plan_partner_beneficiaries.add(_partner)

    # Cache one structured cost result per invoice row for the full generation run.
    _row_cost_cache = {}

    for item in doc.items or []:
        _selected_slab_rate_val = 0.0
        _prev_att_item = 0.0
        _after_att_item = 0.0
        rule = _match_rule(plan, item.item_code, item.item_group)
        if not rule:
            # Never lose an item that belongs to another applicable plan.
            _assert_item_not_owned_by_other_plan(doc, plan, item)
            continue

        # grant_commission check
        if getattr(rule, "exclude_if_grant_commission_zero", 1) and not getattr(
            item, "grant_commission", 1
        ):
            continue

        # include_free_items check
        if (
            not getattr(rule, "include_free_items", 0)
            and flt(getattr(item, "rate", None) or getattr(item, "price_list_rate", None) or 0) == 0
        ):
            # free item
            if flt(item.net_amount) == 0:
                continue

        _row_cost_snapshot = (_snapshot.get("cost_snapshots") or {}).get(getattr(item, "name", None)) if isinstance(_snapshot, dict) else None
        _require_frozen_cost = bool(on_payment_generation)
        _basis_name = (
            getattr(rule, "basis", None)
            or getattr(rule, "calculation_basis", None)
            or "Net Total"
        )
        _row_cache_key = getattr(item, "name", None) or f"row-{id(item)}"
        _needs_gp_cost = (_basis_name == "Gross Profit") or (getattr(plan, "target_metric", None) == "Gross Profit")
        _row_cost_result = None
        if _needs_gp_cost:
            if _row_cache_key in _row_cost_cache:
                _row_cost_result = _row_cost_cache[_row_cache_key]
            else:
                _row_cost_result = _resolve_cost_for_item(
                    item,
                    doc,
                    company_currency,
                    cost_snapshot=_row_cost_snapshot,
                    require_frozen=_require_frozen_cost,
                    allow_live=not _require_frozen_cost,
                )
                _row_cost_cache[_row_cache_key] = _row_cost_result
        _calc = _compute_component_amounts(
            doc,
            item,
            plan,
            rule,
            _calc_state,
            cost_snapshot=_row_cost_snapshot,
            cost_result=_row_cost_result,
            require_frozen_cost=_require_frozen_cost,
            fixed_key=getattr(rule, "name", None),
            payment_entry=payment_entry,
        )
        if not _calc:
            continue
        basis_name = _calc["basis_name"]
        basis_company = _calc["basis_company"]
        basis_txn = _calc["basis_txn"]
        source_qty = _calc["source_qty"]
        source_uom = _calc["source_uom"]
        _cost_result = _calc["cost_result"]
        item_commission = _calc["item_commission"]
        _selected_slab_rate_val = _calc["selected_slab_rate"]
        _prev_att_item = _calc["prev_att"]
        _after_att_item = _calc["after_att"]

        for rep in _merge_contributor_allocations(contributors):
            split_share = (flt(rep.get("allocated_percentage", 0)) or 0) / 100.0
            if split_share <= 0:
                continue
            ctype = rep.get("contributor_type") or "Sales Person"
            pool_code = rep.get("pool_code") or "INTERNAL_SALES"

            if ctype == "Sales Partner":
                if not _allow_external:
                    continue
                partner = rep.get("sales_partner")
                if not partner:
                    continue
                # F-34: a Sales Partner must use its OWN resolved commission
                # rate, never the internal Commission Rule rate. Compute from
                # the matched rule's basis using the contributor's rate.
                _partner_rate = flt(rep.get("commission_rate", 0))
                if _partner_rate <= 0 and not flt(getattr(rule, "fixed_amount", 0)):
                    # Fall back to the rule rate only if no partner rate is set,
                    # to preserve legacy behaviour for incomplete data.
                    _partner_rate = flt(getattr(rule, "rate_percentage", 0) or getattr(rule, "rate", 0))
                rep_commission = basis_company * (_partner_rate / 100.0) * split_share
                if flt(getattr(rule, "fixed_amount", 0)):
                    rep_commission += flt(getattr(rule, "fixed_amount", 0)) * flt(item.qty) * split_share
                if commission_to_company_rate and commission_to_company_rate != 1.0:
                    rep_commission = flt(rep_commission) / commission_to_company_rate
                rep_commission = _apply_floor_cap(rep_commission, rule)
                if (
                    rep_commission <= 0
                    and not flt(getattr(rule, "fixed_amount", 0))
                    and not _is_quantity_target
                ):
                    continue
                _insert_entry(
                    doc,
                    plan,
                    rule,
                    item,
                    "Sales Partner",
                    partner,
                    pool_code,
                    basis_name,
                    basis_company,
                    basis_txn,
                    source_qty,
                    source_uom,
                    rep_commission,
                    split_share,
                    company_currency,
                    txn_currency,
                    exchange_rate,
                    commission_currency=commission_currency,
                    commission_to_company_rate=commission_to_company_rate,
                    selected_slab_rate=_selected_slab_rate_val,
                    attainment_before_pct=_prev_att_item,
                    attainment_after_pct=_after_att_item,
                    commission_rate_override=_partner_rate,
                    commission_rate_source="Commission Rule",
                    supplier_override=rep.get("supplier") if isinstance(rep, dict) else None,
                    supplier_override_present=isinstance(rep, dict) and "supplier" in rep,
                    cost_snapshot=_row_cost_snapshot,
                    cost_result=_cost_result,
                )
                continue

            if not _allow_internal:
                continue
            # Plan rule rate is the single commission-rate source; do not silently
            # substitute the native Sales Person master rate.
            rep_commission = item_commission * split_share

            if rep_commission <= 0 and not _is_quantity_target:
                continue

            beneficiary = rep.get("sales_person")
            if not beneficiary:
                continue
            _insert_entry(
                doc,
                plan,
                rule,
                item,
                "Sales Person",
                beneficiary,
                pool_code,
                basis_name,
                basis_company,
                basis_txn,
                source_qty,
                source_uom,
                rep_commission,
                split_share,
                company_currency,
                txn_currency,
                exchange_rate,
                commission_currency=commission_currency,
                commission_to_company_rate=commission_to_company_rate,
                selected_slab_rate=_selected_slab_rate_val,
                attainment_before_pct=_prev_att_item,
                attainment_after_pct=_after_att_item,
                employee_override=rep.get("employee") if isinstance(rep, dict) else None,
                employee_override_present=isinstance(rep, dict) and "employee" in rep,
                cost_snapshot=_row_cost_snapshot,
                cost_result=_cost_result,
            )

    # (External partner handled in separate pass below.)

    # --- Independent external Sales Partner pass (F-14) ---
    # Enforce Beneficiary Type: only Sales Partner / Both plans generate the
    # external partner pool.
    if _allow_external and external_partner and external_partner not in plan_partner_beneficiaries:
        if invoice_partner_rate is not None and flt(invoice_partner_rate) > 0:
            for item in doc.items or []:
                # Respect the invoice item's commission eligibility flag:
                # only rows where grant_commission is enabled participate in
                # the partner calculation (ERPNext native behaviour, F-16).
                if not cint(getattr(item, "grant_commission", 1)):
                    continue
                _partner_rule = _match_rule(plan, item.item_code, item.item_group)
                if not _partner_rule:
                    continue
                # Respect the matched rule's calculation basis (Gross Profit /
                # Net Total / etc.) instead of always using Net Total.
                _row_cost_snapshot = (_snapshot.get("cost_snapshots") or {}).get(getattr(item, "name", None)) if isinstance(_snapshot, dict) else None
                _require_frozen_cost = bool(on_payment_generation)
                _basis_name = (
                    getattr(_partner_rule, "basis", None)
                    or getattr(_partner_rule, "calculation_basis", None)
                    or "Net Total"
                )
                _row_cache_key = getattr(item, "name", None) or f"row-{id(item)}"
                _needs_gp_cost = (_basis_name == "Gross Profit") or (getattr(plan, "target_metric", None) == "Gross Profit")
                _row_cost_result = None
                if _needs_gp_cost:
                    if _row_cache_key in _row_cost_cache:
                        _row_cost_result = _row_cost_cache[_row_cache_key]
                    else:
                        _row_cost_result = _resolve_cost_for_item(
                            item,
                            doc,
                            company_currency,
                            cost_snapshot=_row_cost_snapshot,
                            require_frozen=_require_frozen_cost,
                            allow_live=not _require_frozen_cost,
                        )
                        _row_cost_cache[_row_cache_key] = _row_cost_result
                basis_name, basis_company, basis_txn, source_qty, source_uom, _cost_result = _calculate_basis(
                    item,
                    _partner_rule,
                    doc,
                    target_uom=_quantity_target_uom,
                    cost_snapshot=_row_cost_snapshot,
                    require_frozen_cost=_require_frozen_cost,
                    allow_live_cost=not _require_frozen_cost,
                    cost_result=_row_cost_result,
                )
                if basis_company <= 0:
                    continue
                partner_commission = basis_company * (flt(invoice_partner_rate) / 100.0)
                if commission_to_company_rate and commission_to_company_rate != 1.0:
                    partner_commission = flt(partner_commission) / commission_to_company_rate
                partner_commission = _apply_floor_cap(partner_commission, _partner_rule)
                if partner_commission <= 0:
                    continue
                _insert_entry(
                    doc,
                    plan,
                    _partner_rule,
                    item,
                    'Sales Partner',
                    external_partner,
                    'EXTERNAL_PARTNER',
                    basis_name,
                    basis_company,
                    basis_txn,
                    source_qty,
                    source_uom,
                    partner_commission,
                    1.0,
                    company_currency,
                    txn_currency,
                    exchange_rate,
                    commission_currency=commission_currency,
                    commission_to_company_rate=commission_to_company_rate,
                    selected_slab_rate=0.0,
                    attainment_before_pct=0.0,
                    attainment_after_pct=0.0,
                    commission_rate_override=invoice_partner_rate,
                    commission_rate_source=invoice_partner_rate_source,
                    supplier_override=_snapshot_partner_supplier if _snapshot_partner_supplier_present else None,
                    supplier_override_present=_snapshot_partner_supplier_present,
                    cost_snapshot=_row_cost_snapshot,
                    cost_result=_cost_result,
                )

        else:
            frappe.logger("sales_commission_management").warning(
                "Sales Partner %s on %s has no resolvable commission rate; "
                "no partner commission generated.",
                external_partner,
                getattr(doc, "name", None),
            )

    if getattr(doc, "doctype", "") == "POS Invoice":
        _update_pos_collection_eligibility(doc)

def _update_pos_collection_eligibility(doc):
    """Establish collection eligibility for a fully-paid POS Invoice.

    POS Invoices settle payment inside their own payments child table, so
    there is no separate Payment Entry to drive update_commission_payment_status.
    """
    if frappe.db.exists("DocType", "Commission Settings"):
        settings = frappe.get_single("Commission Settings")
        if not cint(getattr(settings, "enabled", 1)):
            return
        if not cint(getattr(settings, "enable_pos_invoice", 1)):
            return
    _rounded = flt(getattr(doc, "base_rounded_total", 0))
    _grand = flt(getattr(doc, "base_grand_total", 0))
    invoice_total = abs(_rounded if abs(_rounded) > 0.000001 else _grand)
    if invoice_total <= 0:
        return
    cumulative = 0.0
    for p in (doc.get("payments") or []):
        base_amt = flt(getattr(p, "base_amount", 0))
        if not base_amt:
            base_amt = flt(getattr(p, "amount", 0)) * flt(getattr(doc, "conversion_rate", 1) or 1)
        cumulative += abs(base_amt)
    cumulative = min(cumulative, invoice_total)
    ratio = (cumulative / invoice_total) if invoice_total > 0 else 0.0
    ratio = min(max(ratio, 0.0), 1.0)

    entries = frappe.get_all(
        "Commission Entry",
        filters={"source_doctype": getattr(doc, "doctype", "POS Invoice"), "source_name": doc.name, "docstatus": 1},
        fields=["name", "earned_commission", "collection_eligible_amount", "settled_amount", "paid_amount", "status", "collection_status", "commission_currency", "company_currency", "plan", "accrued_amount", "payable_amount", "outstanding_amount"],
    )
    for e in entries:
        locked = frappe.db.sql(
            "SELECT name, earned_commission, collection_eligible_amount, commission_currency, company_currency, plan, accrued_amount, payable_amount, outstanding_amount FROM `tabCommission Entry` WHERE name = %s FOR UPDATE",
            (e.name,), as_dict=True,
        )
        if not locked:
            continue
        le = locked[0]
        earned = flt(le.earned_commission)
        target_eligible = earned * ratio
        if target_eligible < 0:
            target_eligible = 0.0
        if target_eligible > earned:
            target_eligible = earned
        # F-35: enforce payout basis. For Accrued plans, settlement eligibility
        # is capped by the accrued amount; zero accrued => not payable.
        _payout_basis = "Accrued"
        try:
            if le.get("plan"):
                _payout_basis = frappe.get_cached_value("Commission Plan", le.get("plan"), "payout_basis") or "Accrued"
        except Exception:
            _payout_basis = "Accrued"
        accrued = flt(le.get("accrued_amount"))
        if _payout_basis == "Accrued":
            if accrued <= 0:
                target_eligible = 0.0
            else:
                target_eligible = min(target_eligible, accrued)
        settled = flt(e.settled_amount or e.paid_amount)
        if target_eligible <= 0:
            coll_status = "Not Eligible"
        elif target_eligible < earned:
            coll_status = "Partially Eligible"
        else:
            coll_status = "Eligible"
        if settled > 0:
            new_status = "Partially Paid" if target_eligible > settled else "Paid"
        elif target_eligible > 0 and (_payout_basis != "Accrued" or accrued > 0):
            new_status = "Payable"
        else:
            new_status = "Earned"
        payable_amount = target_eligible
        outstanding = payable_amount - settled
        if outstanding < 0:
            outstanding = 0.0
        frappe.db.set_value("Commission Entry", e.name, {
            "collection_eligible_amount": target_eligible,
            "collection_status": coll_status,
            "status": new_status,
            "payable_amount": payable_amount,
            "payable_eligible_delta": flt(target_eligible - flt(le.get("collection_eligible_amount")), 6),
            "outstanding_amount": outstanding,
        }, update_modified=False)


def _calculate_slab_amount(
    basis_amount,
    slabs,
    method="Progressive",
    attainment_pct=0.0,
    prev_attainment_pct=0.0,
    target_value=0.0,
):
    """Calculate commission for an invoice using attainment-based slabs.

    Slabs are defined in attainment-percentage bands (min_attainment /
    max_attainment). ``attainment_pct`` is the cumulative target attainment
    including this invoice. ``prev_attainment_pct`` is the attainment before
    this invoice (used for progressive marginal calculation).
    """
    if not slabs:
        return 0.0

    def _from(s):
        return flt(getattr(s, "min_attainment", None) or getattr(s, "from_amount", 0))

    def _to(s):
        v = getattr(s, "max_attainment", None)
        if v is None:
            v = getattr(s, "to_amount", None)
        return flt(v) if v not in (None, 0) else float("inf")

    def _rate(s):
        return flt(getattr(s, "rate_percentage", 0))

    def _fixed(s):
        return flt(getattr(s, "fixed_bonus", None) or getattr(s, "fixed_amount", 0))

    slabs = sorted(slabs, key=_from)

    if method == "Single":
        applicable = None
        for slab in slabs:
            if _from(slab) <= attainment_pct < _to(slab):
                applicable = slab
                break
        if applicable is None and slabs:
            if attainment_pct > _from(slabs[-1]):
                applicable = slabs[-1]
            else:
                applicable = slabs[0]
        if not applicable:
            return 0.0
        rate = _rate(applicable) / 100.0
        fixed = _fixed(applicable)
        return flt(basis_amount * rate + fixed, _cp())

    # Progressive: marginal rates across attainment bands crossed by this invoice.
    before = flt(prev_attainment_pct or 0.0)
    after = flt(attainment_pct or 0.0)
    if after < before:
        after = before
    if after <= before:
        # No attainment movement; fall back to single rate at current attainment.
        applicable = None
        for slab in slabs:
            if _from(slab) <= after <= _to(slab):
                applicable = slab
                break
        if applicable is None and slabs:
            applicable = slabs[-1] if after > _from(slabs[-1]) else slabs[0]
        if not applicable:
            return 0.0
        return flt(basis_amount * (_rate(applicable) / 100.0) + _fixed(applicable), _cp())

    total_change = after - before
    total = 0.0
    for idx, slab in enumerate(slabs):
        slab_to = float("inf") if idx == len(slabs) - 1 else _to(slab)
        lo = max(_from(slab), before)
        hi = min(slab_to, after)
        if hi <= lo:
            continue
        band_width = hi - lo
        portion = basis_amount * (band_width / total_change) if total_change else 0.0
        rate = _rate(slab) / 100.0
        total += portion * rate
    # Apply fixed bonus only when this invoice crosses into a slab, so a
    # fixed bonus is not re-applied on every subsequent invoice in the same slab.
    for idx, slab in enumerate(slabs):
        crossed = False
        if _from(slab) == 0:
            if idx == 0 and before == 0 and after > 0:
                crossed = True
        else:
            if before < _from(slab) <= after:
                crossed = True
        if crossed:
            if _fixed(slab):
                total += _fixed(slab)
            break
    return flt(total, _cp())


def _selected_slab_rate(slabs, method, attainment_pct):
    """Return the rate percentage of the slab applicable to attainment_pct."""
    if not slabs:
        return 0.0

    def _from(s):
        return flt(getattr(s, "min_attainment", None) or getattr(s, "from_amount", 0))

    def _to(s):
        v = getattr(s, "max_attainment", None)
        if v is None:
            v = getattr(s, "to_amount", None)
        return flt(v) if v not in (None, 0) else float("inf")

    slabs = sorted(slabs, key=_from)
    attainment_pct = flt(attainment_pct or 0.0)
    applicable = None
    for slab in slabs:
        if _from(slab) <= attainment_pct < _to(slab):
            applicable = slab
            break
    if applicable is None and slabs:
        if attainment_pct > _from(slabs[-1]):
            applicable = slabs[-1]
        else:
            applicable = slabs[0]
    if not applicable:
        return 0.0
    return flt(getattr(applicable, "rate_percentage", 0))


def generate_commission_on_payment(payment_entry, method=None):
    """Generate commission entries for invoices whose plan uses
    earning_event = 'On Payment', triggered by Payment Entry submit.

    Entries are only created if they do not already exist for the invoice.
    """
    # Validate the payment entry is a genuine customer receipt.
    if getattr(payment_entry, "payment_type", None) not in (None, "Receive"):
        return
    if getattr(payment_entry, "party_type", None) not in (None, "Customer"):
        return
    if getattr(payment_entry, "docstatus", 0) != 1:
        return
    # Check settings.
    if frappe.db.exists("DocType", "Commission Settings"):
        settings = frappe.get_single("Commission Settings")
        if not cint(getattr(settings, "enabled", 1)):
            return
        if not cint(getattr(settings, "enable_payment_entry", 1)):
            return

    references = payment_entry.get("references") or []
    invoice_refs = []  # list of (doctype, name)
    for ref in references:
        rdt = getattr(ref, "reference_doctype", None)
        rname = getattr(ref, "reference_name", None)
        if rdt in ("Sales Invoice", "POS Invoice") and rname:
            if flt(getattr(ref, "allocated_amount", 0)) <= 0:
                continue
            invoice_refs.append((rdt, rname))

    for rdt, invoice_name in invoice_refs:
        try:
            inv = frappe.get_doc(rdt, invoice_name)
        except frappe.DoesNotExistError:
            frappe.throw(
                _(
                    "Payment Entry {0} references missing {1} {2}. "
                    "On Payment commission generation cannot continue."
                ).format(getattr(payment_entry, "name", None), rdt, invoice_name),
                frappe.ValidationError,
            )
        # Item-level (v7) snapshots execute their frozen On Payment components.
        # The legacy loader rejects v7 unconditionally, so this must be checked
        # first; a corrupt v7 snapshot propagates and never falls back.
        from sales_commission_management.sales_commission_management.item_attribution import (
            load_item_attribution_snapshot,
        )

        item_snapshot = load_item_attribution_snapshot(inv)
        if item_snapshot:
            _execute_frozen_components(
                inv, item_snapshot, {"On Payment"}, payment_entry=payment_entry
            )
            continue
        # Prefer the frozen snapshot's plan/earning_event over the current
        # plan so later plan edits cannot change an earlier invoice's
        # commission agreement (F-18).
        snapshot = _load_invoice_attribution(inv, required=False)
        plan = None
        frozen_earning_event = None
        if snapshot:
            frozen_earning_event = snapshot.get("earning_event")
            plan_name = snapshot.get("plan")
            if plan_name:
                try:
                    plan = frappe.get_doc("Commission Plan", plan_name)
                except Exception as ex:
                    frappe.throw(
                        _("Frozen Commission Plan {0} could not be loaded for {1}: {2}").format(
                            plan_name, getattr(inv, "name", None), str(ex)
                        )
                    )
        if plan is None:
            # F-32: do NOT substitute the currently resolved plan when a frozen
            # snapshot plan exists but could not be loaded. Only resolve a
            # current plan when there is no frozen plan reference at all.
            if not (snapshot and snapshot.get("plan")):
                plan = _resolve_plan(
                    getattr(inv, "customer", None),
                    getattr(inv, "customer_group", None),
                    getattr(inv, "territory", None),
                    getattr(inv, "company", None),
                    getattr(inv, "posting_date", None),
                )
            else:
                # Frozen plan reference present but unloadable: fail closed.
                frappe.throw(
                    _("Frozen Commission Plan {0} could not be loaded for {1}.").format(
                        snapshot.get("plan"), getattr(inv, "name", None)
                    )
                )
        if not plan:
            continue
        earning_event = frozen_earning_event or getattr(plan, "earning_event", None) or "On Invoice Submit"
        if earning_event != "On Payment":
            continue
        # Entry-level idempotency (F-31): do not skip the whole invoice
        # when some entries already exist; _insert_entry() dedups per entry.
        # generate (force=True bypasses the earning_event check)
        generate_commission_entries(
            inv,
            method=method,
            force=True,
            payment_entry=payment_entry,
            on_payment_generation=True,
        )


def _get_row_stock_qty(item):
    """Get stock quantity for a Sales Invoice Item row."""
    sq = flt(getattr(item, "stock_qty", 0))
    if sq:
        return abs(sq)
    qty = abs(flt(getattr(item, "qty", 0)))
    cf = flt(getattr(item, "conversion_factor", 0)) or 1.0
    return qty * cf


def _build_return_allocations(return_doc, original_doc):
    """Map returned quantities and amounts to exact original invoice item rows.

    Uses Sales Invoice Item.sales_invoice_item to identify the original row.
    Never allocates by item_code alone.
    """
    original_items = {row.name: row for row in (original_doc.items or [])}
    allocations = {}
    for returned_item in return_doc.items or []:
        original_row_name = getattr(returned_item, "sales_invoice_item", None)
        if not original_row_name:
            frappe.throw(
                _(
                    "Return row {0} is not linked to an original Sales Invoice "
                    "Item row. Please recreate or correct the return reference."
                ).format(returned_item.idx)
            )
        original_item = original_items.get(original_row_name)
        if not original_item:
            frappe.throw(
                _(
                    "Return row {0} references invalid original invoice row {1}."
                ).format(returned_item.idx, original_row_name)
            )
        if returned_item.item_code != original_item.item_code:
            frappe.throw(
                _("Item mismatch on return row {0}.").format(returned_item.idx)
            )
        original_stock_uom = original_item.get("stock_uom")
        return_stock_uom = returned_item.get("stock_uom")
        if (
            original_stock_uom
            and return_stock_uom
            and original_stock_uom != return_stock_uom
        ):
            frappe.throw(
                _("Stock UOM mismatch for original row {0}.").format(
                    original_row_name
                )
            )
        original_cf = flt(original_item.get("conversion_factor")) or 1.0
        if original_cf <= 0:
            frappe.throw(
                _("Invalid original conversion factor for row {0}.").format(
                    original_row_name
                )
            )
        returned_stock_qty = _get_row_stock_qty(returned_item)
        returned_qty = returned_stock_qty / original_cf
        if returned_qty <= 0:
            continue
        allocation = allocations.setdefault(
            original_row_name,
            {
                "qty": 0.0,
                "stock_qty": 0.0,
                "net_company": 0.0,
            },
        )
        allocation["qty"] += returned_qty
        allocation["stock_qty"] += returned_stock_qty
        allocation["net_company"] += abs(
            flt(returned_item.get("base_net_amount"))
        )
    return allocations


def _get_submitted_return_quantities(original_doc):
    """Get cumulative submitted return quantities by original row name.

    Uses submitted return invoices as the authoritative source.
    """
    return_names = frappe.get_all(
        "Sales Invoice",
        filters={
            "return_against": original_doc.name,
            "is_return": 1,
            "docstatus": 1,
        },
        pluck="name",
    )
    if not return_names:
        return {}
    returned_rows = frappe.get_all(
        "Sales Invoice Item",
        filters={
            "parent": ["in", return_names],
            "parenttype": "Sales Invoice",
        },
        fields=[
            "name",
            "item_code",
            "sales_invoice_item",
            "qty",
            "stock_qty",
            "conversion_factor",
        ],
    )
    totals = {}
    for row in returned_rows:
        source_row = row.get("sales_invoice_item")
        if not source_row:
            frappe.throw(
                _("Submitted return item {0} has no original row reference.").format(
                    row.name
                )
            )
        original_items = {r.name: r for r in (original_doc.items or [])}
        original_item = original_items.get(source_row)
        if not original_item or row.item_code != original_item.item_code:
            frappe.throw(
                _("Invalid original invoice row reference on return item {0}.").format(
                    row.name
                )
            )
        original_cf = flt(original_item.get("conversion_factor")) or 1.0
        if original_cf <= 0:
            frappe.throw(
                _("Invalid original conversion factor for row {0}.").format(
                    source_row
                )
            )
        returned_qty = _get_row_stock_qty(row) / original_cf
        totals[source_row] = totals.get(source_row, 0.0) + returned_qty
    return totals


def _is_original_invoice_fully_returned(original_doc, returned_totals):
    """Determine whether every original invoice item row is fully returned."""
    has_items = False
    for original_item in original_doc.items or []:
        original_qty = abs(flt(original_item.qty))
        if original_qty <= 0:
            continue
        has_items = True
        source_row = original_item.name
        returned_qty = returned_totals.get(source_row, 0.0)
        if returned_qty < original_qty - 0.0001:
            return False
    return has_items


def _get_submitted_return_allocations_cumulative(original_doc):
    """Cumulative submitted return allocations by original row name.

    Returns a dict mapping original row name -> {qty, stock_qty, net_company}
    across all submitted return invoices against original_doc.
    """
    return_names = frappe.get_all(
        "Sales Invoice",
        filters={
            "return_against": original_doc.name,
            "is_return": 1,
            "docstatus": 1,
        },
        pluck="name",
    )
    if not return_names:
        return {}
    returned_rows = frappe.get_all(
        "Sales Invoice Item",
        filters={
            "parent": ["in", return_names],
            "parenttype": "Sales Invoice",
        },
        fields=[
            "name",
            "item_code",
            "sales_invoice_item",
            "qty",
            "stock_qty",
            "conversion_factor",
            "base_net_amount",
        ],
    )
    original_items = {r.name: r for r in (original_doc.items or [])}
    totals = {}
    for row in returned_rows:
        source_row = row.get("sales_invoice_item")
        if not source_row:
            continue
        original_item = original_items.get(source_row)
        if not original_item or row.get("item_code") != original_item.item_code:
            continue
        original_cf = flt(original_item.get("conversion_factor")) or 1.0
        if original_cf <= 0:
            continue
        returned_stock_qty = _get_row_stock_qty(row)
        returned_qty = returned_stock_qty / original_cf
        allocation = totals.setdefault(
            source_row,
            {"qty": 0.0, "stock_qty": 0.0, "net_company": 0.0},
        )
        allocation["qty"] += returned_qty
        allocation["stock_qty"] += returned_stock_qty
        allocation["net_company"] += abs(flt(row.get("base_net_amount")))
    return totals


_RETURN_MONEY_TOLERANCE = 0.005
_RETURN_QTY_TOLERANCE = 0.0001


def _get_return_adjustment_remaining_balances(original_entry):
    adjustments = frappe.get_all(
        "Commission Entry",
        filters={
            "original_entry": original_entry,
            "event_type": "Return Adjustment",
            "docstatus": 1,
        },
        fields=[
            "name",
            "commission_basis_amount",
            "earned_commission",
            "accrued_amount",
            "source_qty",
        ],
        order_by="name desc",
    )
    if not adjustments:
        return []
    adjustment_names = [row.name for row in adjustments]
    reversals = frappe.get_all(
        "Commission Entry",
        filters={
            "reverses_entry": ["in", adjustment_names],
            "event_type": "Cancellation Reversal",
            "docstatus": 1,
        },
        fields=[
            "reverses_entry",
            "commission_basis_amount",
            "earned_commission",
            "accrued_amount",
            "source_qty",
        ],
    )
    reversed_totals = {}
    for reversal in reversals:
        totals = reversed_totals.setdefault(
            reversal.reverses_entry,
            {
                "basis": 0.0,
                "commission": 0.0,
                "accrued": 0.0,
                "qty": 0.0,
            },
        )
        totals["basis"] += abs(flt(reversal.commission_basis_amount))
        totals["commission"] += abs(flt(reversal.earned_commission))
        totals["accrued"] += abs(flt(reversal.accrued_amount))
        totals["qty"] += abs(flt(reversal.source_qty))

    results = []
    for adjustment in adjustments:
        reversed_amounts = reversed_totals.get(adjustment.name, {})
        remaining = {
            "name": adjustment.name,
            "basis": (
                abs(flt(adjustment.commission_basis_amount))
                - reversed_amounts.get("basis", 0.0)
            ),
            "commission": (
                abs(flt(adjustment.earned_commission))
                - reversed_amounts.get("commission", 0.0)
            ),
            "accrued": (
                abs(flt(adjustment.accrued_amount))
                - reversed_amounts.get("accrued", 0.0)
            ),
            "qty": (
                abs(flt(adjustment.source_qty))
                - reversed_amounts.get("qty", 0.0)
            ),
        }
        tolerances = {
            "basis": _RETURN_MONEY_TOLERANCE,
            "commission": _RETURN_MONEY_TOLERANCE,
            "accrued": _RETURN_MONEY_TOLERANCE,
            "qty": _RETURN_QTY_TOLERANCE,
        }
        for field, tolerance in tolerances.items():
            if remaining[field] < -tolerance:
                frappe.throw(
                    _(
                        "Return Adjustment {0} is over-reversed for {1}. "
                        "Check its cancellation history."
                    ).format(adjustment.name, field)
                )
            remaining[field] = max(0.0, remaining[field])
        results.append(remaining)
    return results


def _allocate_cancellation_excess(original_entry, excess, adjustment_balances):
    _comm_precision = _cp(getattr(original_entry, "commission_currency", None))
    _company_precision = _cp(getattr(original_entry, "company_currency", None))
    remaining = {
        "commission": max(0.0, flt(excess.get("commission"))),
        "basis": max(0.0, flt(excess.get("basis"))),
        "accrued": max(0.0, flt(excess.get("accrued"))),
        "qty": max(0.0, flt(excess.get("qty"))),
    }
    allocations = []
    for adjustment in adjustment_balances:
        allocation = {
            "adjustment": adjustment["name"],
            "commission": flt(
                min(remaining["commission"], adjustment["commission"]), _comm_precision
            ),
            "basis": flt(
                min(remaining["basis"], adjustment["basis"]), _company_precision
            ),
            "accrued": flt(
                min(remaining["accrued"], adjustment["accrued"]), _comm_precision
            ),
            "qty": flt(
                min(remaining["qty"], adjustment["qty"]), 6
            ),
        }
        if (
            allocation["commission"] > 0
            or allocation["basis"] > 0
            or allocation["accrued"] > 0
            or allocation["qty"] > 0
        ):
            allocations.append(allocation)
        remaining["commission"] = max(
            0.0, remaining["commission"] - allocation["commission"]
        )
        remaining["basis"] = max(0.0, remaining["basis"] - allocation["basis"])
        remaining["accrued"] = max(
            0.0, remaining["accrued"] - allocation["accrued"]
        )
        remaining["qty"] = max(0.0, remaining["qty"] - allocation["qty"])

    if (
        remaining["commission"] > _RETURN_MONEY_TOLERANCE
        or remaining["basis"] > _RETURN_MONEY_TOLERANCE
        or remaining["accrued"] > _RETURN_MONEY_TOLERANCE
        or remaining["qty"] > _RETURN_QTY_TOLERANCE
    ):
        frappe.throw(
            _(
                "Cannot fully reconcile cancellation excess for entry {0}: "
                "unallocated commission={1}, basis={2}, accrued={3}, qty={4}."
            ).format(
                original_entry,
                remaining["commission"],
                remaining["basis"],
                remaining["accrued"],
                remaining["qty"],
            )
        )
    return allocations


def _sum_return_adjustment_balances(adjustment_balances):
    total = {
        "basis": 0.0,
        "commission": 0.0,
        "accrued": 0.0,
        "qty": 0.0,
    }
    for adj in adjustment_balances:
        total["basis"] += adj["basis"]
        total["commission"] += adj["commission"]
        total["accrued"] += adj["accrued"]
        total["qty"] += adj["qty"]
    return total



def _active_return_financial_totals(original_entry):
    """Return active cumulative return adjustment balances."""
    adjustment_balances = (
        _get_return_adjustment_remaining_balances(original_entry)
    )
    return _sum_return_adjustment_balances(adjustment_balances)


def _get_original_split_share(orig, snapshot):
    company_basis = abs(flt(orig.company_basis_amount))
    allocated_basis = abs(flt(orig.commission_basis_amount))
    if company_basis <= 0:
        frappe.throw(
            _("Cannot determine original company basis for {0}.").format(
                orig.name
            )
        )
    derived_share = allocated_basis / company_basis
    snapshot_share = flt((snapshot or {}).get("split_share"))
    if snapshot_share > 0:
        if not 0 < snapshot_share <= 1.0001:
            frappe.throw(
                _("Invalid contributor split for {0}.").format(orig.name)
            )
        if abs(snapshot_share - derived_share) > 0.001:
            frappe.throw(
                _("Contributor split snapshot mismatch for {0}.").format(
                    orig.name
                )
            )
        return snapshot_share
    if 0 < derived_share <= 1.0001:
        return derived_share
    frappe.throw(
        _("Invalid contributor split for {0}.").format(orig.name)
    )


def _validate_existing_cancellation_reversal(
    existing_doc,
    target_adjustment,
    original_entry,
    allocation,
):
    _comm_precision = _cp(getattr(original_entry, "commission_currency", None))
    _company_precision = _cp(getattr(original_entry, "company_currency", None))
    if (
        existing_doc.reverses_entry != target_adjustment
        or existing_doc.original_entry != original_entry
        or abs(
            flt(existing_doc.earned_commission)
            - flt(allocation["commission"], _comm_precision)
        ) > _RETURN_MONEY_TOLERANCE
        or abs(
            flt(existing_doc.commission_basis_amount)
            - flt(allocation["basis"], _company_precision)
        ) > _RETURN_MONEY_TOLERANCE
        or abs(
            flt(existing_doc.accrued_amount)
            - flt(allocation["accrued"], _comm_precision)
        ) > _RETURN_MONEY_TOLERANCE
        or abs(
            flt(existing_doc.source_qty)
            - flt(allocation["qty"], 6)
        ) > _RETURN_QTY_TOLERANCE
    ):
        frappe.throw(
            _(
                "Existing cancellation reversal {0} does not match "
                "the expected allocation for {1}."
            ).format(existing_doc.name, target_adjustment)
        )


def _calculate_return_basis_company(orig, original_item, allocation, snapshot, original_qty):
    """Calculate returned basis in company currency after contributor split.

    Handles Net Total, Gross Profit, Net Profit, and Fixed Amount basis types.
    Applies the original contributor split to the returned basis.
    """
    split_share = _get_original_split_share(orig, snapshot)
    basis_type = orig.commission_basis
    if basis_type == "Net Total":
        full_returned_basis = flt(allocation["net_company"])
    elif basis_type in ("Gross Profit", "Net Profit"):
        original_net = abs(flt(original_item.base_net_amount))
        original_profit = abs(flt(orig.company_basis_amount))
        original_cost = original_net - original_profit
        if original_cost < -0.01:
            frappe.throw(
                _("Invalid original cost snapshot for entry {0}.").format(
                    orig.name
                )
            )
        original_stock_qty = _get_row_stock_qty(original_item)
        if original_stock_qty <= 0:
            frappe.throw(
                _("Cannot determine original stock quantity for row {0}.").format(
                    original_item.name
                )
            )
        returned_cost = (
            max(0.0, original_cost)
            * allocation["stock_qty"]
            / original_stock_qty
        )
        full_returned_basis = allocation["net_company"] - returned_cost
    elif basis_type in ("Fixed Amount", "Fixed"):
        if original_qty <= 0:
            frappe.throw(
                _("Invalid original quantity for entry {0}.").format(
                    orig.name
                )
            )
        quantity_ratio = (
            flt(allocation["qty"]) / original_qty
        )
        # company_basis_amount is stored in company currency
        # and represents the full basis before contributor allocation.
        full_returned_basis = (
            abs(flt(orig.company_basis_amount)) * quantity_ratio
        )
    else:
        full_returned_basis = flt(allocation["net_company"])
    # Apply contributor split.
    returned_basis = full_returned_basis * split_share
    return flt(returned_basis, 6)

def _validate_commission_fx_snapshot(orig):
    import math

    orig_comm_curr = getattr(orig, "commission_currency", None)
    orig_comp_curr = getattr(orig, "company_currency", None)

    if not orig_comm_curr or not orig_comp_curr:
        frappe.throw(
            _("Missing commission or company currency for entry {0}.").format(
                orig.name
            )
        )

    orig_rate = flt(orig.commission_to_company_rate)

    if not math.isfinite(orig_rate) or orig_rate <= 0:
        frappe.throw(
            _("Invalid commission-to-company rate for entry {0}.").format(
                orig.name
            )
        )

    if orig_comm_curr == orig_comp_curr:
        if abs(orig_rate - 1.0) > 1e-9:
            frappe.throw(
                _("Commission and company currencies match but rate is not 1.0 "
                  "for entry {0}.").format(orig.name)
            )

    if orig_comm_curr != orig_comp_curr and orig_rate <= 0:
        frappe.throw(
            _("Invalid commission-to-company rate for foreign currency "
              "entry {0}.").format(orig.name)
        )

    # When commission currency equals transaction currency, the stored rate
    # should be consistent with the conversion_rate_snapshot.
    if orig_comm_curr == getattr(orig, "transaction_currency", None):
        snapshot_rate = flt(getattr(orig, "conversion_rate_snapshot", 0))
        if not math.isfinite(snapshot_rate) or snapshot_rate <= 0:
            frappe.throw(
                _("Missing or invalid transaction conversion rate snapshot "
                  "for entry {0}.").format(orig.name)
            )
        if abs(orig_rate - snapshot_rate) > 1e-6:
            frappe.throw(
                _("Commission-to-company rate {0} does not match transaction "
                  "conversion rate {1} for entry {2}.").format(
                    orig_rate, snapshot_rate, orig.name
                )
            )


def handle_return_invoice(doc, method=None):
    """Handle credit notes / returns: create proportional clawback entries.

    Uses exact original invoice item row matching via sales_invoice_item.
    Fails closed on missing/invalid original invoice references.
    """
    original_name = getattr(doc, "return_against", None)
    if not original_name:
        return

    if _entries_exist(doc.name, getattr(doc, "doctype", None)):
        return

    # Lock original invoice to serialize concurrent return processing.
    frappe.db.sql(
        """
        SELECT name
        FROM `tabSales Invoice`
        WHERE name = %s
        FOR UPDATE
        """,
        original_name,
    )

    # Fail closed: do not suppress original invoice lookup errors.
    original_doc = frappe.get_doc("Sales Invoice", original_name)
    if original_doc.docstatus != 1:
        frappe.throw(_("Original invoice must be submitted."))
    if original_doc.company != doc.company:
        frappe.throw(
            _("Return and original invoice must have the same company.")
        )
    if original_doc.customer != doc.customer:
        frappe.throw(
            _("Return and original invoice must have the same customer.")
        )

    original_items = {row.name: row for row in (original_doc.items or [])}

    # Build exact row allocations from return document.
    allocations = _build_return_allocations(doc, original_doc)

    # Get submitted return quantities (authoritative source).
    returned_totals = _get_submitted_return_quantities(original_doc)
    invoice_fully_returned = _is_original_invoice_fully_returned(
        original_doc, returned_totals
    )

    original_entries = frappe.get_all(
        "Commission Entry",
        filters={"sales_invoice": original_name, "docstatus": 1},
        fields=[
            "name",
            "item_code",
            "source_row",
            "source_qty",
            "source_uom",
            "earned_commission",
            "commission_basis_amount",
            "company_basis_amount",
            "fixed_amount_snapshot",
            "calculation_snapshot",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "commission_basis",
            "plan",
            "transaction_currency",
            "company_currency",
            "commission_currency",
            "conversion_rate_snapshot",
            "commission_to_company_rate",
            "pool_code",
        ],
    )
    if not original_entries:
        return

    # Process Fixed Per Invoice entries first (invoice-level, not row-level).
    # These do not require an anchor row in the current return.
    for orig in original_entries:
        snapshot = frappe.parse_json(orig.calculation_snapshot or "{}") or {}
        calc_method = snapshot.get("calculation_method") or "Percentage"
        if calc_method != "Fixed Per Invoice":
            continue
        if not invoice_fully_returned:
            continue

        item = orig.item_code
        key = orig.get("name")
        original_item = original_items.get(orig.source_row)
        if not original_item:
            # For invoice-level, try to find any original item.
            if not original_items:
                frappe.throw(
                    _("Missing original invoice items for entry {0}.").format(orig.name)
                )
            original_item = list(original_items.values())[0]

        original_qty = abs(flt(orig.source_qty))
        if original_qty <= 0:
            original_qty = abs(flt(original_item.qty))
        if original_qty <= 0:
            frappe.throw(
                _("Cannot determine original quantity for entry {0}.").format(
                    orig.name
                )
            )

        history = _active_return_financial_totals(orig.name)
        already_returned_qty = history.get("qty", 0.0)
        # Fixed Per Invoice: reverse only once (full invoice).
        if history.get("commission", 0.0) > 0:
            # Already reversed; skip.
            continue

        ratio = 1.0

        clawback_commission = -1 * flt(orig.earned_commission) * ratio
        clawback_basis = -1 * flt(orig.commission_basis_amount) * ratio
        clawback_company_basis = -1 * flt(orig.company_basis_amount) * ratio

        from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import _accrued_for_entry

        _orig_accrued = _accrued_for_entry(orig.name)
        clawback_accrued = -1 * flt(_orig_accrued) * ratio

        ev_key = _event_key(
            getattr(doc, "doctype", "Sales Invoice"),
            doc.name,
            orig.get("name"),
            orig.get("plan"),
            orig.get("pool_code"),
            orig.beneficiary_type,
            orig.sales_person or orig.sales_partner,
            "Return Adjustment",
        )

        existing = frappe.db.get_value(
            "Commission Entry", {"event_key": ev_key, "docstatus": ["!=", 2]}, "name"
        )
        if existing:
            continue

        # Validate only entries that will generate a Return Adjustment.
        _validate_commission_fx_snapshot(orig)

        alloc_pct = flt(getattr(orig, "beneficiary_allocation_pct", 0) or 0, 6)
        if not alloc_pct:
            cb = abs(flt(getattr(orig, "company_basis_amount", 0)))
            cba = abs(flt(getattr(orig, "commission_basis_amount", 0)))
            alloc_pct = flt((cba / cb * 100.0) if cb else 100.0, 6)

        orig_net = getattr(orig, "target_net_sales_company_amount", None)
        orig_cogs = getattr(orig, "target_cogs_company_amount", None)
        orig_gp = getattr(orig, "target_gross_profit_company_amount", None)
        if orig_net is None:
            # Fallback: derive from source item if available. Do not guess COGS;
            # leave GP/COGS snapshots unset when posted cost is not traceable.
            try:
                src_row = getattr(orig, "source_row", None)
                if src_row and frappe.db.exists("Sales Invoice Item", src_row):
                    src_item = frappe.db.get_value(
                        "Sales Invoice Item",
                        src_row,
                        ["base_net_amount", "net_amount", "valuation_rate", "qty", "conversion_factor"],
                        as_dict=True,
                    )
                    orig_net = flt(src_item.get("base_net_amount") or src_item.get("net_amount"))
                    cogs_full = _resolve_posted_cost(
                        frappe._dict(
                            {
                                **src_item,
                                "item_code": orig.item_code,
                                "name": src_row,
                                "parent": original_name,
                            }
                        ),
                        doc.company,
                        getattr(orig, "company_currency", None),
                    )
                    if cogs_full is not None:
                        orig_cogs = flt(cogs_full, 6)
                        orig_gp = flt(orig_net - orig_cogs, 6)
                    else:
                        orig_cogs = None
                        orig_gp = None
            except Exception:
                pass

        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "event_key": ev_key,
                "event_type": "Return Adjustment",
                "company": doc.company,
                "posting_date": doc.posting_date,
                "source_doctype": "Sales Invoice",
                "source_name": doc.name,
                "original_invoice": original_name,
                "return_invoice": doc.name,
                "plan": orig.plan,
                "pool_code": orig.pool_code,
                "beneficiary_type": orig.beneficiary_type,
                "sales_person": orig.sales_person,
                "sales_partner": orig.sales_partner,
                "source_row": getattr(orig, "source_row", None),
                "source_qty": flt(-abs(original_qty), 6),
                "original_entry": orig.name,
                "item_code": orig.item_code,
                "commission_basis": orig.commission_basis,
                "company_basis_amount": flt(clawback_company_basis, _cp(getattr(orig, "company_currency", None))),
                "commission_basis_amount": flt(clawback_basis, _cp(getattr(orig, "company_currency", None))),
                "target_net_sales_company_amount": flt(-abs(flt(orig_net or 0)), 6) if orig_net is not None else None,
                "target_cogs_company_amount": flt(-abs(flt(orig_cogs or 0)), 6) if orig_cogs is not None else None,
                "target_gross_profit_company_amount": (
                    flt(-abs(flt(orig_gp)), 6)
                    if orig_gp is not None
                    else (
                        flt(-abs(flt(orig_net) - flt(orig_cogs)), 6)
                        if orig_net is not None and orig_cogs is not None
                        else None
                    )
                ),
                "beneficiary_allocation_pct": alloc_pct,
                "transaction_currency": orig.transaction_currency,
                "company_currency": orig.company_currency,
                "conversion_rate_snapshot": orig.conversion_rate_snapshot,
                "commission_currency": orig.get("commission_currency"),
                "commission_to_company_rate": flt(
                    orig.commission_to_company_rate
                ),
                "earned_delta": flt(clawback_commission, 6),
                "sales_invoice": doc.name,
                "exchange_rate": orig.conversion_rate_snapshot,
                "earned_commission": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "collection_eligible_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "payable_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "accrued_amount": flt(clawback_accrued, _cp(getattr(orig, "commission_currency", None))),
                "paid_amount": 0,
                "settled_amount": 0,
                "outstanding_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "status": "Reversed",
                "remarks": f"Clawback for return {doc.name} against {original_name}",
            }
        )
        _previous_generation = getattr(frappe.flags, "in_commission_generation", False)
        frappe.flags.in_commission_generation = True
        try:
            entry.insert(ignore_permissions=True)
        except frappe.DuplicateEntryError:
            continue
        finally:
            frappe.flags.in_commission_generation = _previous_generation
        entry.submit()

    for orig in original_entries:
        item = orig.item_code
        key = orig.get("name")

        snapshot = frappe.parse_json(orig.calculation_snapshot or "{}") or {}
        calc_method = snapshot.get("calculation_method") or "Percentage"

        # Skip Fixed Per Invoice (handled above).
        if calc_method == "Fixed Per Invoice":
            continue

        original_item = original_items.get(orig.source_row)
        if not original_item:
            frappe.throw(
                _("Missing original invoice row for entry {0}.").format(orig.name)
            )

        original_qty = abs(flt(orig.source_qty))
        if original_qty <= 0:
            original_qty = abs(flt(original_item.qty))
        if original_qty <= 0:
            frappe.throw(
                _("Cannot determine original quantity for entry {0}.").format(
                    orig.name
                )
            )

        # Find the returned quantity for this exact original row.
        allocation = allocations.get(orig.source_row)
        if not allocation:
            # No return for this row; skip.
            continue

        rq = allocation["qty"]

        # Skip if no return quantity for this item.
        if rq <= 0:
            continue

        # Get active return financial totals (cancellation-aware).
        history = _active_return_financial_totals(orig.name)
        original_basis = abs(flt(orig.commission_basis_amount))
        original_commission = abs(flt(orig.earned_commission))
        original_accrued = abs(flt(history.get("accrued", 0))) or abs(flt(orig.accrued_amount))

        # remaining quantity that can still be returned
        already_returned_qty = history.get("qty", 0.0)
        remaining_qty = max(0.0, original_qty - already_returned_qty)
        if remaining_qty <= 0:
            continue

        # Reject if return exceeds remaining (do not silently cap).
        if rq > remaining_qty + 0.0001:
            frappe.throw(
                _(
                    "Return quantity {0} exceeds remaining returnable quantity {1} "
                    "for item {2} in entry {3}."
                ).format(rq, remaining_qty, item, orig.name)
            )

        effective_returned = min(rq, remaining_qty)
        if effective_returned <= 0:
            continue

        # Cumulative returned quantity (for Fixed Per Line).
        cumulative_returned = already_returned_qty + effective_returned

        # Calculate the reversal ratio.
        basis_type = orig.commission_basis

        if calc_method in ("Fixed Per Unit",):
            ratio = (effective_returned / original_qty) if original_qty else 0.0
        elif calc_method == "Fixed Per Line":
            # This contains all submitted returns, including the current return.
            cumulative_returned = flt(
                returned_totals.get(orig.source_row, 0)
            )
            if cumulative_returned > original_qty + 0.0001:
                frappe.throw(
                    _("Returned quantity exceeds original quantity for row {0}.").format(
                        orig.source_row
                    )
                )
            # Wait until the complete original invoice row is returned.
            if cumulative_returned < original_qty - 0.0001:
                continue
            # Reverse only the remaining commission.
            remaining_commission = max(
                0.0,
                original_commission - history.get("commission", 0.0)
            )
            if remaining_commission <= 0.005:
                continue
            ratio = remaining_commission / original_commission
        else:
            returned_basis = _calculate_return_basis_company(
                orig, original_item, allocation, snapshot, original_qty
            )
            if original_basis > 0:
                ratio = min(1.0, returned_basis / original_basis)
            else:
                ratio = (effective_returned / original_qty) if original_qty else 0.0

        # Enforce cumulative limits.
        remaining_basis_limit = max(0.0, original_basis - history.get("basis", 0.0))
        if clawback_basis_abs := abs(flt(orig.commission_basis_amount) * ratio):
            if clawback_basis_abs > remaining_basis_limit + 0.0001:
                ratio = remaining_basis_limit / original_basis if original_basis > 0 else 0.0
        remaining_comm_limit = max(0.0, original_commission - history.get("commission", 0.0))
        clawback_comm_abs = abs(flt(orig.earned_commission) * ratio)
        if clawback_comm_abs > remaining_comm_limit + 0.0001:
            ratio = remaining_comm_limit / original_commission if original_commission > 0 else 0.0

        if ratio < 0:
            ratio = 0.0
        if ratio > 1:
            ratio = 1.0

        if ratio <= 0:
            continue

        clawback_commission = -1 * flt(orig.earned_commission) * ratio
        clawback_basis = -1 * flt(orig.commission_basis_amount) * ratio
        clawback_company_basis = -1 * flt(orig.company_basis_amount) * ratio

        # Reverse the accrued portion proportionally.
        from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import _accrued_for_entry

        _orig_accrued = _accrued_for_entry(orig.name)
        _already_reversed_accrued = history.get("accrued", 0.0)
        _remaining_accrued = max(0.0, abs(_orig_accrued) - _already_reversed_accrued)
        clawback_accrued = -1 * min(abs(_orig_accrued) * ratio, _remaining_accrued)

        ev_key = _event_key(
            getattr(doc, "doctype", "Sales Invoice"),
            doc.name,
            orig.get("name"),
            orig.get("plan"),
            orig.get("pool_code"),
            orig.beneficiary_type,
            orig.sales_person or orig.sales_partner,
            "Return Adjustment",
        )

        existing = frappe.db.get_value(
            "Commission Entry", {"event_key": ev_key, "docstatus": ["!=", 2]}, "name"
        )
        if existing:
            continue

        # Validate only entries that will generate a Return Adjustment.
        _validate_commission_fx_snapshot(orig)

        alloc_pct = flt(_get_original_split_share(orig, snapshot) * 100.0, 6)
        returned_net_sales = flt(allocation.get("net_company", 0), 6)
        returned_cogs = None
        # Compute actual returned COGS (full, before split) for target-independent GP.
        # Do not guess COGS; if not traceable, leave COGS/GP snapshots unset.
        try:
            original_stock_qty = _get_row_stock_qty(original_item)
            if original_stock_qty > 0:
                cogs_full = _resolve_posted_cost(
                    original_item, doc.company, getattr(orig, "company_currency", None)
                )
                if cogs_full is not None:
                    returned_cogs = flt(
                        flt(cogs_full) * flt(allocation.get("stock_qty", 0)) / original_stock_qty,
                        6,
                    )
        except Exception:
            returned_cogs = None
        returned_gp = (
            flt(returned_net_sales - flt(returned_cogs), 6)
            if returned_cogs is not None
            else None
        )

        entry = frappe.get_doc(
            {
                "doctype": "Commission Entry",
                "event_key": ev_key,
                "event_type": "Return Adjustment",
                "company": doc.company,
                "posting_date": doc.posting_date,
                "source_doctype": "Sales Invoice",
                "source_name": doc.name,
                "original_invoice": original_name,
                "return_invoice": doc.name,
                "plan": orig.plan,
                "pool_code": orig.pool_code,
                "beneficiary_type": orig.beneficiary_type,
                "sales_person": orig.sales_person,
                "sales_partner": orig.sales_partner,
                "source_row": getattr(orig, "source_row", None),
                "source_qty": flt(-abs(effective_returned), 6),
                "original_entry": orig.name,
                "item_code": orig.item_code,
                "commission_basis": orig.commission_basis,
                "company_basis_amount": flt(clawback_company_basis, _cp(getattr(orig, "company_currency", None))),
                "commission_basis_amount": flt(clawback_basis, _cp(getattr(orig, "company_currency", None))),
                "target_net_sales_company_amount": flt(-abs(returned_net_sales), 6),
                "target_cogs_company_amount": (
                    flt(-abs(flt(returned_cogs)), 6) if returned_cogs is not None else None
                ),
                "target_gross_profit_company_amount": (
                    flt(-abs(flt(returned_gp)), 6) if returned_gp is not None else None
                ),
                "beneficiary_allocation_pct": alloc_pct,
                "transaction_currency": orig.transaction_currency,
                "company_currency": orig.company_currency,
                "conversion_rate_snapshot": orig.conversion_rate_snapshot,
                "commission_currency": orig.get("commission_currency"),
                "commission_to_company_rate": flt(
                    orig.commission_to_company_rate
                ),
                "earned_delta": flt(clawback_commission, 6),
                "sales_invoice": doc.name,
                "exchange_rate": orig.conversion_rate_snapshot,
                "earned_commission": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "collection_eligible_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "payable_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "accrued_amount": flt(clawback_accrued, _cp(getattr(orig, "commission_currency", None))),
                "paid_amount": 0,
                "settled_amount": 0,
                "outstanding_amount": flt(clawback_commission, _cp(getattr(orig, "commission_currency", None))),
                "status": "Reversed" if ratio >= 0.999 else "Adjusted",
                "remarks": f"Clawback for return {doc.name} against {original_name}",
            }
        )
        _previous_generation = getattr(frappe.flags, "in_commission_generation", False)
        frappe.flags.in_commission_generation = True
        try:
            entry.insert(ignore_permissions=True)
        except frappe.DuplicateEntryError:
            continue
        finally:
            frappe.flags.in_commission_generation = _previous_generation
        entry.submit()
def reverse_commission_entries(doc, method=None):
    """Triggered on Sales Invoice cancellation: full clawback of all entries."""
    _rev_filters = {"docstatus": 1}
    if getattr(doc, "doctype", "Sales Invoice") == "Sales Invoice":
        _rev_or = [
            {"sales_invoice": doc.name},
            {"source_doctype": getattr(doc, "doctype", "Sales Invoice"), "source_name": doc.name},
        ]
    else:
        _rev_or = [{"source_doctype": getattr(doc, "doctype", "Sales Invoice"), "source_name": doc.name}]
    existing_entries = frappe.get_all(
        "Commission Entry",
        filters=_rev_filters,
        or_filters=_rev_or,
        fields=[
            "name",
            "earned_commission",
            "commission_basis_amount",
            "plan",
            "pool_code",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "item_code",
            "source_row",
            "paid_amount",
            "settled_amount",
        ],
    )
    # Lock the original Commission Entry rows in deterministic order before
    # any lifecycle checks, so concurrent cancellations/settlements cannot race.
    for _locked in sorted(existing_entries, key=lambda r: r.get("name") or ""):
        frappe.db.sql(
            "SELECT name FROM `tabCommission Entry` WHERE name = %s FOR UPDATE",
            _locked.get("name"),
        )
    # Re-read the latest state while holding the locks.
    _rev_filters = {"docstatus": 1}
    if getattr(doc, "doctype", "Sales Invoice") == "Sales Invoice":
        _rev_or = [
            {"sales_invoice": doc.name},
            {"source_doctype": getattr(doc, "doctype", "Sales Invoice"), "source_name": doc.name},
        ]
    else:
        _rev_or = [{"source_doctype": getattr(doc, "doctype", "Sales Invoice"), "source_name": doc.name}]
    existing_entries = frappe.get_all(
        "Commission Entry",
        filters=_rev_filters,
        or_filters=_rev_or,
        fields=[
            "name",
            "earned_commission",
            "commission_basis_amount",
            "plan",
            "pool_code",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "item_code",
            "source_row",
            "paid_amount",
            "settled_amount",
        ],
    )
    # Guard: if commission has already been reclassified to payable or paid,
    # invoice cancellation cannot be safely auto-reversed. Require resolution
    # of the commission position first. Fail closed on any error.
    for entry in existing_entries:
        from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import (
            _reclassified_for_entry as _recl,
        )

        reclassified = _recl(entry.name, use_company_amount=True)
        # Authoritative payout status from the submitted Commission Payout Event
        # ledger, not the entry's paid_amount snapshot.
        payout_events = frappe.get_all(
            "Commission Payout Event",
            filters={"commission_entry": entry.name, "docstatus": 1},
            fields=["event_type", "commission_amount"],
        )
        paid = 0.0
        has_recovery_activity = False
        for ev in payout_events or []:
            et = ev.get("event_type")
            if et == "Payout":
                paid += flt(ev.get("commission_amount"))
            elif et == "Payout Reversal":
                paid -= flt(ev.get("commission_amount"))
            elif et in ("Recovery", "Recovery Reversal"):
                # Recovery lifecycle implies funds were previously disbursed;
                # treat as blocking activity even when net payout is zero.
                has_recovery_activity = True
        if paid == 0 and not has_recovery_activity:
            paid = flt(entry.get("paid_amount"))
        disbursed = has_recovery_activity or (paid and abs(paid) > 0.005)
        if (reclassified and abs(reclassified) > 0.005) or disbursed:
            frappe.throw(
                _(
                    "Cannot cancel Sales Invoice {0}: commission entry {1} has "
                    "reclassified ({2}) or paid/recovered ({3}) amounts that require "
                    "manual resolution before cancellation."
                ).format(doc.name, entry.name, reclassified, paid)
            )
    for entry in existing_entries:
        original = frappe.get_doc("Commission Entry", entry.name)
        from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import _accrued_for_entry

        # Fail closed: do not fall back to stale accrued_amount.
        _total_accrued = _accrued_for_entry(original.name, use_company_amount=True)
        # Subtract amounts already reclassified to payable by submitted settlements.
        from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import _reclassified_for_entry

        _already_reclassified = _reclassified_for_entry(original.name, use_company_amount=True)
        _orig_accrued = flt(_total_accrued - _already_reclassified)
        ev_key = _event_key(
            getattr(doc, "doctype", "Sales Invoice"),
            doc.name,
            entry.get("source_row"),
            entry.get("plan"),
            entry.get("pool_code"),
            entry.beneficiary_type,
            entry.sales_person or entry.sales_partner,
            "Cancellation Reversal",
        )
        existing = frappe.db.get_value(
            "Commission Entry", {"event_key": ev_key, "docstatus": ["!=", 2]}, "name"
        )
        if existing:
            continue

        clawback = frappe.copy_doc(original)
        clawback.event_key = ev_key
        clawback.event_type = "Cancellation Reversal"
        # Use the actual cancellation event date for reporting, not the
        # original invoice date inherited via copy_doc.
        clawback.posting_date = frappe.utils.nowdate()
        # Reverse the signed sales-basis and quantity fields as well.
        clawback.source_qty = -1 * flt(original.source_qty)
        clawback.commission_qty = -1 * flt(original.commission_qty)
        clawback.transaction_basis_amount = -1 * flt(original.transaction_basis_amount)
        clawback.company_basis_amount = -1 * flt(original.company_basis_amount)
        clawback.earned_commission = -1 * flt(original.earned_commission)
        clawback.commission_basis_amount = -1 * flt(original.commission_basis_amount)
        clawback.earned_delta = -1 * flt(original.earned_delta)
        if getattr(original, "target_net_sales_company_amount", None) is not None:
            clawback.target_net_sales_company_amount = -1 * flt(original.target_net_sales_company_amount)
        if getattr(original, "target_cogs_company_amount", None) is not None:
            clawback.target_cogs_company_amount = -1 * flt(original.target_cogs_company_amount)
        if getattr(original, "target_gross_profit_company_amount", None) is not None:
            clawback.target_gross_profit_company_amount = -1 * flt(original.target_gross_profit_company_amount)
        clawback.beneficiary_allocation_pct = flt(getattr(original, "beneficiary_allocation_pct", 0) or 0)
        # Reverse all financial balances, not just earned.
        clawback.collection_eligible_amount = -1 * flt(original.collection_eligible_amount)
        clawback.payable_amount = -1 * flt(original.payable_amount)
        # Derive the full reversed payable-eligible amount from the original's
        # aggregate eligibility, not just the latest event delta (which is an
        # incremental change and would understate multi-payment reversals).
        _orig_eligible = flt(original.collection_eligible_amount)
        if _orig_eligible == 0:
            _orig_eligible = flt(original.payable_amount)
        clawback.payable_eligible_delta = -1 * _orig_eligible
        clawback.reserved_delta = -1 * flt(original.reserved_delta)
        clawback.paid_delta = -1 * flt(original.paid_delta)
        clawback.settled_amount = -1 * flt(original.settled_amount)
        clawback.paid_amount = -1 * flt(original.paid_amount)
        clawback.accrued_amount = -1 * flt(original.accrued_amount)
        clawback.accrued_reversal_company_amount = -1 * flt(_orig_accrued)
        clawback.outstanding_amount = clawback.earned_commission
        clawback.status = "Reversed"
        clawback.collection_status = "Not Eligible"
        clawback.settlement_status = "Not Reserved"
        clawback.remarks = f"Clawback due to cancellation of {doc.name}"
        clawback.reverses_entry = original.name
        clawback.original_entry = original.original_entry or original.name
        _previous_generation = getattr(frappe.flags, "in_commission_generation", False)
        frappe.flags.in_commission_generation = True
        try:
            clawback.insert(ignore_permissions=True)
        except frappe.DuplicateEntryError:
            continue
        finally:
            frappe.flags.in_commission_generation = _previous_generation
        clawback.submit()

        # Mark the original entry as reversed so it is excluded from settlement
        # and its balances are zeroed (prevents double-availability). This is a
        # critical financial operation; failure must abort the cancellation.
        frappe.db.set_value(
            "Commission Entry",
            original.name,
            {
                "status": "Reversed",
                "collection_eligible_amount": 0,
                "payable_amount": 0,
                "accrued_amount": 0,
                "outstanding_amount": 0,
                "collection_status": "Not Eligible",
                "settlement_status": "Not Reserved",
            },
            update_modified=False,
        )

        # Reverse the accrual GL if an accrual was posted for this entry.
        if _orig_accrued and abs(_orig_accrued) > 0.005:
            if not frappe.db.exists("DocType", "Commission Settings"):
                frappe.throw(
                    _("Commission Settings must be configured before invoice cancellation.")
                )
            settings = frappe.get_single("Commission Settings")
            accounting_mode = getattr(settings, "accounting_mode", None)
            if accounting_mode not in ("Subledger Until Settlement", "Periodic Accrual"):
                frappe.throw(_("Invalid Commission Accounting Mode."))
            if accounting_mode == "Periodic Accrual":
                # Resolve originating accrued liability account(s) from the
                # original entry's accrual batches, not the current mapping.
                try:
                    from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import (
                        _accrued_for_entry_by_account as _by_acct,
                    )

                    by_acct = _by_acct(original.name)
                except Exception:
                    raise
                total_accrued = sum(flt(v) for v in (by_acct or {}).values())
                if total_accrued <= 0.005:
                    # Fall back to configured mapping only if no batch data.
                    accrued_account = None
                    expense_account = None
                    cost_center = None
                    if settings:
                        for row in (getattr(settings, "account_mappings", None) or []):
                            if getattr(row, "company", None) == original.company and cint(getattr(row, "enabled", 1)):
                                accrued_account = getattr(row, "accrued_commission_payable_account", None)
                                expense_account = getattr(row, "commission_expense_account", None)
                                cost_center = getattr(row, "cost_center", None)
                                break
                        if not accrued_account:
                            accrued_account = getattr(settings, "default_accrued_liability_account", None)
                        if not expense_account:
                            expense_account = getattr(settings, "default_commission_expense_account", None)
                        if not cost_center:
                            cost_center = getattr(settings, "default_cost_center", None)
                    if not accrued_account or not expense_account:
                        frappe.throw(
                            _("Accrued liability or expense account not configured for company {0}.").format(original.company)
                        )
                    by_acct = {accrued_account: abs(_orig_accrued)}
                    total_accrued = abs(_orig_accrued) if abs(_orig_accrued) > 0.005 else 1.0
                else:
                    expense_account = None
                    cost_center = None
                    if settings:
                        for row in (getattr(settings, "account_mappings", None) or []):
                            if getattr(row, "company", None) == original.company and cint(getattr(row, "enabled", 1)):
                                expense_account = getattr(row, "commission_expense_account", None)
                                cost_center = getattr(row, "cost_center", None)
                                break
                        if not expense_account:
                            expense_account = getattr(settings, "default_commission_expense_account", None)
                        if not cost_center:
                            cost_center = getattr(settings, "default_cost_center", None)
                    if not expense_account:
                        frappe.throw(
                            _("Expense account not configured for company {0}.").format(original.company)
                        )
                amt = abs(_orig_accrued)
                # Build debit lines per originating accrued account, proportional.
                accrued_debit_lines = {}
                for acct, aamt in (by_acct or {}).items():
                    share = flt(aamt) / total_accrued if total_accrued else 0.0
                    allocated = flt(amt * share, _cp(original.company_currency))
                    if allocated:
                        accrued_debit_lines[acct] = flt(
                            accrued_debit_lines.get(acct, 0.0) + allocated, _cp(original.company_currency)
                        )
                # Rounding reconcile.
                if accrued_debit_lines:
                    dsum = sum(flt(v) for v in accrued_debit_lines.values())
                    if abs(dsum - flt(amt, _cp(original.company_currency))) > 0.005:
                        first = next(iter(accrued_debit_lines))
                        accrued_debit_lines[first] = flt(
                            accrued_debit_lines[first] + (flt(amt, _cp(original.company_currency)) - dsum),
                            _cp(original.company_currency),
                        )
                je_accounts = []
                for acct, damt in accrued_debit_lines.items():
                    je_accounts.append(
                        {
                            "account": acct,
                            "debit_in_account_currency": flt(damt, _cp(original.company_currency)),
                        }
                    )
                je_accounts.append(
                    {
                        "account": expense_account,
                        "credit_in_account_currency": flt(amt, _cp(original.company_currency)),
                    }
                )
                je = frappe.get_doc(
                    {
                        "doctype": "Journal Entry",
                        "voucher_type": "Journal Entry",
                        "company": original.company,
                        "posting_date": frappe.utils.nowdate(),
                        "accounts": je_accounts,
                        "user_remark": "Reverse accrued commission for cancelled invoice {0}".format(
                            doc.name
                        ),
                    }
                )
                if cost_center:
                    for a in je.accounts:
                        a.cost_center = cost_center
                je.insert(ignore_permissions=True)
                je.submit()
                frappe.db.set_value(
                    "Commission Entry",
                    clawback.name,
                    "reversal_journal_entry",
                    je.name,
                    update_modified=False,
                )


def reconcile_return_cancellation(doc, method=None):
    """Reconcile commission clawbacks when a return invoice is cancelled.

    A cancellation of an earlier partial return can leave later returns having
    created more clawback than is currently justified. This function recomputes
    the required cumulative clawback per original commission entry from the
    remaining submitted returns and creates immutable compensating entries for
    any excess.
    """
    if not getattr(doc, "is_return", 0):
        return
    original_name = getattr(doc, "return_against", None)
    if not original_name:
        return

    # Lock original invoice to serialize concurrent processing.
    frappe.db.sql(
        "SELECT name FROM `tabSales Invoice` WHERE name = %s FOR UPDATE",
        original_name,
    )
    original_doc = frappe.get_doc("Sales Invoice", original_name)
    if original_doc.docstatus != 1:
        return

    returned_totals = _get_submitted_return_quantities(original_doc)
    cumulative_allocations = _get_submitted_return_allocations_cumulative(original_doc)
    invoice_fully_returned = _is_original_invoice_fully_returned(
        original_doc, returned_totals
    )

    original_items = {row.name: row for row in (original_doc.items or [])}

    original_entries = frappe.get_all(
        "Commission Entry",
        filters={"sales_invoice": original_name, "docstatus": 1},
        fields=[
            "name",
            "item_code",
            "source_row",
            "source_qty",
            "earned_commission",
            "commission_basis_amount",
            "company_basis_amount",
            "calculation_snapshot",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "commission_basis",
            "plan",
            "pool_code",
            "original_entry",
            "accrued_amount",
        ],
    )
    if not original_entries:
        return

    for orig in original_entries:
        orig_name = orig.name
        snapshot = frappe.parse_json(orig.calculation_snapshot or "{}") or {}
        calc_method = snapshot.get("calculation_method") or "Percentage"

        original_item = original_items.get(orig.source_row)
        original_qty = abs(flt(orig.source_qty))
        if original_qty <= 0 and original_item is not None:
            original_qty = abs(flt(original_item.qty))
        if original_qty <= 0:
            continue

        original_basis = abs(flt(orig.commission_basis_amount))
        original_commission = abs(flt(orig.earned_commission))
        from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import _accrued_for_entry

        original_accrued = abs(flt(_accrued_for_entry(orig_name)))

        # Compute required cumulative ratio.
        ratio = 0.0
        if calc_method == "Fixed Per Invoice":
            ratio = 1.0 if invoice_fully_returned else 0.0
        elif calc_method == "Fixed Per Line":
            cum_qty = returned_totals.get(orig.source_row, 0.0)
            ratio = 1.0 if (cum_qty >= original_qty - 0.0001 and original_qty > 0) else 0.0
        elif calc_method in ("Fixed Per Unit", "Fixed Amount", "Fixed"):
            cum_qty = returned_totals.get(orig.source_row, 0.0)
            ratio = min(1.0, cum_qty / original_qty) if original_qty else 0.0
        else:
            cum_alloc = cumulative_allocations.get(orig.source_row)
            if cum_alloc and original_item is not None:
                returned_basis = _calculate_return_basis_company(
                    orig, original_item, cum_alloc, snapshot, original_qty
                )
                if original_basis > 0:
                    ratio = min(1.0, returned_basis / original_basis)
                else:
                    cum_qty = returned_totals.get(orig.source_row, 0.0)
                    ratio = min(1.0, cum_qty / original_qty) if original_qty else 0.0

        required_commission = original_commission * ratio
        required_basis = original_basis * ratio
        required_accrued = original_accrued * ratio
        required_qty = original_qty * ratio

        existing = _active_return_financial_totals(orig_name)
        excess_commission = existing.get("commission", 0.0) - required_commission
        excess_basis = existing.get("basis", 0.0) - required_basis
        excess_accrued = existing.get("accrued", 0.0) - required_accrued
        excess_qty = existing.get("qty", 0.0) - required_qty

        if (
            excess_commission <= 0.005
            and excess_basis <= 0.005
            and excess_accrued <= 0.005
            and excess_qty <= _RETURN_QTY_TOLERANCE
        ):
            continue

        # Get per-adjustment remaining balances for bounded allocation.
        adjustment_balances = _get_return_adjustment_remaining_balances(
            orig_name
        )
        if not adjustment_balances:
            continue

        # Allocate the excess across adjustments.
        excess = {
            "commission": excess_commission,
            "basis": excess_basis,
            "accrued": excess_accrued,
            "qty": excess_qty,
        }
        allocations = _allocate_cancellation_excess(
            orig_name, excess, adjustment_balances
        )

        # Create a compensating entry for each allocation.
        for alloc in allocations:
            target_adjustment = alloc["adjustment"]
            adj_doc = frappe.get_doc(
                "Commission Entry", target_adjustment
            )

            alloc_ev_key = _event_key(
                "Sales Invoice",
                doc.name,
                orig_name,
                orig.plan,
                orig.pool_code,
                orig.beneficiary_type,
                orig.sales_person or orig.sales_partner,
                "Cancellation Reversal",
            )
            # Make event key unique per adjustment.
            alloc_ev_key = alloc_ev_key + "|" + target_adjustment

            existing_entry = frappe.db.get_value(
                "Commission Entry",
                {"event_key": alloc_ev_key, "docstatus": ["!=", 2]},
                "name",
            )
            if existing_entry:
                existing_doc = frappe.get_doc(
                    "Commission Entry", existing_entry
                )
                _validate_existing_cancellation_reversal(
                    existing_doc,
                    target_adjustment,
                    orig_name,
                    alloc,
                )
                continue

            comp = frappe.copy_doc(adj_doc)
            comp.event_key = alloc_ev_key
            comp.event_type = "Cancellation Reversal"
            comp.source_doctype = "Sales Invoice"
            comp.source_name = doc.name
            comp.sales_invoice = doc.name
            comp.return_invoice = doc.name
            comp.posting_date = doc.posting_date
            comp.earned_commission = flt(alloc["commission"], _cp(getattr(original, "commission_currency", None)))
            comp.commission_basis_amount = flt(alloc["basis"], _cp(getattr(original, "company_currency", None)))
            comp.earned_delta = flt(alloc["commission"], 6)
            comp.accrued_amount = flt(alloc["accrued"], _cp(getattr(original, "commission_currency", None)))
            comp.collection_eligible_amount = flt(alloc["commission"], _cp(getattr(original, "commission_currency", None)))
            comp.payable_amount = flt(alloc["commission"], _cp(getattr(original, "commission_currency", None)))
            comp.outstanding_amount = flt(alloc["commission"], _cp(getattr(original, "commission_currency", None)))
            comp.source_qty = flt(alloc["qty"], 6)
            # Negate target-independent snapshots proportionally.
            adj_net = getattr(adj_doc, "target_net_sales_company_amount", None)
            adj_cogs = getattr(adj_doc, "target_cogs_company_amount", None)
            adj_gp = getattr(adj_doc, "target_gross_profit_company_amount", None)
            adj_basis = abs(flt(getattr(adj_doc, "commission_basis_amount", 0)))
            ratio = (flt(alloc["basis"], 6) / adj_basis) if adj_basis else 1.0
            if adj_net is not None:
                comp.target_net_sales_company_amount = flt(-1 * flt(adj_net) * ratio, 6)
            if adj_cogs is not None:
                comp.target_cogs_company_amount = flt(-1 * flt(adj_cogs) * ratio, 6)
            if adj_gp is not None:
                comp.target_gross_profit_company_amount = flt(-1 * flt(adj_gp) * ratio, 6)
            comp.beneficiary_allocation_pct = flt(getattr(adj_doc, "beneficiary_allocation_pct", 0) or 0)
            comp.status = "Reversed"
            comp.collection_status = "Not Eligible"
            comp.settlement_status = "Not Reserved"
            comp.remarks = (
                "Reconciliation clawback reversal due to cancellation of "
                + doc.name
            )
            comp.reverses_entry = target_adjustment
            comp.original_entry = orig_name
            try:
                comp.insert(ignore_permissions=True)
            except frappe.DuplicateEntryError:
                dup_name = frappe.db.get_value(
                    "Commission Entry",
                    {"event_key": alloc_ev_key, "docstatus": ["!=", 2]},
                    "name",
                )
                if not dup_name:
                    raise
                dup_doc = frappe.get_doc(
                    "Commission Entry", dup_name
                )
                _validate_existing_cancellation_reversal(
                    dup_doc,
                    target_adjustment,
                    orig_name,
                    alloc,
                )
                continue
            comp.submit()

def _is_lock_contention_error(exc):
    """Check if an exception is a MariaDB lock contention error (1205).

    Frappe v15/v16 wraps PyMySQL exceptions in frappe.QueryTimeoutError,
    so we need to unwrap the exception chain to find the original error code.
    """
    pending = [exc]
    seen = set()
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        args = getattr(current, "args", ()) or ()
        if args and args[0] in (1205, "1205"):
            return True
        if args and isinstance(args[0], BaseException):
            pending.append(args[0])
        for attr in ("orig", "__cause__", "__context__"):
            nested = getattr(current, attr, None)
            if isinstance(nested, BaseException):
                pending.append(nested)
    return False


def lock_referenced_invoices(payment_entry, method=None):
    """Acquire sorted invoice locks before the Payment Entry is saved.

    Called from before_submit and before_cancel hooks to establish a
    consistent lock order (Sales Invoice -> Payment Entry -> ...) and
    prevent deadlocks during concurrent payment processing.
    """
    references = payment_entry.get("references") or []
    invoices = sorted(
        {
            (ref.reference_doctype, ref.reference_name)
            for ref in references
            if ref.reference_doctype in ("Sales Invoice", "POS Invoice") and ref.reference_name
        }
    )
    for rdt, invoice in invoices:
        table = "tabSales Invoice" if rdt == "Sales Invoice" else "tabPOS Invoice"
        frappe.db.sql(
            "SELECT name FROM `{0}` WHERE name = %s FOR UPDATE".format(table),
            (invoice,),
        )


def _get_allocated_amount_in_transaction_currency_safe(
    payment_entry, allocated_amount, reference_doctype, reference_name
):
    """Convert a Payment Entry reference allocation to the reference transaction currency.

    App-owned replacement for ERPNext's version-dependent
    `get_allocated_amount_in_transaction_currency()` (signature differs across
    v15/v16/develop and may fail on string-typed exchange rates).

    Rules:
    - Same party/reference currency: return allocated amount as-is.
    - Otherwise divide by the reference document's conversion_rate (invoice->company).
    - Fails closed on missing/invalid/non-positive/non-finite rate.
    """
    allocated_amount = flt(allocated_amount)
    if not allocated_amount:
        return 0.0
    if allocated_amount < 0 or not math.isfinite(allocated_amount):
        frappe.throw(_("Allocated amount must be a positive finite number."))

    party_currency = getattr(payment_entry, "party_account_currency", None)
    reference_currency = None
    reference_conversion_rate = None
    if reference_doctype and reference_name:
        ref = frappe.db.get_value(
            reference_doctype,
            reference_name,
            ["currency", "conversion_rate"],
            as_dict=True,
        )
        if ref:
            reference_currency = ref.get("currency")
            reference_conversion_rate = ref.get("conversion_rate")

    if party_currency and reference_currency and party_currency == reference_currency:
        return flt(allocated_amount, 6)

    exchange_rate = flt(reference_conversion_rate)
    if not exchange_rate or exchange_rate <= 0 or not math.isfinite(exchange_rate):
        frappe.throw(
            _("Missing or invalid conversion rate for {0} {1}.").format(
                reference_doctype, reference_name
            )
        )

    return flt(allocated_amount / exchange_rate, 6)


def _dn_entry_belongs_to_invoice(entry, item_names_for_invoice, dn_linked_invoice_count):
    """Whether a Delivery Note Commission Entry belongs to the invoice.

    Modern entries carry ``source_row`` (exact DN item row). Legacy entries
    without it are only safe to attribute when the Delivery Note itself is
    linked to a single invoice; on a multi-invoice DN they are unresolved and
    must be excluded instead of being counted for every invoice.
    """
    source_row = getattr(entry, "source_row", None)
    if source_row:
        return bool(item_names_for_invoice) and source_row in item_names_for_invoice
    if not item_names_for_invoice:
        return True
    return cint(dn_linked_invoice_count) == 1


def _get_commission_entries_for_invoice(rdt, invoice, fields):
    """Return submitted Commission Entries belonging to one invoice.

    Unions the modern source fields with the legacy ``sales_invoice`` link
    using two explicit queries. ``or_filters`` is deliberately not used: on
    supported Frappe versions it can be ignored, which silently widened the
    query to every submitted entry and attached collection events from one
    payment to unrelated invoices' entries.
    """
    by_name = {}
    if rdt == "Sales Invoice":
        queries = [
            {"docstatus": 1, "sales_invoice": invoice},
            {"docstatus": 1, "source_doctype": rdt, "source_name": invoice},
        ]
    else:
        queries = [{"docstatus": 1, "source_doctype": rdt, "source_name": invoice}]
    for query in queries:
        for row in frappe.get_all("Commission Entry", filters=query, fields=fields):
            by_name.setdefault(row.get("name"), row)
    return list(by_name.values())


def update_commission_payment_status(
    payment_entry, method=None, extra_invoices=None, emit_collection_events=True,
    cumulative_cutoff_entry=None
):
    """On Payment Entry submit/cancel, recompute collection eligibility.

    Customer Payment Entry allocations unlock collection_eligible_amount
    (commission unlocked by customer collection), NOT paid_amount (actual
    payout to the beneficiary). This keeps customer-collection eligibility
    separate from salesperson/supplier payout.

    Eligibility is recalculated from ALL submitted Payment Entries for the
    invoice, so multiple payments, partial payments, and cancellations are
    handled correctly and idempotently.

    ``extra_invoices`` lets a caller force recalculation of invoices that are
    no longer present on ``payment_entry.references`` (for example an
    unreconciled allocation, where ERPNext has already removed the reference
    row). Those invoices are recalculated only; collection events are emitted
    exclusively for invoices that still have live reference rows. The caller
    that removed the allocation owns reversal-event creation.

    Returns per-invoice diagnostics so callers can build reversal events
    without duplicating the eligibility math:
        {(reference_doctype, reference_name): {
            "cumulative_ratio": float,
            "entries": {commission_entry: {"old": f, "new": f, "delta": f}},
        }}
    """
    if getattr(payment_entry, "payment_type", None) != "Receive":
        return {}
    if getattr(payment_entry, "party_type", None) != "Customer":
        return {}
    if frappe.db.exists("DocType", "Commission Settings"):
        settings = frappe.get_single("Commission Settings")
        if not cint(getattr(settings, "enabled", 1)):
            return {}
        if not cint(getattr(settings, "enable_payment_entry", 1)):
            return {}
    references = payment_entry.get("references") or []
    invoices = set()
    for ref in references:
        if ref.reference_doctype in ("Sales Invoice", "POS Invoice") and ref.reference_name:
            invoices.add((ref.reference_doctype, ref.reference_name))
    for extra in extra_invoices or []:
        if not extra:
            continue
        try:
            _extra_rdt, _extra_name = extra
        except (TypeError, ValueError):
            continue
        if _extra_rdt in ("Sales Invoice", "POS Invoice") and _extra_name:
            invoices.add((_extra_rdt, _extra_name))

    diagnostics = {}

    for rdt, invoice in sorted(invoices):
        # Read invoice total via locking read after acquiring the invoice lock.
        _table = "tabSales Invoice" if rdt == "Sales Invoice" else "tabPOS Invoice"
        if rdt == "Sales Invoice":
            locked_inv = frappe.db.sql(
                "SELECT COALESCE(base_grand_total, base_rounded_total, 0) AS base_grand_total, base_rounded_total, company FROM `tabSales Invoice` WHERE name = %s FOR UPDATE",
                (invoice,),
                as_dict=True,
            )
        else:
            locked_inv = frappe.db.sql(
                "SELECT COALESCE(base_grand_total, base_rounded_total, 0) AS base_grand_total, base_rounded_total, company FROM `tabPOS Invoice` WHERE name = %s FOR UPDATE",
                (invoice,),
                as_dict=True,
            )
        # Prefer posted rounded receivable total when rounding applies; fallback to grand total.
        inv_row = locked_inv[0] if locked_inv else {}
        rounded = flt(inv_row.get("base_rounded_total")) if isinstance(inv_row, dict) else flt(getattr(inv_row, "base_rounded_total", 0))
        grand = flt(inv_row.get("base_grand_total")) if isinstance(inv_row, dict) else flt(getattr(inv_row, "base_grand_total", 0))
        inv_total = rounded if abs(rounded) > 0.000001 else grand
        invoice_company = ((inv_row.get("company") if isinstance(inv_row, dict) else getattr(inv_row, "company", None)) if inv_row else None) or getattr(payment_entry, "company", None)
        company_currency = frappe.get_cached_value("Company", invoice_company, "default_currency") if invoice_company else None
        invoice_total = abs(inv_total)
        if invoice_total <= 0:
            frappe.throw(_("Invalid invoice total for {0}.").format(invoice))
        # Compute cumulative collection ratio from all submitted Payment Entries
        # referencing this invoice, converted to invoice transaction currency.
        cumulative_allocated = 0.0
        # Lock only Payment Entry Reference rows (not Payment Entry parent rows)
        # to avoid deadlocks with concurrent Payment Entry submissions.
        # Read PE details separately without locking PE rows.
        locked_refs = frappe.db.sql(
            """
            SELECT
                allocated_amount,
                parent
            FROM `tabPayment Entry Reference`
            WHERE
                reference_doctype = %s
                AND reference_name = %s
            FOR UPDATE
            """,
            (rdt, invoice),
            as_dict=True,
        )
        # Cache PE details using a locking read to get current committed data.
        pe_cache = {}
        for r in locked_refs or []:
            pe_name = r.parent
            if pe_name not in pe_cache:
                # Use NOWAIT to fail fast instead of waiting (deadlock prevention).
                # Retry a few times before giving up.
                for attempt in range(3):
                    try:
                        locked_pe = frappe.db.sql(
                            """
                            SELECT
                                docstatus,
                                payment_type,
                                party_type,
                                source_exchange_rate,
                                posting_date,
                                creation
                            FROM `tabPayment Entry`
                            WHERE name = %s
                            FOR UPDATE NOWAIT
                            """,
                            (pe_name,),
                            as_dict=True,
                        )
                        pe_cache[pe_name] = locked_pe[0] if locked_pe else None
                        break
                    except Exception as e:
                        # Unwrap Frappe's QueryTimeoutError to find MariaDB error 1205.
                        if not _is_lock_contention_error(e):
                            raise
                        if attempt < 2:
                            import time
                            time.sleep(0.1)
                            continue
                        frappe.throw(
                            _("Could not obtain lock on Payment Entry {0}. Please retry.").format(pe_name)
                        )
            pe = pe_cache[pe_name]
            if not pe or pe.docstatus != 1:
                continue
            if pe.payment_type not in (None, "Receive"):
                continue
            if pe.party_type not in (None, "Customer"):
                continue
            # When replaying historical payments, only include payments
            # up to the cutoff entry for incremental attribution. Use a
            # composite key (posting_date, creation, name) so same-day
            # payments are ordered deterministically.
            if cumulative_cutoff_entry:
                _cutoff_pe = frappe.db.get_value(
                    "Payment Entry", cumulative_cutoff_entry,
                    ["posting_date", "creation", "name"], as_dict=True,
                )
                if _cutoff_pe and getattr(pe, "posting_date", None):
                    _pe_key = (str(pe.posting_date), str(getattr(pe, "creation", "") or ""), str(pe_name))
                    _cutoff_key = (str(_cutoff_pe.posting_date), str(_cutoff_pe.creation or ""), str(cumulative_cutoff_entry))
                    if _pe_key > _cutoff_key:
                        continue
            allocated_raw = flt(r.allocated_amount)
            if allocated_raw == 0:
                continue
            # allocated_raw is denominated in the party (receivable) account
            # currency; convert to company currency using the source exchange
            # rate (paid-from -> company), NOT the target (paid-to -> company)
            # rate, which would mis-scale foreign-currency collections.
            source_rate = flt(pe.source_exchange_rate)
            if source_rate <= 0:
                frappe.throw(
                    _("Invalid source exchange rate in Payment Entry {0}.").format(
                        pe_name
                    )
                )
            allocated = allocated_raw * source_rate
            cumulative_allocated += abs(allocated)

        cumulative_ratio = min(max(cumulative_allocated / invoice_total, 0.0), 1.0)
        diagnostics[(rdt, invoice)] = {"cumulative_ratio": cumulative_ratio, "entries": {}}

        is_cancel = getattr(payment_entry, "docstatus", 0) == 2
        matching_refs = [
            r for r in (payment_entry.get("references") or [])
            if r.reference_doctype == rdt and r.reference_name == invoice
        ]

        # 2.4a: record standalone invoice-level allocation fact once per
        # reference row / allocation operation. This is independent of
        # Commission Entry existence and independent of CE eligibility deltas.
        if emit_collection_events and matching_refs:
            for matching_ref in matching_refs:
                ref_allocated_raw = flt(getattr(matching_ref, "allocated_amount", 0))
                source_rate = flt(getattr(payment_entry, "source_exchange_rate", 0))
                if source_rate <= 0:
                    frappe.throw(
                        "Invalid source exchange rate for Payment Entry {0}".format(
                            payment_entry.name
                        )
                    )
                previous_allocated = flt(ref_allocated_raw, 6) if is_cancel else 0.0
                new_allocated = 0.0 if is_cancel else flt(ref_allocated_raw, 6)
                allocation_delta = flt(new_allocated - previous_allocated, 6)
                company_currency_allocation_delta = flt(allocation_delta * source_rate, 6)
                operation_token = payment_entry.name
                operation_type = "Cancel" if is_cancel else "Submit"
                payment_ref_name = getattr(matching_ref, "name", None) or ""
                allocation_operation_id = build_allocation_operation_id(
                    payment_entry.name,
                    payment_ref_name,
                    previous_allocated,
                    new_allocated,
                    operation_type,
                    operation_token,
                )
                prev_allocated_tx = 0.0
                if previous_allocated:
                    prev_allocated_tx = flt(
                        _get_allocated_amount_in_transaction_currency_safe(
                            payment_entry, previous_allocated, rdt, invoice
                        ),
                        6,
                    )
                new_allocated_tx = 0.0 if is_cancel else flt(
                    _get_allocated_amount_in_transaction_currency_safe(
                        payment_entry, new_allocated, rdt, invoice
                    ),
                    6,
                )
                _record_standalone_collection_allocation_event(
                    allocation_operation_id=allocation_operation_id,
                    operation_type=operation_type,
                    posting_date=getattr(payment_entry, "posting_date", None),
                    company=getattr(payment_entry, "company", None) or invoice_company,
                    reference_doctype=rdt,
                    reference_name=invoice,
                    invoice_currency=frappe.get_value(rdt, invoice, "currency"),
                    company_currency=company_currency or frappe.get_cached_value("Company", getattr(payment_entry, "company", None), "default_currency"),
                    invoice_total_snapshot=flt(invoice_total, 6),
                    payment_entry=payment_entry.name,
                    payment_reference=payment_ref_name,
                    party_account_currency=getattr(payment_entry, "party_account_currency", None),
                    previous_allocated_amount=previous_allocated,
                    new_allocated_amount=new_allocated,
                    allocation_delta=allocation_delta,
                    invoice_currency_allocation_delta=flt(new_allocated_tx - prev_allocated_tx, 6),
                    company_currency_allocation_delta=company_currency_allocation_delta,
                    source_exchange_rate=source_rate,
                    cumulative_ratio=cumulative_ratio,
                    is_reversal=1 if is_cancel else 0,
                )

        entries = _get_commission_entries_for_invoice(
            rdt,
            invoice,
            [
                "name",
                "earned_commission",
                "collection_eligible_amount",
                "settled_amount",
                "paid_amount",
                "status",
                "accrual_status",
                "collection_status",
                "settlement_status",
                "commission_currency",
                "company_currency",
            ],
        )

        # Also include Delivery Note commission entries linked to this invoice.
        if rdt == "Sales Invoice":
            linked_dni = frappe.get_all(
                "Delivery Note Item",
                filters={"against_sales_invoice": invoice},
                fields=["parent", "name"],
            )
            dn_item_map = {}
            for dni in (linked_dni or []):
                dn_item_map.setdefault(dni.parent, set()).add(dni.name)
            dn_names = list(dn_item_map.keys())
            for dn_name in dn_names:
                item_names_for_invoice = dn_item_map.get(dn_name, set())
                dn_entries = frappe.get_all(
                    "Commission Entry",
                    filters={"source_doctype": "Delivery Note", "source_name": dn_name, "docstatus": 1},
                    fields=[
                        "name",
                        "earned_commission",
                        "collection_eligible_amount",
                        "settled_amount",
                        "paid_amount",
                        "status",
                        "accrual_status",
                        "collection_status",
                        "settlement_status",
                        "commission_currency",
                        "company_currency",
                        "source_row",
                    ],
                )
                _dn_linked_invoice_count = frappe.db.sql(
                    """
                    SELECT COUNT(DISTINCT against_sales_invoice)
                    FROM `tabDelivery Note Item`
                    WHERE parent = %s AND against_sales_invoice IS NOT NULL
                    """,
                    dn_name,
                )[0][0]
                filtered_entries = []
                for de in dn_entries:
                    if _dn_entry_belongs_to_invoice(
                        de, item_names_for_invoice, _dn_linked_invoice_count
                    ):
                        filtered_entries.append(de)
                # Avoid duplicates
                existing_names = {e.name for e in entries}
                for de in filtered_entries:
                    if de.name not in existing_names:
                        entries.append(de)

        for e in entries:
            # Lock the entry row and retrieve current values in one locking read.
            locked = frappe.db.sql(
                """
                SELECT
                    name,
                    earned_commission,
                    collection_eligible_amount,
                    commission_currency,
                    company_currency
                FROM `tabCommission Entry`
                WHERE name = %s
                FOR UPDATE
                """,
                (e.name,),
                as_dict=True,
            )
            if not locked:
                continue
            le = locked[0]
            e.earned_commission = flt(le.earned_commission)
            e.collection_eligible_amount = flt(le.collection_eligible_amount)
            e.commission_currency = le.commission_currency
            e.company_currency = le.company_currency
            earned = flt(e.earned_commission)
            # Resolve payout_basis from the entry's plan.
            payout_basis = "On Collection"
            plan_name = frappe.get_cached_value("Commission Entry", e.name, "plan")
            if plan_name:
                payout_basis = (
                    frappe.get_cached_value(
                        "Commission Plan", plan_name, "payout_basis"
                    )
                    or "On Collection"
                )
            if payout_basis == "Accrued":
                # F-35: Accrued plans only become settlement-eligible up to the
                # accrued amount. Zero accrued => not payable.
                from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import (
                    _accrued_for_entry,
                )

                _accrued = flt(_accrued_for_entry(e.name))
                if _accrued <= 0:
                    target_eligible = 0.0
                else:
                    target_eligible = min(earned, _accrued)
            else:
                target_eligible = earned * cumulative_ratio
            # clamp
            if target_eligible < 0:
                target_eligible = 0.0
            if target_eligible > earned:
                target_eligible = earned
            settled = flt(e.settled_amount or e.paid_amount)
            outstanding = target_eligible - settled
            if outstanding < 0:
                outstanding = 0.0
            if target_eligible <= 0:
                coll_status = "Not Eligible"
            elif target_eligible < earned:
                coll_status = "Partially Eligible"
            else:
                coll_status = "Eligible"
            if settled > 0:
                new_status = "Partially Paid" if target_eligible > settled else "Paid"
            elif target_eligible > 0 and (payout_basis != "Accrued" or flt(_accrued) > 0):
                new_status = "Payable"
            else:
                new_status = "Earned"
            frappe.db.set_value(
                "Commission Entry",
                e.name,
                {
                    "collection_eligible_amount": flt(target_eligible, 6),
                    "payable_amount": flt(target_eligible, 6),
                    "payable_eligible_delta": flt(
                        target_eligible - flt(e.collection_eligible_amount), 6
                    ),
                    "outstanding_amount": flt(outstanding, 6),
                    "status": new_status,
                    "collection_status": coll_status,
                },
                update_modified=False,
            )

            # Determine if this is a cancellation/reversal.
            is_cancel = getattr(payment_entry, "docstatus", 0) == 2

            # Find ALL matching reference rows for this invoice from the current
            # payment entry (not a stale ref from an earlier loop).
            matching_refs = [
                r for r in (payment_entry.get("references") or [])
                if r.reference_doctype == rdt and r.reference_name == invoice
            ]

            # The eligibility delta for THIS payment event.
            total_add_eligible = target_eligible - flt(e.collection_eligible_amount)

            diagnostics[(rdt, invoice)]["entries"][e.name] = {
                "old": flt(e.collection_eligible_amount, 6),
                "new": flt(target_eligible, 6),
                "delta": flt(total_add_eligible, 6),
            }

            # An invoice that is no longer referenced by this Payment Entry (for
            # example after an unreconcile) is recalculated only. The caller
            # that removed the allocation records the reversal events.
            if not matching_refs:
                continue

            # Distribute the eligibility delta proportionally across reference rows.
            total_raw = sum(
                flt(getattr(r, "allocated_amount", 0)) if r else 0.0
                for r in matching_refs
            )
            if not total_raw:
                total_raw = 1.0

            remaining_delta = flt(total_add_eligible, 6)

            # Record one immutable collection event per reference row.
            if emit_collection_events:
                for idx, matching_ref in enumerate(matching_refs):
                    ref_allocated_raw = flt(getattr(matching_ref, "allocated_amount", 0))
                    # Fail closed: do not fall back to raw amount on conversion failure.
                    ref_allocated = _get_allocated_amount_in_transaction_currency_safe(
                        payment_entry, ref_allocated_raw, rdt, invoice
                    )

                    # Proportional share of the eligibility delta.
                    if total_raw:
                        share = ref_allocated_raw / total_raw
                    else:
                        share = 1.0
                    if idx == len(matching_refs) - 1:
                        ref_delta = flt(remaining_delta, 6)
                    else:
                        ref_delta = flt(total_add_eligible * share, 6)
                        remaining_delta = flt(remaining_delta - ref_delta, 6)

                    event_type_name = "Reversal" if is_cancel else "Collection"
                    payment_ref_name = getattr(matching_ref, "name", None) or ""
                    # Stable grouping identity (not per-revision).
                    collection_source_key = "|".join([
                        payment_entry.name or "",
                        payment_ref_name,
                        rdt or "",
                        invoice or "",
                        event_type_name,
                    ])

                    source_rate = flt(getattr(payment_entry, "source_exchange_rate", 0))
                    if source_rate <= 0:
                        frappe.throw(
                            "Invalid source exchange rate for Payment Entry {0}".format(
                                payment_entry.name
                            )
                        )

                    previous_allocated = flt(ref_allocated_raw, 6) if is_cancel else 0.0
                    new_allocated = 0.0 if is_cancel else flt(ref_allocated_raw, 6)
                    allocation_delta = flt(new_allocated - previous_allocated, 6)
                    company_currency_allocation_delta = flt(allocation_delta * source_rate, 6)
                    operation_token = payment_entry.name
                    operation_type = "Cancel" if is_cancel else "Submit"
                    allocation_operation_id = build_allocation_operation_id(
                        payment_entry.name,
                        payment_ref_name,
                        previous_allocated,
                        new_allocated,
                        operation_type,
                        operation_token,
                    )
                    legacy_event_key = "|".join([
                        e.name or "",
                        payment_entry.name or "",
                        payment_ref_name,
                        event_type_name,
                    ])
                    event_key = build_collection_event_key(
                        e.name,
                        allocation_operation_id,
                        event_type_name,
                        legacy_event_key=legacy_event_key,
                    )
                    new_allocated_tx = 0.0 if is_cancel else flt(ref_allocated, 6)

                    get_or_create_collection_event({
                        "event_key": event_key,
                        "legacy_event_key": legacy_event_key,
                        "allocation_operation_id": allocation_operation_id,
                        "operation_type": operation_type,
                        "collection_source_key": collection_source_key,
                        "parent": e.name,
                        "parentfield": "collection_events",
                        "parenttype": "Commission Entry",
                        "payment_entry": payment_entry.name,
                        "payment_reference": payment_ref_name,
                        "posting_date": getattr(payment_entry, "posting_date", None),
                        "party_account_currency": getattr(payment_entry, "party_account_currency", None),
                        "invoice_currency": frappe.get_value(rdt, invoice, "currency"),
                        "commission_currency": getattr(e, "commission_currency", None),
                        "company_currency": getattr(e, "company_currency", None),
                        "allocated_amount": flt(new_allocated, 6),
                        "invoice_currency_allocated": flt(new_allocated_tx, 6),
                        "company_currency_allocated": flt(new_allocated * source_rate, 6),
                        "previous_allocated_amount": previous_allocated,
                        "new_allocated_amount": new_allocated,
                        "allocation_delta": allocation_delta,
                        "company_currency_allocation_delta": company_currency_allocation_delta,
                        "source_exchange_rate": source_rate,
                        "collection_ratio": flt(cumulative_ratio * 100.0, 6),
                        "eligibility_delta": flt(ref_delta, 6),
                        "is_reversal": 1 if is_cancel else 0,
                    })

    return diagnostics


def _compute_refresh_target_eligible(earned, accrued, is_return_adjustment=False):
    """Pure helper: compute target collection/payable eligibility for refresh.

    For ordinary (positive) entries: eligibility tracks accrued, capped at
    earned, and never goes negative. For Return Adjustment entries (negative
    values), preserve the negative eligibility capped by the actual negative
    accrued amount; do not apply the positive-entry zero clamp.
    """
    earned = flt(earned)
    accrued = flt(accrued)
    if is_return_adjustment:
        if accrued >= 0 or earned >= 0:
            return 0.0
        # max() gives the less-negative value, capping magnitude at min(|earned|, |accrued|).
        target = max(earned, accrued)
        if target > 0:
            target = 0.0
        return flt(target, 6)
    if accrued <= 0:
        target = 0.0
    else:
        target = min(earned, accrued)
    if target < 0:
        target = 0.0
    if target > earned:
        target = earned
    return flt(target, 6)


def refresh_accrued_collection_eligibility(entry_name):
    """Recompute collection/payable eligibility for an Accrued-basis entry.

    Called when a Commission Accrual Batch is submitted or cancelled so that
    the entry's eligibility tracks the authoritative posted accrued amount
    instead of staying stale until the next customer payment.

    Only Accrued payout-basis entries are affected; On Collection entries
    depend on customer payments and are untouched here. No collection event
    is recorded (this is not a payment).
    """
    if not entry_name or not frappe.db.exists("Commission Entry", entry_name):
        return
    locked = frappe.db.sql(
        "SELECT name, earned_commission, collection_eligible_amount, "
        "settled_amount, paid_amount, commission_currency, company_currency, "
        "event_type, status "
        "FROM `tabCommission Entry` WHERE name = %s FOR UPDATE",
        (entry_name,),
        as_dict=True,
    )
    if not locked:
        return
    le = locked[0]
    earned = flt(le.get("earned_commission"))
    is_return_adjustment = le.get("event_type") == "Return Adjustment"
    entry_doc_name = le.get("name")
    plan_name = frappe.get_cached_value("Commission Entry", entry_doc_name, "plan")
    payout_basis = "On Collection"
    if plan_name:
        payout_basis = (
            frappe.get_cached_value("Commission Plan", plan_name, "payout_basis")
            or "On Collection"
        )
    if payout_basis != "Accrued":
        return
    from sales_commission_management.sales_commission_management.doctype.commission_accrual_batch.commission_accrual_batch import (
        _accrued_for_entry,
    )

    accrued = flt(_accrued_for_entry(entry_doc_name))
    if abs(accrued) <= 0.005:
        accrual_status = "Not Accrued"
    elif abs(earned) > 0.005 and abs(accrued) < abs(earned) - 0.005:
        accrual_status = "Partially Accrued"
    else:
        accrual_status = "Accrued"
    target_eligible = _compute_refresh_target_eligible(
        earned, accrued, is_return_adjustment
    )
    settled = flt(le.get("settled_amount") or le.get("paid_amount"))
    outstanding = target_eligible - settled
    if outstanding < 0:
        outstanding = 0.0
    if target_eligible <= 0:
        coll_status = "Not Eligible"
    elif target_eligible < earned:
        coll_status = "Partially Eligible"
    else:
        coll_status = "Eligible"
    if is_return_adjustment:
        # Preserve the Return Adjustment lifecycle status (Adjusted/Reversed)
        # during accrual refresh; only balances are updated.
        new_status = le.get("status") or "Adjusted"
    elif settled > 0:
        new_status = "Partially Paid" if target_eligible > settled else "Paid"
    elif target_eligible > 0 and accrued > 0:
        new_status = "Payable"
    else:
        new_status = "Earned"
    frappe.db.set_value(
        "Commission Entry",
        entry_doc_name,
        {
            "accrued_amount": flt(accrued, 6),
            "accrual_status": accrual_status,
            "collection_eligible_amount": flt(target_eligible, 6),
            "payable_amount": flt(target_eligible, 6),
            "outstanding_amount": flt(outstanding, 6),
            "status": new_status,
            "collection_status": coll_status,
        },
        update_modified=False,
    )
def recompute_period_slabs():
    """Scheduled daily job: recompute period attainment per beneficiary and metric.

    Aggregates Commission Entry earned amounts within each open Commission Period's
    date range and updates the matching Commission Target attainment. Entries are
    never mutated; only target attainment (a cached, rebuildable value) is written.
    """
    try:
        periods = frappe.get_all(
            "Commission Period",
            filters={"status": ["in", ["Open", "Reopened"]]},
            fields=["name", "period_from", "period_to", "company"],
        )
    except Exception:
        frappe.log_error(
            frappe.get_traceback(), "recompute_period_slabs: period lookup failed"
        )
        return

    for period in periods:
        try:
            _recompute_one_period(period)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "recompute_period_slabs failed for period {}".format(
                    period.get("name")
                ),
            )


def _sales_person_ancestors(name):
    """Return list of ancestor (and self) Sales Person names via parent link."""
    result = []
    current = name
    seen = set()
    while current and current not in seen:
        seen.add(current)
        result.append(current)
        try:
            parent = frappe.get_cached_value(
                "Sales Person", current, "parent_sales_person"
            )
        except Exception:
            parent = None
        if not parent or parent == current:
            break
        current = parent
    return result


def _period_range(posting_date, period_type):
    """Return (from_date, to_date) for the period containing posting_date."""
    from datetime import date, timedelta

    d = getdate(posting_date)
    pt = (period_type or "Monthly").strip()
    if pt == "Quarterly":
        q = (d.month - 1) // 3
        start = date(d.year, q * 3 + 1, 1)
        end_month = q * 3 + 3
        if end_month == 12:
            end = date(d.year, 12, 31)
        else:
            end = date(d.year, end_month + 1, 1) - timedelta(days=1)
        return start, end
    if pt == "Yearly":
        return date(d.year, 1, 1), date(d.year, 12, 31)
    if pt == "Per Invoice":
        return d, d
    # Monthly (default)
    start = date(d.year, d.month, 1)
    if d.month == 12:
        end = date(d.year, 12, 31)
    else:
        end = date(d.year, d.month + 1, 1) - timedelta(days=1)
    return start, end


_METRIC_TO_BASIS = {
    "Net Sales": "Net Total",
    "Gross Profit": "Gross Profit",
    "Net Profit": "Net Profit",
    "Collected Net Sales": "Net Total",
}


def _target_metric_current_delta(
    plan,
    item,
    doc,
    source_qty,
    target_uom=None,
    payment_entry=None,
    cost_snapshot=None,
    require_frozen_cost=False,
    allow_live_cost=True,
    cost_result=None,
):
    """Current transaction contribution to the plan's target metric.

    Independent of the Commission Rule basis. Used for slab attainment and
    running cumulative progress so mixed basis/metric plans do not miscalculate.

    If ``cost_result`` is supplied, it is treated as the row's single resolved
    cost result and is not resolved again.
    """
    target_metric = getattr(plan, "target_metric", None)
    if not target_metric:
        return 0.0
    if target_metric == "Net Profit":
        frappe.throw(
            _(
                "Commission Plan {0} uses Net Profit target metric, which is not supported. "
                "Net Profit is a period-level P&L metric (Income minus Expenses); "
                "per-invoice-item allocation is not supported."
            ).format(getattr(plan, "name", None) or _("(unsaved)"))
        )

    if target_metric == "Quantity":
        qty = flt(source_qty)
        return qty

    company_currency = _company_currency(doc.company)
    net_company = flt(getattr(item, "base_net_amount", None))
    if not net_company:
        net_company = flt(getattr(item, "net_amount", 0))

    if target_metric == "Net Sales":
        return flt(net_company, 6)

    if target_metric == "Gross Profit":
        cost_result = _normalize_cost_snapshot(cost_result, expected_currency=company_currency)
        if cost_result is None or cost_result.get("resolution_status") not in ("Resolved", "Unresolved", "Error"):
            cost_result = _resolve_cost_for_item(
                item,
                doc,
                company_currency,
                cost_snapshot=cost_snapshot,
                require_frozen=require_frozen_cost,
                allow_live=allow_live_cost,
            )
        cost_result = _normalize_cost_snapshot(cost_result, expected_currency=company_currency) or cost_result
        if (cost_result or {}).get("resolution_status") != "Resolved" or (cost_result or {}).get("amount_company") is None:
            reason = (cost_result or {}).get("reason_code") or "unresolved"
            frappe.throw(
                _(
                    "Cannot calculate Gross Profit target metric for item {0} on {1}: "
                    "no resolvable/frozen COGS was found ({2}). "
                    "Commission accrual is blocked until posted cost is resolved."
                ).format(
                    getattr(item, "item_code", "") or getattr(item, "name", ""),
                    getattr(doc, "name", ""),
                    reason,
                )
            )
        return flt(net_company - flt(cost_result.get("amount_company"), 6), 6)

    if target_metric == "Collected Net Sales":
        if not payment_entry:
            return 0.0
        if getattr(payment_entry, "payment_type", None) != "Receive":
            return 0.0
        if getattr(payment_entry, "party_type", None) != "Customer":
            return 0.0
        pe_name = getattr(payment_entry, "name", None)
        if pe_name:
            try:
                if frappe.db.exists(
                    "Commission Collection Event",
                    {"payment_entry": pe_name, "parenttype": "Commission Entry"},
                ):
                    return 0.0
            except Exception:
                pass

        invoice_name = getattr(doc, "name", None)
        rdt = getattr(doc, "doctype", "Sales Invoice")
        refs = [
            r
            for r in (payment_entry.get("references") or [])
            if getattr(r, "reference_doctype", None) == rdt
            and getattr(r, "reference_name", None) == invoice_name
            and flt(getattr(r, "allocated_amount", 0)) > 0
        ]
        if not refs:
            return 0.0

        inv_total = abs(
            flt(
                getattr(doc, "base_grand_total", None)
                or getattr(doc, "base_rounded_total", 0)
            )
        )
        inv_net = flt(getattr(doc, "base_net_total", None))
        if not inv_net:
            inv_net = flt(getattr(doc, "net_total", 0))
        if inv_total <= 0 or inv_net <= 0:
            return 0.0
        net_factor = flt(inv_net) / flt(inv_total)

        item_net = net_company
        item_share = flt(item_net) / flt(inv_net) if flt(inv_net) else 0.0
        if item_share <= 0:
            return 0.0

        # allocated_amount is in party/receivable currency; convert to company
        # currency using source_exchange_rate (paid-from -> company), matching
        # update_commission_payment_status.
        source_rate = flt(getattr(payment_entry, "source_exchange_rate", 0))
        if source_rate <= 0:
            frappe.throw(
                _("Invalid source exchange rate in Payment Entry {0}.").format(
                    getattr(payment_entry, "name", "")
                )
            )
        collected_company = 0.0
        for r in refs:
            collected_company += abs(flt(getattr(r, "allocated_amount", 0))) * source_rate
        if collected_company <= 0:
            return 0.0
        return flt(collected_company * net_factor * item_share, 6)

    return 0.0


def _plan_target_value(plan, item=None):
    """Target value for slab attainment.

    With an item, the most specific matching target row provides its own
    denominator (target independence). Without an item, target values are
    summed across rows matching the plan's metric (legacy behaviour), so
    mixed-metric plans do not combine incompatible units.
    """
    if item is not None:
        target = _resolve_target_for_item(plan, item)
        if target is not None:
            return flt(getattr(target, "target_value", 0))
    plan_metric = getattr(plan, "target_metric", None)
    total = 0.0
    for t in getattr(plan, "targets", None) or []:
        tm = getattr(t, "target_metric", None)
        if plan_metric and tm and tm != plan_metric:
            continue
        total += flt(getattr(t, "target_value", 0))
    return flt(total)


def _plan_cumulative_metric(plan, company, posting_date, payment_entry=None, target=None):
    """Aggregate plan target metric from submitted Commission Entries in the
    period containing posting_date.

    Target attainment is independent of Commission Rule basis. Use
    target-independent snapshots for Net Sales / Gross Profit, actual collection
    events for Collected Net Sales, and quantity snapshots for Quantity.
    Dedupe by source so multi-contributor invoices are not double-counted.
    """
    if not plan or not posting_date:
        return 0.0

    period_type = "Monthly"
    if target is not None and getattr(target, "period_type", None):
        # Target independence: each target owns its period.
        period_type = getattr(target, "period_type")
    else:
        for _t in getattr(plan, "targets", None) or []:
            _pt = getattr(_t, "period_type", None)
            if _pt:
                period_type = _pt
                break
    pf, pt = _period_range(posting_date, period_type)
    target_metric = getattr(plan, "target_metric", None)
    if not target_metric:
        return 0.0
    if target_metric == "Net Profit":
        frappe.throw(
            _(
                "Commission Plan {0} uses Net Profit target metric, which is not supported. "
                "Net Profit is a period-level P&L metric (Income minus Expenses); "
                "per-invoice-item allocation is not supported."
            ).format(getattr(plan, "name", None) or _("(unsaved)"))
        )

    filters = {
        "docstatus": 1,
        "plan": plan.name,
    }
    if company:
        filters["company"] = company
    # Collected Net Sales is attributed by collection event posting date, not
    # invoice posting date. Fetch all plan entries and filter by event dates.
    if target_metric != "Collected Net Sales":
        filters["posting_date"] = ["between", [pf, pt]]

    try:
        entries = frappe.get_all(
            "Commission Entry",
            filters=filters,
            fields=[
                "name",
                "event_type",
                "commission_basis",
                "company_basis_amount",
                "commission_basis_amount",
                "source_name",
                "source_row",
                "source_doctype",
                "posting_date",
                "sales_invoice",
                "commission_qty",
                "source_qty",
                "target_net_sales_company_amount",
                "target_gross_profit_company_amount",
                "target_cogs_company_amount",
                "beneficiary_allocation_pct",
                "company_currency",
                "item_code",
                "item_group",
            ],
        )
    except Exception:
        return 0.0

    if target is not None:
        # Attribute historical entries to the same target identity: only the
        # entries whose item falls under this target's scope count.
        entries = [
            e
            for e in (entries or [])
            if _target_matches_item(
                target,
                frappe._dict(
                    item_code=e.get("item_code"), item_group=e.get("item_group")
                ),
            )
        ]

    seen = set()
    total = 0.0

    if target_metric == "Collected Net Sales":
        try:
            from sales_commission_management.sales_commission_management.target_performance import (
                _collection_events_for_entry,
                _invoice_item_net_amount,
                _invoice_net_grand,
            )
        except Exception:
            _collection_events_for_entry = None
            _invoice_item_net_amount = None
            _invoice_net_grand = None

        for e in entries or []:
            invoice_name = e.get("sales_invoice") or e.get("source_name")
            row_name = e.get("source_row")
            if not invoice_name or not row_name or not _collection_events_for_entry:
                continue
            events = _collection_events_for_entry(e.get("name"))
            if not events:
                continue

            inv_net, inv_grand = (None, None)
            if _invoice_net_grand:
                try:
                    inv_net, inv_grand = _invoice_net_grand(e.get("company"), invoice_name)
                except Exception:
                    inv_net, inv_grand = (None, None)
            if not inv_grand or not flt(inv_net):
                continue
            net_factor = flt(inv_net) / flt(inv_grand)

            item_net = None
            if _invoice_item_net_amount:
                try:
                    item_net = _invoice_item_net_amount(invoice_name, row_name)
                except Exception:
                    item_net = None
            if item_net is None:
                continue
            item_share = flt(item_net) / flt(inv_net) if flt(inv_net) else 0.0

            for ev in events:
                ev_date = getdate(ev.get("posting_date")) if ev.get("posting_date") else None
                if not ev_date or ev_date < getdate(pf) or ev_date > getdate(pt):
                    continue

                source_identity = ev.get("collection_source_key")
                if not source_identity:
                    pe = ev.get("payment_entry")
                    pref = ev.get("payment_reference")
                    rev = cint(ev.get("is_reversal"))
                    if pe and pref and invoice_name:
                        etype = "Reversal" if rev else "Collection"
                        rdt = e.get("source_doctype") or "Sales Invoice"
                        source_identity = "|".join([pe, pref, rdt, invoice_name, etype])
                    else:
                        source_identity = ev.get("event_key") or ev.get("name")

                item_identity = row_name or e.get("item_code") or e.get("name")
                dedup_identity = (
                    ev.get("allocation_operation_id")
                    or source_identity
                    or ev.get("event_key")
                    or ev.get("name")
                )
                dedup_key = (dedup_identity, item_identity)
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)

                delta_company = ev.get("company_currency_allocation_delta")
                if delta_company is None or delta_company == "":
                    collected_company = flt(ev.get("company_currency_allocated"))
                    if not collected_company:
                        continue
                    collected_net = collected_company * net_factor * item_share
                    if cint(ev.get("is_reversal")):
                        collected_net = -abs(collected_net)
                else:
                    collected_company = flt(delta_company)
                    if not collected_company:
                        continue
                    collected_net = collected_company * net_factor * item_share

                total += flt(collected_net)

        # Include current Payment Entry allocation before collection events are
        # persisted (P1: on-payment generation runs before status update).
        if payment_entry and getattr(payment_entry, "docstatus", 0) == 1:
            if (
                getattr(payment_entry, "payment_type", None) == "Receive"
                and getattr(payment_entry, "party_type", None) == "Customer"
            ):
                pe_date = getdate(getattr(payment_entry, "posting_date", None))
                if pe_date and getdate(pf) <= pe_date <= getdate(pt):
                    pe_name = getattr(payment_entry, "name", None)
                    pe_has_events = False
                    if pe_name:
                        try:
                            pe_has_events = bool(
                                frappe.db.exists(
                                    "Commission Collection Event",
                                    {
                                        "payment_entry": pe_name,
                                        "parenttype": "Commission Entry",
                                    },
                                )
                            )
                        except Exception:
                            pe_has_events = False
                    if not pe_has_events:
                        source_rate = flt(getattr(payment_entry, "source_exchange_rate", 0))
                        if source_rate <= 0:
                            frappe.throw(
                                _("Invalid source exchange rate in Payment Entry {0}.").format(
                                    pe_name or ""
                                )
                            )
                        pe_refs = [
                            r
                            for r in (payment_entry.get("references") or [])
                            if getattr(r, "reference_doctype", None)
                            in ("Sales Invoice", "POS Invoice")
                            and getattr(r, "reference_name", None)
                            and flt(getattr(r, "allocated_amount", 0)) > 0
                        ]
                        # Aggregate by invoice for net_factor/item_share calculation.
                        inv_ref_alloc = {}
                        for r in pe_refs:
                            inv_name = getattr(r, "reference_name")
                            inv_rdt = getattr(r, "reference_doctype")
                            inv_ref_alloc.setdefault((inv_rdt, inv_name), 0.0)
                            inv_ref_alloc[(inv_rdt, inv_name)] += abs(
                                flt(getattr(r, "allocated_amount", 0))
                            ) * source_rate

                        for (inv_rdt, inv_name), collected_company in inv_ref_alloc.items():
                            if collected_company <= 0:
                                continue
                            inv_net, inv_grand = (None, None)
                            if _invoice_net_grand:
                                try:
                                    inv_net, inv_grand = _invoice_net_grand(company, inv_name)
                                except Exception:
                                    inv_net, inv_grand = (None, None)
                            if not inv_grand or not flt(inv_net):
                                continue
                            net_factor = flt(inv_net) / flt(inv_grand)
                            for e in entries or []:
                                e_inv = e.get("sales_invoice") or e.get("source_name")
                                e_rdt = e.get("source_doctype") or "Sales Invoice"
                                if e_inv != inv_name:
                                    continue
                                if e_rdt not in (inv_rdt, "Sales Invoice", "POS Invoice"):
                                    continue
                                row_name = e.get("source_row")
                                if not row_name:
                                    continue
                                item_net = None
                                if _invoice_item_net_amount:
                                    try:
                                        item_net = _invoice_item_net_amount(inv_name, row_name)
                                    except Exception:
                                        item_net = None
                                if item_net is None:
                                    continue
                                item_share = flt(item_net) / flt(inv_net) if flt(inv_net) else 0.0
                                if item_share <= 0:
                                    continue
                                syn_key = (pe_name, inv_rdt, inv_name, row_name)
                                if syn_key in seen:
                                    continue
                                seen.add(syn_key)
                                total += flt(collected_company * net_factor * item_share)

        return flt(total)

    for e in entries or []:
        ev_type = e.get("event_type") or "Invoice Earned"
        key = (
            e.get("sales_invoice") or e.get("source_name"),
            e.get("source_row"),
            ev_type,
            e.get("plan"),
            e.get("pool_code"),
        )
        if key in seen:
            continue
        seen.add(key)

        if target_metric == "Quantity":
            qty = flt(e.get("commission_qty") or e.get("source_qty") or 0)
            ev_type = e.get("event_type")
            if ev_type in ("Cancellation Reversal", "Return Adjustment") and qty > 0:
                qty = -qty
            total += qty
            continue

        if target_metric == "Net Sales":
            amount = e.get("target_net_sales_company_amount")
            if amount is None:
                # Legacy fallback only when the entry basis is Net Total.
                if e.get("commission_basis") == "Net Total":
                    amount = flt(e.get("company_basis_amount"))
                else:
                    continue
            total += flt(amount)
            continue

        if target_metric == "Gross Profit":
            amount = e.get("target_gross_profit_company_amount")
            if amount is None:
                # Fail closed for GP: do not infer from valuation or mismatched basis.
                continue
            total += flt(amount)
            continue

    return flt(total)


def _recompute_one_period(period):
    """Recompute target attainment for one Commission Period using the canonical engine.

    This is the scheduled recalculation path. It must not calculate target
    performance independently; it delegates to target_performance.compute_rows().
    """
    period_from = period.get("period_from")
    period_to = period.get("period_to")
    company = period.get("company")
    if not period_from or not period_to:
        return

    from sales_commission_management.sales_commission_management.target_performance import (
        compute_rows,
    )

    period_type = (period.get("period_type") or "Monthly").strip()
    if period_type == "Per Invoice":
        frappe.log_error(
            "Commission Period {0} has period type 'Per Invoice', which is not supported by scheduled target recalculation. "
            "Recompute Per Invoice targets through the canonical target performance engine with an explicit invoice scope.".format(
                period.get("name")
            ),
            "Commission Target Recompute Unsupported Period",
        )
        return
    if period_type not in ("Monthly", "Quarterly", "Yearly"):
        frappe.throw(
            _(
                "Commission Period {0} has unsupported period type '{1}'. Supported types: Monthly, Quarterly, Yearly."
            ).format(period.get("name"), period_type)
        )

    rows = compute_rows(
        {
            "company": company,
            "from_date": period_from,
            "to_date": period_to,
            "period": period_type,
        }
    ) or []

    # Aggregate per Commission Target in case the window spans multiple buckets.
    by_target = {}
    for r in rows:
        target_name = r.get("commission_target")
        if not target_name:
            continue
        agg = by_target.setdefault(
            target_name,
            {
                "target": 0.0,
                "actual": 0.0,
                "incomplete": False,
                "period_from": r.get("period_from"),
                "period_to": r.get("period_to"),
            },
        )
        agg["target"] += flt(r.get("target"))
        agg["actual"] += flt(r.get("actual"))
        agg["incomplete"] = agg["incomplete"] or bool(cint(r.get("incomplete")))
        if r.get("period_from") and (
            not agg["period_from"] or getdate(r.get("period_from")) < getdate(agg["period_from"])
        ):
            agg["period_from"] = r.get("period_from")
        if r.get("period_to") and (
            not agg["period_to"] or getdate(r.get("period_to")) > getdate(agg["period_to"])
        ):
            agg["period_to"] = r.get("period_to")

    try:
        from sales_commission_management.sales_commission_management.target_performance import (
            _status_for_progress,
        )
    except Exception:
        _status_for_progress = None

    for target_name, agg in by_target.items():
        target_val = flt(agg["target"])
        actual_val = flt(agg["actual"])
        pct = (actual_val / target_val * 100.0) if target_val else 0.0
        pf = agg.get("period_from") or period_from
        pt = agg.get("period_to") or period_to
        if _status_for_progress:
            status = _status_for_progress(
                actual_val, target_val, pf, pt, incomplete=agg.get("incomplete")
            )
        else:
            status = "Incomplete" if agg.get("incomplete") else ("Achieved" if target_val and actual_val >= target_val else "Not Started")
        values = {
            "attainment_percentage": flt(pct, 2),
        }
        try:
            meta = frappe.get_meta("Commission Target")
            if meta.has_field("attainment_status"):
                values["attainment_status"] = status
        except Exception:
            pass
        try:
            frappe.db.set_value("Commission Target", target_name, values, update_modified=False)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "Commission Target Recompute Persistence Failed: {0} / {1}".format(
                    period.get("name"), target_name
                ),
            )
            raise

def build_allocation_operation_id(
    pe_name,
    ref_name,
    previous_allocated,
    new_allocated,
    operation_type,
    operation_token=None,
):
    """Deterministic immutable identity for one allocation change operation.

    Same operation retried => same ID (idempotent).
    Different revisions (different prev/new/token) => different IDs.
    """
    import hashlib
    import json

    identity = {
        "pe": pe_name or "",
        "ref": ref_name or "",
        "prev": str(flt(previous_allocated, 6)),
        "new": str(flt(new_allocated, 6)),
        "op": operation_type or "",
        "token": str(operation_token or ""),
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_collection_event_key(commission_entry_name, allocation_operation_id, event_type, legacy_event_key=None):
    """Build event key for a collection event.

    New events use allocation_operation_id so different revisions do not
    collapse. legacy_event_key is accepted for explicit compatibility callers.
    """
    if allocation_operation_id:
        import hashlib
        import json

        identity = {
            "ce": commission_entry_name or "",
            "allocation_operation_id": allocation_operation_id or "",
            "event_type": event_type or "",
        }
        canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if legacy_event_key:
        return legacy_event_key
    frappe.throw(_("allocation_operation_id or legacy_event_key is required."))


def _is_original_legacy_collection_operation(operation_type):
    """Return True when legacy event-key fallback is safe.

    Original PE submit/cancel operations may need to adopt pre-op-id legacy
    events. Increase/Decrease allocation revisions must not match the original
    submission's legacy event key, otherwise a later revision can be swallowed
    by the historical row.
    """
    return operation_type in (None, "", "Submit", "Cancel")


def _find_existing_collection_event(
    event_key,
    parent,
    allocation_operation_id=None,
    legacy_event_key=None,
    operation_type=None,
):
    """Locking lookup for an existing collection event by operation identity or key."""
    if allocation_operation_id:
        locked = frappe.db.sql(
            "SELECT name FROM `tabCommission Collection Event` "
            "WHERE parent = %s AND allocation_operation_id = %s FOR UPDATE",
            (parent, allocation_operation_id),
            as_dict=True,
        )
        if locked:
            return locked[0].name

    keys = [event_key]
    if legacy_event_key and (
        not allocation_operation_id or _is_original_legacy_collection_operation(operation_type)
    ):
        keys.append(legacy_event_key)

    for key in keys:
        if not key:
            continue
        locked = frappe.db.sql(
            "SELECT name FROM `tabCommission Collection Event` "
            "WHERE event_key = %s AND parent = %s FOR UPDATE",
            (key, parent),
            as_dict=True,
        )
        if locked:
            return locked[0].name
    return None


def _record_standalone_collection_allocation_event(
    *,
    allocation_operation_id,
    operation_type,
    posting_date,
    company,
    reference_doctype,
    reference_name,
    invoice_currency,
    company_currency,
    invoice_total_snapshot,
    payment_entry,
    payment_reference,
    party_account_currency,
    previous_allocated_amount,
    new_allocated_amount,
    allocation_delta,
    invoice_currency_allocation_delta,
    company_currency_allocation_delta,
    source_exchange_rate,
    cumulative_ratio,
    is_reversal,
):
    """2.4a plumbing: record invoice-level allocation fact as a standalone event.

    Idempotent by allocation_operation_id/event_key. This does NOT decide which
    targets receive collection credit (2.4b).
    """
    if not allocation_operation_id:
        return None
    if not company or not reference_doctype or not reference_name:
        return None
    if not payment_entry or not payment_reference:
        return None
    invoice_total_snapshot = flt(invoice_total_snapshot, 6)
    if invoice_total_snapshot <= 0:
        return None

    # Ratio delta is derived from the company-currency allocation delta over the
    # invoice company-currency total snapshot. This is deterministic and does not
    # depend on target policy (2.4b).
    collection_ratio_delta = flt(
        flt(company_currency_allocation_delta, 6) / invoice_total_snapshot, 12
    )
    # Store the cumulative collection ratio snapshot after this operation.
    # Do NOT derive/store an authoritative "previous cumulative ratio" from
    # (cumulative - delta): cumulative is invoice-level while delta is this
    # reference-row operation; the subtraction is not a reliable per-reference
    # previous invoice snapshot.
    new_collection_ratio = flt(cumulative_ratio, 12)
    if new_collection_ratio < 0:
        new_collection_ratio = 0.0
    if new_collection_ratio > 1:
        new_collection_ratio = 1.0

    event_key = allocation_operation_id
    payload = {
        "event_key": event_key,
        "allocation_operation_id": allocation_operation_id,
        "operation_type": operation_type or ("Cancel" if is_reversal else "Submit"),
        "posting_date": posting_date,
        "company": company,
        "reference_doctype": reference_doctype,
        "reference_name": reference_name,
        "invoice_currency": invoice_currency,
        "company_currency": company_currency,
        "invoice_total_snapshot": invoice_total_snapshot,
        "payment_entry": payment_entry,
        "payment_reference": payment_reference,
        "party_account_currency": party_account_currency,
        "previous_allocated_amount": flt(previous_allocated_amount, 6),
        "new_allocated_amount": flt(new_allocated_amount, 6),
        "allocation_delta": flt(allocation_delta, 6),
        "invoice_currency_allocation_delta": flt(invoice_currency_allocation_delta, 6),
        "company_currency_allocation_delta": flt(company_currency_allocation_delta, 6),
        "source_exchange_rate": flt(source_exchange_rate, 9),
        "new_collection_ratio": new_collection_ratio,
        "collection_ratio_delta": collection_ratio_delta,
        "is_reversal": 1 if is_reversal else 0,
        "calculation_snapshot": _safe_json_for_collection_event(
            {
                "allocation_operation_id": allocation_operation_id,
                "reference_doctype": reference_doctype,
                "reference_name": reference_name,
                "invoice_total_snapshot": invoice_total_snapshot,
                "company_currency_allocation_delta": flt(company_currency_allocation_delta, 6),
                "collection_ratio_delta": collection_ratio_delta,
                "cumulative_collection_ratio_snapshot": flt(cumulative_ratio, 12),
                "note": "Standalone allocation fact; target credit policy decided in 2.4b. previous_collection_ratio intentionally omitted.",
            }
        ),
    }
    from sales_commission_management.sales_commission_management.target_progress import (
        insert_collection_allocation_event,
        create_collection_target_progress_events_from_allocation,
    )

    event_name = insert_collection_allocation_event(payload)
    # Stage 2.4b: generate Collected Net Sales target progress events from the
    # standalone allocation event (authoritative source). Idempotent; fail-closed.
    if event_name:
        create_collection_target_progress_events_from_allocation(event_name)
    return event_name


def _safe_json_for_collection_event(payload):
    import json

    def _default(value):
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return str(value)

    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=_default)


def get_or_create_collection_event(event_data):
    """Retrieve an existing Commission Collection Event or create a new one.

    Idempotent and concurrency-safe: uses a locking read plus a retry loop
    mirroring ``get_or_create_payout_event`` so concurrent first-time inserts
    are recognized instead of failing the whole Payment Entry submit.

    When allocation_operation_id is provided, idempotency is keyed by that
    operation identity (same operation retried => same event; different
    revisions => different events). Legacy rows without allocation_operation_id
    remain discoverable by event_key only for the same original legacy
    operation (Submit/Cancel). Increase/Decrease revisions must not fall back
    to legacy event keys, otherwise a new revision can be swallowed by a
    historical row.
    """
    import time

    if not event_data or not isinstance(event_data, dict):
        frappe.throw(_("Event data must be a non-empty dict."))
    event_key = event_data.get("event_key")
    parent = event_data.get("parent")
    allocation_operation_id = event_data.get("allocation_operation_id")
    legacy_event_key = event_data.get("legacy_event_key")
    operation_type = event_data.get("operation_type")
    if not event_key:
        frappe.throw(_("Event Key is required."))
    if not parent:
        frappe.throw(_("Parent is required."))

    canonical = {
        k: v
        for k, v in event_data.items()
        if k not in ("doctype", "event_key", "legacy_event_key", "operation_type")
    }
    doc_data = dict(canonical)
    doc_data["doctype"] = "Commission Collection Event"
    doc_data["event_key"] = event_key

    for attempt in range(3):
        try:
            existing = _find_existing_collection_event(
                event_key,
                parent,
                allocation_operation_id=allocation_operation_id,
                legacy_event_key=legacy_event_key,
                operation_type=operation_type,
            )
            if existing:
                return existing

            doc = frappe.get_doc(doc_data)
            doc.insert(ignore_permissions=True)
            return doc.name
        except Exception as e:
            is_dup = isinstance(e, frappe.DuplicateEntryError)
            is_contention = False
            pending = [e]
            seen = set()
            while pending:
                current = pending.pop()
                if not isinstance(current, BaseException) or id(current) in seen:
                    continue
                seen.add(id(current))
                args = getattr(current, "args", ()) or ()
                if args and args[0] in (1205, 1213, "1205", "1213"):
                    is_contention = True
                    break
                if args and isinstance(args[0], BaseException):
                    pending.append(args[0])
                for attr in ("orig", "__cause__", "__context__"):
                    nested = getattr(current, attr, None)
                    if isinstance(nested, BaseException):
                        pending.append(nested)

            if is_dup or is_contention:
                existing = _find_existing_collection_event(
                    event_key,
                    parent,
                    allocation_operation_id=allocation_operation_id,
                    legacy_event_key=legacy_event_key,
                    operation_type=operation_type,
                )
                if existing:
                    return existing
                if attempt < 2:
                    time.sleep(0.1)
                    continue
                frappe.throw(
                    _("Could not retrieve existing collection event for key {0}.").format(event_key)
                )
            else:
                raise




def audit_ambiguous_attribution_snapshots():
    """Read-only audit of Sales/POS Invoices with ambiguous/invalid attribution.

    Returns a list of dicts (never mutates). Each row describes an invoice whose
    frozen commission attribution snapshot is ambiguous, invalid, malformed, or
    unreadable.

    A snapshot is considered ambiguous when it carries the ``_ambiguous_legacy``
    marker or its ``contributor_source`` is missing/invalid (not one of the
    allowed values). Malformed/unreadable snapshots are included with an
    ``Unreadable`` review status. Database read failures are re-raised so they
    are not mistaken for a clean audit.

    Fields: source_doctype, source_document, commission_plan, original_source,
    review_status.
    """
    _ALLOWED_CS = ("Plan Contributors", "Sales Invoice Sales Team", "No Internal Contributors")
    rows = []
    _batch = 500
    for dt in ("Sales Invoice", "POS Invoice"):
        try:
            has_col = bool(frappe.db.has_column(dt, "commission_attribution_snapshot"))
        except Exception:
            raise
        if not has_col:
            continue
        start = 0
        while True:
            try:
                docs = frappe.get_all(
                    dt,
                    fields=["name", "commission_attribution_snapshot"],
                    filters={"commission_attribution_snapshot": ["not in", ["", None]]},
                    limit_start=start,
                    limit_page_length=_batch,
                    order_by="name asc",
                )
            except Exception:
                raise
            if not docs:
                break
            for d in (docs or []):
                raw = d.get("commission_attribution_snapshot")
                if not raw:
                    continue
                try:
                    parsed = frappe.parse_json(raw)
                except Exception:
                    rows.append({
                        "source_doctype": dt,
                        "source_document": d.get("name"),
                        "commission_plan": None,
                        "original_source": "Unreadable",
                        "review_status": "Unreadable",
                    })
                    continue
                if not isinstance(parsed, dict):
                    rows.append({
                        "source_doctype": dt,
                        "source_document": d.get("name"),
                        "commission_plan": None,
                        "original_source": "Unreadable",
                        "review_status": "Unreadable",
                    })
                    continue
                is_ambiguous = bool(parsed.get("_ambiguous_legacy")) or (
                    parsed.get("contributor_source") not in _ALLOWED_CS
                )
                if not is_ambiguous:
                    continue
                original_source = parsed.get("_original_contributor_source", parsed.get("contributor_source"))
                if original_source is None:
                    original_source = "Unavailable"
                rows.append({
                    "source_doctype": dt,
                    "source_document": d.get("name"),
                    "commission_plan": parsed.get("plan"),
                    "original_source": original_source,
                    "review_status": "Unresolved",
                })
            if len(docs) < _batch:
                break
            start += _batch
    return rows


get_ambiguous_attribution_audit = audit_ambiguous_attribution_snapshots
list_ambiguous_attribution_snapshots = audit_ambiguous_attribution_snapshots
audit_ambiguous_legacy_snapshots = audit_ambiguous_attribution_snapshots

def replay_payment_allocations_for_delivery_note(doc, method=None):
    """After a Delivery Note is submitted and commission entries are created,
    replay any earlier Payment Entry allocations that referenced the
    originating Sales Invoice. This ensures that prepayments made before
    delivery unlock collection eligibility on the newly created commission
    entries.
    """
    if not doc or not getattr(doc, "name", None):
        return
    if getattr(doc, "doctype", "") != "Delivery Note":
        return

    originating_invoices = set()
    for item in (getattr(doc, "items", None) or []):
        si = getattr(item, "against_sales_invoice", None)
        if si:
            originating_invoices.add(si)

    if not originating_invoices:
        return

    for invoice in originating_invoices:
        payment_refs = frappe.get_all(
            "Payment Entry Reference",
            filters={
                "reference_doctype": "Sales Invoice",
                "reference_name": invoice,
            },
            fields=["parent"],
        )
        pe_names = set(pr.parent for pr in (payment_refs or []))
        # Sort chronologically to ensure correct incremental attribution.
        sorted_pe_names = sorted(
            pe_names,
            key=lambda n: (frappe.db.get_value("Payment Entry", n, "posting_date") or "", frappe.db.get_value("Payment Entry", n, "creation") or "", n),
        )
        for pe_name in sorted_pe_names:
            try:
                pe = frappe.get_doc("Payment Entry", pe_name)
                if pe.docstatus != 1 or pe.payment_type != "Receive":
                    continue
                has_positive = False
                for ref in (pe.references or []):
                    if ref.reference_name == invoice and flt(ref.allocated_amount) > 0:
                        has_positive = True
                        break
                if not has_positive:
                    continue
                update_commission_payment_status(
                    pe, method=None, extra_invoices={invoice}, emit_collection_events=True,
                    cumulative_cutoff_entry=pe_name
                )
            except Exception:
                frappe.log_error(
                    frappe.get_traceback(),
                    "replay_payment_allocations_for_delivery_note: failed for {0}".format(pe_name),
                )

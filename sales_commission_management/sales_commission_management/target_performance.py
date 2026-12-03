# Copyright (c) 2026, Manaa-Soft and contributors
# Commission Target Performance engine.
#
# Shared calculation used by the "Commission Target Performance" report and
# the "Commission Target Achievement" records. Computes per-target, per-period
# actual achievement from the attributed Commission Entry ledger, independently
# of the commission basis.

import frappe
from frappe import _
from frappe.utils import flt, getdate, get_first_day, get_last_day, add_months
from datetime import date, timedelta

_MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
_MONTH_NUM = {m: i + 1 for i, m in enumerate(_MONTH_NAMES)}


def _company_currency(company):
    if not company:
        return None
    try:
        return frappe.get_cached_value("Company", company, "default_currency")
    except Exception:
        return frappe.db.get_value("Company", company, "default_currency")


def _item_group_ancestors(item_group):
    if not item_group:
        return []
    try:
        return frappe.get_ancestors("Item Group", item_group) or []
    except Exception:
        return []


def _conversion_factor_item_to_uom(item_code, from_uom, to_uom):
    if not from_uom or not to_uom or from_uom == to_uom:
        return 1.0
    # Try UOM conversion via Item
    try:
        if item_code:
            conversions = frappe.get_all(
                "UOM Conversion Detail",
                filters={"parent": item_code},
                fields=["uom", "conversion_factor"],
            )
            for c in conversions or []:
                if c.get("uom") == from_uom:
                    # conversion_factor converts from UOM to stock UOM; need chain
                    pass
    except Exception:
        pass
    # Fallback: global UOM conversion table
    try:
        row = frappe.db.get_value(
            "UOM Conversion Factor",
            {"from_uom": from_uom, "to_uom": to_uom},
            "value",
        )
        if row:
            return flt(row)
    except Exception:
        pass
    try:
        # ERPNext helper
        from erpnext.stock.doctype.item.item import get_conversion_factor

        cf = get_conversion_factor(item_code, from_uom, to_uom)
        if cf:
            return flt(cf)
    except Exception:
        pass
    return None


def _resolve_posted_cost(item_obj, company, company_currency):
    """Resolve actual COGS for a Sales Invoice Item row. Returns amount in
    company currency or None when it cannot be established."""
    try:
        # ERPNext GL-based actual cost
        from erpnext.accounts.utils import get_stock_value

        # Best-effort: use valuation_rate * qty if posted cost not available.
        pass
    except Exception:
        pass
    # Try Sales Invoice Item's incoming_rate / actual cost fields
    for fld in ("incoming_rate", "valuation_rate"):
        v = getattr(item_obj, fld, None)
        if v:
            try:
                qty = flt(getattr(item_obj, "qty", 0))
                conv = flt(getattr(item_obj, "conversion_factor", 1) or 1) or 1.0
                return flt(v) * qty * conv
            except Exception:
                pass
    return None


def get_monthly_distribution_pct(md_name, month_number):
    """Return percentage allocation for a given month (1-12) from a
    Monthly Distribution record. Falls back to even 100/12 when missing."""
    if not md_name:
        return 100.0 / 12.0
    try:
        doc = frappe.get_doc("Monthly Distribution", md_name)
    except Exception:
        return 100.0 / 12.0
    pcts = getattr(doc, "percentages", None) or []
    for p in pcts:
        mname = p.get("month") if isinstance(p, dict) else getattr(p, "month", None)
        if mname and _MONTH_NUM.get(mname) == month_number:
            val = p.get("percentage_allocation") if isinstance(p, dict) else getattr(p, "percentage_allocation", None)
            return flt(val or 0)
    return 0.0


def _distribution_for_period(md_name, from_date, to_date):
    """Sum monthly distribution percentages covering from_date..to_date."""
    if not md_name:
        # even distribution across months in range
        months = _months_in_range(from_date, to_date)
        return (100.0 / 12.0) * len(months) if months else 0.0
    total = 0.0
    for m in _months_in_range(from_date, to_date):
        total += get_monthly_distribution_pct(md_name, m)
    return total


def _months_in_range(from_date, to_date):
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    months = set()
    cur = date(from_date.year, from_date.month, 1)
    while cur <= to_date:
        months.add(cur.month)
        # advance one month
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return sorted(months)


def _period_buckets(period_type, from_date, to_date):
    """Return list of (label, from_date, to_date) buckets."""
    from_date = getdate(from_date)
    to_date = getdate(to_date)
    buckets = []
    pt = (period_type or "Monthly").strip()
    if pt == "Yearly":
        y = from_date.year
        while y <= to_date.year:
            buckets.append(("{}".format(y), date(y, 1, 1), date(y, 12, 31)))
            y += 1
        return buckets
    if pt == "Quarterly":
        # iterate quarters
        cur = date(from_date.year, ((from_date.month - 1) // 3) * 3 + 1, 1)
        while cur <= to_date:
            q = (cur.month - 1) // 3 + 1
            qstart = date(cur.year, (q - 1) * 3 + 1, 1)
            if q == 4:
                qend = date(cur.year, 12, 31)
            else:
                qend = date(cur.year, q * 3 + 1, 1) - timedelta(days=1)
            # clamp
            s = max(qstart, from_date)
            e = min(qend, to_date)
            if s <= e:
                buckets.append(("Q{} {}".format(q, cur.year), s, e))
            # advance quarter
            if q == 4:
                cur = date(cur.year + 1, 1, 1)
            else:
                cur = date(cur.year, q * 3 + 1, 1)
        return buckets
    # Monthly default
    cur = date(from_date.year, from_date.month, 1)
    while cur <= to_date:
        ms = cur
        if cur.month == 12:
            me = date(cur.year, 12, 31)
        else:
            me = date(cur.year, cur.month + 1, 1) - timedelta(days=1)
        s = max(ms, from_date)
        e = min(me, to_date)
        if s <= e:
            buckets.append(("{} {}".format(_MONTH_NAMES[cur.month - 1], cur.year), s, e))
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return buckets


def _fetch_entries(filters, from_date, to_date):
    f = {"docstatus": 1, "posting_date": ["between", [from_date, to_date]]}
    if filters.get("company"):
        f["company"] = filters["company"]
    if filters.get("commission_plan"):
        f["plan"] = filters["commission_plan"]
    if filters.get("beneficiary_type"):
        f["beneficiary_type"] = filters["beneficiary_type"]
    if filters.get("sales_person"):
        f["sales_person"] = filters["sales_person"]
    if filters.get("sales_partner"):
        f["sales_partner"] = filters["sales_partner"]
    try:
        return frappe.get_all(
            "Commission Entry",
            filters=f,
            fields=[
                "beneficiary_type", "sales_person", "sales_partner",
                "commission_basis", "company_basis_amount", "commission_basis_amount",
                "source_name", "source_row", "sales_invoice", "company",
                "company_currency", "plan", "item_code", "item_group",
                "commission_qty", "commission_uom", "source_qty", "source_uom",
                "posting_date", "source_payment_entry",
            ],
            limit_page_length=0,
        ) or []
    except Exception:
        return []


def _match_target(target, entry):
    bt = target["beneficiary_type"]
    if entry.get("beneficiary_type") != bt:
        return False
    ben = target["beneficiary"]
    eben = entry.get("sales_person") if bt == "Sales Person" else entry.get("sales_partner")
    if eben != ben:
        # group expansion handled by caller; here exact
        return False
    # plan scope
    if target.get("plan") and entry.get("plan") and entry.get("plan") != target.get("plan"):
        return False
    # item scope
    tc = target.get("item_code")
    tg = target.get("item_group")
    ec = entry.get("item_code")
    eg = entry.get("item_group")
    if tc and ec != tc:
        return False
    if (not tc) and tg:
        if tg != eg and tg not in _item_group_ancestors(eg):
            return False
    return True


def compute_rows(filters=None):
    filters = filters or {}
    period_type = filters.get("period") or "Monthly"
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    if not from_date or not to_date:
        today = date.today()
        from_date = from_date or date(today.year, 1, 1)
        to_date = to_date or date(today.year, 12, 31)
    from_date = getdate(from_date)
    to_date = getdate(to_date)

    # Fetch targets
    tf = {"docstatus": ["!=", 2]}
    if filters.get("commission_plan"):
        tf["parent"] = filters["commission_plan"]
    if filters.get("beneficiary_type"):
        tf["beneficiary_type"] = filters["beneficiary_type"]
    if filters.get("target_metric"):
        tf["target_metric"] = filters["target_metric"]
    if filters.get("target_credit_method"):
        tf["target_credit_method"] = filters["target_credit_method"]
    if filters.get("item_group"):
        tf["item_group"] = filters["item_group"]
    if filters.get("item_code"):
        tf["item_code"] = filters["item_code"]
    if filters.get("sales_person"):
        tf["sales_person"] = filters["sales_person"]
    if filters.get("sales_partner"):
        tf["sales_partner"] = filters["sales_partner"]

    # targets are child table; query via parent plan filter on company
    # Build list of plans first if company filter
    plan_names = None
    if filters.get("company"):
        plan_names = frappe.get_all(
            "Commission Plan",
            filters={"company": filters["company"], "docstatus": ["!=", 2]},
            pluck="name",
        ) or []
        if plan_names:
            tf["parent"] = ["in", plan_names]
        else:
            return []

    try:
        all_targets = frappe.get_all(
            "Commission Target",
            filters=tf,
            fields=[
                "name", "parent", "beneficiary_type", "sales_person", "sales_partner",
                "target_metric", "target_value", "target_currency", "target_uom",
                "target_credit_method", "item_group", "item_code",
                "period_type", "monthly_distribution", "fiscal_year",
                "attainment_percentage",
            ],
            limit_page_length=0,
        ) or []
    except Exception:
        all_targets = []

    # Enrich with plan company
    plan_cache = {}
    def _plan(name):
        if name not in plan_cache:
            try:
                plan_cache[name] = frappe.get_doc("Commission Plan", name)
            except Exception:
                plan_cache[name] = None
        return plan_cache[name]

    # Expand group sales persons
    descendant_cache = {}
    def _descendants(name):
        if name in descendant_cache:
            return descendant_cache[name]
        try:
            is_group = frappe.get_cached_value("Sales Person", name, "is_group")
        except Exception:
            is_group = 0
        if not is_group:
            res = [name]
        else:
            try:
                lft, rgt = frappe.get_cached_value("Sales Person", name, ["lft", "rgt"])
            except Exception:
                lft, rgt = None, None
            if not lft or not rgt:
                res = [name]
            else:
                try:
                    res = frappe.get_all(
                        "Sales Person",
                        filters={"lft": [">=", lft], "rgt": ["<=", rgt]},
                        pluck="name",
                    ) or [name]
                except Exception:
                    res = [name]
        descendant_cache[name] = res
        return res

    buckets = _period_buckets(period_type, from_date, to_date)

    # Pre-fetch entries once per bucket? Entries differ by date; fetch per bucket.
    rows = []
    for target in all_targets:
        plan = _plan(target.get("parent"))
        if not plan:
            continue
        if filters.get("company") and getattr(plan, "company", None) != filters["company"]:
            continue
        bt = target.get("beneficiary_type")
        ben = target.get("sales_person") if bt == "Sales Person" else target.get("sales_partner")
        if not ben:
            continue
        members = _descendants(ben) if bt == "Sales Person" else [ben]
        target_metric = target.get("target_metric")
        target_value = flt(target.get("target_value"))
        target_currency = target.get("target_currency")
        target_uom = target.get("target_uom")
        credit_method = target.get("target_credit_method") or "Full Value"
        md_name = target.get("monthly_distribution")
        plan_company = getattr(plan, "company", None)
        company_currency = _company_currency(plan_company)
        incomplete = False

        for (label, bfrom, bto) in buckets:
            # target for this bucket
            if md_name:
                pct = _distribution_for_period(md_name, bfrom, bto)
                bucket_target = target_value * (pct / 100.0)
            else:
                # even distribution by bucket count
                n = len(buckets) if buckets else 1
                bucket_target = target_value / n
            # entries
            entries = _fetch_entries(filters, bfrom, bto)
            seen = set()
            total_metric = 0.0
            for e in entries:
                ebt = e.get("beneficiary_type")
                eben = e.get("sales_person") if ebt == "Sales Person" else e.get("sales_partner")
                if ebt != bt or eben not in members:
                    continue
                if target.get("parent") and e.get("plan") and e.get("plan") != target.get("parent"):
                    continue
                ec = e.get("item_code")
                eg = e.get("item_group")
                tc = target.get("item_code")
                tg = target.get("item_group")
                if tc and ec != tc:
                    continue
                if (not tc) and tg:
                    if tg != eg and tg not in _item_group_ancestors(eg):
                        continue
                # Collected filter
                if target_metric == "Collected Net Sales":
                    if not e.get("source_payment_entry"):
                        continue
                # dedup
                src_key = (e.get("sales_invoice") or e.get("source_name"), e.get("source_row"))
                if credit_method == "Allocated Share":
                    dedup_key = (eben, src_key)
                else:
                    dedup_key = src_key
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)

                if target_metric == "Quantity":
                    qty = flt(e.get("commission_qty") or e.get("source_qty") or 0)
                    from_uom = e.get("commission_uom") or e.get("source_uom")
                    if target_uom and from_uom and from_uom != target_uom:
                        factor = _conversion_factor_item_to_uom(ec, from_uom, target_uom)
                        if factor is None:
                            incomplete = True
                            continue
                        qty = flt(qty * factor, 6)
                    total_metric += qty
                else:
                    # monetary: derive from source transaction
                    company_currency_e = e.get("company_currency") or _company_currency(e.get("company"))
                    amount = 0.0
                    invoice_name = e.get("sales_invoice") or e.get("source_name")
                    row_name = e.get("source_row")
                    item = None
                    if row_name:
                        try:
                            item = frappe.db.get_value(
                                "Sales Invoice Item",
                                row_name,
                                ["item_code", "item_group", "net_amount", "base_net_amount",
                                 "valuation_rate", "qty", "conversion_factor", "uom"],
                                as_dict=True,
                            )
                        except Exception:
                            item = None
                    if item:
                        net_company = flt(item.get("base_net_amount"))
                        if not net_company:
                            net_company = flt(item.get("net_amount"))
                        if target_metric in ("Gross Profit", "Net Profit"):
                            cogs_company = _resolve_posted_cost(
                                frappe._dict(item), e.get("company"), company_currency_e
                            )
                            if cogs_company is None:
                                # fallback to valuation_rate (flag incomplete)
                                incomplete = True
                                conv = flt(item.get("conversion_factor") or 1) or 1.0
                                cogs_company = flt(item.get("valuation_rate") or 0) * flt(item.get("qty") or 0) * conv
                            amount = net_company - flt(cogs_company or 0)
                        else:
                            amount = net_company
                        if credit_method == "Allocated Share":
                            cb = flt(e.get("company_basis_amount"))
                            cba = flt(e.get("commission_basis_amount"))
                            if cb:
                                amount = amount * (cba / cb)
                    else:
                        # fallback to stored basis if metric matches
                        basis_name_map = {
                            "Net Sales": "Net Total",
                            "Gross Profit": "Gross Profit",
                            "Net Profit": "Net Profit",
                            "Collected Net Sales": "Net Total",
                        }
                        bn = basis_name_map.get(target_metric)
                        if bn and e.get("commission_basis") != bn:
                            continue
                        amount = flt(e.get("company_basis_amount"))
                        if credit_method == "Allocated Share":
                            amount = flt(e.get("commission_basis_amount"))
                    # FX conversion
                    if target_currency and company_currency_e and target_currency != company_currency_e:
                        txn_date = e.get("posting_date") or bfrom
                        try:
                            from erpnext.setup.utils import get_exchange_rate

                            rate = get_exchange_rate(company_currency_e, target_currency, txn_date)
                            if not rate or flt(rate) <= 0:
                                raise ValueError("no rate")
                            amount = amount * flt(rate)
                        except Exception:
                            incomplete = True
                            continue
                    total_metric += amount

            target_num = flt(bucket_target, 2)
            actual_num = flt(total_metric, 2)
            variance = flt(actual_num - target_num, 2)
            pct = (actual_num / target_num * 100.0) if target_num else 0.0
            remaining = flt(target_num - actual_num, 2)
            if target_num <= 0:
                status = "Not Started"
            elif actual_num <= 0:
                status = "Not Started"
            elif incomplete:
                status = "Incomplete"
            elif actual_num >= target_num:
                status = "Achieved"
            elif pct >= 80:
                status = "On Track"
            else:
                status = "At Risk"

            if filters.get("achievement_status") and status != filters["achievement_status"]:
                continue

            rows.append({
                "commission_plan": target.get("parent"),
                "plan_name": getattr(plan, "plan_name", target.get("parent")),
                "beneficiary_type": bt,
                "beneficiary": ben,
                "target_scope": ("Item: " + tc) if tc else (("Item Group: " + tg) if tg else "All Items"),
                "target_metric": target_metric,
                "period": label,
                "period_from": bfrom,
                "period_to": bto,
                "target": target_num,
                "actual": actual_num,
                "variance": variance,
                "achievement_pct": flt(pct, 2),
                "remaining": remaining,
                "status": status,
                "credit_method": credit_method,
                "currency_or_uom": (target_currency if target_metric != "Quantity" else target_uom),
                "target_currency": target_currency,
                "target_uom": target_uom,
                "incomplete": 1 if incomplete else 0,
                "fiscal_year": target.get("fiscal_year"),
            })
    return rows


def get_columns():
    return [
        {"fieldname": "commission_plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
        {"fieldname": "beneficiary_type", "label": _("Beneficiary Type"), "fieldtype": "Data", "width": 110},
        {"fieldname": "beneficiary", "label": _("Beneficiary"), "fieldtype": "Data", "width": 140},
        {"fieldname": "target_scope", "label": _("Target Scope"), "fieldtype": "Data", "width": 120},
        {"fieldname": "target_metric", "label": _("Target Metric"), "fieldtype": "Data", "width": 120},
        {"fieldname": "period", "label": _("Period"), "fieldtype": "Data", "width": 120},
        {"fieldname": "target", "label": _("Target"), "fieldtype": "Float", "width": 120},
        {"fieldname": "actual", "label": _("Actual"), "fieldtype": "Float", "width": 120},
        {"fieldname": "variance", "label": _("Variance"), "fieldtype": "Float", "width": 120},
        {"fieldname": "achievement_pct", "label": _("Achievement %"), "fieldtype": "Percent", "width": 110},
        {"fieldname": "remaining", "label": _("Remaining"), "fieldtype": "Float", "width": 110},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
        {"fieldname": "credit_method", "label": _("Credit Method"), "fieldtype": "Data", "width": 120},
        {"fieldname": "currency_or_uom", "label": _("Currency / UOM"), "fieldtype": "Data", "width": 110},
    ]

"""GL Component Reconciliation.

Attributes each commission liability account's GL postings to the credit
components that produced them. Accrual batch items, settlement Journal Entry
lines (allocated across the settlement's items) and payout events all link to
a Commission Entry, and the entry carries the frozen component identity
(plan, Plan Version, stack group). The difference between an account's GL
balance and the attributed total is unattributed GL: manual or legacy
postings that no component explains.

Read-only. Query policy: ``frappe.get_list`` everywhere so document and User
Permission checks apply; never ``get_all`` on financial data.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate

from sales_commission_management.sales_commission_management.report_utils import (
    resolve_commission_accounts,
)

READ_ROLES = ("System Manager", "Commission Manager", "Accounts Manager")
_TOLERANCE = 0.005
_COMPONENT_FALLBACK = ("", "", "")


def execute(filters=None):
    _require_read_access()
    filters = filters or {}
    return get_columns(), get_data(filters)


def _require_read_access():
    """The reconciliation is administrative: finance and governance roles only."""
    if not set(frappe.get_roles()) & set(READ_ROLES):
        frappe.throw(
            _("You are not permitted to view the GL/component reconciliation."),
            frappe.PermissionError,
        )


def _build_filters(filters):
    filters = filters or {}
    company = filters.get("company")
    if not company:
        frappe.throw(_("Company is required."))
    from_date = filters.get("from_date")
    to_date = filters.get("to_date") or nowdate()
    if from_date and getdate(from_date) > getdate(to_date):
        frappe.throw(_("From Date cannot be after To Date."))
    return {"company": company, "from_date": from_date, "to_date": to_date}


def get_columns():
    return [
        {"fieldname": "account", "label": _("Account"), "fieldtype": "Link", "options": "Account", "width": 220},
        {"fieldname": "component_label", "label": _("Component"), "fieldtype": "Data", "width": 260},
        {"fieldname": "plan", "label": _("Commission Plan"), "fieldtype": "Link", "options": "Commission Plan", "width": 150},
        {"fieldname": "plan_version", "label": _("Plan Version"), "fieldtype": "Link", "options": "Commission Plan Version", "width": 150},
        {"fieldname": "stack_group", "label": _("Stack Group"), "fieldtype": "Data", "width": 120},
        {"fieldname": "gl_balance", "label": _("GL Balance"), "fieldtype": "Currency", "options": "company_currency", "width": 130},
        {"fieldname": "attributed_amount", "label": _("Attributed"), "fieldtype": "Currency", "options": "company_currency", "width": 130},
        {"fieldname": "difference", "label": _("Difference"), "fieldtype": "Currency", "options": "company_currency", "width": 120},
        {"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 170},
        {"fieldname": "company_currency", "label": _("Company Currency"), "fieldtype": "Link", "options": "Currency", "hidden": 1, "width": 80},
        {"fieldname": "indent", "label": _("Indent"), "fieldtype": "Int", "width": 60},
    ]


def _get(obj, fieldname, default=None):
    getter = getattr(obj, "get", None)
    if callable(getter):
        return getter(fieldname, default)
    return getattr(obj, fieldname, default)


def _in_range(value, from_date, to_date):
    """Date window check; a missing date fails closed (never silently included)."""
    if not value:
        return False
    day = getdate(value)
    if from_date and day < getdate(from_date):
        return False
    if to_date and day > getdate(to_date):
        return False
    return True


def _component_key(row):
    return tuple(
        str(_get(row, field) or "")
        for field in ("plan", "plan_version", "stack_group")
    )


def _component_label(key):
    plan, version, stack_group = key
    if not (plan or version or stack_group):
        return _("No component identity (legacy)")
    return " / ".join(part for part in (plan, version, stack_group) if part)


def _allocate_line(line_amount, weights):
    """Split one Journal Entry line across entries, proportionally to weights.

    The shares sum to the line amount, so attribution never invents or loses
    GL value.
    """
    weights = [(entry, flt(weight)) for entry, weight in weights if entry]
    total = sum(abs(weight) for _, weight in weights)
    if total <= 0:
        return []
    allocations = []
    for entry, weight in weights:
        share = flt(line_amount) * abs(weight) / total
        if share:
            allocations.append((entry, share))
    return allocations


def _payout_signed_amount(event_type, amount):
    """Payout reduces the liability; its reversal restores it."""
    amount = abs(flt(amount))
    if event_type == "Payout":
        return -amount
    if event_type == "Payout Reversal":
        return amount
    return 0.0


def _attribute_sources(accrual_items, settlement_allocations, payout_events, component_of):
    """Aggregate signed source amounts by (account, component identity)."""
    attributed = {}
    for source in (
        list(accrual_items) + list(settlement_allocations) + list(payout_events)
    ):
        account = _get(source, "account")
        entry = _get(source, "entry")
        amount = flt(_get(source, "amount"))
        if not account or not amount:
            continue
        key = (account, component_of(entry))
        attributed[key] = flt(attributed.get(key, 0.0) + amount)
    return attributed


def _build_rows(gl_balances, attributed):
    """Account totals followed by their component rows and unattributed GL."""
    rows = []
    accounts = sorted(set(gl_balances or {}) | {account for account, _ in attributed})
    for account in accounts:
        gl_balance = flt((gl_balances or {}).get(account))
        components = {
            key: flt(amount)
            for (row_account, key), amount in attributed.items()
            if row_account == account
        }
        attributed_total = flt(sum(components.values()))
        difference = flt(gl_balance - attributed_total)
        rows.append(
            {
                "account": account,
                "component_label": _("Account total"),
                "gl_balance": gl_balance,
                "attributed_amount": attributed_total,
                "difference": difference,
                "status": _("Reconciled")
                if abs(difference) <= _TOLERANCE
                else _("Unattributed difference"),
                "indent": 0,
            }
        )
        for key in sorted(components):
            amount = components[key]
            if not amount:
                continue
            plan, version, stack_group = key
            rows.append(
                {
                    "account": account,
                    "component_label": _component_label(key),
                    "plan": plan or None,
                    "plan_version": version or None,
                    "stack_group": stack_group or None,
                    "gl_balance": 0.0,
                    "attributed_amount": amount,
                    "difference": 0.0,
                    "status": "",
                    "indent": 1,
                }
            )
        if abs(difference) > _TOLERANCE:
            rows.append(
                {
                    "account": account,
                    "component_label": _("Unattributed (GL)"),
                    "gl_balance": 0.0,
                    "attributed_amount": difference,
                    "difference": difference,
                    "status": "",
                    "indent": 1,
                }
            )
    return rows


def _gl_balance(account, company, to_date):
    """GL liability balance (credit - debit) as of to_date (inclusive)."""
    rows = frappe.get_list(
        "GL Entry",
        filters={
            "account": account,
            "company": company,
            "is_cancelled": 0,
            "posting_date": ["<=", to_date],
        },
        fields=["debit", "credit"],
        limit_page_length=0,
    )
    return flt(
        sum(flt(row.get("credit")) - flt(row.get("debit")) for row in rows or [])
    )


def _journal_entry_dates(journal_entries):
    names = sorted({name for name in journal_entries if name})
    if not names:
        return {}
    rows = frappe.get_list(
        "Journal Entry",
        filters={"name": ["in", names]},
        fields=["name", "posting_date"],
        limit_page_length=0,
    )
    return {row.name: row.posting_date for row in rows}


def _load_accrual_items(company, from_date, to_date):
    batches = frappe.get_list(
        "Commission Accrual Batch",
        filters={"company": company, "docstatus": 1},
        fields=["name", "accrual_date", "journal_entry"],
        limit_page_length=0,
    )
    if not batches:
        return []
    je_dates = _journal_entry_dates(batch.journal_entry for batch in batches)
    in_range = {
        batch.name
        for batch in batches
        if _in_range(
            je_dates.get(batch.journal_entry) or batch.accrual_date,
            from_date,
            to_date,
        )
    }
    if not in_range:
        return []
    items = frappe.get_list(
        "Commission Accrual Batch Item",
        filters={"parent": ["in", sorted(in_range)]},
        fields=[
            "parent",
            "commission_ledger_entry",
            "company_amount",
            "accrued_liability_account",
        ],
        limit_page_length=0,
    )
    return [
        frappe._dict(
            account=item.accrued_liability_account,
            entry=item.commission_ledger_entry,
            amount=flt(item.company_amount),
        )
        for item in items or []
        if item.accrued_liability_account
        and item.commission_ledger_entry
        and flt(item.company_amount)
    ]


def _load_settlements(company, from_date, to_date):
    """Return (items, JE lines by JE, settlement -> JE) inside the window."""
    settlements = frappe.get_list(
        "Commission Settlement",
        filters={"company": company, "docstatus": 1},
        fields=["name", "approval_date", "settlement_journal_entry"],
        limit_page_length=0,
    )
    if not settlements:
        return [], {}, {}
    je_dates = _journal_entry_dates(
        settlement.settlement_journal_entry for settlement in settlements
    )
    settlement_je = {}
    for settlement in settlements:
        cutoff = je_dates.get(settlement.settlement_journal_entry) or settlement.approval_date
        if _in_range(cutoff, from_date, to_date):
            settlement_je[settlement.name] = settlement.settlement_journal_entry
    if not settlement_je:
        return [], {}, {}
    items = frappe.get_list(
        "Commission Settlement Item",
        filters={"parent": ["in", sorted(settlement_je)]},
        fields=[
            "parent",
            "commission_ledger_entry",
            "base_currency_amount",
            "reclassified_company_amount",
        ],
        limit_page_length=0,
    )
    lines = {}
    active_jes = sorted({je for je in settlement_je.values() if je})
    if active_jes:
        for line in frappe.get_list(
            "Journal Entry Account",
            filters={"parent": ["in", active_jes]},
            fields=["parent", "account", "debit", "credit"],
            limit_page_length=0,
        ):
            lines.setdefault(line.parent, []).append(line)
    return items, lines, settlement_je


def _settlement_allocations(items, je_lines, settlement_je):
    """Attribute settlement JE lines to the components of the settled entries."""
    items_by_settlement = {}
    for item in items or []:
        items_by_settlement.setdefault(item.parent, []).append(item)
    allocations = []
    for settlement, je in settlement_je.items():
        weights = []
        for item in items_by_settlement.get(settlement, []):
            amount = item.reclassified_company_amount
            if amount in (None, ""):
                amount = item.base_currency_amount
            amount = flt(amount)
            if item.commission_ledger_entry and amount:
                weights.append((item.commission_ledger_entry, amount))
        if not weights:
            continue
        for line in je_lines.get(je, []):
            signed = flt(line.credit) - flt(line.debit)
            if not line.account or not signed:
                continue
            for entry, share in _allocate_line(signed, weights):
                allocations.append(
                    frappe._dict(account=line.account, entry=entry, amount=share)
                )
    return allocations


def _load_payout_events(company, from_date, to_date, payable_account, settlement_je, je_lines):
    events = frappe.get_list(
        "Commission Payout Event",
        filters={"company": company, "docstatus": 1},
        fields=[
            "name",
            "event_type",
            "company_amount",
            "posting_date",
            "commission_entry",
            "settlement",
        ],
        limit_page_length=0,
    )
    account_by_settlement = {}
    for settlement, je in settlement_je.items():
        for line in je_lines.get(je, []):
            if line.account and flt(line.credit) > 0:
                account_by_settlement[settlement] = line.account
                break
    payload = []
    for event in events or []:
        if not _in_range(event.posting_date, from_date, to_date):
            continue
        amount = _payout_signed_amount(event.event_type, event.company_amount)
        if not amount:
            continue
        payload.append(
            frappe._dict(
                account=account_by_settlement.get(event.settlement) or payable_account,
                entry=event.commission_entry,
                amount=amount,
            )
        )
    return payload


def _load_component_resolver(entry_names):
    keys = {}
    names = sorted({name for name in entry_names if name})
    if names:
        for row in frappe.get_list(
            "Commission Entry",
            filters={"name": ["in", names]},
            fields=["name", "plan", "plan_version", "stack_group"],
            limit_page_length=0,
        ):
            keys[row.name] = _component_key(row)
    return lambda entry: keys.get(entry, _COMPONENT_FALLBACK)


def get_data(filters):
    scoped = _build_filters(filters)
    company = scoped["company"]
    from_date = scoped["from_date"]
    to_date = scoped["to_date"]

    settings = frappe.get_single("Commission Settings")
    accrued_account, payable_account = resolve_commission_accounts(settings, company)

    accrual_items = _load_accrual_items(company, from_date, to_date)
    settlement_items, je_lines, settlement_je = _load_settlements(
        company, from_date, to_date
    )
    payout_events = _load_payout_events(
        company, from_date, to_date, payable_account, settlement_je, je_lines
    )

    entry_names = {
        _get(source, "entry")
        for source in accrual_items + payout_events
    } | {
        item.commission_ledger_entry for item in settlement_items or []
    }
    component_of = _load_component_resolver(entry_names)

    attributed = _attribute_sources(
        accrual_items=accrual_items,
        settlement_allocations=_settlement_allocations(
            settlement_items, je_lines, settlement_je
        ),
        payout_events=payout_events,
        component_of=component_of,
    )

    accounts = {account for account in (accrued_account, payable_account) if account}
    accounts |= {account for account, _ in attributed}
    gl_balances = {
        account: _gl_balance(account, company, to_date) for account in accounts
    }
    rows = _build_rows(gl_balances, attributed)
    currency = frappe.get_cached_value("Company", company, "default_currency")
    for row in rows:
        row["company_currency"] = currency
    return rows

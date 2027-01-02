"""Performance measurement contract (Phase 2B).

Single authoritative measurement-result shape consumed by Performance
Achievement rebuild and diagnostic reports. Owns no targets, no commission
ledgers, and no achievement persistence.

Independence rules:
- Uses Performance's own fact path and the neutral cost/source resolver.
- Never reads Commission Target Progress Events or Commission Entries as
  performance facts.
- A zero result is "Complete" only when source coverage is proven and all
  in-scope facts resolved; unresolved facts produce "Incomplete"; missing
  coverage proof produces "No Evidence".
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import flt, get_datetime, now_datetime

from sales_commission_management.sales_commission_management import (
    performance_engine as pe,
)
from sales_commission_management.sales_commission_management.cost_evidence import (
    resolve_posted_cost_result,
)
from sales_commission_management.sales_performance.doctype.performance_plan_version.performance_plan_version import (
    version_contract,
)
from sales_commission_management.sales_performance.performance_constants import (
    ScopeMode,
)
from sales_commission_management.sales_performance.net_profit_resolver import (
    resolve_net_profit,
)
from sales_commission_management.sales_performance.performance_contract import (
    MeasurementRequest,
)

MEASUREMENT_STATUSES = ("Complete", "Incomplete", "No Evidence")
COVERAGE_STATUSES = ("Covered", "Uncovered", "Unknown")


def _diag(reason_code, *, source_doctype="", source_document="", source_row="", resolution_status="Unresolved", message=""):
    d = {
        "reason_code": reason_code or "",
        "source_doctype": source_doctype or "",
        "source_document": source_document or "",
        "source_row": source_row or "",
        "resolution_status": resolution_status or "Unresolved",
    }
    if message:
        d["message"] = message
    return d


def measurement_status_for(coverage_status, diagnostics):
    """Derive measurement status from coverage + diagnostics."""
    if coverage_status != "Covered":
        return "No Evidence"
    for d in (diagnostics or []):
        rs = (d.get("resolution_status") or "").lower()
        if rs in ("unresolved", "incomplete", "error", ""):
            if d.get("reason_code") or rs:
                return "Incomplete"
    return "Complete"


def build_measurement_result(
    *,
    target,
    target_version,
    as_of_cutoff,
    coverage_status,
    achieved_amount=None,
    achieved_quantity=None,
    currency=None,
    uom=None,
    diagnostics=None,
):
    diagnostics = list(diagnostics or [])
    status = measurement_status_for(coverage_status, diagnostics)
    return {
        "performance_target": target,
        "target_version": target_version,
        "as_of_cutoff": str(as_of_cutoff) if as_of_cutoff else None,
        "coverage_status": coverage_status,
        "measurement_status": status,
        "achieved_amount": achieved_amount,
        "achieved_quantity": achieved_quantity,
        "currency": currency,
        "uom": uom,
        "diagnostics": diagnostics,
        "diagnostic_payload": {
            "measurement_status": status,
            "coverage_status": coverage_status,
            "diagnostics": diagnostics,
        },
    }


def _target_scope(target):
    scope = {}
    # Engine scope keys: company, region, item_group, item_code, customer
    for key in ("company", "region", "item_group", "item_code", "customer"):
        value = target.get(key)
        if value:
            scope[key] = value
    # channel/customer_group are target dimensions filtered directly by the fact adapter.
    return scope


def _assert_performance_target_access(target_name: str, *, ptype: str = "read"):
    """Enforce record-level access for a Performance Target diagnostic."""
    if not target_name:
        frappe.throw(_("target_name is required."), frappe.ValidationError)

    target = frappe.db.get_value(
        "Performance Target",
        target_name,
        ["name", "company", "owner_type", "target_owner"],
        as_dict=True,
    )
    if not target:
        frappe.throw(_("Performance Target {0} not found.").format(target_name), frappe.DoesNotExistError)

    user = frappe.session.user
    roles = set(frappe.get_roles(user))
    if user == "Administrator" or "System Manager" in roles:
        return target

    if not frappe.has_permission("Performance Target", ptype, target.get("name")):
        frappe.throw(_("Not permitted to access this Performance Target.").format(target_name), frappe.PermissionError)

    # Portfolio roles keep DocType-level access (consistent with Commission Entry policy).
    portfolio_roles = {"Commission Manager", "Accounts Manager"}
    if roles & portfolio_roles:
        return target

    if "Sales Performance Manager" in roles:
        _assert_target_in_manager_scope(target, user=user)
        return target

    if "Sales Performance User" in roles:
        _assert_target_is_own(target, user=user)
        return target

    frappe.throw(_("Not permitted to access this Performance Target.").format(target_name), frappe.PermissionError)


def _assert_target_is_own(target, *, user=None):
    from sales_commission_management.sales_commission_management.permissions import (
        get_user_sales_person,
    )

    own = get_user_sales_person(user)
    if not own:
        frappe.throw(_("Not permitted to access this Performance Target."), frappe.PermissionError)
    if (target.get("owner_type") or "") != "Sales Person" or (target.get("target_owner") or "") != own:
        frappe.throw(_("Not permitted to access this Performance Target."), frappe.PermissionError)


def _assert_target_in_manager_scope(target, *, user=None):
    from sales_commission_management.sales_commission_management.permissions import (
        get_visible_scope,
    )

    scope = get_visible_scope(user)
    own = scope.get("own")
    owner_type = target.get("owner_type") or ""
    owner = target.get("target_owner") or ""
    company = target.get("company") or ""

    if owner_type == "Sales Person" and own and owner == own:
        return
    if owner_type == "Sales Person" and (company, owner) in (scope.get("team") or set()):
        return

    frappe.throw(_("Not permitted to access this Performance Target."), frappe.PermissionError)


def _is_privileged_measurement_user(user=None):
    user = user or frappe.session.user
    roles = set(frappe.get_roles(user))
    return user == "Administrator" or "System Manager" in roles


def _can_access_source_document(source_doctype, source_document=None, user=None):
    """Check independent access to a source document (per-document when provided)."""
    user = user or frappe.session.user
    if _is_privileged_measurement_user(user=user):
        return True
    if not source_doctype:
        return True
    if source_document:
        return bool(
            frappe.has_permission(
                source_doctype,
                ptype="read",
                doc=source_document,
                user=user,
            )
        )
    return bool(frappe.has_permission(source_doctype, ptype="read", user=user))


def _can_access_measurement_source_rows(user=None, source_document=None):
    """Source rows are Sales Invoice evidence; require independent source-read access."""
    return _can_access_source_document("Sales Invoice", source_document=source_document, user=user)


def _redact_diagnostic_source_refs(diagnostic):
    """Remove source document identifiers while preserving reason/status/count semantics."""
    if not isinstance(diagnostic, dict):
        return diagnostic
    redacted = dict(diagnostic)
    had_source_ref = bool(redacted.get("source_document") or redacted.get("source_row"))
    if redacted.get("source_document"):
        redacted["source_document"] = ""
    if redacted.get("source_row"):
        redacted["source_row"] = ""
    # Keep source_doctype only as non-identifying type context when no document ref remains.
    if had_source_ref and redacted.get("source_doctype") and not redacted.get("source_document"):
        # preserve doctype type; it's not a record identifier
        pass
    return redacted


def _sanitize_diagnostics_for_user(diagnostics, user=None, access_cache=None):
    sanitized = []
    redacted_any = False
    access_cache = {} if access_cache is None else access_cache
    for diag in (diagnostics or []):
        if not isinstance(diag, dict):
            sanitized.append(diag)
            continue
        source_doctype = diag.get("source_doctype") or ""
        source_document = diag.get("source_document") or ""
        key = (source_doctype, source_document, user)
        if source_document:
            if key not in access_cache:
                access_cache[key] = _can_access_source_document(
                    source_doctype, source_document=source_document, user=user
                )
            if not access_cache[key]:
                sanitized.append(_redact_diagnostic_source_refs(diag))
                redacted_any = True
            else:
                sanitized.append(dict(diag))
        else:
            # No concrete document reference; keep as-is.
            sanitized.append(dict(diag))
    return sanitized, redacted_any


def _sanitize_measurement_rows_for_user(rows, user=None, access_cache=None):
    visible = []
    hidden_count = 0
    access_cache = {} if access_cache is None else access_cache
    for row in (rows or []):
        if not isinstance(row, dict):
            continue
        source_doctype = row.get("source_doctype") or "Sales Invoice"
        source_document = row.get("source_document") or ""
        key = (source_doctype, source_document, user)
        if key not in access_cache:
            access_cache[key] = _can_access_source_document(
                source_doctype, source_document=source_document or None, user=user
            )
        if not access_cache[key]:
            hidden_count += 1
            continue
        visible.append(row)
    return visible, hidden_count


def _sanitize_measurement_result_for_user(result, user=None):
    """Hide invoice-level evidence when the caller lacks independent source read access."""
    if not isinstance(result, dict):
        return result
    if _is_privileged_measurement_user(user=user):
        return result

    sanitized = dict(result)
    access_cache = {}
    diagnostics, redacted_diag_refs = _sanitize_diagnostics_for_user(
        sanitized.get("diagnostics") or [], user=user, access_cache=access_cache
    )

    hidden_rows = 0
    if "measurement_rows" in sanitized:
        visible_rows, hidden_rows = _sanitize_measurement_rows_for_user(
            sanitized.get("measurement_rows") or [], user=user, access_cache=access_cache
        )
        if hidden_rows:
            sanitized["measurement_rows"] = visible_rows
        else:
            sanitized["measurement_rows"] = visible_rows

    if hidden_rows:
        diagnostics.append(
            _diag(
                "source_rows_hidden",
                source_doctype="Sales Invoice",
                resolution_status="Resolved",
                message="Invoice-level measurement rows were omitted because the caller lacks independent Sales Invoice read access.",
            )
        )
    if redacted_diag_refs:
        diagnostics.append(
            _diag(
                "source_refs_hidden",
                source_doctype="Sales Invoice",
                resolution_status="Resolved",
                message="Invoice-level diagnostic source references were omitted because the caller lacks independent Sales Invoice read access.",
            )
        )

    if hidden_rows or redacted_diag_refs or "diagnostics" in sanitized or "diagnostic_payload" in sanitized:
        sanitized["diagnostics"] = diagnostics
        payload = dict(sanitized.get("diagnostic_payload") or {})
        payload["diagnostics"] = diagnostics
        if hidden_rows and "measurement_rows" in payload:
            # never persist/expose raw rows in payload
            payload["measurement_rows"] = []
        sanitized["diagnostic_payload"] = payload

    # If all rows were hidden, remove the key to avoid implying empty evidence shape? keep key with empty list is also fine.
    # Existing behavior removed the key when hidden; preserve that.
    if hidden_rows and not sanitized.get("measurement_rows"):
        sanitized.pop("measurement_rows", None)

    return sanitized


def _sanitize_measurement_result_for_storage(result):
    """Redact source-document identifiers before persisting diagnostic snapshots.

    Stored Performance Achievement records are readable by roles that may not have
    access to the underlying Sales Invoices. Keep reason codes/status/counts/messages.
    """
    if not isinstance(result, dict):
        return result
    sanitized = dict(result)
    # Never persist row-level evidence payload.
    sanitized.pop("measurement_rows", None)

    redacted_diags = []
    for diag in (sanitized.get("diagnostics") or []):
        if isinstance(diag, dict) and (diag.get("source_document") or diag.get("source_row")):
            redacted_diags.append(_redact_diagnostic_source_refs(diag))
        elif isinstance(diag, dict):
            redacted_diags.append(dict(diag))
        else:
            redacted_diags.append(diag)
    sanitized["diagnostics"] = redacted_diags
    payload = dict(sanitized.get("diagnostic_payload") or {})
    payload["diagnostics"] = redacted_diags
    payload.pop("measurement_rows", None)
    sanitized["diagnostic_payload"] = payload
    return sanitized


def _load_target(target_name):
    target = frappe.get_doc("Performance Target", target_name)
    if int(target.docstatus) != 1:
        frappe.throw(_("Performance Target {0} is not approved.").format(target_name))
    return target


def _load_version(target):
    version = frappe.get_doc("Performance Plan Version", target.plan_version)
    if int(version.docstatus) != 1:
        frappe.throw(_("Plan Version {0} is not approved.").format(target.plan_version))
    if version.plan != target.performance_plan:
        frappe.throw(_("Plan Version does not belong to the target's plan."))
    return version


def _credit_events_for_target(target, *, request=None):
    """Load sales credit events for credit-basis measurement.

    Reads Sales Credit Event ledger (Stage 4) - not commission entries and not
    commission target progress events.
    """
    if not frappe.db.table_exists("Sales Credit Event"):
        return [], [_diag("missing_sales_credit_ledger", resolution_status="Unresolved", message="Sales Credit Event table is missing")]
    filters = {"docstatus": 1, "metric": target.metric}
    if target.company:
        filters["company"] = target.company
    rows = frappe.get_all(
        "Sales Credit Event",
        filters=filters,
        fields=[
            "name", "event_key", "reverses_event", "recipient_type", "recipient_id", "credit_pool", "credit_type",
            "event_type", "metric", "credited_amount", "credited_quantity",
            "currency", "uom", "region", "item_group", "item_code", "customer",
            "company", "derived_from_credit_event", "source_doctype", "source_document", "source_row",
        ],
    )
    # Period filter by source posting date when possible.
    out = []
    for row in rows:
        if request is not None and request.is_incremental:
            if row.get("source_doctype") != request.source_doctype or row.get("source_document") != request.source_name:
                continue
        posting_date = None
        if row.get("source_doctype") and row.get("source_document"):
            try:
                posting_date = frappe.db.get_value(row["source_doctype"], row["source_document"], "posting_date")
            except Exception:
                posting_date = None
        if posting_date:
            if str(posting_date) < str(target.period_from) or str(posting_date) > str(target.period_to):
                continue
            row["posting_date"] = posting_date
        else:
            # No period proof.
            row["_missing_posting_date"] = True
        out.append(row)
    return out, []


def _invoice_rows_for_scope(target, as_of_cutoff=None, *, request=None):
	"""Source invoice rows in period/scope (facts only, no commission ledgers).

	Incremental requests narrow the scan to the one changed Sales Invoice; a
	request that is incremental but lacks a source filter is rejected upstream
	by MeasurementRequest.validate, never silently widened here.
	"""
	si = frappe.qb.DocType("Sales Invoice")
	sii = frappe.qb.DocType("Sales Invoice Item")
	query = (
		frappe.qb.from_(sii)
		.inner_join(si)
		.on(si.name == sii.parent)
		.select(
			si.name.as_("source_document"),
			si.posting_date,
			si.posting_time,
			si.modified.as_("source_modified"),
			si.company,
			si.customer,
			si.customer_group,
			si.currency,
			si.conversion_rate,
			si.update_stock,
			si.set_warehouse,
			sii.name.as_("source_row"),
			sii.item_code,
			sii.item_group,
			sii.qty,
			sii.stock_qty,
			sii.uom,
			sii.stock_uom,
			sii.base_net_amount,
			sii.net_amount,
			sii.income_account,
			sii.cost_center,
			sii.warehouse,
			sii.delivered_by_supplier,
			sii.dn_detail,
			sii.delivery_note,
			sii.so_detail,
			sii.sales_order,
		)
		.where(si.docstatus == 1)
		.where(si.posting_date[target.period_from:target.period_to])
	)

	if request is not None and request.is_incremental:
		if request.source_doctype != "Sales Invoice":
			raise ValueError(
				f"Incremental measurement of Sales Invoice facts cannot use source {request.source_doctype!r}."
			)
		query = query.where(si.name == request.source_name)

	if as_of_cutoff:
		# Historical cutoff is a full posting datetime boundary, not date-only.
		# Compare using posting_date + posting_time (missing time treated as 00:00:00).
		# NOTE: this enforces economic posting timestamp; it does not prove the
		# document was known/submitted by cutoff when backdated entries exist.
		raw_cutoff = as_of_cutoff
		cutoff_dt = get_datetime(raw_cutoff)
		# Preserve legacy inclusive behavior for date-only cutoffs.
		is_date_only = False
		if isinstance(raw_cutoff, str):
			is_date_only = len(raw_cutoff.strip()) <= 10
		else:
			try:
				import datetime as _dt

				is_date_only = isinstance(raw_cutoff, _dt.date) and not isinstance(raw_cutoff, _dt.datetime)
			except Exception:
				is_date_only = False
		if is_date_only:
			cutoff_date = cutoff_dt.date()
			cutoff_time = "23:59:59.999999"
		else:
			cutoff_date = cutoff_dt.date()
			cutoff_time = cutoff_dt.time().strftime("%H:%M:%S.%f")
		from frappe.query_builder.functions import Coalesce
		posting_time = Coalesce(si.posting_time, "00:00:00")
		query = query.where(
			(si.posting_date < cutoff_date)
			| ((si.posting_date == cutoff_date) & (posting_time <= cutoff_time))
		)

	if target.company:
		query = query.where(si.company == target.company)
	if target.item_code:
		query = query.where(sii.item_code == target.item_code)
	if target.item_group:
		query = query.where(sii.item_group == target.item_group)
	customer = getattr(target, "customer", None)
	if not customer and hasattr(target, "get"):
		customer = target.get("customer")
	if customer:
		query = query.where(si.customer == customer)
	customer_group = getattr(target, "customer_group", None)
	if not customer_group and hasattr(target, "get"):
		customer_group = target.get("customer_group")
	if customer_group:
		query = query.where(si.customer_group == customer_group)

	# region/channel are not directly on SI; left to no-match/diagnostic if set.
	query = query.orderby(si.posting_date).orderby(si.name).orderby(sii.idx)
	return query.run(as_dict=True)

def _owners_for_invoice(source_document, owner_type, owner):
    """Independent owner attribution proof for a source invoice."""
    if owner_type == "Sales Person":
        rows = frappe.get_all(
            "Sales Team",
            filters={"parenttype": "Sales Invoice", "parent": source_document, "sales_person": owner},
            fields=["sales_person", "allocated_percentage"],
        )
        return rows
    # For other owner types, no independent attribution wired yet.
    return None


def _gross_profit_facts(target, as_of_cutoff=None, *, request=None):
    diagnostics = []
    # Unsupported owner attribution for fact basis.
    if target.owner_type != "Sales Person":
        diagnostics.append(_diag(
            "owner_attribution_not_implemented",
            resolution_status="Unresolved",
            message=f"No independent owner attribution is wired for owner type {target.owner_type} on fact basis {target.measurement_basis}."
        ))
        return [], diagnostics, "Unknown"

    # Unsupported scope dimensions for this adapter.
    if target.get("region") or target.get("channel"):
        diagnostics.append(_diag(
            "scope_not_implemented",
            resolution_status="Unresolved",
            message="Region/channel scope is not implemented for Gross Profit fact measurement."
        ))
        return [], diagnostics, "Unknown"

    company_currency = None
    if target.company:
        try:
            company_currency = frappe.get_cached_value("Company", target.company, "default_currency")
        except Exception:
            company_currency = frappe.db.get_value("Company", target.company, "default_currency")
    if not company_currency:
        diagnostics.append(_diag(
            "missing_company_currency",
            resolution_status="Unresolved",
            message="Company currency is required for Gross Profit measurement; cannot resolve fact currency safely.",
        ))
        return [], diagnostics, "Covered"
    fact_currency = company_currency
    target_currency_differs = bool(target.currency and target.currency != company_currency)

    try:
        rows = _invoice_rows_for_scope(target, as_of_cutoff=as_of_cutoff, request=request)
    except Exception as e:
        diagnostics.append(_diag("source_query_error", resolution_status="Error", message=str(e)))
        return [], diagnostics, "Unknown"

    # Coverage contract: this adapter scans Sales Invoice rows only.
    diagnostics.append(_diag(
        "coverage_limited_sales_invoice_only",
        resolution_status="Resolved",
        message="Gross Profit fact adapter scanned Sales Invoice rows only; POS Invoices are not included.",
    ))

    facts = []
    covered = "Covered"
    for row in rows:
        owners = _owners_for_invoice(row.source_document, target.owner_type, target.target_owner)
        if not owners:
            # row exists but not attributed to this owner - not a fact for this target
            continue

        # Resolve Sales Team allocation evidence.
        team_pct = None
        has_null_allocation = False
        for owner_row in owners:
            val = owner_row.get("allocated_percentage")
            if val is None or val == "":
                has_null_allocation = True
                continue
            team_pct = (team_pct or 0.0) + flt(val)

        credit_method = (target.get("target_credit_method") or "Full Value").strip()
        if credit_method == "Allocated Share":
            if team_pct is None or has_null_allocation:
                diagnostics.append(_diag(
                    "missing_sales_team_allocation",
                    source_doctype="Sales Invoice",
                    source_document=row.source_document,
                    source_row=row.source_row,
                    resolution_status="Unresolved",
                    message="Allocated Share target requires Sales Team allocation evidence; missing/null allocated_percentage cannot be treated as full allocation.",
                ))
                continue
            applied_pct = flt(team_pct)
            team_allocation_evidence = flt(team_pct)
        else:
            # Full Value (default): credit the full in-scope fact to the attributed owner.
            # Missing Sales Team percentage does not block Full Value credit.
            applied_pct = 100.0
            team_allocation_evidence = flt(team_pct) if team_pct is not None else None

        # Resolve gross profit
        item_obj = frappe._dict({
            "name": row.source_row,
            "parent": row.source_document,
            "item_code": row.item_code,
            "item_group": row.item_group,
            "base_net_amount": row.base_net_amount,
            "net_amount": row.net_amount,
            "qty": row.qty,
            "stock_qty": row.stock_qty,
            "uom": row.uom,
            "stock_uom": row.stock_uom,
            "income_account": row.income_account,
            "cost_center": row.cost_center,
            "warehouse": row.warehouse or row.set_warehouse,
            "delivered_by_supplier": row.delivered_by_supplier,
            "dn_detail": row.dn_detail,
            "delivery_note": row.delivery_note,
            "so_detail": row.so_detail,
            "sales_order": row.sales_order,
            "posting_date": row.posting_date,
        })
        doc_ctx = frappe._dict({
            "doctype": "Sales Invoice",
            "name": row.source_document,
            "posting_date": row.posting_date,
            "posting_time": row.posting_time or "00:00:00",
            "company": row.company,
            "update_stock": row.update_stock,
            "set_warehouse": row.set_warehouse,
        })
        # Cost resolver expects/returns company currency amounts.
        cost = resolve_posted_cost_result(item_obj, target.company, company_currency, doc=doc_ctx)
        if not isinstance(cost, dict) or cost.get("resolution_status") != "Resolved":
            reason = (cost.get("reason_code") if isinstance(cost, dict) else "cost_unresolved") or "cost_unresolved"
            diagnostics.append(_diag(
                reason,
                source_doctype="Sales Invoice",
                source_document=row.source_document,
                source_row=row.source_row,
                resolution_status=(cost.get("resolution_status") if isinstance(cost, dict) else "Unresolved"),
                message="Gross Profit cost evidence unresolved for in-scope row."
            ))
            facts.append({
                "metric": "Gross Profit",
                "amount": None,
                "quantity": flt(row.qty) * flt(applied_pct) / 100.0,
                "currency": fact_currency,
                "uom": row.uom,
                "company": row.company,
                "item_code": row.item_code,
                "item_group": row.item_group,
                "customer": row.customer,
                "source_doctype": "Sales Invoice",
                "source_document": row.source_document,
                "source_row": row.source_row,
                "posting_date": row.posting_date,
                "source_modified": row.get("source_modified"),
                "source_revision": str(row.get("source_modified") or ""),
                "qty": flt(row.qty),
                "stock_qty": flt(row.stock_qty),
                "stock_uom": row.stock_uom,
                "net_amount": flt(row.net_amount),
                "exchange_rate": flt(row.conversion_rate),
                "customer_group": row.customer_group,
                "base_net_amount": flt(row.base_net_amount),
                "resolved_cost_company": (flt(cost.get("amount_company")) if isinstance(cost, dict) and cost.get("amount_company") is not None else None),
                "allocation_percentage": flt(applied_pct),
                "resolution_status": (cost.get("resolution_status") if isinstance(cost, dict) else "Unresolved"),
                "reason_code": reason,
                "cost_evidence": cost if isinstance(cost, dict) else {},
            })
            continue

        gp = (flt(row.base_net_amount) - flt(cost.get("amount_company"))) * flt(applied_pct) / 100.0
        qty = flt(row.qty) * flt(applied_pct) / 100.0
        amount_currency = fact_currency
        amount_value = gp
        if target_currency_differs:
            converted = None
            try:
                from erpnext.setup.utils import get_exchange_rate

                rate = get_exchange_rate(company_currency, target.currency, row.posting_date)
                if rate:
                    converted = flt(gp) * flt(rate)
            except Exception:
                converted = None
            if converted is None:
                diagnostics.append(_diag(
                    "currency_conversion_not_supported",
                    source_doctype="Sales Invoice",
                    source_document=row.source_document,
                    source_row=row.source_row,
                    resolution_status="Unresolved",
                    message=(
                        f"Cannot convert Gross Profit from {company_currency} to {target.currency} for posting date {row.posting_date}."
                    ),
                ))
                continue
            amount_value = flt(converted, 6)
            amount_currency = target.currency

        facts.append({
            "metric": "Gross Profit",
            "amount": amount_value,
            "quantity": qty,
            "currency": amount_currency,
            "uom": row.uom,
            "company": row.company,
            "item_code": row.item_code,
            "item_group": row.item_group,
            "customer": row.customer,
            "source_doctype": "Sales Invoice",
            "source_document": row.source_document,
            "source_row": row.source_row,
            "posting_date": row.posting_date,
            "source_modified": row.get("source_modified"),
            "source_revision": str(row.get("source_modified") or ""),
            "qty": flt(row.qty),
            "stock_qty": flt(row.stock_qty),
            "stock_uom": row.stock_uom,
            "net_amount": flt(row.net_amount),
            "exchange_rate": flt(row.conversion_rate),
            "customer_group": row.customer_group,
            "base_net_amount": flt(row.base_net_amount),
            "allocation_percentage": flt(applied_pct),
            "team_allocation_percentage": team_allocation_evidence,
            "target_credit_method": credit_method,
            "cost_evidence": cost if isinstance(cost, dict) else {},
        })

    return facts, diagnostics, covered


def _company_pl_facts(target, as_of_cutoff=None, *, request=None):
    """Period-level Net Profit fact from ERPNext P&L (company currency)."""
    diagnostics = []
    if target.owner_type != "Company":
        diagnostics.append(_diag(
            "owner_attribution_not_implemented",
            resolution_status="Unresolved",
            message="Net Profit (Company P&L) requires a Company owner.",
        ))
        return [], diagnostics, "Unknown"
    # Accounting permission gate.
    allowed = False
    try:
        allowed = bool(frappe.has_permission("GL Entry", "read"))
    except Exception:
        allowed = False
    if not allowed:
        roles = set(frappe.get_roles(frappe.session.user))
        allowed = bool(roles & {"Accounts Manager", "Accounts User", "System Manager", "Auditor"})
    if not allowed:
        diagnostics.append(_diag(
            "accounting_permission_denied",
            resolution_status="Unresolved",
            message="Net Profit (Company P&L) requires accounting read access.",
        ))
        return [], diagnostics, "Unknown"
    if target.target_owner and target.target_owner != target.company:
        diagnostics.append(_diag(
            "owner_mismatch",
            resolution_status="Unresolved",
            message="Company P&L target owner must equal the target company.",
        ))
        return [], diagnostics, "Unknown"

    company_currency = None
    if target.company:
        try:
            company_currency = frappe.get_cached_value("Company", target.company, "default_currency")
        except Exception:
            company_currency = frappe.db.get_value("Company", target.company, "default_currency")
    if not company_currency:
        diagnostics.append(_diag(
            "missing_company_currency",
            resolution_status="Unresolved",
            message="Company currency is required for Company P&L measurement.",
        ))
        return [], diagnostics, "Covered"

    if target.currency and target.currency != company_currency:
        diagnostics.append(_diag(
            "currency_conversion_not_supported",
            resolution_status="Unresolved",
            message="Company P&L is company-currency only in v1; target currency differs.",
        ))
        return [], diagnostics, "Covered"

    period_from = getattr(target, "period_from", None)
    period_to = getattr(target, "period_to", None)
    if not period_from or not period_to:
        diagnostics.append(_diag(
            "missing_period",
            resolution_status="Unresolved",
            message="Company P&L requires a target period.",
        ))
        return [], diagnostics, "Unknown"

    try:
        result = resolve_net_profit(target.company, period_from, period_to, as_of_cutoff=as_of_cutoff)
    except Exception as e:
        diagnostics.append(_diag("resolver_error", resolution_status="Error", message=str(e)))
        return [], diagnostics, "Unknown"

    if (result.get("resolution_status") or "") != "Resolved":
        diagnostics.append(_diag(
            result.get("reason_code") or "unresolved",
            resolution_status=result.get("resolution_status") or "Unresolved",
            message=result.get("message") or "Net Profit could not be resolved.",
        ))
        return [], diagnostics, "Unknown"

    facts = [{
        "metric": "Net Profit",
        "amount": flt(result.get("amount")),
        "quantity": None,
        "currency": result.get("currency") or company_currency,
        "uom": None,
        "company": target.company,
        "item_code": None,
        "item_group": None,
        "customer": None,
        "source_doctype": "GL Entry",
        "source_document": None,
        "source_row": None,
        "posting_date": str(period_to),
        "source_modified": None,
        "source_revision": result.get("evidence_hash"),
        "cost_evidence": {},
        "resolver_version": result.get("resolver_version"),
        "evidence_hash": result.get("evidence_hash"),
    }]
    return facts, diagnostics, "Covered"


def _measure_performance_target(target_name, as_of_cutoff=None, *, credit_events=None, facts=None, coverage_status=None, request=None):
    """Authoritative measurement for one approved Performance Target."""
    request = (request or MeasurementRequest(target=target_name)).validate()
    if request.knowledge_cutoff:
        as_of_cutoff = request.knowledge_cutoff
    target = _load_target(target_name)
    version = _load_version(target)
    contract = version_contract(version)

    if as_of_cutoff is None:
        as_of_cutoff = now_datetime()

    diagnostics = []
    for w in (contract.get("warnings") or []):
        diagnostics.append(_diag("legacy_policy_warning", resolution_status="Resolved", message=w))

    owner = {"owner_type": target.owner_type, "owner": target.target_owner}
    scope = _target_scope(target)
    basis = target.measurement_basis

    if basis in pe._CREDIT_BASIS_SELECTORS:
        rows = credit_events
        row_diags = []
        cov = "Covered" if coverage_status in (None, "Covered") else coverage_status
        if rows is None:
            rows, row_diags = _credit_events_for_target(target, request=request)
        diagnostics.extend(row_diags)
        if coverage_status is None and row_diags:
            cov = "Unknown"
        # If we couldn't prove period for any rows, mark No Evidence.
        missing_period = [r for r in (rows or []) if r.get("_missing_posting_date")]
        if missing_period:
            diagnostics.append(_diag("missing_posting_date", resolution_status="Unresolved", message="Some credit events have no provable posting date for period filtering."))
            cov = "Unknown"
        try:
            # strip helper flag
            clean_rows = []
            for r in (rows or []):
                rr = dict(r)
                rr.pop("_missing_posting_date", None)
                clean_rows.append(rr)
            measurement = pe.measure_credit_basis(clean_rows, basis, scope=scope, owner=owner)
            result = build_measurement_result(
                target=target.name,
                target_version=target.plan_version,
                as_of_cutoff=as_of_cutoff,
                coverage_status=cov,
                achieved_amount=measurement.get("amount"),
                achieved_quantity=measurement.get("quantity"),
                currency=measurement.get("currency") or target.currency,
                uom=measurement.get("uom") or target.uom,
                diagnostics=diagnostics,
            )
            result["measurement"] = measurement
            result["measurement_rows"] = clean_rows
            return result
        except Exception as e:
            diagnostics.append(_diag("measurement_error", resolution_status="Error", message=str(e)))
            return build_measurement_result(
                target=target.name,
                target_version=target.plan_version,
                as_of_cutoff=as_of_cutoff,
                coverage_status="Unknown",
                achieved_amount=0,
                achieved_quantity=0,
                currency=target.currency,
                uom=target.uom,
                diagnostics=diagnostics,
            )

    if basis in pe._FACT_BASIS_METRICS:
        rows = facts
        cov = "Covered" if coverage_status in (None, "Covered") else coverage_status
        if rows is None:
            if basis == "Gross Profit":
                rows, row_diags, cov = _gross_profit_facts(target, as_of_cutoff=as_of_cutoff, request=request)
                diagnostics.extend(row_diags)
            elif basis == "Company P&L":
                rows, row_diags, cov = _company_pl_facts(target, as_of_cutoff=as_of_cutoff, request=request)
                diagnostics.extend(row_diags)
            else:
                diagnostics.append(_diag(
                    "fact_source_not_implemented",
                    resolution_status="Unresolved",
                    message=f"No Performance fact source adapter is wired for basis {basis}."
                ))
                cov = "Unknown"
                rows = []
        if cov != "Covered" and not rows:
            result = build_measurement_result(
                target=target.name,
                target_version=target.plan_version,
                as_of_cutoff=as_of_cutoff,
                coverage_status=cov,
                achieved_amount=0,
                achieved_quantity=0,
                currency=target.currency,
                uom=target.uom,
                diagnostics=diagnostics,
            )
            result["measurement_rows"] = []
            return result
        try:
            measurement = pe.measure_fact_basis(rows or [], basis, scope=scope, owner=owner)
            result = build_measurement_result(
                target=target.name,
                target_version=target.plan_version,
                as_of_cutoff=as_of_cutoff,
                coverage_status=cov,
                achieved_amount=measurement.get("amount"),
                achieved_quantity=measurement.get("quantity"),
                currency=measurement.get("currency") or target.currency,
                uom=measurement.get("uom") or target.uom,
                diagnostics=diagnostics,
            )
            result["measurement"] = measurement
            result["measurement_rows"] = rows or []
            return result
        except Exception as e:
            diagnostics.append(_diag("measurement_error", resolution_status="Error", message=str(e)))
            return build_measurement_result(
                target=target.name,
                target_version=target.plan_version,
                as_of_cutoff=as_of_cutoff,
                coverage_status="Unknown",
                achieved_amount=0,
                achieved_quantity=0,
                currency=target.currency,
                uom=target.uom,
                diagnostics=diagnostics,
            )

    diagnostics.append(_diag("unsupported_basis", resolution_status="Error", message=f"Unsupported basis {basis}"))
    return build_measurement_result(
        target=target.name,
        target_version=target.plan_version,
        as_of_cutoff=as_of_cutoff,
        coverage_status="Unknown",
        achieved_amount=0,
        achieved_quantity=0,
        currency=target.currency,
        uom=target.uom,
        diagnostics=diagnostics,
    )


def _rebuild_performance_achievement(target_name, as_of_cutoff=None, *, refresh_draft_name=None, result=None, **kwargs):
    """Backwards-compatible wrapper (B2.1): delegates to the event-only
    projection service.  Measured ``result`` is no longer the source of the
    displayed amounts; the projection derives them from Progress Events.
    """
    from sales_commission_management.sales_performance.performance_achievement_service import (
        rebuild_current_achievement,
    )

    coverage_status = None
    coverage_run = None
    if isinstance(result, dict):
        coverage_status = result.get("coverage_status")
    coverage_run = kwargs.get("coverage_run") or coverage_run
    request = kwargs.get("request")
    return rebuild_current_achievement(
        target_name,
        effective_cutoff=as_of_cutoff,
        knowledge_cutoff=as_of_cutoff,
        request=request,
        coverage_status=coverage_status,
        coverage_run=coverage_run,
    )


@frappe.whitelist()
def measure_performance_target(target_name: str, as_of_cutoff: str | None = None):
    """Read-only diagnostic/measurement view (Phase 3)."""
    from sales_commission_management.sales_performance.performance_authorization import assert_measure, assert_target_access
    assert_measure()
    assert_target_access(frappe.session.user, target_name, "read")
    _assert_performance_target_access(target_name, ptype="read")
    result = _measure_performance_target(target_name, as_of_cutoff=as_of_cutoff)
    return _sanitize_measurement_result_for_user(result)


@frappe.whitelist(methods=["POST"])
def rebuild_performance_achievement(target_name: str, as_of_cutoff: str | None = None):
    """Rebuild (upsert) Performance Achievement for one target."""
    from sales_commission_management.sales_performance.performance_authorization import assert_rebuild, assert_target_access
    assert_rebuild()
    assert_target_access(frappe.session.user, target_name, "write")
    _assert_performance_target_access(target_name, ptype="read")
    response = _rebuild_performance_achievement(target_name, as_of_cutoff=as_of_cutoff)
    if isinstance(response, dict) and "result" in response:
        response = dict(response)
        response["result"] = _sanitize_measurement_result_for_user(response.get("result"))
    return response

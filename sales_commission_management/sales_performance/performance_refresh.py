"""Sales Performance refresh triggers (independent of Commission).

Listens to Sales Invoice lifecycle events and rebuilds affected Performance
Achievements. This module never reads Commission Plan/Entry/Target Progress.
"""

from __future__ import annotations

import frappe
from frappe.utils import now_datetime


def _is_sales_invoice(doc) -> bool:
	return getattr(doc, "doctype", None) == "Sales Invoice"


def enqueue_invoice_refresh(doc, method=None):
	"""Enqueue Performance Achievement refresh after SI submit/cancel commit."""
	if not _is_sales_invoice(doc):
		return
	# Only react to submitted/cancelled invoices (source facts are submitted rows).
	if int(getattr(doc, "docstatus", 0) or 0) not in (1, 2):
		return
	if not frappe.db.table_exists("Performance Target"):
		return

	frappe.enqueue(
		"sales_commission_management.sales_performance.performance_refresh.refresh_for_invoice",
		queue="long",
		enqueue_after_commit=True,
		source_doctype=doc.doctype,
		source_name=doc.name,
	)


def refresh_for_invoice(source_doctype: str, source_name: str):
	"""Rebuild affected Performance Achievements for one Sales Invoice.

	Runs in a background worker after commit. Reads only Sales Invoice facts and
	Performance Target/Achievement records; never reads Commission ledgers.
	"""
	if source_doctype != "Sales Invoice" or not source_name:
		return
	if not frappe.db.exists("Sales Invoice", source_name):
		return
	if not frappe.db.table_exists("Performance Target"):
		return

	invoice = frappe.db.get_value(
		"Sales Invoice",
		source_name,
		["name", "docstatus", "company", "posting_date", "posting_time", "customer", "customer_group"],
		as_dict=True,
	)
	if not invoice or int(invoice.get("docstatus") or 0) not in (1, 2):
		return

	targets = _affected_targets(invoice)
	for target_name in targets:
		_rebuild_target_snapshot(target_name)


def _affected_targets(invoice: dict) -> list[str]:
	"""Conservatively select approved Performance Targets affected by an invoice."""
	posting_date = invoice.get("posting_date")
	company = invoice.get("company")
	if not posting_date or not company:
		return []

	item_rows = frappe.get_all(
		"Sales Invoice Item",
		filters={"parent": invoice.get("name"), "parenttype": "Sales Invoice"},
		fields=["item_code", "item_group"],
	)
	item_codes = {r.get("item_code") for r in item_rows if r.get("item_code")}
	item_groups = {r.get("item_group") for r in item_rows if r.get("item_group")}

	sales_people = {
		r.get("sales_person")
		for r in frappe.get_all(
			"Sales Team",
			filters={"parent": invoice.get("name"), "parenttype": "Sales Invoice"},
			fields=["sales_person"],
		)
		if r.get("sales_person")
	}

	# No independent owner attribution proof possible for current Gross Profit adapter.
	if not sales_people:
		return []

	candidates = frappe.get_all(
		"Performance Target",
		filters={
			"docstatus": 1,
			"company": company,
			"period_from": ["<=", posting_date],
			"period_to": [">=", posting_date],
			"owner_type": "Sales Person",
			"target_owner": ["in", list(sales_people)],
		},
		fields=[
			"name",
			"target_owner",
			"item_code",
			"item_group",
			"customer",
			"customer_group",
			"region",
			"channel",
		],
	)

	affected: list[str] = []
	for target in candidates:
		if _target_matches_invoice(target, invoice, item_codes=item_codes, item_groups=item_groups):
			affected.append(target["name"])
	# Stable order, dedup.
	return list(dict.fromkeys(affected))


def _target_matches_invoice(
	target: dict,
	invoice: dict,
	*,
	item_codes: set[str],
	item_groups: set[str],
) -> bool:
	"""Return True only when target scope is provably compatible with invoice facts."""
	# Unsupported scope dimensions for current fact adapter -> skip conservatively.
	if target.get("region") or target.get("channel"):
		return False

	target_item_code = target.get("item_code")
	if target_item_code and target_item_code not in item_codes:
		return False

	target_item_group = target.get("item_group")
	if target_item_group and target_item_group not in item_groups:
		return False

	target_customer = target.get("customer")
	if target_customer and target_customer != invoice.get("customer"):
		return False

	target_customer_group = target.get("customer_group")
	if target_customer_group and target_customer_group != invoice.get("customer_group"):
		return False

	return True


def _draft_cutoff_for_target(target_name: str):
	"""Return cutoff for a current draft snapshot.

	Reuses the latest non-approved snapshot cutoff to avoid snapshot explosion.
	Never targets an Approved snapshot. Returns None only when the target cannot
	be rebuilt safely.
	"""
	if not frappe.db.table_exists("Performance Achievement"):
		return now_datetime()

	draft = frappe.get_all(
		"Performance Achievement",
		filters={
			"performance_target": target_name,
			"approval_status": ["!=", "Approved"],
		},
		fields=["name", "as_of_cutoff"],
		order_by="modified desc",
		limit_page_length=1,
	)
	if draft and draft[0].get("as_of_cutoff"):
		return draft[0]["as_of_cutoff"]

	# No draft exists. Use a fresh cutoff so we never overwrite an approved snapshot.
	return now_datetime()


def _rebuild_target_snapshot(target_name: str):
	"""Upsert a current draft Performance Achievement without touching approved ones."""
	from sales_commission_management.sales_performance.performance_measurement import (
		_rebuild_performance_achievement,
	)

	cutoff = _draft_cutoff_for_target(target_name)
	if cutoff is None:
		return

	try:
		_rebuild_performance_achievement(target_name, as_of_cutoff=cutoff)
	except Exception:
		frappe.log_error(frappe.get_traceback(), f"Performance refresh failed for {target_name}")

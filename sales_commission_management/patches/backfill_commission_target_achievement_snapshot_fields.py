"""Backfill Commission Target Achievement snapshot fields added by P0-3.

P0-3 adds persisted snapshot fields (company, currency_or_uom, data_source,
expected_progress_pct, pacing_variance_pct) so the Target Achievement Register
reads actual DocType fields.

This patch is idempotent and conservative:
- Backfills ``company`` from the linked Commission Plan (deterministic).
- Backfills ``currency_or_uom`` from target_currency/target_uom/target_metric
  when the row already carries those values (deterministic).
- Does NOT invent historical ``data_source``, ``expected_progress_pct``, or
  ``pacing_variance_pct``. For rows never rebuilt with P0-3, those fields are
  NULLed so missing historical snapshots are not presented as genuine zeroes.
"""

import frappe


def _null_snapshot_percents():
	"""Allow NULL for snapshot percent fields and clear fake default zeroes.

	Existing rows predate P0-3 snapshot persistence. Frappe's Float/Percent
	columns default to 0, which would silently present missing historical
	values as real zeroes. Only rows with no P0-3 data_source are affected.
	"""
	doctype = "Commission Target Achievement"
	table = "`tabCommission Target Achievement`"
	for field in ("expected_progress_pct", "pacing_variance_pct"):
		if not frappe.db.has_column(doctype, field):
			continue
		# Make nullable (idempotent). Keep decimal type compatible with Frappe.
		frappe.db.sql_ddl(f"ALTER TABLE {table} MODIFY `{field}` decimal(21,9) NULL DEFAULT NULL")
		frappe.db.sql(
			f"""
			UPDATE {table}
			SET `{field}` = NULL
			WHERE IFNULL(`data_source`, '') = ''
			""",
		)


def execute():
	doctype = "Commission Target Achievement"
	if not frappe.db.exists("DocType", doctype):
		print("backfill_commission_target_achievement_snapshot_fields: doctype missing, skip")
		return

	table = "`tabCommission Target Achievement`"

	# Company is deterministically derivable from the linked Commission Plan.
	if frappe.db.has_column(doctype, "company") and frappe.db.has_column("Commission Plan", "company"):
		frappe.db.sql(
			f"""
			UPDATE {table} cta
			INNER JOIN `tabCommission Plan` cp ON cp.name = cta.commission_plan
			SET cta.company = cp.company
			WHERE IFNULL(cta.company, '') = '' AND IFNULL(cp.company, '') != ''
			""",
		)

	# currency_or_uom is deterministically derivable from stored target fields.
	if frappe.db.has_column(doctype, "currency_or_uom"):
		if frappe.db.has_column(doctype, "target_currency"):
			frappe.db.sql(
				f"""
				UPDATE {table}
				SET currency_or_uom = target_currency
				WHERE IFNULL(currency_or_uom, '') = ''
				  AND IFNULL(target_currency, '') != ''
				  AND IFNULL(target_metric, '') != 'Quantity'
				""",
			)
		if frappe.db.has_column(doctype, "target_uom"):
			frappe.db.sql(
				f"""
				UPDATE {table}
				SET currency_or_uom = target_uom
				WHERE IFNULL(currency_or_uom, '') = ''
				  AND IFNULL(target_uom, '') != ''
				  AND IFNULL(target_metric, '') = 'Quantity'
				""",
			)

	_null_snapshot_percents()

	# Never fabricate data_source for historical rows; leave empty/NULL.
	print("backfill_commission_target_achievement_snapshot_fields: done")

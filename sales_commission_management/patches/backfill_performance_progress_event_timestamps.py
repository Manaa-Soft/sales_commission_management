import frappe


def execute():
	"""Backfill effective/recorded timestamps on existing progress events."""
	if not frappe.db.table_exists("Performance Target Progress Event"):
		return
	frappe.db.sql(
		"""
		update `tabPerformance Target Progress Event`
		set recorded_at = creation
		where recorded_at is null
		"""
	)
	frappe.db.sql(
		"""
		update `tabPerformance Target Progress Event`
		set effective_at = timestamp(posting_date)
		where effective_at is null and posting_date is not null
		"""
	)

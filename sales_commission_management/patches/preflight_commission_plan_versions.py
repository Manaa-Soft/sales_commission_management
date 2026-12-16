"""Upgrade preflight for Commission Plan Versions (P1).

Existing sites can migrate successfully and still be unable to process new
invoices: v7 attribution requires a submitted, current-schema Plan Version
effective at the snapshot cutover, and the cutover patch deliberately creates
none. This patch closes that gap by auditing every enabled plan and freezing
missing/stale versions with ``effective_from`` equal to the cutover date, so
the version boundary agrees with the legacy boundary.

If any plan cannot be frozen or validated, the patch raises with the full
report and migrate aborts. A green migrate is then evidence that every active
plan is v7-ready, not merely that the schema was applied.
"""

import frappe


def execute():
    if not frappe.db.exists("DocType", "Commission Settings"):
        print("preflight_commission_plan_versions: settings doctype missing, skip")
        return
    from sales_commission_management.sales_commission_management.plan_versioning import (
        ensure_active_plan_versions,
        get_snapshot_required_from,
    )

    cutover = get_snapshot_required_from()
    if not cutover:
        print("preflight_commission_plan_versions: no snapshot cutover set, skip")
        return
    report = ensure_active_plan_versions(cutover)
    print(
        "preflight_commission_plan_versions: cutover={0} ready={1} frozen={2}".format(
            report["cutover"], len(report["ready"]), len(report["frozen"])
        )
    )

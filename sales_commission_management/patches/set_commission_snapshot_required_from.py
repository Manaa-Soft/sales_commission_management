"""Set the attribution-snapshot legacy cutover date (P0 Step 4).

Sets Commission Settings.snapshot_required_from to the migration date only
when it is still empty. This is an honest cutover boundary: documents posted
before it follow legacy policy, documents on/after it must carry a valid
Commission Plan Version reference. The patch deliberately creates NO plan
versions and backfills NO snapshots claiming historical agreement.
"""

import frappe
from frappe.utils import getdate, nowdate


def execute():
    if not frappe.db.exists("DocType", "Commission Settings"):
        print("set_commission_snapshot_required_from: settings doctype missing, skip")
        return
    # Singles store values in tabSingles, so has_column is not meaningful
    # here; metadata presence is the correct guard.
    try:
        has_field = frappe.get_meta("Commission Settings").has_field(
            "snapshot_required_from"
        )
    except Exception:
        has_field = False
    if not has_field:
        print("set_commission_snapshot_required_from: field missing, skip")
        return
    current = frappe.db.get_single_value(
        "Commission Settings", "snapshot_required_from"
    )
    # Unset Date singles surface as 0001-01-01, which is truthy; treat any
    # pre-2000 value as unset.
    is_unset = not current
    if current and not is_unset:
        try:
            is_unset = getdate(current).year < 2000
        except Exception:
            is_unset = True
    if not is_unset:
        print("set_commission_snapshot_required_from: already set, skip")
        return
    frappe.db.set_single_value(
        "Commission Settings", "snapshot_required_from", nowdate()
    )
    print("set_commission_snapshot_required_from: done")

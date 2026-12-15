"""Temporary rollback-only probe: is the missing Fiscal Year the SI insert cause?"""

import frappe


def run():
    try:
        fy = frappe.get_all(
            "Fiscal Year",
            filters={
                "year_start_date": ["<=", "2025-06-15"],
                "year_end_date": [">=", "2025-06-15"],
            },
            pluck="name",
        )
        print("FY covering 2025-06-15:", fy)
        if fy:
            frappe.db.sql("DELETE FROM `tabFiscal Year` WHERE name = %s", (fy[0],))
            frappe.db.sql("DELETE FROM `tabFiscal Year Company` WHERE parent = %s", (fy[0],))
        customer = frappe.get_all("Customer", limit=1, pluck="name")[0]
        company = frappe.get_all("Company", limit=1, pluck="name")[0]
        item = frappe.get_all("Item", limit=1, pluck="name")[0]
        try:
            si = frappe.get_doc({
                "doctype": "Sales Invoice",
                "customer": customer,
                "company": company,
                "posting_date": "2025-06-15",
                "set_posting_time": 1,
                "items": [{"item_code": item, "qty": 1, "rate": 100}],
            })
            si.insert(ignore_permissions=True)
            print("SI inserted without a Fiscal Year (no error)")
        except Exception as ex:
            print("SI ERROR:", type(ex).__name__, str(ex)[:300])
    finally:
        frappe.db.rollback()
        print("PROBE rolled back")

"""Temporary rollback-only probe: accounts of a test-created Company."""

import frappe


def run():
    try:
        uid = frappe.generate_hash(length=6)
        company = "Probe Company " + uid
        frappe.get_doc({
            "doctype": "Company",
            "company_name": company,
            "abbr": uid[:5].upper(),
            "default_currency": "USD",
            "country": "United States",
        }).insert(ignore_permissions=True)
        accounts = frappe.get_all(
            "Account",
            filters={"company": company},
            fields=["name", "account_type", "account_currency", "is_group"],
            order_by="name asc",
        )
        print("ACCOUNT COUNT:", len(accounts))
        for a in accounts:
            if a.account_type or "Debtor" in (a.name or "") or "Creditor" in (a.name or ""):
                print("ACC", a)
        for field in (
            "default_receivable_account",
            "default_payable_account",
            "default_currency",
        ):
            print("COMPANY", field, "=", frappe.get_cached_value("Company", company, field))
    finally:
        frappe.db.rollback()
        print("PROBE rolled back")

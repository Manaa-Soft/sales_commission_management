"""Seed the Performance owner-type and scope-dimension registries.

Idempotent: an existing key is kept exactly as it is (never relabeled or
re-enabled); only missing keys are created. Registry keys are permanent
identities, so this patch never renames or deletes one.
"""

import frappe

from sales_commission_management.sales_performance import performance_contract as contract


def execute():
    for key in contract.OWNER_TYPES:
        if not frappe.db.exists("Performance Owner Type", key):
            frappe.get_doc(
                {
                    "doctype": "Performance Owner Type",
                    "owner_type_key": key,
                    "label": key,
                    "enabled": 1,
                }
            ).insert(ignore_permissions=True)
    for key in contract.SCOPE_DIMENSIONS:
        if not frappe.db.exists("Performance Scope Dimension", key):
            frappe.get_doc(
                {
                    "doctype": "Performance Scope Dimension",
                    "dimension_key": key,
                    "label": key,
                    "enabled": 1,
                }
            ).insert(ignore_permissions=True)

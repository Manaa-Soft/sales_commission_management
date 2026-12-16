# Copyright (c) 2026, Manaa-Soft and contributors
# For license information, please see license.txt

import frappe
from sales_commission_management.sales_commission_management.report_utils import (
    convert_between_company_rates,
    convert_to_company_currency,
)
from frappe import _
from frappe.utils import flt

from sales_commission_management.sales_commission_management.doctype.commission_entry.commission_entry import (
    _expand_sales_person,
)


def execute(filters=None):
    filters = filters or {}
    columns = get_columns(filters)
    data = get_data(filters)
    return columns, data


def get_columns(filters=None):
    filters = filters or {}
    columns = [
        {
            "fieldname": "sales_invoice",
            "label": _("Sales Invoice"),
            "fieldtype": "Link",
            "options": "Sales Invoice",
            "width": 140,
        },
        {
            "fieldname": "beneficiary_type",
            "label": _("Beneficiary Type"),
            "fieldtype": "Data",
            "width": 120,
        },
        {
            "fieldname": "beneficiary",
            "label": _("Beneficiary"),
            "fieldtype": "Data",
            "width": 140,
        },
        {
            "fieldname": "fx_status",
            "label": _("FX Snapshot"),
            "fieldtype": "Data",
            "width": 130,
        },
        {
            "fieldname": "earned_commission",
            "label": _("Earned"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "collection_eligible_amount",
            "label": _("Collection Eligible"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "payable_amount",
            "label": _("Payable"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "paid_amount",
            "label": _("Paid to Beneficiary"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 120,
        },
        {
            "fieldname": "outstanding_amount",
            "label": _("Outstanding"),
            "fieldtype": "Currency",
            "options": "company_currency",
            "width": 110,
        },
        {
            "fieldname": "collection_pct",
            "label": _("Collection Eligibility %"),
            "fieldtype": "Percent",
            "width": 110,
        },
        {
            "fieldname": "payout_pct",
            "label": _("Payout %"),
            "fieldtype": "Percent",
            "width": 100,
        },
        {
            "fieldname": "status",
            "label": _("Status"),
            "fieldtype": "Data",
            "width": 100,
        },
        {
            "fieldname": "company_currency",
            "label": _("Company Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },
        {
            "fieldname": "transaction_currency",
            "label": _("Transaction Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },
        {
            "fieldname": "commission_currency",
            "label": _("Commission Currency"),
            "fieldtype": "Link",
            "options": "Currency",
            "hidden": 1,
            "width": 80,
        },
    ]

    if filters.get("add_values_in_transaction_currency"):
        # Keep each transaction-currency amount beside its company-currency
        # counterpart so users can compare the two values without scrolling
        # to a separate block at the end of the report.
        transaction_columns = {
            "earned_commission": {
                "fieldname": "earned_commission_transaction",
                "label": _("Earned (Transaction)"),
                "fieldtype": "Currency",
                "options": "transaction_currency",
                "width": 110,
            },
            "collection_eligible_amount": {
                "fieldname": "collection_eligible_transaction",
                "label": _("Collection Eligible (Transaction)"),
                "fieldtype": "Currency",
                "options": "transaction_currency",
                "width": 120,
            },
            "payable_amount": {
                "fieldname": "payable_transaction",
                "label": _("Payable (Transaction)"),
                "fieldtype": "Currency",
                "options": "transaction_currency",
                "width": 110,
            },
            "paid_amount": {
                "fieldname": "paid_transaction",
                "label": _("Paid (Transaction)"),
                "fieldtype": "Currency",
                "options": "transaction_currency",
                "width": 120,
            },
            "outstanding_amount": {
                "fieldname": "outstanding_transaction",
                "label": _("Outstanding (Transaction)"),
                "fieldtype": "Currency",
                "options": "transaction_currency",
                "width": 110,
            },
        }
        columns = [
            item
            for column in columns
            for item in (
                [column, transaction_columns[column["fieldname"]]]
                if column["fieldname"] in transaction_columns
                else [column]
            )
        ]

    return columns


def get_data(filters):
    flt_filters = {"docstatus": 1}
    if filters.get("company"):
        flt_filters["company"] = filters["company"]
    if filters.get("from_date"):
        flt_filters["posting_date"] = [">=", filters["from_date"]]
    if filters.get("to_date"):
        if "posting_date" in flt_filters and isinstance(
            flt_filters["posting_date"], list
        ):
            flt_filters["posting_date"] = [
                "between",
                [filters["from_date"], filters["to_date"]],
            ]
        else:
            flt_filters["posting_date"] = ["<=", filters["to_date"]]
    if filters.get("sales_person"):
        expanded = _expand_sales_person(filters["sales_person"])
        if len(expanded) == 1:
            flt_filters["sales_person"] = expanded[0]
        else:
            flt_filters["sales_person"] = ["in", expanded]
    if filters.get("sales_partner"):
        flt_filters["sales_partner"] = filters["sales_partner"]

    rows = frappe.get_list(
        "Commission Entry",
        filters=flt_filters,
        fields=[
            "sales_invoice",
            "beneficiary_type",
            "sales_person",
            "sales_partner",
            "commission_currency",
            "company_currency",
            "transaction_currency",
            "commission_to_company_rate",
            "conversion_rate_snapshot",
            "earned_commission",
            "collection_eligible_amount",
            "payable_amount",
            "paid_amount",
            "outstanding_amount",
            "status",
        ],
        limit_page_length=0,
    )

    data = []
    for r in rows:
        earned = flt(r.earned_commission)
        eligible = flt(r.collection_eligible_amount)
        payable = flt(r.payable_amount)
        paid = flt(r.paid_amount)
        # Customer collection eligibility is separate from commission payout.
        collection_pct = (eligible / earned * 100.0) if earned else 0.0
        payout_pct = (paid / payable * 100.0) if payable else 0.0
        # Normalize identity rates: when a currency is already the company
        # currency, the rate is 1.0 regardless of what is stored.
        comm_rate = (
            1.0
            if r.commission_currency == r.company_currency
            else (r.commission_to_company_rate or 0)
        )
        txn_rate = (
            1.0
            if r.transaction_currency == r.company_currency
            else (r.conversion_rate_snapshot or 0)
        )

        earned_company = convert_to_company_currency(
            r.earned_commission, comm_rate,
            r.commission_currency, r.company_currency
        )
        collection_eligible_company = convert_to_company_currency(
            r.collection_eligible_amount, comm_rate,
            r.commission_currency, r.company_currency
        )
        payable_company = convert_to_company_currency(
            r.payable_amount, comm_rate,
            r.commission_currency, r.company_currency
        )
        paid_company = convert_to_company_currency(
            r.paid_amount, comm_rate,
            r.commission_currency, r.company_currency
        )
        outstanding_company = convert_to_company_currency(
            r.outstanding_amount, comm_rate,
            r.commission_currency, r.company_currency
        )

        earned_transaction = convert_between_company_rates(
            r.earned_commission, comm_rate, txn_rate,
            r.commission_currency, r.transaction_currency
        )
        collection_eligible_transaction = convert_between_company_rates(
            r.collection_eligible_amount, comm_rate, txn_rate,
            r.commission_currency, r.transaction_currency
        )
        payable_transaction = convert_between_company_rates(
            r.payable_amount, comm_rate, txn_rate,
            r.commission_currency, r.transaction_currency
        )
        paid_transaction = convert_between_company_rates(
            r.paid_amount, comm_rate, txn_rate,
            r.commission_currency, r.transaction_currency
        )
        outstanding_transaction = convert_between_company_rates(
            r.outstanding_amount, comm_rate, txn_rate,
            r.commission_currency, r.transaction_currency
        )

        fx_complete = earned_company is not None
        if filters.get("add_values_in_transaction_currency"):
            fx_complete = (
                fx_complete
                and earned_transaction is not None
                and collection_eligible_transaction is not None
                and payable_transaction is not None
                and paid_transaction is not None
                and outstanding_transaction is not None
            )

        data.append(
            {
                "sales_invoice": r.sales_invoice,
                "beneficiary_type": r.beneficiary_type,
                "beneficiary": r.sales_person or r.sales_partner,
                "commission_currency": r.commission_currency,
                "company_currency": r.company_currency,
                "transaction_currency": r.transaction_currency,
                "currency": r.company_currency,
                "earned_commission": earned_company,
                "collection_eligible_amount": collection_eligible_company,
                "payable_amount": payable_company,
                "paid_amount": paid_company,
                "outstanding_amount": outstanding_company,
                "fx_status": "Complete" if fx_complete else "Missing FX snapshot",
                "collection_pct": flt(collection_pct),
                "payout_pct": flt(payout_pct),
                "status": r.status,
                "earned_commission_transaction": earned_transaction,
                "collection_eligible_transaction": collection_eligible_transaction,
                "payable_transaction": payable_transaction,
                "paid_transaction": paid_transaction,
                "outstanding_transaction": outstanding_transaction,
            }
        )
    return data

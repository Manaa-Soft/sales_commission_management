# App-owned HRMS payroll payable adapter.
#
# Purpose: compute the bank-entry payable amount the same way HRMS does
# (earnings - deductions - loan repayment, with Salary Detail inclusion
# rules) without calling version-specific HRMS methods or falling back to
# Salary Slip.net_pay.
#
# Fail closed on ambiguity/missing schema evidence.

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt


def _has_column(doctype: str, fieldname: str) -> bool:
    try:
        meta = frappe.get_meta(doctype)
        return bool(meta and meta.has_field(fieldname))
    except Exception:
        return False


def _is_statistical_component(component: str | None, cache: dict[str, bool]) -> bool:
    if not component:
        return False
    if component in cache:
        return cache[component]
    try:
        val = frappe.db.get_value("Salary Component", component, "statistical_component", cache=True)
    except Exception:
        # Fail closed: cannot prove component is not statistical.
        frappe.throw(
            _("Cannot determine whether Salary Component {0} is statistical.").format(component)
        )
    result = bool(val)
    cache[component] = result
    return result


def get_hrms_payable_by_employee(payroll_entry_doc, *, for_withheld_salaries: bool = False) -> dict:
    """Return HRMS-correct payable amounts per employee for a Payroll Entry.

    Mirrors HRMS develop make_bank_entry/get_salary_slip_details logic:
    - include Salary Detail rows where (do_not_include_in_total == 0) OR
      (do_not_include_in_total == 1 AND do_not_include_in_accounts == 0)
    - exclude statistical components
    - earnings add, deductions subtract
    - subtract total_loan_repayment once per salary slip (when field exists)

    Returns:
        {
            "by_employee": {
                <employee>: {
                    "expected_payable": <float>,
                    "salary_slip_names": [<name>, ...],
                    "total_loan_repayment": <float>,
                }
            },
            "total": <float>,
            "currency": <company_currency>,
            "for_withheld_salaries": <bool>,
        }

    Raises frappe.ValidationError on ambiguous/missing schema evidence.
    """
    if not payroll_entry_doc or not getattr(payroll_entry_doc, "name", None):
        frappe.throw(_("Payroll Entry is required for HRMS payable calculation."))

    company = getattr(payroll_entry_doc, "company", None)
    company_currency = frappe.get_cached_value("Company", company, "default_currency") if company else None
    if not company_currency:
        frappe.throw(_("Cannot determine company currency for Payroll Entry {0}.").format(payroll_entry_doc.name))

    # Schema guards (fail closed when required fields are missing).
    required_slip_fields = ["employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency"]
    for f in required_slip_fields:
        if not _has_column("Salary Slip", f):
            frappe.throw(
                _("Salary Slip is missing required field '{0}'; cannot compute HRMS payable safely.").format(f)
            )
    for f in ["salary_component", "amount", "parentfield", "parent"]:
        if not _has_column("Salary Detail", f):
            frappe.throw(
                _("Salary Detail is missing required field '{0}'; cannot compute HRMS payable safely.").format(f)
            )

    has_do_not_include_in_total = _has_column("Salary Detail", "do_not_include_in_total")
    has_do_not_include_in_accounts = _has_column("Salary Detail", "do_not_include_in_accounts")
    has_total_loan_repayment = _has_column("Salary Slip", "total_loan_repayment")

    # Fetch submitted salary slips for this Payroll Entry.
    slip_filters = {
        "payroll_entry": payroll_entry_doc.name,
        "docstatus": 1,
    }
    # Match HRMS date scoping when available.
    if getattr(payroll_entry_doc, "start_date", None):
        slip_filters["start_date"] = [">=", payroll_entry_doc.start_date]
    if getattr(payroll_entry_doc, "end_date", None):
        slip_filters["end_date"] = ["<=", payroll_entry_doc.end_date]

    slip_fields = ["name", "employee", "currency", "status", "salary_structure"]
    if has_total_loan_repayment:
        slip_fields.append("total_loan_repayment")

    salary_slips = frappe.get_all("Salary Slip", filters=slip_filters, fields=slip_fields)

    # Apply withheld/normal separation explicitly.
    filtered_slips = []
    for ss in (salary_slips or []):
        status = (ss.get("status") if isinstance(ss, dict) else getattr(ss, "status", None)) or ""
        is_withheld = str(status).strip().lower() == "withheld"
        if for_withheld_salaries and is_withheld:
            filtered_slips.append(ss)
        elif (not for_withheld_salaries) and (not is_withheld):
            filtered_slips.append(ss)
    salary_slips = filtered_slips

    # Validate currency and one-slip-per-employee assumption.
    slips_by_employee: dict[str, list[dict]] = {}
    slip_by_name: dict[str, dict] = {}
    for ss in (salary_slips or []):
        name = ss.get("name")
        emp = ss.get("employee")
        curr = ss.get("currency")
        if not name or not emp:
            frappe.throw(_("Salary Slip {0} is missing employee/name.").format(name or "<unknown>"))
        if curr and curr != company_currency:
            frappe.throw(
                _("Salary Slip {0} currency ({1}) does not match company currency ({2}).").format(
                    name, curr, company_currency
                )
            )
        slip_by_name[name] = ss
        slips_by_employee.setdefault(emp, []).append(ss)

    # HRMS loan-repayment logic keys by employee and assumes one slip per employee.
    # Fail closed if multiple submitted slips exist for same employee in this PE.
    for emp, slips in slips_by_employee.items():
        if len(slips) > 1:
            frappe.throw(
                _("Multiple submitted Salary Slips found for employee {0} in Payroll Entry {1}; "
                  "cannot compute HRMS payable safely.").format(emp, payroll_entry_doc.name)
            )

    by_employee: dict[str, dict] = {}
    for emp, slips in slips_by_employee.items():
        ss = slips[0]
        by_employee[emp] = {
            "expected_payable": 0.0,
            "salary_slip_names": [ss["name"]],
            "total_loan_repayment": flt(ss.get("total_loan_repayment")) if has_total_loan_repayment else 0.0,
            "salary_structure": ss.get("salary_structure"),
        }

    if not by_employee:
        return {
            "by_employee": {},
            "total": 0.0,
            "currency": company_currency,
            "for_withheld_salaries": bool(for_withheld_salaries),
        }

    # Fetch Salary Detail rows for these slips.
    slip_names = list(slip_by_name.keys())
    detail_fields = ["parent", "parentfield", "salary_component", "amount"]
    if has_do_not_include_in_total:
        detail_fields.append("do_not_include_in_total")
    if has_do_not_include_in_accounts:
        detail_fields.append("do_not_include_in_accounts")

    details = frappe.get_all(
        "Salary Detail",
        filters={"parent": ["in", slip_names]},
        fields=detail_fields,
    )

    stat_cache: dict[str, bool] = {}
    for row in (details or []):
        parent = row.get("parent")
        ss = slip_by_name.get(parent)
        if not ss:
            continue
        emp = ss.get("employee")
        if not emp or emp not in by_employee:
            continue

        parentfield = (row.get("parentfield") or "").strip().lower()
        if parentfield not in ("earnings", "deductions"):
            continue

        # HRMS inclusion rule.
        do_not_include_in_total = bool(row.get("do_not_include_in_total")) if has_do_not_include_in_total else False
        do_not_include_in_accounts = bool(row.get("do_not_include_in_accounts")) if has_do_not_include_in_accounts else False
        include = (not do_not_include_in_total) or (do_not_include_in_total and not do_not_include_in_accounts)
        if not include:
            continue

        component = row.get("salary_component")
        if _is_statistical_component(component, stat_cache):
            continue

        amount = flt(row.get("amount"))
        if parentfield == "earnings":
            by_employee[emp]["expected_payable"] = flt(by_employee[emp]["expected_payable"] + amount)
        else:
            by_employee[emp]["expected_payable"] = flt(by_employee[emp]["expected_payable"] - amount)

    # Subtract loan repayment once per slip/employee (HRMS behavior).
    if has_total_loan_repayment:
        for emp, info in by_employee.items():
            loan = flt(info.get("total_loan_repayment"))
            if loan:
                info["expected_payable"] = flt(flt(info["expected_payable"]) - loan)

    total = 0.0
    for emp, info in by_employee.items():
        # Keep precise float but normalized.
        info["expected_payable"] = flt(info["expected_payable"])
        total = flt(total + info["expected_payable"])

    return {
        "by_employee": by_employee,
        "total": total,
        "currency": company_currency,
        "for_withheld_salaries": bool(for_withheld_salaries),
    }


def classify_bank_entry_payroll_scope(doc, payroll_entry_doc, salary_slips) -> dict:
    """Classify whether this Bank/Cash JE is normal or withheld payroll disbursement.

    Fail closed when evidence is ambiguous.

    Rules:
    - Mixed withheld + non-withheld slips in same PE scope => fail closed.
    - All withheld => withheld scope (slip status is explicit HRMS evidence).
    - All non-withheld => normal scope.
    - Empty/unknown => fail closed.

    Returns: {"scope": "normal"|"withheld", "reason": str}
    """
    statuses = set()
    for ss in (salary_slips or []):
        status = (ss.get("status") if isinstance(ss, dict) else getattr(ss, "status", None)) or ""
        statuses.add(str(status).strip().lower())

    has_withheld = "withheld" in statuses
    has_non_withheld = any(s and s != "withheld" for s in statuses)

    if has_withheld and has_non_withheld:
        frappe.throw(
            _("Payroll Entry {0} contains both withheld and non-withheld Salary Slips; "
              "cannot classify bank entry safely.").format(getattr(payroll_entry_doc, "name", None))
        )

    if has_withheld:
        # Slip status is explicit HRMS evidence of withholding. The JE is already
        # known to reference this Payroll Entry's payable account; do not guess
        # "normal" when slips are withheld.
        return {"scope": "withheld", "reason": "all_salary_slips_withheld"}

    if has_non_withheld:
        return {"scope": "normal", "reason": "non_withheld_salary_slips"}

    frappe.throw(
        _("Cannot classify payroll bank entry scope for Payroll Entry {0}: Salary Slip statuses are missing.").format(
            getattr(payroll_entry_doc, "name", None)
        )
    )

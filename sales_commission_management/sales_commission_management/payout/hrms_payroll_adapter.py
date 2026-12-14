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


_IMPLICIT_DOCTYPE_COLUMNS = {
    "name",
    "docstatus",
    "parent",
    "parenttype",
    "parentfield",
    "idx",
    "owner",
    "creation",
    "modified",
    "modified_by",
}


def _has_column(doctype: str, fieldname: str) -> bool:
    try:
        meta = frappe.get_meta(doctype)
        if meta and meta.has_field(fieldname):
            return True
        # Implicit/framework columns (docstatus, child-table parent links, etc.)
        # may not be exposed as explicit DocField metadata by has_field().
        if fieldname in _IMPLICIT_DOCTYPE_COLUMNS and meta:
            return bool(frappe.db.has_column(doctype, fieldname))
        return False
    except Exception:
        return False


def _is_statistical_component(component: str | None, cache: dict[str, bool]) -> bool:
    if not component:
        frappe.throw(_("Salary Detail row is missing Salary Component; cannot compute HRMS payable safely."))
    if component in cache:
        return cache[component]
    if not _has_column("Salary Component", "statistical_component"):
        frappe.throw(
            _("Salary Component is missing field 'statistical_component'; cannot compute HRMS payable safely.")
        )
    try:
        # Single read: also proves component exists/readable.
        val = frappe.db.get_value("Salary Component", component, "statistical_component")
    except Exception:
        frappe.throw(
            _("Cannot determine whether Salary Component {0} is statistical.").format(component)
        )
    if val is None and not frappe.db.exists("Salary Component", component):
        frappe.throw(_("Salary Component {0} not found; cannot compute HRMS payable safely.").format(component))
    result = bool(val)
    cache[component] = result
    return result


def get_hrms_payable_by_employee(
    payroll_entry_doc,
    *,
    for_withheld_salaries: bool = False,
    salary_slip_names: list[str] | None = None,
) -> dict:
    """Return HRMS-correct payable amounts per employee for a Payroll Entry.

    Mirrors HRMS develop make_bank_entry/get_salary_slip_details logic:
    - include Salary Detail rows where (do_not_include_in_total == 0) OR
      (do_not_include_in_total == 1 AND do_not_include_in_accounts == 0)
    - exclude statistical components
    - earnings add, deductions subtract
    - subtract total_loan_repayment once per salary slip (when field exists)

    `salary_slip_names`, when provided, is the authoritative scope (e.g. normal
    vs withheld JE scope resolved by withholding-cycle linkage). Do not rely on
    mutable Salary Slip.status for historical JE classification.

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
    required_slip_fields = ["employee", "payroll_entry", "docstatus", "start_date", "end_date", "currency"]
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

    # HRMS calculation depends on these inclusion flags; missing schema means
    # we cannot mirror HRMS safely.
    has_do_not_include_in_total = _has_column("Salary Detail", "do_not_include_in_total")
    has_do_not_include_in_accounts = _has_column("Salary Detail", "do_not_include_in_accounts")
    if not has_do_not_include_in_total or not has_do_not_include_in_accounts:
        frappe.throw(
            _("Salary Detail is missing inclusion-flag fields required by HRMS payable calculation "
              "(do_not_include_in_total/do_not_include_in_accounts).")
        )

    # Loan repayment only when Lending app is installed and field exists (mirror HRMS).
    has_total_loan_repayment = False
    try:
        installed = frappe.get_installed_apps() or []
    except Exception:
        installed = []
    if "lending" in installed:
        if not _has_column("Salary Slip", "total_loan_repayment"):
            frappe.throw(
                _("Lending app is installed but Salary Slip is missing 'total_loan_repayment'; cannot compute HRMS payable safely.")
            )
        has_total_loan_repayment = True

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

    slip_fields = ["name", "employee", "currency", "status", "salary_structure", "salary_withholding_cycle"] if _has_column("Salary Slip", "salary_withholding_cycle") else ["name", "employee", "currency", "status", "salary_structure"]
    if has_total_loan_repayment:
        slip_fields.append("total_loan_repayment")

    salary_slips = frappe.get_all("Salary Slip", filters=slip_filters, fields=slip_fields)

    if salary_slip_names is not None:
        allowed = {n for n in (salary_slip_names or []) if n}
        salary_slips = [ss for ss in (salary_slips or []) if ss.get("name") in allowed]
        missing = allowed - {ss.get("name") for ss in (salary_slips or [])}
        if missing:
            frappe.throw(
                _("Salary Slip(s) {0} not found in submitted Payroll Entry {1} scope.").format(
                    ", ".join(sorted(missing)), payroll_entry_doc.name
                )
            )
    else:
        # Fallback: structural withholding linkage (not mutable status).
        pe_slip_names = {ss.get("name") for ss in (salary_slips or []) if ss.get("name")}
        all_withheld = _get_all_withheld_cycle_slips_for_pe(payroll_entry_doc.name)
        if for_withheld_salaries:
            allowed = pe_slip_names & all_withheld
        else:
            allowed = pe_slip_names - all_withheld
        salary_slips = [ss for ss in (salary_slips or []) if ss.get("name") in allowed]

    # Validate currency and one-slip-per-employee assumption.
    slips_by_employee: dict[str, list[dict]] = {}
    slip_by_name: dict[str, dict] = {}
    for ss in (salary_slips or []):
        name = ss.get("name")
        emp = ss.get("employee")
        curr = ss.get("currency")
        if not name or not emp:
            frappe.throw(_("Salary Slip {0} is missing employee/name.").format(name or "<unknown>"))
        if not curr:
            frappe.throw(
                _("Salary Slip {0} is missing currency; cannot compute HRMS payable safely.").format(name)
            )
        if curr != company_currency:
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


def _get_valid_withholding_cycles_for_je(je_name: str) -> list[str]:
    """Return submitted-parent Salary Withholding Cycle names linked to this JE.

    Salary Withholding Cycle is a child table (no docstatus field). Validate
    via parent Salary Withholding.docstatus == 1.
    """
    if not je_name:
        return []
    if not frappe.db.exists("DocType", "Salary Withholding Cycle"):
        frappe.throw(_("Salary Withholding Cycle DocType is missing; cannot classify payroll withholding scope safely."))
    if not frappe.db.exists("DocType", "Salary Withholding"):
        frappe.throw(_("Salary Withholding DocType is missing; cannot classify payroll withholding scope safely."))
    if not _has_column("Salary Withholding Cycle", "journal_entry"):
        frappe.throw(_("Salary Withholding Cycle is missing 'journal_entry' field; cannot classify payroll withholding scope safely."))
    if not _has_column("Salary Withholding Cycle", "parent"):
        frappe.throw(_("Salary Withholding Cycle is missing 'parent' field; cannot classify payroll withholding scope safely."))
    if not _has_column("Salary Slip", "salary_withholding_cycle"):
        frappe.throw(_("Salary Slip is missing 'salary_withholding_cycle' field; cannot classify payroll withholding scope safely."))

    swc = frappe.qb.DocType("Salary Withholding Cycle")
    sw = frappe.qb.DocType("Salary Withholding")
    rows = (
        frappe.qb.from_(swc)
        .join(sw)
        .on(swc.parent == sw.name)
        .select(swc.name)
        .where(
            (swc.journal_entry == je_name)
            & (swc.parenttype == "Salary Withholding")
            & (swc.parentfield == "cycles")
            & (sw.docstatus == 1)
        )
    ).run(pluck=True)
    return list(rows or [])


def _get_valid_withholding_cycles_for_cycles(cycle_names: list[str]) -> set[str]:
    """Filter cycle names to those belonging to submitted Salary Withholding parents."""
    if not cycle_names:
        return set()
    if not frappe.db.exists("DocType", "Salary Withholding Cycle"):
        frappe.throw(_("Salary Withholding Cycle DocType is missing; cannot validate withholding evidence safely."))
    if not frappe.db.exists("DocType", "Salary Withholding"):
        frappe.throw(_("Salary Withholding DocType is missing; cannot validate withholding evidence safely."))
    if not _has_column("Salary Withholding Cycle", "parent"):
        frappe.throw(_("Salary Withholding Cycle is missing 'parent' field; cannot validate withholding evidence safely."))

    swc = frappe.qb.DocType("Salary Withholding Cycle")
    sw = frappe.qb.DocType("Salary Withholding")
    rows = (
        frappe.qb.from_(swc)
        .join(sw)
        .on(swc.parent == sw.name)
        .select(swc.name)
        .where(
            (swc.name.isin(list(cycle_names)))
            & (swc.parenttype == "Salary Withholding")
            & (swc.parentfield == "cycles")
            & (sw.docstatus == 1)
        )
    ).run(pluck=True)
    return set(rows or [])


def _get_withholding_cycle_slips_for_je(je_name: str, pe_name: str) -> set[str]:
    """Return Salary Slip names paid by this JE via Salary Withholding Cycle linkage.

    Positive evidence only: Salary Withholding Cycle rows whose journal_entry
    equals this JE and whose parent Salary Withholding is submitted (docstatus=1),
    resolved to Salary Slips through salary_withholding_cycle.
    """
    if not je_name or not pe_name:
        return set()
    if not _has_column("Salary Slip", "salary_withholding_cycle"):
        frappe.throw(_("Salary Slip is missing 'salary_withholding_cycle' field; cannot classify payroll withholding scope safely."))

    cycles = _get_valid_withholding_cycles_for_je(je_name)
    if not cycles:
        return set()

    slips = frappe.get_all(
        "Salary Slip",
        filters={
            "payroll_entry": pe_name,
            "docstatus": 1,
            "salary_withholding_cycle": ["in", list(cycles)],
        },
        pluck="name",
    )
    return set(slips or [])


def _get_all_withheld_cycle_slips_for_pe(pe_name: str) -> set[str]:
    """Return Salary Slip names that belong to any valid withholding cycle for this PE.

    Uses structural linkage (Salary Slip.salary_withholding_cycle set) but only
    treats it as withheld when the cycle's parent Salary Withholding is submitted.
    Not mutable slip status.
    """
    if not pe_name:
        return set()
    if not _has_column("Salary Slip", "salary_withholding_cycle"):
        frappe.throw(_("Salary Slip is missing 'salary_withholding_cycle' field; cannot validate withholding evidence safely."))
    rows = frappe.get_all(
        "Salary Slip",
        filters={"payroll_entry": pe_name, "docstatus": 1},
        fields=["name", "salary_withholding_cycle"],
    )
    candidates = {}
    for r in (rows or []):
        cycle = r.get("salary_withholding_cycle") if isinstance(r, dict) else getattr(r, "salary_withholding_cycle", None)
        name = r.get("name") if isinstance(r, dict) else getattr(r, "name", None)
        if cycle and name:
            candidates.setdefault(name, cycle)

    if not candidates:
        return set()

    valid_cycles = _get_valid_withholding_cycles_for_cycles(list(set(candidates.values())))
    out = set()
    for slip_name, cycle in candidates.items():
        if cycle in valid_cycles:
            out.add(slip_name)
        # If cycle exists but parent not submitted/valid, do NOT classify as
        # structurally withheld for normal-scope exclusion.
    return out


def classify_bank_entry_payroll_scope(doc, payroll_entry_doc, salary_slips=None) -> dict:
    """Classify whether this Bank/Cash JE is normal or withheld payroll disbursement.

    Uses actual HRMS withholding linkage (Salary Withholding Cycle.journal_entry),
    NOT mutable Salary Slip.status.

    Returns:
        {
            "scope": "normal"|"withheld",
            "reason": str,
            "salary_slip_names": [<slip names in scope for this JE>],
        }
    """
    je_name = getattr(doc, "name", None)
    pe_name = getattr(payroll_entry_doc, "name", None)
    if not je_name or not pe_name:
        frappe.throw(_("Journal Entry and Payroll Entry are required for payroll scope classification."))
    if not _has_column("Salary Slip", "salary_withholding_cycle"):
        frappe.throw(_("Salary Slip is missing 'salary_withholding_cycle' field; cannot classify payroll withholding scope safely."))

    pe_slips = frappe.get_all(
        "Salary Slip",
        filters={"payroll_entry": pe_name, "docstatus": 1},
        fields=["name", "salary_withholding_cycle"],
    )
    pe_slip_names = {r.get("name") for r in (pe_slips or []) if r.get("name")}
    if not pe_slip_names:
        frappe.throw(_("No submitted Salary Slips found for Payroll Entry {0}.").format(pe_name))

    # Positive withheld evidence for THIS JE.
    withheld_for_this_je = _get_withholding_cycle_slips_for_je(je_name, pe_name)
    # Structural withheld slips (have withholding cycle) for the PE.
    all_withheld_structural = _get_all_withheld_cycle_slips_for_pe(pe_name)

    if withheld_for_this_je:
        # This JE is a withholding release JE for the linked slips.
        # Do not include slips linked to a different withholding JE.
        unknown = withheld_for_this_je - pe_slip_names
        if unknown:
            frappe.throw(
                _("Withholding cycle linkage for Journal Entry {0} references Salary Slips outside Payroll Entry {1}.").format(
                    je_name, pe_name
                )
            )
        return {
            "scope": "withheld",
            "reason": "salary_withholding_cycle_journal_entry_linkage",
            "salary_slip_names": sorted(withheld_for_this_je),
        }

    # Not a withholding release JE. Normal scope = PE slips that are not
    # structurally withheld (no salary_withholding_cycle). Slips that have a
    # withholding cycle belong to their own withholding release JE.
    normal_slips = sorted(pe_slip_names - all_withheld_structural)
    if not normal_slips:
        # All slips are structurally withheld, but this JE is not linked as a
        # withholding release JE. Fail closed.
        frappe.throw(
            _("Journal Entry {0} is not linked as a withholding release for Payroll Entry {1}, "
              "and no normal (non-withheld) Salary Slips are available for this Payroll Entry.").format(
                je_name, pe_name
            )
        )

    return {
        "scope": "normal",
        "reason": "non_withholding_release_je_for_payroll_entry",
        "salary_slip_names": normal_slips,
    }

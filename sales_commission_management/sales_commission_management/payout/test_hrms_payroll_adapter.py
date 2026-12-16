import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from sales_commission_management.sales_commission_management.payout import hrms_payroll_adapter


class _FakeExpr:
    """Hashable expression node that supports & like frappe QB criteria."""
    def __init__(self, op, *args):
        self.op = op
        self.args = args

    def __and__(self, other):
        return _FakeExpr("and", self, other)

    def __rand__(self, other):
        return _FakeExpr("and", other, self)

    def __repr__(self):
        return f"({self.op}, {', '.join(repr(a) for a in self.args)})"

    def __eq__(self, other):
        return repr(self) == repr(other)


class _FakeField:
    def __init__(self, doctype, name):
        self.doctype = doctype
        self.name = name

    def __eq__(self, other):
        return _FakeExpr("eq", self.doctype, self.name, other)

    def isin(self, values):
        return _FakeExpr("in", self.doctype, self.name, list(values))

    def __repr__(self):
        return f"{self.doctype}.{self.name}"


class _FakeDT:
    def __init__(self, doctype):
        self._doctype = doctype

    def __getattr__(self, item):
        return _FakeField(self._doctype, item)


class _FakeQuery:
    def __init__(self):
        self.where_calls = []
        self.joins = []
        self.ons = []

    def join(self, dt):
        self.joins.append(dt.name)
        return self

    def on(self, cond):
        self.ons.append(cond)
        return self

    def select(self, *a, **k):
        return self

    def where(self, cond):
        self.where_calls.append(cond)
        return self

    def run(self, pluck=False):
        self.pluck = pluck
        return ["SWC-1"]


class TestHRMSPayrollAdapter(unittest.TestCase):
    def test_withholding_cycle_query_joins_parent_and_does_not_filter_child_docstatus(self):
        # Regression: Salary Withholding Cycle is a child table (no docstatus).
        fake_query = _FakeQuery()

        def fake_dt(name):
            return _FakeDT(name)

        with patch.object(hrms_payroll_adapter.frappe.db, "exists", return_value=True), \
             patch.object(hrms_payroll_adapter, "_has_column", return_value=True), \
             patch.object(hrms_payroll_adapter.frappe.qb, "DocType", side_effect=fake_dt), \
             patch.object(hrms_payroll_adapter.frappe.qb, "from_", return_value=fake_query):
            res = hrms_payroll_adapter._get_valid_withholding_cycles_for_je("JE-1")

        self.assertEqual(res, ["SWC-1"])
        # Join must be to parent Salary Withholding, and ON must bind child.parent == parent.name.
        self.assertEqual(fake_query.joins, ["Salary Withholding"])
        self.assertEqual(len(fake_query.ons), 1)
        on_repr = repr(fake_query.ons[0])
        self.assertIn("Salary Withholding Cycle", on_repr)
        self.assertIn("parent", on_repr)
        self.assertIn("Salary Withholding.name", on_repr)
        self.assertEqual(len(fake_query.where_calls), 1)
        cond = fake_query.where_calls[0]
        # Exact WHERE structure: JE linkage + child-table identity + PARENT docstatus.
        cond_repr = repr(cond)
        self.assertIn("'Salary Withholding Cycle'", cond_repr)
        self.assertIn("'journal_entry'", cond_repr)
        self.assertIn("'JE-1'", cond_repr)
        self.assertIn("'parenttype'", cond_repr)
        self.assertIn("'parentfield'", cond_repr)
        self.assertIn("'cycles'", cond_repr)
        self.assertIn("'Salary Withholding'", cond_repr)
        self.assertIn("'docstatus'", cond_repr)
        self.assertIn("1", cond_repr)
        # Must NOT filter child docstatus.
        self.assertNotIn("('eq', 'Salary Withholding Cycle', 'docstatus', 1)", cond_repr)
        self.assertNotIn("(eq, 'Salary Withholding Cycle', 'docstatus', 1)", cond_repr)

    def test_missing_withholding_schema_fails_closed(self):
        with patch.object(hrms_payroll_adapter.frappe.db, "exists", return_value=False):
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter._get_valid_withholding_cycles_for_je("JE-1")

    def test_missing_withholding_cycle_journal_entry_field_fails_closed(self):
        def fake_exists(doctype, name=None):
            return doctype in ("Salary Withholding Cycle", "Salary Withholding")

        def fake_has_column(doctype, fieldname):
            # missing journal_entry on Salary Withholding Cycle
            return not (doctype == "Salary Withholding Cycle" and fieldname == "journal_entry")

        with patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column):
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter._get_valid_withholding_cycles_for_je("JE-1")

    def test_missing_salary_slip_withholding_cycle_field_fails_closed_in_helper(self):
        def fake_exists(doctype, name=None):
            return doctype in ("Salary Withholding Cycle", "Salary Withholding")

        def fake_has_column(doctype, fieldname):
            # doctypes/JE/parent fields exist, but Salary Slip.salary_withholding_cycle missing
            if doctype == "Salary Slip" and fieldname == "salary_withholding_cycle":
                return False
            return True

        with patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column):
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter._get_valid_withholding_cycles_for_je("JE-1")

    def test_classifier_fails_closed_when_salary_slip_withholding_cycle_field_missing(self):
        pe = SimpleNamespace(name="PE-1")
        je = SimpleNamespace(name="JE-1")

        def fake_has_column(doctype, fieldname):
            return not (doctype == "Salary Slip" and fieldname == "salary_withholding_cycle")

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe, "get_all") as get_all:
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter.classify_bank_entry_payroll_scope(je, pe, [])
            # Guard must happen before querying Salary Slips.
            salary_slip_calls = [c for c in get_all.call_args_list if c.args and c.args[0] == "Salary Slip"]
            self.assertEqual(salary_slip_calls, [])

    def test_scope_mixed_pe_normal_and_withheld_bank_entries_classified_by_je_linkage(self):
        pe = SimpleNamespace(name="PE-1")
        normal_je = SimpleNamespace(name="JE-NORMAL")
        withheld_je = SimpleNamespace(name="JE-WITHHELD")
        pe_slips = [
            {"name": "SS-1", "salary_withholding_cycle": None},
            {"name": "SS-2", "salary_withholding_cycle": "SWC-1"},
        ]

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip" and filters and filters.get("payroll_entry") == "PE-1":
                rows = pe_slips
                swc = filters.get("salary_withholding_cycle")
                if isinstance(swc, list) and len(swc) == 2 and swc[0] == "in":
                    rows = [r for r in rows if r.get("salary_withholding_cycle") in swc[1]]
                if pluck == "name":
                    return [r["name"] for r in rows]
                return rows
            return []

        def fake_cycles_for_je(je_name):
            return ["SWC-1"] if je_name == "JE-WITHHELD" else []

        def fake_valid_cycles(cycle_names):
            return set(cycle_names)

        def fake_has_column(doctype, fieldname):
            return (doctype, fieldname) == ("Salary Slip", "salary_withholding_cycle")

        with patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter, "_get_valid_withholding_cycles_for_je", side_effect=fake_cycles_for_je), \
             patch.object(hrms_payroll_adapter, "_get_valid_withholding_cycles_for_cycles", side_effect=fake_valid_cycles), \
             patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column):
            normal = hrms_payroll_adapter.classify_bank_entry_payroll_scope(normal_je, pe, [])
            withheld = hrms_payroll_adapter.classify_bank_entry_payroll_scope(withheld_je, pe, [])

        self.assertEqual(normal["scope"], "normal")
        self.assertEqual(normal["salary_slip_names"], ["SS-1"])
        self.assertEqual(withheld["scope"], "withheld")
        self.assertEqual(withheld["salary_slip_names"], ["SS-2"])

    def test_scope_historical_withheld_je_remains_withheld_even_if_slip_status_changed(self):
        pe = SimpleNamespace(name="PE-1")
        withheld_je = SimpleNamespace(name="JE-WITHHELD-OLD")
        pe_slips = [{"name": "SS-2", "salary_withholding_cycle": "SWC-1"}]

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip" and filters and filters.get("payroll_entry") == "PE-1":
                if pluck == "name":
                    return [r["name"] for r in pe_slips if (not filters.get("salary_withholding_cycle")) or r.get("salary_withholding_cycle") in (filters.get("salary_withholding_cycle")[1] if isinstance(filters.get("salary_withholding_cycle"), list) else [])]
                return pe_slips
            return []

        with patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter, "_get_valid_withholding_cycles_for_je", return_value=["SWC-1"]), \
             patch.object(hrms_payroll_adapter, "_get_valid_withholding_cycles_for_cycles", return_value={"SWC-1"}), \
             patch.object(hrms_payroll_adapter, "_has_column", return_value=True):
            res = hrms_payroll_adapter.classify_bank_entry_payroll_scope(withheld_je, pe, [])

        self.assertEqual(res["scope"], "withheld")
        self.assertEqual(res["salary_slip_names"], ["SS-2"])

    def test_scope_normal_je_excludes_only_valid_submitted_parent_withheld_cycles(self):
        # Cycle is on slip but parent withholding is not valid/submitted -> do NOT treat as structural withheld.
        pe = SimpleNamespace(name="PE-1")
        normal_je = SimpleNamespace(name="JE-NORMAL")
        pe_slips = [
            {"name": "SS-1", "salary_withholding_cycle": None},
            {"name": "SS-2", "salary_withholding_cycle": "SWC-DRAFT"},
        ]

        with patch.object(hrms_payroll_adapter.frappe, "get_all", return_value=pe_slips), \
             patch.object(hrms_payroll_adapter, "_get_valid_withholding_cycles_for_je", return_value=[]), \
             patch.object(hrms_payroll_adapter, "_get_valid_withholding_cycles_for_cycles", return_value=set()), \
             patch.object(hrms_payroll_adapter, "_has_column", return_value=True):
            res = hrms_payroll_adapter.classify_bank_entry_payroll_scope(normal_je, pe, [])

        self.assertEqual(res["scope"], "normal")
        self.assertEqual(sorted(res["salary_slip_names"]), ["SS-1", "SS-2"])

    def test_get_hrms_payable_by_employee_uses_inclusion_rules_and_loan_once(self):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "total_loan_repayment", "salary_structure", "salary_withholding_cycle"},
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
                "Salary Component": {"statistical_component"},
            }
            return fieldname in cols.get(doctype, set())

        slips = [{"name": "SS-1", "employee": "EMP-1", "currency": "YER", "status": "Submitted", "salary_structure": "SS", "total_loan_repayment": 50, "salary_withholding_cycle": None}]
        details = [
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "Basic", "amount": 1000, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
            {"parent": "SS-1", "parentfield": "deductions", "salary_component": "Tax", "amount": 200, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "Benefit", "amount": 999, "do_not_include_in_total": 1, "do_not_include_in_accounts": 1},
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "AcctOnly", "amount": 10, "do_not_include_in_total": 1, "do_not_include_in_accounts": 0},
            {"parent": "SS-1", "parentfield": "earnings", "salary_component": "STAT", "amount": 500, "do_not_include_in_total": 0, "do_not_include_in_accounts": 0},
        ]

        def fake_get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Salary Component" and fieldname == "statistical_component":
                return 1 if name == "STAT" else 0
            if doctype == "Company":
                return "YER"
            return None

        def fake_exists(doctype, name=None):
            if doctype == "Salary Component":
                return name in {"Basic", "Tax", "Benefit", "AcctOnly", "STAT"}
            return False

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip":
                return slips
            if doctype == "Salary Detail":
                return details
            return []

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe.db, "get_value", side_effect=fake_get_value), \
             patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"), \
             patch.object(hrms_payroll_adapter.frappe, "get_installed_apps", return_value=["lending", "hrms"]):
            res = hrms_payroll_adapter.get_hrms_payable_by_employee(pe, for_withheld_salaries=False, salary_slip_names=["SS-1"])

        self.assertEqual(res["currency"], "YER")
        self.assertIn("EMP-1", res["by_employee"])
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["expected_payable"], 760.0, places=6)
        self.assertAlmostEqual(res["total"], 760.0, places=6)

    def test_get_hrms_payable_fails_closed_when_lending_installed_but_loan_field_missing(self):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "salary_structure", "salary_withholding_cycle"},
                # total_loan_repayment intentionally missing
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
                "Salary Component": {"statistical_component"},
            }
            return fieldname in cols.get(doctype, set())

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"), \
             patch.object(hrms_payroll_adapter.frappe, "get_installed_apps", return_value=["lending", "hrms"]):
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter.get_hrms_payable_by_employee(pe, for_withheld_salaries=False, salary_slip_names=["SS-1"])

    def test_get_hrms_payable_requires_currency(self):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "salary_structure", "salary_withholding_cycle"},
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
                "Salary Component": {"statistical_component"},
            }
            return fieldname in cols.get(doctype, set())

        slips = [{"name": "SS-1", "employee": "EMP-1", "currency": None, "status": "Submitted", "salary_structure": "SS", "salary_withholding_cycle": None}]

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe, "get_all", return_value=slips), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"):
            with self.assertRaises(frappe.ValidationError):
                hrms_payroll_adapter.get_hrms_payable_by_employee(pe, for_withheld_salaries=False, salary_slip_names=["SS-1"])


class TestHRMSPayrollAdapterStep3(unittest.TestCase):
    """Step 3 pins: deduction-side inclusion rules, ambiguity, currency, loan gating."""

    def _run_payable(self, slips, details, statistical=(), installed=("hrms",), missing_cols=(), scope_names=None):
        pe = SimpleNamespace(name="PE-1", company="C1", start_date="2026-01-01", end_date="2026-01-31")

        def fake_has_column(doctype, fieldname):
            if (doctype, fieldname) in missing_cols:
                return False
            cols = {
                "Salary Slip": {"employee", "payroll_entry", "docstatus", "start_date", "end_date", "status", "currency", "total_loan_repayment", "salary_structure", "salary_withholding_cycle"},
                "Salary Detail": {"salary_component", "amount", "parentfield", "parent", "do_not_include_in_total", "do_not_include_in_accounts"},
                "Salary Component": {"statistical_component"},
            }
            return fieldname in cols.get(doctype, set())

        def fake_get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Salary Component" and fieldname == "statistical_component":
                return 1 if name in statistical else 0
            if doctype == "Company":
                return "YER"
            return None

        component_names = {d.get("salary_component") for d in details} | set(statistical)

        def fake_exists(doctype, name=None):
            if doctype == "Salary Component":
                return name in component_names
            return False

        def fake_get_all(doctype, filters=None, fields=None, pluck=None):
            if doctype == "Salary Slip":
                return slips
            if doctype == "Salary Detail":
                return details
            return []

        if scope_names is None:
            scope_names = [s["name"] for s in slips]

        with patch.object(hrms_payroll_adapter, "_has_column", side_effect=fake_has_column), \
             patch.object(hrms_payroll_adapter.frappe.db, "get_value", side_effect=fake_get_value), \
             patch.object(hrms_payroll_adapter.frappe.db, "exists", side_effect=fake_exists), \
             patch.object(hrms_payroll_adapter.frappe, "get_all", side_effect=fake_get_all), \
             patch.object(hrms_payroll_adapter.frappe, "get_cached_value", return_value="YER"), \
             patch.object(hrms_payroll_adapter.frappe, "get_installed_apps", return_value=list(installed)):
            return hrms_payroll_adapter.get_hrms_payable_by_employee(
                pe, for_withheld_salaries=False, salary_slip_names=list(scope_names)
            )

    def _slip(self, name="SS-1", employee="EMP-1", currency="YER", loan=0):
        return {
            "name": name,
            "employee": employee,
            "currency": currency,
            "status": "Submitted",
            "salary_structure": "SS",
            "total_loan_repayment": loan,
            "salary_withholding_cycle": None,
        }

    def _detail(self, parentfield, component, amount, total_flag=0, accounts_flag=0, parent="SS-1"):
        return {
            "parent": parent,
            "parentfield": parentfield,
            "salary_component": component,
            "amount": amount,
            "do_not_include_in_total": total_flag,
            "do_not_include_in_accounts": accounts_flag,
        }

    def test_deduction_inclusion_and_statistical_rules(self):
        slips = [self._slip()]
        details = [
            self._detail("earnings", "Basic", 1000),
            self._detail("deductions", "TaxStat", 200),
            self._detail("deductions", "BenefitDed", 300, total_flag=1, accounts_flag=1),
            self._detail("deductions", "AcctDed", 50, total_flag=1, accounts_flag=0),
        ]
        res = self._run_payable(slips, details, statistical=("TaxStat",))
        # 1000 - 50 (statistical and fully-excluded deductions do not count).
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["expected_payable"], 950.0, places=6)

    def test_multiple_slips_same_employee_fails_closed(self):
        slips = [self._slip("SS-1"), self._slip("SS-2")]
        details = [self._detail("earnings", "Basic", 1000, parent="SS-1")]
        with self.assertRaises(frappe.ValidationError):
            self._run_payable(slips, details)

    def test_slip_currency_mismatch_fails_closed(self):
        slips = [self._slip(currency="USD")]
        details = [self._detail("earnings", "Basic", 1000)]
        with self.assertRaises(frappe.ValidationError):
            self._run_payable(slips, details)

    def test_missing_inclusion_flag_fields_fails_closed(self):
        slips = [self._slip()]
        details = [self._detail("earnings", "Basic", 1000)]
        with self.assertRaises(frappe.ValidationError):
            self._run_payable(
                slips, details, missing_cols={("Salary Detail", "do_not_include_in_total")}
            )

    def test_loan_repayment_ignored_when_lending_not_installed(self):
        slips = [self._slip(loan=500)]
        details = [self._detail("earnings", "Basic", 1000)]
        res = self._run_payable(slips, details, installed=("hrms",))
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["expected_payable"], 1000.0, places=6)
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["total_loan_repayment"], 0.0, places=6)

    def test_scope_names_missing_slip_fails_closed(self):
        slips = [self._slip()]
        details = [self._detail("earnings", "Basic", 1000)]
        with self.assertRaises(frappe.ValidationError):
            self._run_payable(slips, details, scope_names=["SS-MISSING"])

    def test_negative_expected_payable_returned_at_adapter_level(self):
        slips = [self._slip()]
        details = [
            self._detail("earnings", "Basic", 100),
            self._detail("deductions", "Tax", 250),
        ]
        res = self._run_payable(slips, details)
        self.assertAlmostEqual(res["by_employee"]["EMP-1"]["expected_payable"], -150.0, places=6)

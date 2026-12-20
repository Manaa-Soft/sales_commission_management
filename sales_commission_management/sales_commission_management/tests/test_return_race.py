"""MariaDB race: two returns of one original credit, submitted at once.

A return reverses the original credit event instead of creating new credit,
and the cumulative reversed balance must never exceed the original. The
original event is locked (``_lock_source_event``) and its reversals are read
with a locking read, so concurrent returns are serialized. This test drives
two real return invoice submissions in parallel worker connections, with a
barrier at the lock boundary, then validates the whole resulting ledger.

ERPNext also writes the original invoice row while a return is submitted
(status and outstanding amount). That write would serialize the two
submissions on the invoice row before the credit lock is ever reached, which
would mask the race under test, so ``Database.set_value`` is suppressed for
the race invoices only. Everything else - document validation, GL posting,
the full submit pipeline, the credit ledger hooks - runs for real.

The test commits its fixtures, as a genuinely concurrent submission must, and
tearDown removes every committed record it created.
"""

import json
import threading
import time
from unittest.mock import patch

import frappe
from frappe.utils import flt

from sales_commission_management.sales_commission_management import (
    credit_ledger as cl,
    sales_credit,
)
from sales_commission_management.sales_commission_management.tests.test_credit_ledger import (
    _LedgerFixture,
)

_RETURN_RATIO = 0.6
_ORIGINAL_QTY = 5
_RETURN_QTY = -3
_LAYOUT_FIELDS = {"Section Break", "Column Break", "Tab Break", "HTML", "Button"}
_WORKER_TIMEOUT = 180


def _snapshot(row):
    value = row.get("calculation_snapshot")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value or {}


class TestReturnRace(_LedgerFixture):
    """Two 60% returns of one original row, submitted in parallel."""

    def setUp(self):
        # Captured before the fixture changes any of them.
        self._settings_before = self._capture_settings()
        self._masters_before = self._capture_masters()
        self._workers = []
        super().setUp()
        self._track_created_masters()
        self._configure_credit_ledger_only()
        self._race_invoices = ()

        self._original = self._new_invoice_doc()
        self._original.items[0].qty = _ORIGINAL_QTY
        self._original.submit()
        self._race_invoices += (self._original.name,)
        self._original_events = frappe.get_all(
            "Sales Credit Event",
            filters={"source_document": self._original.name, "event_type": "Credit"},
            fields=["name", "event_key", "credited_amount", "credited_quantity"],
        )
        if len(self._original_events) != 1:
            raise AssertionError(
                "The race fixture needs exactly one original credit event, got "
                f"{len(self._original_events)}."
            )
        self._return_a = self._build_return_invoice(self._original, qty=_RETURN_QTY)
        self._race_invoices += (self._return_a.name,)
        self._return_b = self._build_return_invoice(self._original, qty=_RETURN_QTY)
        self._race_invoices += (self._return_b.name,)
        self._isolate_legacy_engine()
        frappe.db.commit()  # nosemgrep - race workers need committed fixtures

    @staticmethod
    def _capture_settings():
        doc = frappe.get_single("Commission Settings")
        return {
            field.fieldname: doc.get(field.fieldname)
            for field in frappe.get_meta("Commission Settings").fields
            if field.fieldname and field.fieldtype not in _LAYOUT_FIELDS
        }

    @staticmethod
    def _capture_masters():
        today = frappe.utils.getdate(frappe.utils.nowdate())

        # Mirrors _LedgerFixture's own lookups exactly, so "existed before"
        # is judged on the same row the fixture would reuse.
        def first(doctype, **filters):
            names = frappe.get_all(
                doctype,
                filters=filters or None,
                limit=1,
                pluck="name",
                order_by="name asc",
            )
            return names[0] if names else None

        return {
            "Company": first("Company"),
            "Item": first("Item"),
            "UOM": first("UOM"),
            "Item Group": first("Item Group"),
            "Customer Group": first("Customer Group", is_group=0),
            "Sales Person Group": first("Sales Person", is_group=1),
            "Fiscal Year": first(
                "Fiscal Year",
                year_start_date=["<=", today],
                year_end_date=[">=", today],
            ),
            "Price List": set(frappe.get_all("Price List", pluck="name")),
        }

    def _track_created_masters(self):
        before = self._masters_before
        self._created_masters = []

        def track(doctype, name):
            if name and frappe.db.exists(doctype, name):
                self._created_masters.append((doctype, name))

        if not before["Company"]:
            track("Company", self.company)
        if not before["Item"]:
            track("Item", self.item)
        if not before["UOM"]:
            track("UOM", "Nos")
        if not before["Item Group"]:
            track("Item Group", "All Item Groups")
        if not before["Customer Group"]:
            track("Customer Group", "Credit Test CG")
        if not before["Sales Person Group"]:
            track("Sales Person", "Credit Test Group")
        if not before["Fiscal Year"]:
            track(
                "Fiscal Year",
                str(frappe.utils.getdate(frappe.utils.nowdate()).year),
            )
        for price_list in ("Standard Selling", "Standard Buying"):
            if price_list not in before["Price List"]:
                track("Price List", price_list)
        track("Customer", self.customer)
        track("Sales Person", self.sales_person)

    def _configure_credit_ledger_only(self):
        settings = frappe.get_single("Commission Settings")
        settings.enable_sales_credit_ledger = 1
        settings.sales_credit_cutover_date = frappe.utils.nowdate()
        settings.snapshot_required_from = "2020-01-01"
        settings.save(ignore_permissions=True)
        frappe.clear_document_cache("Commission Settings", "Commission Settings")

    def _isolate_legacy_engine(self):
        # The legacy commission engine stays on for the original invoice (it
        # freezes the attribution snapshot the credit is built from), then is
        # switched off so the two return submissions run only the credit
        # ledger hooks: its own writes would add unrelated contention.
        settings = frappe.get_single("Commission Settings")
        settings.enabled = 0
        settings.save(ignore_permissions=True)
        frappe.clear_document_cache("Commission Settings", "Commission Settings")

    def test_concurrent_returns_serialize_on_the_original_event_lock(self):
        if frappe.db.db_type != "mariadb":
            self.skipTest("The race needs MariaDB row locks.")

        original_row = self._original.items[0]
        for return_invoice in (self._return_a, self._return_b):
            ratio = abs(flt(return_invoice.items[0].base_net_amount)) / abs(
                flt(original_row.base_net_amount)
            )
            self.assertAlmostEqual(ratio, _RETURN_RATIO, places=4)
            self.assertEqual(return_invoice.docstatus, 0)
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", self._original.name, "docstatus"), 1
        )

        site = frappe.local.site
        primary_connection = frappe.local.db
        lock_barrier = threading.Barrier(2)
        start = threading.Event()
        init_lock = threading.Lock()
        gated_threads = threading.local()
        barrier_entries = []
        results, errors = {}, {}
        real_lock = cl._lock_source_event

        def gated_lock(original_name):
            if getattr(gated_threads, "synced", False):
                real_lock(original_name)
                return
            gated_threads.synced = True
            barrier_entries.append(lock_barrier.wait(timeout=60))
            real_lock(original_name)
            # Hold the row lock long enough that the other worker must be
            # waiting on it: the race is decided by the lock, not by speed.
            time.sleep(0.5)

        def worker(index, invoice_name):
            try:
                with init_lock:
                    frappe.init(site=site)
                    frappe.connect()
                    frappe.set_user("Administrator")  # nosemgrep - worker connection
                start.wait(timeout=60)
                doc = frappe.get_doc("Sales Invoice", invoice_name)
                doc.submit()
                frappe.db.commit()  # nosemgrep - race workers need committed fixtures
                results[index] = doc.name
            except Exception as exc:  # noqa: BLE001 - reported in the main thread
                import traceback

                errors[index] = (
                    f"{exc}\n{traceback.format_exc()}"
                )
                try:
                    frappe.db.rollback()
                except Exception:
                    pass
            finally:
                try:
                    frappe.local.db.close()
                except Exception:
                    pass

        from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
        from frappe.database.database import Database

        from sales_commission_management.sales_commission_management import (
            target_progress,
        )

        real_set_status = SalesInvoice.set_status
        original_name = self._original.name

        def guarded_set_status(doc_self, *args, **kwargs):
            # set_status(update=True) on the original reloads it FOR UPDATE,
            # which would serialize the workers on the invoice row.
            if doc_self.name == original_name:
                return
            return real_set_status(doc_self, *args, **kwargs)

        real_set_value = Database.set_value
        suppressed_targets = {("Sales Invoice", name) for name in self._race_invoices}
        # Submitting any invoice updates the company's month-to-date sales
        # aggregate; it is unrelated to the ledger and would serialize the
        # workers on the company row before the credit lock.
        suppressed_targets.add(("Company", self.company))
        suppressed_writes = []

        def guarded_set_value(db_self, doctype, name, *args, **kwargs):
            # The original invoice row is written by ERPNext's return submit
            # (status, outstanding). Skipping only those writes keeps the
            # credit event lock the single shared resource of this race.
            if (doctype, name) in suppressed_targets:
                suppressed_writes.append((doctype, name, args[:1]))
                return
            return real_set_value(db_self, doctype, name, *args, **kwargs)

        self._workers = [
            threading.Thread(
                target=worker, args=(0, self._return_a.name), name="return-race-a"
            ),
            threading.Thread(
                target=worker, args=(1, self._return_b.name), name="return-race-b"
            ),
        ]
        with patch.object(cl, "_lock_source_event", side_effect=gated_lock), \
                patch.object(SalesInvoice, "set_status", guarded_set_status), \
                patch.object(Database, "set_value", guarded_set_value), \
                patch.object(
                    target_progress, "create_invoice_target_progress_events", lambda *a, **k: None
                ):
            for worker_thread in self._workers:
                worker_thread.start()
            start.set()
            try:
                for worker_thread in self._workers:
                    worker_thread.join(timeout=_WORKER_TIMEOUT)
            finally:
                for worker_thread in self._workers:
                    worker_thread.join(timeout=120)

        for worker_thread in self._workers:
            self.assertFalse(
                worker_thread.is_alive(), f"{worker_thread.name} did not terminate"
            )
        frappe.local.db = primary_connection
        self.assertEqual(
            errors,
            {},
            f"Return submissions failed: {errors} suppressed={suppressed_writes}",
        )
        self.assertEqual(sorted(barrier_entries), [0, 1])

        frappe.db.commit()  # nosemgrep - race workers need committed fixtures
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", self._return_a.name, "docstatus"), 1
        )
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", self._return_b.name, "docstatus"), 1
        )
        self.assertEqual(
            results, {0: self._return_a.name, 1: self._return_b.name}
        )

        original = self._original_events[0]
        original_amount = abs(flt(original.credited_amount))
        reversals = frappe.get_all(
            "Sales Credit Event",
            filters={"reverses_event": original.event_key, "event_type": "Reversal"},
            fields=[
                "name",
                "event_key",
                "credited_amount",
                "cumulative_reversed_amount",
                "calculation_snapshot",
            ],
            order_by="creation asc",
        )
        self.assertEqual(len(reversals), 2)
        cumulative = sorted(
            abs(flt(row.cumulative_reversed_amount)) for row in reversals
        )
        self.assertAlmostEqual(cumulative[0], original_amount * _RETURN_RATIO, places=2)
        self.assertAlmostEqual(cumulative[1], original_amount, places=2)
        self.assertAlmostEqual(
            sum(abs(flt(row.credited_amount)) for row in reversals),
            original_amount,
            places=2,
        )
        already = sorted(flt(_snapshot(row).get("already_reversed")) for row in reversals)
        self.assertAlmostEqual(already[0], 0.0, places=2)
        self.assertAlmostEqual(already[1], original_amount * _RETURN_RATIO, places=2)
        self.assertEqual(
            sorted(_snapshot(row).get("reason") or "" for row in reversals),
            sorted(f"Return {name}" for name in (self._return_a.name, self._return_b.name)),
        )

        ledger = frappe.get_all(
            "Sales Credit Event",
            filters={"source_document": self._original.name},
            fields=["*"],
        )
        ledger += frappe.get_all(
            "Sales Credit Event",
            filters={
                "source_document": ["in", [self._return_a.name, self._return_b.name]]
            },
            fields=["*"],
        )
        sales_credit.validate_credit_ledger(ledger)

    def tearDown(self):
        try:
            self._cleanup_committed_records()
        finally:
            super().tearDown()

    def _cleanup_committed_records(self):
        try:
            self._join_workers()
            names = getattr(self, "_race_invoices", ())
            if names:
                # A return that posted credit reversals cannot be cancelled
                # (by design), so its ledger rows go first - the same
                # test-only SQL approach the payout race cleanup uses.
                self._delete_credit_events(names)
                for invoice_name in (
                    getattr(getattr(self, "_return_a", None), "name", None),
                    getattr(getattr(self, "_return_b", None), "name", None),
                    getattr(getattr(self, "_original", None), "name", None),
                ):
                    self._delete_invoice(invoice_name)
                self._delete_credit_events(names)
            self._delete_plan()
            self._delete_created_masters()
            self._restore_settings()
        finally:
            frappe.db.commit()  # nosemgrep - race workers need committed fixtures

    def _join_workers(self):
        for worker_thread in self._workers:
            if worker_thread.is_alive():
                worker_thread.join(timeout=120)

    @staticmethod
    def _delete_credit_events(invoice_names):
        placeholders = ", ".join(["%s"] * len(invoice_names))
        keys = frappe.db.sql(
            "select event_key from `tabSales Credit Event` "
            f"where source_document in ({placeholders})",
            tuple(invoice_names),
        )
        frappe.db.sql(
            "delete from `tabSales Credit Event` "
            f"where source_document in ({placeholders})",
            tuple(invoice_names),
        )
        keys = [row[0] for row in keys]
        if keys:
            key_placeholders = ", ".join(["%s"] * len(keys))
            frappe.db.sql(
                "delete from `tabSales Credit Event` "
                f"where reverses_event in ({key_placeholders})",
                tuple(keys),
            )
        frappe.db.commit()  # nosemgrep - race workers need committed fixtures

    @staticmethod
    def _delete_invoice(invoice_name):
        if not invoice_name or not frappe.db.exists("Sales Invoice", invoice_name):
            return
        from sales_commission_management.sales_commission_management.doctype.commission_entry import (
            commission_entry,
        )

        try:
            doc = frappe.get_doc("Sales Invoice", invoice_name)
            # Rows the legacy engine wrote for this test invoice block its
            # cancellation by link check and by its own cancel guard, which
            # scans unrelated entries on this site. Both are outside the
            # credit ledger, so they are removed first.
            frappe.db.delete("Commission Entry", {"sales_invoice": invoice_name})
            frappe.db.delete("Commission Entry", {"source_name": invoice_name})
            frappe.db.commit()  # nosemgrep - race workers need committed fixtures
            if doc.docstatus == 1:
                with patch.object(
                    commission_entry,
                    "reverse_commission_entries",
                    lambda *a, **k: None,
                ):
                    doc.cancel()
            frappe.db.commit()  # nosemgrep - race workers need committed fixtures
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                f"Return race cleanup cancel: Sales Invoice {invoice_name}",
            )
            frappe.db.rollback()
        try:
            frappe.db.delete("Commission Entry", {"sales_invoice": invoice_name})
            frappe.db.delete("Commission Entry", {"source_name": invoice_name})
            # Cancelled vouchers keep their Payment Ledger Entry rows, which
            # are not submittable and so always count as links.
            frappe.db.delete(
                "Payment Ledger Entry",
                {"voucher_type": "Sales Invoice", "voucher_no": invoice_name},
            )
            frappe.db.delete(
                "Payment Ledger Entry",
                {"against_voucher_type": "Sales Invoice", "against_voucher_no": invoice_name},
            )
            frappe.db.delete(
                "GL Entry", {"voucher_type": "Sales Invoice", "voucher_no": invoice_name}
            )
            frappe.db.commit()  # nosemgrep - race workers need committed fixtures
        except Exception:
            frappe.db.rollback()
        try:
            frappe.delete_doc("Sales Invoice", invoice_name, ignore_permissions=True)
            frappe.db.commit()  # nosemgrep - race workers need committed fixtures
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                f"Return race cleanup delete: Sales Invoice {invoice_name}",
            )
            frappe.db.rollback()

    def _delete_plan(self):
        plan = getattr(self, "plan", None)
        if not plan or not frappe.db.exists("Commission Plan", plan.name):
            return
        try:
            doc = frappe.get_doc("Commission Plan", plan.name)
            if doc.enabled:
                doc.enabled = 0
                doc.save(ignore_permissions=True)
                frappe.db.commit()  # nosemgrep - race workers need committed fixtures
            frappe.delete_doc("Commission Plan", plan.name, ignore_permissions=True)
            frappe.db.commit()  # nosemgrep - race workers need committed fixtures
        except Exception:
            frappe.db.rollback()

    def _delete_created_masters(self):
        for doctype, name in reversed(getattr(self, "_created_masters", [])):
            if not frappe.db.exists(doctype, name):
                continue
            try:
                frappe.delete_doc(doctype, name, ignore_permissions=True)
                frappe.db.commit()  # nosemgrep - race workers need committed fixtures
            except Exception:
                frappe.db.rollback()

    def _restore_settings(self):
        if not self._settings_before:
            return
        try:
            settings = frappe.get_single("Commission Settings")
            for fieldname, value in self._settings_before.items():
                settings.set(fieldname, value)
            settings.save(ignore_permissions=True)
        except Exception:
            frappe.db.rollback()
            for fieldname, value in self._settings_before.items():
                frappe.db.set_single_value("Commission Settings", fieldname, value)
        frappe.clear_document_cache("Commission Settings", "Commission Settings")
        frappe.db.commit()  # nosemgrep - race workers need committed fixtures

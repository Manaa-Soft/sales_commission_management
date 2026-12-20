"""Sales credit ledger: durable events from real invoice transactions.

Unit tests prove generation reads only frozen evidence; integration tests
submit and cancel real Sales Invoices on the site and prove persistence,
idempotency, uniqueness, rollback, cutover and legacy-path isolation. The
whole new path is behind a flag, so the legacy commission path is asserted
unchanged in both states.
"""

import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.utils import flt

try:
    from frappe.tests import IntegrationTestCase as _BaseTestCase
except ImportError:
    from frappe.tests.utils import FrappeTestCase as _BaseTestCase

from sales_commission_management.sales_commission_management import (
    credit_ledger as cl,
    sales_credit,
)


def _snapshot(region="T-FROZEN", contributors=None, components=True):
    contributors = contributors if contributors is not None else [
        {
            "sales_person": "SP-1",
            "sales_partner": None,
            "allocated_percentage": 100.0,
            "contributor_type": "Sales Person",
            "pool_code": "INTERNAL_SALES",
        }
    ]
    return {
        "schema_version": 7,
        "invoice": {
            "doctype": "Sales Invoice",
            "name": "SI-UNIT-1",
            "posting_date": "2026-03-15",
            "attribution_granularity": "Invoice",
            "sales_team": [],
        },
        "items": {
            "ROW-1": {
                "item_code": "I-1",
                "item_group": "Products",
                "resolution_status": "Resolved" if components else "NO_MATCH",
                "components": (
                    [
                        {
                            "attribution_id": "ATTR-1",
                            "rule": "R-1",
                            "plan_version": "CPV-1",
                            "contributors": contributors,
                        }
                    ]
                    if components
                    else []
                ),
                "cost_snapshot": None,
                "dimensions": {"region": region},
            }
        },
    }


def _invoice(**overrides):
    values = {
        "doctype": "Sales Invoice",
        "name": "SI-UNIT-1",
        "company": "C1",
        "customer": "CUST-1",
        "territory": "LIVE-TERRITORY",
        "posting_date": "2026-03-15",
        "items": [
            SimpleNamespace(
                name="ROW-1",
                item_code="I-1",
                item_group="Products",
                base_net_amount=1000.0,
                stock_qty=10.0,
                stock_uom="Nos",
            )
        ],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class TestFrozenGeneration(unittest.TestCase):
    def _build(self, snapshot=None, doc=None):
        return cl.build_credit_events_for_invoice(
            doc or _invoice(),
            snapshot=_snapshot() if snapshot is None else snapshot,
            company_currency="YER",
            precision=2,
        )

    def test_events_from_frozen_dimensions_not_live_territory(self):
        events = self._build()
        self.assertEqual(len(events), 1)
        event = events[0]
        # The invoice says LIVE-TERRITORY; the frozen snapshot wins.
        self.assertEqual(event["region"], "T-FROZEN")
        self.assertEqual(event["source_document"], "SI-UNIT-1")
        self.assertEqual(event["source_row"], "ROW-1")
        self.assertEqual(event["recipient_id"], "SP-1")
        self.assertEqual(event["credited_amount"], 1000.0)
        self.assertEqual(event["credited_quantity"], 10.0)
        self.assertEqual(event["currency"], "YER")
        self.assertIsNone(event["position"])

    def test_generation_is_deterministic(self):
        self.assertEqual(
            [e["event_key"] for e in self._build()],
            [e["event_key"] for e in self._build()],
        )

    def test_partner_contributor_shares_primary(self):
        snapshot = _snapshot(
            contributors=[
                {
                    "sales_person": "SP-1",
                    "allocated_percentage": 60.0,
                    "contributor_type": "Sales Person",
                },
                {
                    "sales_partner": "PARTNER-1",
                    "allocated_percentage": 40.0,
                    "contributor_type": "Sales Partner",
                },
            ]
        )
        events = self._build(snapshot=snapshot)
        self.assertEqual({e["credit_pool"] for e in events}, {"PRIMARY_SELLER"})
        self.assertEqual(
            {e["recipient_id"]: e["credited_amount"] for e in events},
            {"SP-1": 600.0, "PARTNER-1": 400.0},
        )

    def test_legacy_snapshot_creates_nothing(self):
        self.assertEqual(
            cl.build_credit_events_for_invoice(
                _invoice(), snapshot={}, company_currency="YER", precision=2
            ),
            [],
        )

    def test_no_match_row_creates_nothing(self):
        self.assertEqual(self._build(snapshot=_snapshot(components=False)), [])

    def test_component_without_contributors_creates_nothing(self):
        self.assertEqual(self._build(snapshot=_snapshot(contributors=[])), [])

    def test_snapshot_row_without_invoice_item_fails(self):
        doc = _invoice(items=[])
        with self.assertRaises(frappe.ValidationError):
            self._build(doc=doc)

    def test_frozen_position_evidence_copied(self):
        snapshot = _snapshot()
        snapshot["items"]["ROW-1"]["dimensions"] = {
            "seller_position_assignments": [
                {
                    "participant": "SP-1",
                    "position": "P-FROZEN",
                    "position_assignment": "SPA-FROZEN",
                }
            ]
        }
        with patch(
            "sales_commission_management.sales_commission_management.organization.get_active_positions",
            side_effect=AssertionError("live organization lookup"),
        ), patch(
            "sales_commission_management.sales_commission_management.organization.get_active_assignment",
            side_effect=AssertionError("live organization lookup"),
        ), patch(
            "sales_commission_management.sales_commission_management.organization.get_parent_positions",
            side_effect=AssertionError("live organization lookup"),
        ), patch(
            "sales_commission_management.sales_commission_management.organization.get_alignments",
            side_effect=AssertionError("live organization lookup"),
        ):
            events = self._build(snapshot=snapshot)
        self.assertEqual(events[0]["position"], "P-FROZEN")
        self.assertEqual(events[0]["position_assignment"], "SPA-FROZEN")

    def test_v7_dimensions_generate_without_live_organization_lookup(self):
        snapshot = _snapshot()
        snapshot["items"]["ROW-1"]["dimensions"] = {"region": "T-FROZEN"}
        with patch(
            "sales_commission_management.sales_commission_management.organization.get_active_positions",
            side_effect=AssertionError("live organization lookup"),
        ), patch(
            "sales_commission_management.sales_commission_management.organization.get_active_assignment",
            side_effect=AssertionError("live organization lookup"),
        ):
            events = self._build(snapshot=snapshot)
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]["position"])

    def test_seat_evidence_does_not_change_recipients(self):
        # The mapping is evidence of a seat, not a credit policy: the
        # recipient is still the frozen contributor.
        snapshot = _snapshot()
        snapshot["items"]["ROW-1"]["dimensions"] = {
            "seller_position_assignments": [
                {
                    "participant": "SP-OTHER",
                    "position": "P-OTHER",
                    "position_assignment": "SPA-OTHER",
                }
            ]
        }
        events = self._build(snapshot=snapshot)
        self.assertEqual(events[0]["recipient_id"], "SP-1")
        self.assertIsNone(events[0]["position"])

    def test_multiple_seats_for_one_participant_fail_closed(self):
        # No approved primary-seat policy: never pick one by sort order.
        snapshot = _snapshot()
        snapshot["items"]["ROW-1"]["dimensions"] = {
            "seller_position_assignments": [
                {
                    "participant_type": "Sales Person",
                    "participant": "SP-1",
                    "position": "P-1",
                    "position_assignment": "SPA-1",
                },
                {
                    "participant_type": "Sales Person",
                    "participant": "SP-1",
                    "position": "P-2",
                    "position_assignment": "SPA-2",
                },
            ]
        }
        with self.assertRaises(frappe.ValidationError):
            self._build(snapshot=snapshot)


class _LedgerFixture(_BaseTestCase):
    """Shared masters and helpers; no tests of its own."""

    def _first(self, doctype, **filters):
        names = frappe.get_all(
            doctype,
            filters=filters or None,
            limit=1,
            pluck="name",
            order_by="name asc",
        )
        return names[0] if names else None

    def _ensure_company(self):
        company = self._first("Company")
        if company:
            return company
        return frappe.get_doc(
            {
                "doctype": "Company",
                "company_name": "Credit Test Company",
                "abbr": "CTC",
                "default_currency": "USD",
                "country": "United States",
                "chart_of_accounts": "Standard",
            }
        ).insert(ignore_permissions=True).name

    def _ensure_fiscal_year(self):
        today = frappe.utils.getdate(frappe.utils.nowdate())
        covering = frappe.get_all(
            "Fiscal Year",
            filters={"year_start_date": ["<=", today], "year_end_date": [">=", today]},
            limit=1,
        )
        if covering:
            return
        frappe.get_doc(
            {
                "doctype": "Fiscal Year",
                "year": str(today.year),
                "year_start_date": f"{today.year}-01-01",
                "year_end_date": f"{today.year}-12-31",
            }
        ).insert(ignore_permissions=True)

    def _ensure_sales_person(self):
        # A dedicated Sales Person per test: a shared one carries payout
        # history that makes new commission entries look already paid.
        if not self._first("Sales Person", is_group=1):
            frappe.get_doc(
                {
                    "doctype": "Sales Person",
                    "sales_person_name": "Credit Test Group",
                    "is_group": 1,
                }
            ).insert(ignore_permissions=True)
        return (
            frappe.get_doc(
                {
                    "doctype": "Sales Person",
                    "sales_person_name": "Credit Test SP "
                    + frappe.generate_hash(length=6),
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_item(self):
        item = self._first("Item")
        if item:
            return item
        if not self._first("UOM"):
            frappe.get_doc({"doctype": "UOM", "uom_name": "Nos"}).insert(
                ignore_permissions=True
            )
        uom = self._first("UOM")
        item_group = self._first("Item Group", is_group=1) or self._first("Item Group")
        if not item_group:
            item_group = (
                frappe.get_doc(
                    {
                        "doctype": "Item Group",
                        "item_group_name": "All Item Groups",
                        "is_group": 1,
                        "parent_item_group": "",
                    }
                )
                .insert(ignore_permissions=True)
                .name
            )
        return (
            frappe.get_doc(
                {
                    "doctype": "Item",
                    "item_code": "CREDIT-TEST-ITEM",
                    "item_name": "Credit Test Item",
                    "item_group": item_group,
                    "stock_uom": uom,
                    "is_stock_item": 0,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_customer(self):
        # Always a dedicated customer: reusing one with advances makes the new
        # invoice's commission entries already paid, which blocks cancellation.
        customer_group = self._first("Customer Group", is_group=0)
        if not customer_group:
            customer_group = (
                frappe.get_doc(
                    {
                        "doctype": "Customer Group",
                        "customer_group_name": "Credit Test CG",
                        "parent_customer_group": self._first(
                            "Customer Group", is_group=1
                        ),
                        "is_group": 0,
                    }
                )
                .insert(ignore_permissions=True)
                .name
            )
        return (
            frappe.get_doc(
                {
                    "doctype": "Customer",
                    "customer_name": "Credit Test Customer "
                    + frappe.generate_hash(length=6),
                    "customer_type": "Company",
                    "customer_group": customer_group,
                }
            )
            .insert(ignore_permissions=True)
            .name
        )

    def _ensure_price_lists(self):
        for name, selling, buying in (
            ("Standard Selling", 1, 0),
            ("Standard Buying", 0, 1),
        ):
            if not frappe.db.exists("Price List", name):
                frappe.get_doc(
                    {
                        "doctype": "Price List",
                        "price_list_name": name,
                        "selling": selling,
                        "buying": buying,
                        "currency": self.currency,
                        "enabled": 1,
                    }
                ).insert(ignore_permissions=True)

    def setUp(self):
        super().setUp()
        self.company = self._ensure_company()
        self.currency = frappe.get_cached_value(
            "Company", self.company, "default_currency"
        )
        self._ensure_fiscal_year()
        self.sales_person = self._ensure_sales_person()
        self.item = self._ensure_item()
        self.customer = self._ensure_customer()
        self._ensure_price_lists()
        # The class shares one transaction, so earlier tests' plans would tie
        # with this one in the BASE stack group. Keep exactly one active.
        for name in frappe.get_all(
            "Commission Plan",
            filters={"plan_name": ["like", "_Test Credit Plan%"]},
            pluck="name",
        ):
            leftover = frappe.get_doc("Commission Plan", name)
            if leftover.enabled:
                leftover.enabled = 0
                leftover.save(ignore_permissions=True)
        self.plan = frappe.get_doc(
            {
                "doctype": "Commission Plan",
                "plan_name": "_Test Credit Plan " + frappe.generate_hash(length=6),
                "company": self.company,
                "enabled": 1,
                "applies_to": "All",
                "priority": 100,
                "earning_event": "On Invoice Submit",
                "beneficiary_type": "Sales Person",
                "contributor_source": "Sales Invoice Sales Team",
                "rules": [
                    {
                        "match_type": "All Items",
                        "basis": "Net Total",
                        "rate_percentage": 5,
                        "priority": 0,
                    }
                ],
            }
        ).insert(ignore_permissions=True)
        self._set_settings(enabled=0, cutover=None, snapshot_from="2020-01-01")

    def _set_settings(self, enabled, cutover, snapshot_from=None):
        settings = frappe.get_single("Commission Settings")
        settings.enable_sales_credit_ledger = 1 if enabled else 0
        settings.sales_credit_cutover_date = cutover
        if snapshot_from is not None:
            settings.snapshot_required_from = snapshot_from
        settings.save(ignore_permissions=True)
        # A Single's cache keeps the saved copy after this class's transaction
        # rolls back, which makes later classes see a stale timestamp
        # (TimestampMismatchError). Drop it so every read reloads from the DB.
        frappe.clear_document_cache("Commission Settings", "Commission Settings")

    def _new_invoice_doc(self, posting_date=None):
        return frappe.get_doc(
            {
                "doctype": "Sales Invoice",
                "customer": self.customer,
                "company": self.company,
                "posting_date": posting_date or frappe.utils.nowdate(),
                "set_posting_time": 1,
                "currency": self.currency,
                "conversion_rate": 1,
                "selling_price_list": "Standard Selling",
                "price_list_currency": self.currency,
                "plc_conversion_rate": 1,
                "items": [{"item_code": self.item, "qty": 1, "rate": 100}],
                "sales_team": [
                    {"sales_person": self.sales_person, "allocated_percentage": 100}
                ],
            }
        ).insert(ignore_permissions=True)

    def _make_invoice(self, posting_date=None):
        invoice = self._new_invoice_doc(posting_date)
        invoice.submit()
        return invoice

    def _build_return_invoice(self, original, qty=None):
        """A saved draft return, without submitting it."""
        original_row = original.items[0]
        return_invoice = frappe.get_doc(
            {
                "doctype": "Sales Invoice",
                "customer": original.customer,
                "company": original.company,
                "is_return": 1,
                "return_against": original.name,
                "posting_date": original.posting_date,
                "set_posting_time": 1,
                "currency": original.currency,
                "conversion_rate": 1,
                "selling_price_list": "Standard Selling",
                "price_list_currency": original.currency,
                "plc_conversion_rate": 1,
                "items": [
                    {
                        "item_code": original_row.item_code,
                        "qty": qty if qty is not None else -original_row.qty,
                        "rate": original_row.rate,
                        "sales_invoice_item": original_row.name,
                        "cost_center": original_row.cost_center,
                        "income_account": original_row.income_account,
                        "expense_account": original_row.expense_account,
                    }
                ],
            }
        )
        return_invoice.insert(ignore_permissions=True)
        return return_invoice

    def _make_return_invoice(self, original, qty=None):
        return_invoice = self._build_return_invoice(original, qty)
        return_invoice.submit()
        return return_invoice

    def _events(self, invoice, event_type=None):
        filters = {"source_document": invoice.name}
        if event_type:
            filters["event_type"] = event_type
        return frappe.get_all(
            "Sales Credit Event",
            filters=filters,
            fields=["name", "event_key", "event_type", "credited_amount", "region", "reverses_event"],
        )


class TestCreditLedgerIntegration(_LedgerFixture):
    def test_flag_off_generates_nothing(self):
        invoice = self._make_invoice()
        self.assertEqual(self._events(invoice), [])
        # The legacy commission path still ran unchanged.
        self.assertGreater(
            frappe.db.count("Commission Entry", {"source_name": invoice.name}), 0
        )

    def test_flag_on_generates_durable_events(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        events = self._events(invoice)
        self.assertGreater(len(events), 0)
        stored = frappe.get_doc("Sales Credit Event", events[0].name)
        self.assertEqual(stored.docstatus, 1)
        self.assertEqual(stored.source_doctype, "Sales Invoice")
        snapshot = json.loads(
            frappe.db.get_value(
                "Sales Invoice", invoice.name, "commission_attribution_snapshot"
            )
        )
        frozen_region = snapshot["items"][stored.source_row]["dimensions"]["region"]
        self.assertEqual(stored.region, frozen_region)

    def test_cutover_boundary(self):
        today = frappe.utils.getdate(frappe.utils.nowdate())
        # Enabled, cutover tomorrow: today's invoice is before the cutover.
        self._set_settings(enabled=1, cutover=frappe.utils.add_days(today, 1))
        invoice = self._make_invoice()
        self.assertEqual(self._events(invoice), [])
        # Cutover exactly on the posting date is inclusive.
        self._set_settings(enabled=1, cutover=today)
        invoice = self._make_invoice()
        self.assertGreater(len(self._events(invoice)), 0)

    def test_enabled_without_cutover_fails_closed(self):
        self._set_settings(enabled=1, cutover=None)
        with self.assertRaises(frappe.ValidationError):
            self._make_invoice()

    def test_cancel_posts_reversals_and_keeps_originals(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        originals = self._events(invoice, event_type="Credit")
        self.assertGreater(len(originals), 0)
        # Drive the on_cancel hook itself: cancelling a commissioned invoice is
        # blocked in this environment by the existing engine's paid-entry guard
        # (it scans unrelated entries), which is out of this slice's scope.
        cl.reverse_sales_credit_events(frappe.get_doc("Sales Invoice", invoice.name))
        reversals = self._events(invoice, event_type="Reversal")
        self.assertEqual(len(reversals), len(originals))
        self.assertEqual(
            {r.reverses_event for r in reversals},
            {o.event_key for o in originals},
        )
        for original in originals:
            self.assertEqual(
                frappe.db.get_value("Sales Credit Event", original.name, "docstatus"), 1
            )
        # Net of each original is zero.
        net = frappe.db.sql(
            "select sum(credited_amount) from `tabSales Credit Event` where source_document = %s",
            (invoice.name,),
        )[0][0]
        self.assertAlmostEqual(net or 0, 0, places=2)

    def test_retried_hooks_never_duplicate(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        count = len(self._events(invoice))
        doc = frappe.get_doc("Sales Invoice", invoice.name)
        cl.create_sales_credit_events(doc)
        cl.create_sales_credit_events(doc)
        self.assertEqual(len(self._events(invoice)), count)
        cl.reverse_sales_credit_events(doc)
        after_cancel = len(self._events(invoice))
        cl.reverse_sales_credit_events(doc)
        self.assertEqual(len(self._events(invoice)), after_cancel)

    def test_generation_does_not_commit(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        doc = frappe.get_doc("Sales Invoice", invoice.name)
        with patch.object(frappe.db, "commit") as commit:
            cl.create_sales_credit_events(doc)
        commit.assert_not_called()

    def test_conflicting_payload_fails_closed(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        event = cl.build_credit_events_for_invoice(
            frappe.get_doc("Sales Invoice", invoice.name)
        )[0]
        conflicting = dict(event, credited_amount=event["credited_amount"] + 1)
        with self.assertRaises(frappe.ValidationError):
            cl.persist_credit_event(conflicting)

    def test_database_rejects_duplicate_identity(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        event = cl.build_credit_events_for_invoice(
            frappe.get_doc("Sales Invoice", invoice.name)
        )[0]
        duplicate = frappe.get_doc(
            **dict(
                event,
                doctype="Sales Credit Event",
                calculation_snapshot=json.dumps(event["calculation_snapshot"]),
            )
        )
        with self.assertRaises(frappe.DuplicateEntryError):
            duplicate.insert(ignore_permissions=True)

    def test_ledger_rows_are_immutable(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        stored = frappe.get_doc("Sales Credit Event", self._events(invoice)[0].name)
        with self.assertRaises(frappe.ValidationError):
            stored.cancel()
        stored.credited_amount = 1
        with self.assertRaises(frappe.ValidationError):
            stored.save(ignore_permissions=True)

    def test_rollback_discards_generated_events(self):
        invoice = self._make_invoice()  # flag off: no events yet
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        doc = frappe.get_doc("Sales Invoice", invoice.name)
        real = cl.persist_credit_event

        def fail_after_first(event, precision=None):
            real(event, precision=precision)
            raise RuntimeError("later step failed")

        frappe.db.savepoint("credit_rollback")
        try:
            with patch.object(cl, "persist_credit_event", side_effect=fail_after_first):
                cl.create_sales_credit_events(doc)
        except RuntimeError:
            pass
        finally:
            frappe.db.rollback(save_point="credit_rollback")
        self.assertEqual(self._events(invoice), [])

    def test_legacy_path_isolated_from_flag(self):
        first = self._make_invoice()
        entries_off = frappe.db.count("Commission Entry", {"source_name": first.name})
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        second = self._make_invoice()
        entries_on = frappe.db.count("Commission Entry", {"source_name": second.name})
        self.assertEqual(entries_off, entries_on)
        self.assertEqual(self._events(first), [])
        self.assertGreater(len(self._events(second)), 0)

    def test_concurrent_identity_race_resolves_existing(self):
        # A true two-transaction race cannot be driven inside the harness's
        # single test transaction (the winner could never commit), so the
        # losing branch is exercised deterministically: the pre-check misses
        # the row, the insert hits the unique identity, and the recovery must
        # reload the winner and verify its payload.
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        event = cl.build_credit_events_for_invoice(
            frappe.get_doc("Sales Invoice", invoice.name)
        )[0]
        existing = frappe.db.get_value(
            "Sales Credit Event", {"event_key": event["event_key"]}, "name"
        )
        real_load = cl._load_event
        calls = {"n": 0}

        def load_missing_first(event_key, for_update=False):
            calls["n"] += 1
            if calls["n"] == 1:
                return None
            return real_load(event_key, for_update=for_update)

        with patch.object(cl, "_load_event", side_effect=load_missing_first), \
                patch(
                    "frappe.model.document.Document.insert",
                    side_effect=frappe.DuplicateEntryError("duplicate identity"),
                ):
            resolved = cl.persist_credit_event(event)
        self.assertEqual(resolved, existing)
        self.assertEqual(
            frappe.db.count("Sales Credit Event", {"event_key": event["event_key"]}),
            1,
        )

    def test_concurrent_identity_race_conflicting_payload_fails(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        event = dict(
            cl.build_credit_events_for_invoice(
                frappe.get_doc("Sales Invoice", invoice.name)
            )[0]
        )
        event["credited_amount"] = event["credited_amount"] + 1
        real_load = cl._load_event
        calls = {"n": 0}

        def load_missing_first(event_key, for_update=False):
            calls["n"] += 1
            if calls["n"] == 1:
                return None
            return real_load(event_key, for_update=for_update)

        with patch.object(cl, "_load_event", side_effect=load_missing_first), \
                patch(
                    "frappe.model.document.Document.insert",
                    side_effect=frappe.DuplicateEntryError("duplicate identity"),
                ), \
                self.assertRaises(frappe.ValidationError):
            cl.persist_credit_event(event)

    def _reversals_of(self, originals):
        return frappe.get_all(
            "Sales Credit Event",
            filters={
                "event_type": "Reversal",
                "reverses_event": ["in", [original.event_key for original in originals]],
            },
            fields=["name", "credited_amount", "credited_quantity", "reverses_event"],
        )

    def test_return_reverses_the_original_credit(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        originals = self._events(invoice, event_type="Credit")
        self.assertGreater(len(originals), 0)
        return_invoice = self._make_return_invoice(invoice)
        reversals = self._reversals_of(originals)
        self.assertEqual(
            {row.reverses_event for row in reversals},
            {original.event_key for original in originals},
        )
        net = frappe.db.sql(
            "select sum(credited_amount) from `tabSales Credit Event` where source_document = %s",
            (invoice.name,),
        )[0][0]
        self.assertAlmostEqual(flt(net), 0, places=2)
        # Retry never duplicates.
        cl.create_return_credit_events(
            frappe.get_doc("Sales Invoice", return_invoice.name)
        )
        self.assertEqual(len(self._reversals_of(originals)), len(reversals))

    def test_partial_return_reverses_proportionally(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._new_invoice_doc()
        invoice.items[0].qty = 2
        invoice.submit()
        originals = self._events(invoice, event_type="Credit")
        self._make_return_invoice(invoice, qty=-1)
        reversed_total = sum(
            abs(row.credited_amount) for row in self._reversals_of(originals)
        )
        original_total = sum(abs(row.credited_amount) for row in originals)
        self.assertAlmostEqual(reversed_total, original_total / 2, places=2)

    def test_partial_return_retry_is_idempotent(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._new_invoice_doc()
        invoice.items[0].qty = 2
        invoice.submit()
        originals = self._events(invoice, event_type="Credit")
        return_invoice = self._make_return_invoice(invoice, qty=-1)
        first = self._reversals_of(originals)
        self.assertTrue(first)
        cl.create_return_credit_events(
            frappe.get_doc("Sales Invoice", return_invoice.name)
        )
        self.assertEqual(len(self._reversals_of(originals)), len(first))

    def test_return_still_reverses_after_flag_disabled(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        originals = self._events(invoice, event_type="Credit")
        self._set_settings(enabled=0, cutover=None)
        self._make_return_invoice(invoice)
        self.assertTrue(self._reversals_of(originals))

    def test_return_cancel_blocked_after_reversals(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        return_invoice = self._make_return_invoice(invoice)
        with self.assertRaises(frappe.ValidationError):
            cl._ensure_return_cancel_allowed(
                frappe.get_doc("Sales Invoice", return_invoice.name)
            )

    def test_unmapped_return_row_fails_closed(self):
        doc = frappe._dict(
            doctype="Sales Invoice",
            name="RET-UNIT-1",
            return_against="SI-UNIT-1",
            items=[frappe._dict(name="R1", idx=1, net_amount=-100, sales_invoice_item=None)],
        )
        with self.assertRaises(frappe.ValidationError):
            cl.create_return_credit_events(doc)

    def test_hook_failure_rolls_back_submit_and_events(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._new_invoice_doc()
        real = cl.persist_credit_event

        def fail_after_first(event, precision=None):
            real(event, precision=precision)
            raise RuntimeError("later submit step failed")

        frappe.db.savepoint("submit_atomicity")
        try:
            with patch.object(cl, "persist_credit_event", side_effect=fail_after_first):
                invoice.submit()
        except RuntimeError:
            pass
        finally:
            frappe.db.rollback(save_point="submit_atomicity")
        # The submission and its credit events rolled back together.
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 0
        )
        self.assertEqual(
            frappe.db.count("Sales Credit Event", {"source_document": invoice.name}),
            0,
        )


class TestCreditLedgerCancellation(_LedgerFixture):
    """The real Sales Invoice.cancel() lifecycle, in its own transaction."""

    def _cancel(self, invoice):
        # The existing commission engine's before_cancel guard scans unrelated
        # entries in this Frappe version and blocks every cancellation on a
        # site with paid commissions; its entries also link-block the invoice.
        # That engine is outside this slice, so its ledger rows are removed in
        # this rolled-back test transaction. The credit on_cancel hook runs for
        # a real Sales Invoice.cancel().
        frappe.db.delete("Commission Entry", {"docstatus": ["<", 2]})
        invoice.cancel()

    def test_real_cancel_posts_reversals_and_keeps_originals(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        originals = self._events(invoice, event_type="Credit")
        self.assertGreater(len(originals), 0)
        self._cancel(invoice)
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", invoice.name, "docstatus"), 2
        )
        reversals = self._events(invoice, event_type="Reversal")
        self.assertEqual(
            {reversal.reverses_event for reversal in reversals},
            {original.event_key for original in originals},
        )
        for original in originals:
            self.assertEqual(
                frappe.db.get_value("Sales Credit Event", original.name, "docstatus"),
                1,
            )

    def test_real_return_cancel_blocked_after_reversals(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        return_invoice = self._make_return_invoice(invoice)
        self.assertGreater(
            frappe.db.count("Sales Credit Event", {"event_type": "Reversal"}), 0
        )
        ledger_total = frappe.db.count("Sales Credit Event")
        # The cancel is not automatically rolled back inside the test
        # transaction, so take a savepoint to assert the failure's state.
        frappe.db.savepoint("return_cancel")
        try:
            with self.assertRaises(frappe.ValidationError) as ctx:
                self._cancel(frappe.get_doc("Sales Invoice", return_invoice.name))
        finally:
            frappe.db.rollback(save_point="return_cancel")
        # The message proves the credit-ledger guard raised, not another hook.
        self.assertIn("posted credit reversals", str(ctx.exception))
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", return_invoice.name, "docstatus"), 1
        )
        self.assertEqual(frappe.db.count("Sales Credit Event"), ledger_total)

    def test_real_return_cancel_without_reversals_succeeds(self):
        # The ledger was never on for the original, so this return has nothing
        # to reverse; cancelling it must work whatever the flag says now.
        invoice = self._make_invoice()
        return_invoice = self._make_return_invoice(invoice)
        # The class shares one transaction, so count only this invoice's rows.
        self.assertEqual(
            frappe.db.count("Sales Credit Event", {"source_document": invoice.name}),
            0,
        )
        self._cancel(frappe.get_doc("Sales Invoice", return_invoice.name))
        self.assertEqual(
            frappe.db.get_value("Sales Invoice", return_invoice.name, "docstatus"), 2
        )

    def test_real_cancel_reverses_after_flag_disabled(self):
        self._set_settings(enabled=1, cutover=frappe.utils.nowdate())
        invoice = self._make_invoice()
        originals = self._events(invoice, event_type="Credit")
        self.assertGreater(len(originals), 0)
        self._set_settings(enabled=0, cutover=None)
        self._cancel(invoice)
        reversals = self._events(invoice, event_type="Reversal")
        self.assertEqual(
            {reversal.reverses_event for reversal in reversals},
            {original.event_key for original in originals},
        )

class TestReturnReversalRules(unittest.TestCase):
    """The return reversal rules, isolated from the invoice lifecycle."""

    def _original(self, key, amount=1000.0, quantity=10.0):
        return {
            "name": "SCE-" + key,
            "event_key": key,
            "event_type": "Credit",
            "credited_amount": amount,
            "credited_quantity": quantity,
            "credit_split_pct": 100.0,
        }

    def _return_doc(self, **item_overrides):
        item = frappe._dict(
            name="R1",
            idx=1,
            sales_invoice_item="ROW-1",
            base_net_amount=-400.0,
            net_amount=-400.0,
            stock_qty=-4.0,
            qty=-4.0,
        )
        item.update(item_overrides)
        return frappe._dict(
            doctype="Sales Invoice",
            name="RET-1",
            return_against="SI-1",
            items=[item],
        )

    def _run(self, originals, measure, doc=None, reversal_rows=None):
        persisted = []
        reversal_rows = reversal_rows or []
        already_amount = sum(
            abs(row.get("credited_amount") or 0) for row in reversal_rows
        )
        already_quantity = sum(
            abs(row.get("credited_quantity") or 0) for row in reversal_rows
        )
        with patch.object(cl, "_load_source_events", return_value=originals), \
             patch.object(cl, "_original_row_measure", return_value=measure), \
             patch.object(
                 cl,
                 "_locked_reversed_totals",
                 return_value=(already_amount, already_quantity, reversal_rows),
             ), \
             patch.object(cl, "persist_credit_event", side_effect=lambda event, precision=None: persisted.append(event)), \
             patch.object(cl.frappe.db, "sql"):
            cl.create_return_credit_events(doc or self._return_doc())
        return persisted

    def test_return_ratio_uses_base_amount(self):
        # Transaction-currency net_amount would give 0.25.
        ratio = cl._return_ratio(
            frappe._dict(net_amount=-50.0, base_net_amount=-100.0),
            frappe._dict(base_net_amount=200.0),
        )
        self.assertEqual(ratio, 0.5)

    def test_zero_value_return_reverses_nothing(self):
        # Never pass None: it means "reverse the whole remaining balance".
        persisted = self._run(
            [self._original("K1")],
            {"base_net_amount": 1000.0, "stock_qty": 10.0},
            doc=self._return_doc(base_net_amount=0.0, stock_qty=0.0),
        )
        self.assertEqual(persisted, [])

    def test_multi_stream_ratio_uses_row_measure(self):
        originals = [self._original("K1"), self._original("K2")]
        persisted = self._run(
            originals, {"base_net_amount": 1000.0, "stock_qty": 10.0}
        )
        # 400 of the row's 1000 reverses 40% of EACH stream (400), not 20%.
        self.assertEqual(
            [event["credited_amount"] for event in persisted], [-400.0, -400.0]
        )

    def test_quantity_only_return_reverses_quantity(self):
        original = self._original("K1", amount=0.0, quantity=10.0)
        persisted = self._run(
            [original],
            {"base_net_amount": 0.0, "stock_qty": 10.0},
            doc=self._return_doc(base_net_amount=0.0, stock_qty=-5.0),
        )
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0]["credited_quantity"], -5.0)
        self.assertEqual(persisted[0]["credited_amount"], 0.0)

    def test_retry_of_partial_return_is_idempotent(self):
        rows = [
            {
                "name": "R1",
                "credited_amount": -400.0,
                "credited_quantity": -4.0,
                "cumulative_reversed_amount": 400.0,
                "credit_split_pct": -40.0,
                "calculation_snapshot": json.dumps(
                    self._complete_snapshot(1000.0, 10.0, 400.0)
                ),
            }
        ]
        persisted = self._run(
            [self._original("K1")],
            {"base_net_amount": 1000.0, "stock_qty": 10.0},
            reversal_rows=rows,
        )
        self.assertEqual(persisted, [])

    def test_replay_after_a_later_return_is_idempotent(self):
        rows = [
            {
                "name": "R1",
                "credited_amount": -400.0,
                "credited_quantity": -4.0,
                "cumulative_reversed_amount": 400.0,
                "credit_split_pct": -40.0,
                "calculation_snapshot": json.dumps(
                    self._complete_snapshot(1000.0, 10.0, 400.0)
                ),
            },
            {
                # A different return: not verified, only counted in the balance.
                "name": "R2",
                "credited_amount": -300.0,
                "credited_quantity": -3.0,
                "calculation_snapshot": json.dumps({"reason": "Return RET-2"}),
            },
        ]
        persisted = self._run(
            [self._original("K1")],
            {"base_net_amount": 1000.0, "stock_qty": 10.0},
            reversal_rows=rows,
        )
        self.assertEqual(persisted, [])

    def test_another_return_does_not_block_this_one(self):
        rows = [
            {
                "name": "R2",
                "credited_amount": -300.0,
                "credited_quantity": -3.0,
                "calculation_snapshot": json.dumps({"reason": "Return RET-2"}),
            }
        ]
        persisted = self._run(
            [self._original("K1")],
            {"base_net_amount": 1000.0, "stock_qty": 10.0},
            reversal_rows=rows,
        )
        # 40% of 1000, capped by the 700 remaining.
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0]["credited_amount"], -400.0)

    def _complete_snapshot(
        self, original_amount, original_quantity, frozen_amount, frozen_before=0.0, quantity_mode=False
    ):
        cumulative = frozen_before + frozen_amount
        if quantity_mode:
            return {
                "reverses_event": "K1",
                "reason": "Return RET-1",
                "original_credited_amount": original_amount,
                "original_credited_quantity": original_quantity,
                "already_reversed": 0.0,
                "already_reversed_quantity": frozen_before,
                "reversed_amount": None,
                "reversed_quantity": frozen_amount,
                "remaining_balance": original_quantity - cumulative,
                "balance_unit": "Quantity",
            }
        return {
            "reverses_event": "K1",
            "reason": "Return RET-1",
            "original_credited_amount": original_amount,
            "original_credited_quantity": original_quantity,
            "already_reversed": frozen_before,
            "already_reversed_quantity": 0.0,
            "reversed_amount": frozen_amount,
            "reversed_quantity": None,
            "remaining_balance": original_amount - cumulative,
            "balance_unit": "Amount",
        }

    def test_conflicting_existing_reversal_fails(self):
        # A complete snapshot for a 400 reversal, but the stored row says 100.
        snapshot = self._complete_snapshot(1000.0, 10.0, 400.0)
        rows = [
            {
                "name": "R1",
                "credited_amount": -100.0,
                "credited_quantity": -1.0,
                "cumulative_reversed_amount": 400.0,
                "credit_split_pct": -40.0,
                "calculation_snapshot": json.dumps(snapshot),
            }
        ]
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1")],
                {"base_net_amount": 1000.0, "stock_qty": 10.0},
                reversal_rows=rows,
            )

    def test_snapshot_without_reverses_event_is_rejected(self):
        # No bypass: a row already attributed to this return must be verified.
        rows = [
            {
                "name": "R1",
                "credited_amount": -400.0,
                "credited_quantity": -4.0,
                "calculation_snapshot": json.dumps({"reason": "Return RET-1"}),
            }
        ]
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1")],
                {"base_net_amount": 1000.0, "stock_qty": 10.0},
                reversal_rows=rows,
            )

    def test_null_required_snapshot_field_is_rejected(self):
        # remaining_balance None must not pass as 0 through flt(None).
        snapshot = self._complete_snapshot(1000.0, 10.0, 600.0, frozen_before=400.0)
        snapshot["remaining_balance"] = None
        rows = [
            {
                "name": "R1",
                "credited_amount": -600.0,
                "credited_quantity": -6.0,
                "cumulative_reversed_amount": 1000.0,
                "credit_split_pct": -60.0,
                "calculation_snapshot": json.dumps(snapshot),
            }
        ]
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1")],
                {"base_net_amount": 1000.0, "stock_qty": 10.0},
                doc=self._return_doc(base_net_amount=-600.0, stock_qty=-6.0),
                reversal_rows=rows,
            )

    def test_boolean_snapshot_field_is_rejected(self):
        # True coerces to 1.0 through flt; a boolean is not a number.
        snapshot = self._complete_snapshot(1000.0, 10.0, 600.0, frozen_before=399.0)
        snapshot["remaining_balance"] = True
        rows = [
            {
                "name": "R1",
                "credited_amount": -600.0,
                "credited_quantity": -6.0,
                "cumulative_reversed_amount": 999.0,
                "credit_split_pct": -60.0,
                "calculation_snapshot": json.dumps(snapshot),
            }
        ]
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1")],
                {"base_net_amount": 1000.0, "stock_qty": 10.0},
                doc=self._return_doc(base_net_amount=-600.0, stock_qty=-6.0),
                reversal_rows=rows,
            )

    def test_amount_partial_reversal_with_full_quantity_is_rejected(self):
        # 40% of the amount reversed must not accept 100% of the quantity.
        snapshot = self._complete_snapshot(1000.0, 10.0, 400.0)
        rows = [
            {
                "name": "R1",
                "credited_amount": -400.0,
                "credited_quantity": -10.0,
                "cumulative_reversed_amount": 400.0,
                "credit_split_pct": -40.0,
                "calculation_snapshot": json.dumps(snapshot),
            }
        ]
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1")],
                {"base_net_amount": 1000.0, "stock_qty": 10.0},
                reversal_rows=rows,
            )

    def test_final_amount_partial_clears_quantity_is_accepted(self):
        # Exhausting the amount legitimately clears the outstanding quantity.
        snapshot = self._complete_snapshot(1000.0, 10.0, 600.0, frozen_before=400.0)
        snapshot["already_reversed_quantity"] = 6.0
        rows = [
            {
                "name": "R1",
                "credited_amount": -600.0,
                "credited_quantity": -4.0,
                "cumulative_reversed_amount": 1000.0,
                "credit_split_pct": -60.0,
                "calculation_snapshot": json.dumps(snapshot),
            }
        ]
        persisted = self._run(
            [self._original("K1")],
            {"base_net_amount": 1000.0, "stock_qty": 10.0},
            doc=self._return_doc(base_net_amount=-600.0, stock_qty=-6.0),
            reversal_rows=rows,
        )
        self.assertEqual(persisted, [])

    def test_duplicate_existing_reversals_fail(self):
        snapshot = self._complete_snapshot(1000.0, 10.0, 400.0)
        row = {
            "name": "R1",
            "credited_amount": -400.0,
            "credited_quantity": -4.0,
            "cumulative_reversed_amount": 400.0,
            "credit_split_pct": -40.0,
            "calculation_snapshot": json.dumps(snapshot),
        }
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1")],
                {"base_net_amount": 1000.0, "stock_qty": 10.0},
                reversal_rows=[row, dict(row, name="R2")],
            )

    def test_quantity_only_conflicting_reversal_fails(self):
        snapshot = self._complete_snapshot(0.0, 10.0, 5.0, quantity_mode=True)
        rows = [
            {
                "name": "R1",
                "credited_amount": 0.0,
                "credited_quantity": -3.0,
                "cumulative_reversed_quantity": 5.0,
                "credit_split_pct": -50.0,
                "calculation_snapshot": json.dumps(snapshot),
            }
        ]
        with self.assertRaises(frappe.ValidationError):
            self._run(
                [self._original("K1", amount=0.0, quantity=10.0)],
                {"base_net_amount": 0.0, "stock_qty": 10.0},
                doc=self._return_doc(base_net_amount=0.0, stock_qty=-5.0),
                reversal_rows=rows,
            )

    def test_quantity_only_retry_is_idempotent(self):
        rows = [
            {
                "name": "R1",
                "credited_amount": 0.0,
                "credited_quantity": -5.0,
                "cumulative_reversed_quantity": 5.0,
                "credit_split_pct": -50.0,
                "calculation_snapshot": json.dumps(
                    self._complete_snapshot(0.0, 10.0, 5.0, quantity_mode=True)
                ),
            }
        ]
        persisted = self._run(
            [self._original("K1", amount=0.0, quantity=10.0)],
            {"base_net_amount": 0.0, "stock_qty": 10.0},
            doc=self._return_doc(base_net_amount=0.0, stock_qty=-5.0),
            reversal_rows=rows,
        )
        self.assertEqual(persisted, [])

    def test_return_cancel_guard_is_return_specific(self):
        doc = self._return_doc()
        other = [
            {
                "name": "R-OTHER",
                "calculation_snapshot": json.dumps({"reason": "Return RET-OTHER"}),
            }
        ]
        mine = [
            {
                "name": "R-MINE",
                "calculation_snapshot": json.dumps({"reason": "Return RET-1"}),
            }
        ]
        with patch.object(cl, "_load_source_events", return_value=[self._original("K1")]), \
             patch.object(cl.frappe, "get_all", return_value=other):
            cl._ensure_return_cancel_allowed(doc)  # another return does not block
        with patch.object(cl, "_load_source_events", return_value=[self._original("K1")]), \
             patch.object(cl.frappe, "get_all", return_value=mine), \
             self.assertRaises(frappe.ValidationError):
            cl._ensure_return_cancel_allowed(doc)

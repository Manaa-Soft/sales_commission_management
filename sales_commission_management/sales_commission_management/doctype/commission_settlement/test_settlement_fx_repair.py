from unittest import mock

from frappe.tests import IntegrationTestCase
import frappe
from frappe import _

from sales_commission_management.sales_commission_management.doctype.commission_settlement import (
    commission_settlement as cs_mod,
)
from sales_commission_management.sales_commission_management.doctype.commission_settlement.commission_settlement import (
    CommissionSettlement,
    repair_settlement_fx,
)


class _FakePurchaseInvoice:
    """Minimal stand-in for a Purchase Invoice document."""

    def __init__(self, values):
        self.values = values if isinstance(values, dict) else {}
        self.name = "PI-NEW-FX-0001"
        self.docstatus = 0
        self.supplier = None
        self.company = None
        self.currency = self.values.get("currency")
        self.conversion_rate = self.values.get("conversion_rate")
        self.posting_date = self.values.get("posting_date")
        self.commission_settlement = None
        self.insert = mock.Mock()


class TestSettlementFxRepair(IntegrationTestCase):
    def test_repair_function_importable(self):
        self.assertTrue(callable(repair_settlement_fx))

    def test_repair_requires_settlement(self):
        self.assertRaises(frappe.ValidationError, repair_settlement_fx, None)

    def test_repair_missing_settlement(self):
        self.assertRaises(frappe.ValidationError, repair_settlement_fx, "NONEXISTENT-CS-XYZ")


class TestSettlementFxRepairLogic(IntegrationTestCase):
    """Deterministic (mock-backed) tests for repair_settlement_fx()."""

    def _settlement(self, **overrides):
        values = {
            "name": "CS-FX-0001",
            "docstatus": 1,
            "company": "TEST-CO",
            "supplier": "TEST-SUPPLIER",
            "commission_currency": "USD",
            "settlement_method": "Supplier Purchase Invoice",
            "settlement_currency": "USD",
            "settlement_fx_rate": None,
            "settlement_fx_date": None,
            "settlement_fx_from_currency": None,
            "settlement_fx_to_currency": None,
            "settlement_fx_source": None,
            "settlement_document_type": "Purchase Invoice",
            "settlement_document": "PI-FX-0001",
        }
        values.update(overrides)
        sett = frappe._dict(values)
        sett.add_comment = mock.Mock()
        return sett

    @staticmethod
    def _pi_lookup(pi):
        def _get_value(doctype, name, fields=None, *args, **kwargs):
            if doctype != "Purchase Invoice":
                return None
            if isinstance(fields, (list, tuple)):
                return frappe._dict(pi)
            return pi.get(fields)

        return _get_value

    def _run(self, sett, *, events=None, pi=None, **kwargs):
        pi = pi or {
            "name": "PI-FX-0001",
            "currency": "EUR",
            "conversion_rate": 1.25,
            "posting_date": "2026-01-01",
            "docstatus": 1,
        }
        with mock.patch.object(frappe, "session", frappe._dict(user="Administrator")), \
            mock.patch.object(frappe.db, "exists", return_value=True), \
            mock.patch.object(frappe.db, "sql"), \
            mock.patch.object(frappe, "get_doc", return_value=sett), \
            mock.patch.object(frappe, "get_all", return_value=events or []), \
            mock.patch.object(frappe.db, "get_value", side_effect=self._pi_lookup(pi)), \
            mock.patch.object(frappe.db, "set_value") as set_value, \
            mock.patch.object(cs_mod, "_company_currency", return_value="USD"), \
            mock.patch.object(frappe, "clear_cache"), \
            mock.patch.object(frappe, "log_error"):
            result = repair_settlement_fx(settlement_name=sett.name, **kwargs)
        return result, set_value

    def test_supplier_pi_repair_uses_linked_invoice_rate(self):
        sett = self._settlement()
        result, set_value = self._run(sett)

        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["settlement_currency"], "EUR")
        self.assertAlmostEqual(result["settlement_fx_rate"], 1.25, places=6)
        self.assertEqual(result["settlement_fx_source"], "Purchase Invoice conversion_rate")

        set_value.assert_called_once()
        doctype, name, payload = set_value.call_args[0][:3]
        self.assertEqual(doctype, "Commission Settlement")
        self.assertEqual(name, "CS-FX-0001")
        self.assertEqual(payload["settlement_currency"], "EUR")
        self.assertAlmostEqual(payload["settlement_fx_rate"], 1.25, places=6)
        self.assertEqual(payload["settlement_fx_from_currency"], "EUR")
        self.assertEqual(payload["settlement_fx_to_currency"], "USD")
        self.assertEqual(payload["settlement_fx_source"], "Purchase Invoice conversion_rate")
        self.assertEqual(payload["settlement_fx_date"], "2026-01-01")

    def test_repair_refuses_when_submitted_payout_events_exist(self):
        sett = self._settlement(settlement_method="Manual Approved Route")
        events = [frappe._dict(name="EV-1", event_type="Payout")]
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._run(sett, events=events)
        self.assertIn("payout events already exist", str(ctx.exception))

    def test_valid_snapshot_is_left_unchanged(self):
        sett = self._settlement(
            settlement_method="Manual Approved Route",
            settlement_currency="USD",
            settlement_fx_rate=1.0,
            settlement_fx_date="2026-01-01",
            settlement_fx_from_currency="USD",
            settlement_fx_to_currency="USD",
            settlement_fx_source="Manual Approved Route default",
            settlement_document_type=None,
            settlement_document=None,
        )
        result, set_value = self._run(sett)
        self.assertEqual(result["status"], "unchanged")
        set_value.assert_not_called()

    def test_manual_override_rejects_inconsistent_same_currency_rate(self):
        sett = self._settlement(
            settlement_method="Manual Approved Route",
            settlement_currency="USD",
            settlement_document_type=None,
            settlement_document=None,
        )
        with self.assertRaises(frappe.ValidationError) as ctx:
            self._run(sett, fx_rate=1.5)
        self.assertIn("must be 1", str(ctx.exception))


class TestPurchaseInvoiceFxSnapshot(IntegrationTestCase):
    """Regression tests for the FX snapshot written by _create_purchase_invoice()."""

    def _settlement(self, **overrides):
        values = {
            "doctype": "Commission Settlement",
            "name": "CS-PI-FX-0001",
            "company": "TEST-CO",
            "supplier": "TEST-SUPPLIER",
            "commission_currency": "USD",
            "settlement_currency": "EUR",
            "settlement_fx_rate": None,
            "settlement_fx_date": None,
            "settlement_fx_from_currency": None,
            "settlement_fx_to_currency": None,
            "settlement_fx_source": None,
            "settlement_document_type": None,
            "settlement_document": None,
            "total_payable": 100.0,
            "entries": [
                frappe._dict(amount_included=100.0, base_currency_amount=100.0),
            ],
        }
        values.update(overrides)
        return frappe._dict(values)

    def _create(self, sett, *, get_rate=1.25, pi_docstatus=0):
        created = {}

        def _get_doc(values, name=None):
            if isinstance(values, dict):
                doc = _FakePurchaseInvoice(dict(values))
                doc.name = "PI-NEW-FX-0001"
                created["doc"] = doc
                return doc
            # Reuse path: get_doc("Purchase Invoice", name)
            doc = _FakePurchaseInvoice({})
            existing_name = name if name is not None else (
                getattr(values, "name", None) if hasattr(values, "name") else str(values)
            )
            # Preserve a stable name for reuse assertions.
            doc.name = "PI-EXISTING-0001"
            doc.docstatus = 1
            doc.currency = "EUR"
            doc.conversion_rate = 1.4
            doc.posting_date = "2026-01-01"
            doc.supplier = None
            doc.company = None
            created.setdefault("reuse_doc", doc)
            return doc

        def _get_value(doctype, name=None, field=None, *args, **kwargs):
            if doctype == "Company":
                return "USD"
            return None

        def _get_all(doctype, *args, **kwargs):
            return []

        with mock.patch.object(
            cs_mod, "_commission_settings",
            return_value=frappe._dict(default_commission_item="COMM-ITEM"),
        ), mock.patch.object(
            frappe, "get_cached_value",
            return_value=frappe._dict(is_stock_item=0, item_group="Services"),
        ), mock.patch.object(
            cs_mod, "_resolve_settlement_accounts",
            return_value=(
                "ACC-ACCRUED", "ACC-PAYABLE", "ACC-CLEARING",
                "ACC-EXPENSE", None, None,
            ),
        ), mock.patch.object(
            cs_mod, "_get_accounting_mode", return_value="Subledger Until Settlement"
        ), mock.patch.object(
            cs_mod, "_cp", side_effect=lambda currency=None: 2
        ), mock.patch.object(
            frappe.db, "get_value", side_effect=_get_value
        ), mock.patch.object(
            frappe, "get_all", side_effect=_get_all
        ), mock.patch.object(
            frappe, "get_doc", side_effect=_get_doc
        ), mock.patch.object(
            frappe.db, "set_value"
        ) as set_value, mock.patch(
            "erpnext.setup.utils.get_exchange_rate", return_value=get_rate
        ):
            name = CommissionSettlement._create_purchase_invoice(sett)
        reuse_doc = created.get("reuse_doc")
        return name, created.get("doc"), set_value, reuse_doc

    def test_snapshot_persisted_on_creation(self):
        sett = self._settlement()
        name, pi, set_value, _reuse = self._create(sett)

        self.assertEqual(name, "PI-NEW-FX-0001")
        self.assertIsNotNone(pi)
        self.assertEqual(pi.values["currency"], "EUR")
        self.assertEqual(pi.values["conversion_rate"], 1.25)
        self.assertAlmostEqual(pi.values["items"][0]["rate"], 80.0, places=2)

        set_value.assert_called_once()
        doctype, doc_name, patch = set_value.call_args[0][:3]
        self.assertEqual(doctype, "Commission Settlement")
        self.assertEqual(doc_name, "CS-PI-FX-0001")
        self.assertEqual(patch["settlement_currency"], "EUR")
        self.assertEqual(patch["settlement_fx_rate"], 1.25)
        self.assertEqual(patch["settlement_fx_from_currency"], "EUR")
        self.assertEqual(patch["settlement_fx_to_currency"], "USD")
        self.assertEqual(patch["settlement_fx_source"], "ERPNext get_exchange_rate")
        self.assertEqual(patch["settlement_document_type"], "Purchase Invoice")
        self.assertEqual(patch["settlement_document"], "PI-NEW-FX-0001")

    def test_reuse_path_persists_snapshot_without_recreating(self):
        sett = self._settlement(
            settlement_document_type="Purchase Invoice",
            settlement_document="PI-EXISTING-0001",
        )
        name, _pi, set_value, reuse_doc = self._create(sett, get_rate=None)

        self.assertEqual(name, "PI-EXISTING-0001")
        # No new PI inserted.
        if _pi is not None:
            _pi.insert.assert_not_called()

        # Commission Settlement FX snapshot must be persisted. The reuse path may
        # also link the existing Purchase Invoice back to the settlement; accept
        # that extra idempotent set_value without weakening the snapshot assertions.
        settlement_calls = [
            c for c in set_value.call_args_list
            if c.args and c.args[0] == "Commission Settlement"
        ]
        self.assertEqual(len(settlement_calls), 1)
        _doctype, _name, patch = settlement_calls[0].args[:3]
        self.assertEqual(_doctype, "Commission Settlement")
        self.assertEqual(patch["settlement_fx_rate"], 1.4)
        self.assertEqual(patch["settlement_fx_source"], "Purchase Invoice conversion_rate")
        self.assertEqual(patch["settlement_fx_from_currency"], "EUR")
        self.assertEqual(patch["settlement_fx_to_currency"], "USD")
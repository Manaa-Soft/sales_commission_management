frappe.ui.form.on("Commission Entry", {
    refresh: function (frm) {
        // Explicit lifecycle indicator instead of leaving the status as a
        // loose, unreflected field. The status Select is read-only on the
        // server; mirror it as a coloured document indicator here.
        _set_status_indicator(frm);

        // View group: only documents that actually exist and are related.
        if (frm.doc.original_invoice) {
            frm.add_custom_button(__("Original Invoice"), function () {
                frappe.set_route("Form", "Sales Invoice", frm.doc.original_invoice);
            }, __("View"));
        }
        if (frm.doc.return_invoice) {
            frm.add_custom_button(__("Return Invoice"), function () {
                frappe.set_route("Form", "Sales Invoice", frm.doc.return_invoice);
            }, __("View"));
        }
        if (frm.doc.sales_invoice && frm.doc.sales_invoice !== frm.doc.original_invoice) {
            frm.add_custom_button(__("Sales Invoice"), function () {
                frappe.set_route("Form", "Sales Invoice", frm.doc.sales_invoice);
            }, __("View"));
        }
        if (frm.doc.source_doctype && frm.doc.source_name) {
            frm.add_custom_button(__(frm.doc.source_doctype), function () {
                frappe.set_route("Form", frm.doc.source_doctype, frm.doc.source_name);
            }, __("View"));
        }
        if (frm.doc.source_payment_entry) {
            frm.add_custom_button(__("Source Payment Entry"), function () {
                frappe.set_route("Form", "Payment Entry", frm.doc.source_payment_entry);
            }, __("View"));
        }
        if (frm.doc.plan) {
            frm.add_custom_button(__("Commission Plan"), function () {
                frappe.set_route("Form", "Commission Plan", frm.doc.plan);
            }, __("View"));
        }
        if (frm.doc.rule) {
            frm.add_custom_button(__("Commission Rule"), function () {
                frappe.set_route("Form", "Commission Rule", frm.doc.rule);
            }, __("View"));
        }
        if (frm.doc.settlement) {
            frm.add_custom_button(__("Commission Settlement"), function () {
                frappe.set_route("Form", "Commission Settlement", frm.doc.settlement);
            }, __("View"));
        }
        if (frm.doc.accrual_batch) {
            frm.add_custom_button(__("Accrual Batch"), function () {
                frappe.set_route("Form", "Commission Accrual Batch", frm.doc.accrual_batch);
            }, __("View"));
        }
        if (frm.doc.reversal_journal_entry) {
            frm.add_custom_button(__("Reversal Journal Entry"), function () {
                frappe.set_route("Form", "Journal Entry", frm.doc.reversal_journal_entry);
            }, __("View"));
        }
        if (frm.doc.reverses_entry) {
            frm.add_custom_button(__("Reversed Entry"), function () {
                frappe.set_route("Form", "Commission Entry", frm.doc.reverses_entry);
            }, __("View"));
        }
        if (frm.doc.original_entry) {
            frm.add_custom_button(__("Original Entry"), function () {
                frappe.set_route("Form", "Commission Entry", frm.doc.original_entry);
            }, __("View"));
        }
        if (frm.doc.sales_person) {
            frm.add_custom_button(__("Sales Person"), function () {
                frappe.set_route("Form", "Sales Person", frm.doc.sales_person);
            }, __("View"));
        }
        if (frm.doc.sales_partner) {
            frm.add_custom_button(__("Sales Partner"), function () {
                frappe.set_route("Form", "Sales Partner", frm.doc.sales_partner);
            }, __("View"));
        }
        if (frm.doc.employee) {
            frm.add_custom_button(__("Employee"), function () {
                frappe.set_route("Form", "Employee", frm.doc.employee);
            }, __("View"));
        }
        if (frm.doc.supplier) {
            frm.add_custom_button(__("Supplier"), function () {
                frappe.set_route("Form", "Supplier", frm.doc.supplier);
            }, __("View"));
        }
        if (frm.doc.item_code) {
            frm.add_custom_button(__("Item"), function () {
                frappe.set_route("Form", "Item", frm.doc.item_code);
            }, __("View"));
        }
    },
});

function _set_status_indicator(frm) {
    var status = frm.doc.status || "Earned";
    var color_map = {
        "Earned": "blue",
        "Accrued": "orange",
        "Payable": "green",
        "Partially Paid": "orange",
        "Paid": "green",
        "Reserved": "yellow",
        "Reversed": "red",
        "Adjusted": "gray",
    };
    var color = color_map[status] || "gray";

    // Preserve the native document lifecycle status alongside the commission
    // status so the submitted/cancelled state is not hidden by the commission
    // status.
    var label = __(status);
    if (frm.doc.docstatus === 1) {
        label = __("Submitted") + " \u00b7 " + label;
    } else if (frm.doc.docstatus === 2) {
        label = __("Cancelled") + " \u00b7 " + label;
    }
    frm.page.set_indicator(label, color);

    // Secondary indicators for the sub-statuses that otherwise read as loose
    // flags deciding the screen.
    var accrual = frm.doc.accrual_status || "Not Accrued";
    var collection = frm.doc.collection_status || "Not Eligible";
    var settlement = frm.doc.settlement_status || "Not Reserved";

    if (frm.doc.docstatus === 1) {
        frm.dashboard.add_indicator(__("Accrual: {0}", [__(accrual)]), _color_for_accrual(accrual));
        frm.dashboard.add_indicator(__("Collection: {0}", [__(collection)]), _color_for_collection(collection));
        frm.dashboard.add_indicator(__("Settlement: {0}", [__(settlement)]), _color_for_settlement(settlement));
    }
}

function _color_for_accrual(value) {
    return {
        "Not Accrued": "gray",
        "Partially Accrued": "orange",
        "Accrued": "green",
        "Reversed": "red",
    }[value] || "gray";
}

function _color_for_collection(value) {
    return {
        "Not Eligible": "gray",
        "Partially Eligible": "orange",
        "Eligible": "green",
    }[value] || "gray";
}

function _color_for_settlement(value) {
    return {
        "Not Reserved": "gray",
        "Partially Reserved": "orange",
        "Reserved": "blue",
        "Partially Paid": "orange",
        "Paid": "green",
    }[value] || "gray";
}

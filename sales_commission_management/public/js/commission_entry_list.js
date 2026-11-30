frappe.listview_settings["Commission Entry"] = {
    disable_count: 0,
    disable_auto_refresh: 0,
    disable_sidebar_stats: 0,
    disable_automatic_recency_filters: 0,
    show_tags: 0,
    disable_comment_count: 0,
    disable_scrolling: 0,
    allow_edit: 0,

    onload: function (listview) {
        if (listview.view !== "List") return;

        const renames = {
            collection_status: __("Customer Collection"),
            outstanding_amount: __("Outstanding Amount"),
            earned_commission: __("Earned Commission"),
            paid_amount: __("Paid Amount"),
            payable_amount: __("Payable Amount"),
            collection_eligible_amount: __("Collection Eligible Amount"),
            settled_amount: __("Settled Amount (Actual Payout)"),
            sales_invoice: __("Sales Invoice"),
            sales_person: __("Beneficiary"),
            item_name: __("Item"),
            posting_date: __("Posting Date"),
            accrual_status: __("Accrual Status"),
            status: __("Status"),
        };

        // Ensure the commission payment status field is visible in the view list
        if (
            !listview.columns.some(
                (col) => col.type === "Field" && col.df && col.df.fieldname === "status"
            )
        ) {
            const status_df = frappe.meta.get_docfield
                ? frappe.meta.get_docfield("Commission Entry", "status")
                : null;
            listview.columns.push({
                type: "Field",
                df: status_df || { fieldname: "status", label: __("Status") },
            });
        }

        // Ensure the requested columns exist in the view list
        const required_fields = [
            "sales_invoice",
            "sales_person",
            "accrual_status",
            "earned_commission",
            "payable_amount",
            "collection_eligible_amount",
            "paid_amount",
            "settled_amount",
            "outstanding_amount",
            "status",
        ];
        required_fields.forEach((fieldname) => {
            if (
                !listview.columns.some(
                    (col) =>
                        col.type === "Field" &&
                        col.df &&
                        col.df.fieldname === fieldname
                )
            ) {
                const df = frappe.meta.get_docfield
                    ? frappe.meta.get_docfield("Commission Entry", fieldname)
                    : null;
                listview.columns.push({
                    type: "Field",
                    df: df || {
                        fieldname: fieldname,
                        label: renames[fieldname] || fieldname,
                    },
                });
            }
        });

        listview.columns = listview.columns.map((col) => {
            // Special Frappe status indicator column
            if (col.type === "Status") {
                return {
                    ...col,
                    df: {
                        ...(col.df || {}),
                        fieldname: "status",
                        label: __("Commission Payment Status"),
                    },
                };
            }

            if (!col.df) return col;

            const label = renames[col.df.fieldname];

            return label
                ? { ...col, df: { ...col.df, label } }
                : col;
        });

        // Reorder columns: ID, Beneficiary, Commission Payment Status (indicator),
        // Accrual Status, Status, Sales Invoice, then amounts
        const priority = [
            "name", // ID (Subject)
            "sales_person", // Beneficiary
            "__indicator__", // Commission Payment Status (Status-type column)
            "accrual_status", // Accrual Status
            "status", // Status
            "sales_invoice", // Sales Invoice
            "earned_commission", // Earned Commission
            "payable_amount", // Payable Amount
            "collection_eligible_amount", // Collection Eligible Amount
            "paid_amount", // Paid Amount
            "settled_amount", // Settled Amount (Actual Payout)
            "outstanding_amount", // Outstanding Amount
        ];
        const ordered = [];
        const remaining = [...listview.columns];
        priority.forEach((key) => {
            const idx = remaining.findIndex((col) => {
                if (key === "name") {
                    return col.type === "Subject";
                }
                if (key === "__indicator__") {
                    return col.type === "Status";
                }
                return (
                    col.type === "Field" &&
                    col.df &&
                    col.df.fieldname === key
                );
            });
            if (idx !== -1) {
                ordered.push(remaining.splice(idx, 1)[0]);
            }
        });
        listview.columns = ordered;

        listview.render_header(true);
    },

    add_fields: [
        "docstatus",
        "status",
        "collection_status",
        "accrual_status",
        "earned_commission",
        "payable_amount",
        "collection_eligible_amount",
        "paid_amount",
        "settled_amount",
        "outstanding_amount",
        "sales_invoice",
        "sales_person",
        "sales_partner",
        "item_name",
        "posting_date",
    ],

    get_indicator: function (doc) {
        const docstatus = Number(doc.docstatus || 0);

        if (docstatus === 0) {
            return [__("Draft"), "gray", "docstatus,=,0"];
        }

        if (docstatus === 2) {
            return [__("Cancelled"), "gray", "docstatus,=,2"];
        }

        const states = {
            "Earned": ["Earned", "blue"],
            "Accrued": ["Accrued", "blue"],
            "Payable": ["Payable", "orange"],
            "Reserved": ["Reserved", "blue"],
            "Partially Paid": ["Partially Paid", "orange"],
            "Paid": ["Paid", "green"],
            "Reversed": ["Reversed", "gray"],
            "Adjusted": ["Adjusted", "gray"],
        };
        const [label, color] =
            states[doc.status] || ["Unknown", "gray"];

        return [
            __(label),
            color,
            "status,=," + doc.status,
        ];
    },

    formatters: {
        sales_person: function (value, df, doc) {
            const beneficiary = (doc && (doc.sales_person || doc.sales_partner)) || value;
            return frappe.utils.escape_html(beneficiary || "");
        },
        collection_status: function (value) {
            const states = {
                "Not Eligible": ["Not Collected", "gray"],
                "Partially Eligible": ["Partially Collected", "orange"],
                "Eligible": ["Fully Collected", "green"],
            };

            const [label, theme] =
                states[value] || [value || __("Unknown"), "gray"];

            return frappe.ui.badge.html({
                label: __(label),
                theme: theme,
            });
        },
    },
};

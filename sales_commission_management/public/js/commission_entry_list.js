frappe.listview_settings["Commission Entry"] = {
    onload: function (listview) {
        if (listview.view !== "List") return;

        const renames = {
            collection_status: __("Customer Collection"),
            outstanding_amount: __("Remaining Commission"),
            earned_commission: __("Total Commission"),
            paid_amount: __("Paid"),
            sales_invoice: __("Sales Invoice"),
            sales_person: __("Sales Person"),
            item_name: __("Item"),
            posting_date: __("Posting Date"),
        };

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

        listview.render_header(true);
    },

    add_fields: [
        "docstatus",
        "status",
        "collection_status",
        "earned_commission",
        "paid_amount",
        "outstanding_amount",
        "sales_invoice",
        "sales_person",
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

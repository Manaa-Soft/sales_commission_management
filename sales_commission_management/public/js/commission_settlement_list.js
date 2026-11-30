frappe.listview_settings["Commission Settlement"] = {
    onload: function (listview) {
        if (listview.view !== "List") return;

        const renames = {
            approval_date: __("Approval Date"),
            beneficiary: __("Beneficiary"),
            settlement_method: __("Settlement Method"),
            total_payable: __("Settlement Amount"),
            actual_paid_amount: __("Paid"),
            outstanding_payout_amount: __("Remaining"),
            payout_status: __("Payment Status"),
        };

        // Ensure the requested columns exist in the view list
        const required_fields = [
            "beneficiary",
            "settlement_method",
            "total_payable",
            "actual_paid_amount",
            "outstanding_payout_amount",
            "approval_date",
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
                    ? frappe.meta.get_docfield("Commission Settlement", fieldname)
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
                        fieldname: "payout_status",
                        label: __("Payment Status"),
                    },
                };
            }

            if (!col.df) return col;

            const label = renames[col.df.fieldname];

            return label
                ? { ...col, df: { ...col.df, label } }
                : col;
        });

        // Reorder columns: ID, Beneficiary, Payment Status (indicator), then details
        const priority = [
            "name", // ID (Subject)
            "beneficiary", // Beneficiary
            "__indicator__", // Payment Status (Status-type column)
            "settlement_method", // Settlement Method
            "total_payable", // Settlement Amount
            "actual_paid_amount", // Paid
            "outstanding_payout_amount", // Remaining
            "approval_date", // Approval Date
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
        "payout_status",
        "total_payable",
        "actual_paid_amount",
        "outstanding_payout_amount",
        "beneficiary",
        "settlement_method",
        "approval_date",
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
            "Not Paid": ["Awaiting Payment", "orange"],
            "Payroll Accrued": ["Payroll Accrued", "blue"],
            "Disbursement Recorded": ["Disbursement Recorded", "blue"],
            "Partially Paid": ["Partially Paid", "orange"],
            "Paid": ["Paid", "green"],
            "Recovery Due": ["Recovery Due", "red"],
            "Recovered": ["Recovered", "green"],
            "Cancelled": ["Cancelled", "gray"],
        };

        const [label, color] =
            states[doc.payout_status] || ["Unknown", "gray"];

        return [
            __(label),
            color,
            "payout_status,=," + doc.payout_status,
        ];
    },
};

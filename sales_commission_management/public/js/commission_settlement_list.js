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

        listview.columns = listview.columns.map((col) => {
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

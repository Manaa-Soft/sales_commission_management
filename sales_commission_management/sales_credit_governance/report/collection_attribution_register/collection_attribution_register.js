// frappe.query_reports["Collection Attribution Register"]
frappe.query_reports["Collection Attribution Register"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
		{ fieldname: "payment_entry", label: __("Payment Entry"), fieldtype: "Link", options: "Payment Entry" },
		{ fieldname: "reference_name", label: __("Reference Document"), fieldtype: "Data" },
		{
			fieldname: "operation_type",
			label: __("Operation"),
			fieldtype: "Select",
			options: ["", "Submit", "Cancel", "Unreconcile", "Reconcile", "Adjustment"],
		},
	],
};

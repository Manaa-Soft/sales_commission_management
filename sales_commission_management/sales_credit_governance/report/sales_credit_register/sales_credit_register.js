// frappe.query_reports["Sales Credit Register"]
frappe.query_reports["Sales Credit Register"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{ fieldname: "recipient", label: __("Recipient"), fieldtype: "Data" },
		{
			fieldname: "event_type",
			label: __("Event Type"),
			fieldtype: "Select",
			options: ["", "Credit", "Reversal"],
		},
		{
			fieldname: "credit_pool",
			label: __("Pool"),
			fieldtype: "Select",
			options: ["", "PRIMARY_SELLER", "TEAM_ROLLUP", "PARTNER_OVERLAY"],
		},
		{ fieldname: "source_document", label: __("Source Document"), fieldtype: "Data" },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
	],
};

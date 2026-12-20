frappe.query_reports["Target Reconciliation"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company" },
		{
			fieldname: "owner_type",
			label: __("Owner Type"),
			fieldtype: "Select",
			options: ["", "Sales Person", "Sales Partner"],
		},
		{
			fieldname: "owner",
			label: __("Owner"),
			fieldtype: "Dynamic Link",
			options: "owner_type",
		},
		{ fieldname: "fiscal_year", label: __("Fiscal Year"), fieldtype: "Link", options: "Fiscal Year" },
		{ fieldname: "only_problems", label: __("Only Problems"), fieldtype: "Check", default: 0 },
	],
};

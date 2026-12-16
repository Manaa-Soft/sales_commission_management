frappe.query_reports["Commission Component Register"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date" },
		{
			fieldname: "plan",
			label: __("Commission Plan"),
			fieldtype: "Link",
			options: "Commission Plan",
		},
		{
			fieldname: "plan_version",
			label: __("Plan Version"),
			fieldtype: "Link",
			options: "Commission Plan Version",
		},
		{ fieldname: "stack_group", label: __("Stack Group"), fieldtype: "Data" },
		{
			fieldname: "beneficiary_type",
			label: __("Beneficiary Type"),
			fieldtype: "Select",
			options: "\nSales Person\nSales Partner",
		},
		{
			fieldname: "sales_person",
			label: __("Sales Person"),
			fieldtype: "Link",
			options: "Sales Person",
		},
		{
			fieldname: "sales_partner",
			label: __("Sales Partner"),
			fieldtype: "Link",
			options: "Sales Partner",
		},
		{ fieldname: "status", label: __("Status"), fieldtype: "Data" },
	],
};

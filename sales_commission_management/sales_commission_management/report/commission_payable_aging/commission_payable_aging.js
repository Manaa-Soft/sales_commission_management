frappe.query_reports["Commission Payable Aging"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			reqd: 1,
			default: frappe.defaults.get_user_default("Company"),
		},
		{ fieldname: "as_on_date", label: __("As On Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{
			fieldname: "plan",
			label: __("Commission Plan"),
			fieldtype: "Link",
			options: "Commission Plan",
		},
		{
			fieldname: "beneficiary_type",
			label: __("Beneficiary Type"),
			fieldtype: "Select",
			options: "\nSales Person\nSales Partner",
		},
	],
};

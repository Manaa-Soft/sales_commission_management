frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Assignment Status"] = {
	method: "sales_commission_management.sales_commission_management.organization_dashboard.chart_assignment_status",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
		},
	],
};
frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Target Status Distribution"] = {
	method: "sales_commission_management.sales_commission_management.target_performance.chart_target_status_distribution",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
		{
			fieldname: "period",
			label: __("Period"),
			fieldtype: "Select",
			options: "Monthly\nQuarterly\nYearly",
			default: "Monthly",
		},
	],
};
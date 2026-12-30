frappe.provide("frappe.dashboards.chart_sources");

frappe.dashboards.chart_sources["Performance Attainment Distribution"] = {
	method: "sales_commission_management.sales_performance.performance_dashboard.chart_performance_attainment_distribution",
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
		},
	],
};